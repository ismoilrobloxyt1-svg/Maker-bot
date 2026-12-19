import logging
import re
from datetime import timedelta
from urllib.parse import urlparse

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.constants import BOT_TYPES, MAKER_SCOPE
from app.models import (
    BotDraft, BotInstance, BotType, Game, Payment, PaymentPackage, ProductCategory,
    PromoCode, PromoRedemption, ReferralSetting, Transaction, User, utcnow,
)
from app.security import decrypt_text, encrypt_text, token_hash
from app.services.common import (
    bot_scope, get_setting, iso, promo_effect, redeem_promo, stars_for,
    validate_promo,
)

log = logging.getLogger(__name__)
TOKEN_RE = re.compile(r"^\d{6,12}:[A-Za-z0-9_-]{30,}$")


class BotCreationError(ValueError):
    pass


class InsufficientBalance(BotCreationError):
    pass


async def validate_bot_token(token: str) -> dict:
    token = (token or "").strip()
    if not TOKEN_RE.match(token):
        raise BotCreationError("Token formati noto'g'ri. BotFather bergan tokenni to'liq yuboring.")
    from aiogram import Bot
    bot = Bot(token=token)
    try:
        me = await bot.get_me()
    except Exception as exc:  # noqa: BLE001
        raise BotCreationError("Token Telegram tomonidan tasdiqlanmadi. Tokenni tekshirib qayta yuboring.") from exc
    finally:
        try:
            await bot.session.close()
        except Exception:  # noqa: BLE001
            pass
    return {"id": me.id, "username": me.username, "first_name": me.first_name, "token": token}


def normalize_buttons(raw) -> list[dict]:
    if raw is None:
        return []
    if isinstance(raw, str):
        items = []
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            if " - " in line:
                label, url = line.split(" - ", 1)
            elif "|" in line:
                label, url = line.split("|", 1)
            else:
                raise BotCreationError("Tugma formati: Tugma nomi - https://havola")
            items.append({"label": label.strip(), "url": url.strip()})
    elif isinstance(raw, list):
        items = raw
    else:
        raise BotCreationError("Tugmalar ro'yxati noto'g'ri")
    if len(items) > 12:
        raise BotCreationError("Ko'pi bilan 12 ta tugma qo'shing")
    result: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            raise BotCreationError("Tugma formati noto'g'ri")
        label = str(item.get("label", "")).strip()
        url = str(item.get("url", "")).strip()
        if not label or len(label) > 64:
            raise BotCreationError("Tugma nomi 1-64 belgidan iborat bo'lishi kerak")
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise BotCreationError(f"'{label}' tugmasi uchun to'g'ri http(s) havola kiriting")
        result.append({"label": label, "url": url})
    return result


async def token_in_use(session: AsyncSession, hashed: str, exclude_bot_id: int | None = None) -> bool:
    query = select(BotInstance.id).where(BotInstance.token_hash == hashed)
    if exclude_bot_id:
        query = query.where(BotInstance.id != exclude_bot_id)
    return (await session.execute(query)).first() is not None


async def create_draft(session: AsyncSession, user: User, bot_type: str, token: str | None, name: str,
                       description: str, start_message: str, buttons, me: dict | None = None,
                       token_encrypted: str | None = None, hashed: str | None = None) -> BotDraft:
    if bot_type not in BOT_TYPES:
        raise BotCreationError("Bot turi topilmadi")
    if me is None:
        me = await validate_bot_token(token or "")
    if not me.get("username"):
        raise BotCreationError("Bot username aniqlanmadi")
    if token_encrypted is None:
        if not token:
            raise BotCreationError("Bot tokeni topilmadi")
        token_encrypted = encrypt_text(token)
    hashed = hashed or (token_hash(token) if token else None)
    if not hashed:
        raise BotCreationError("Bot tokeni topilmadi")
    if await token_in_use(session, hashed):
        raise BotCreationError("Bu token allaqachon boshqa botga ulangan")
    username = me["username"].lower()
    exists = (
        await session.execute(select(BotInstance.id).where(BotInstance.username == username, BotInstance.deleted_at.is_(None)))
    ).first()
    if exists:
        raise BotCreationError("Bu bot allaqachon tizimda mavjud")
    name = (name or me.get("first_name") or "Mening botim").strip()[:128]
    if not name:
        raise BotCreationError("Bot nomini kiriting")
    normalized = normalize_buttons(buttons)
    draft = BotDraft(
        user_id=user.id, bot_type=bot_type, name=name, username=username,
        telegram_bot_id=me.get("id"), token_encrypted=token_encrypted, token_hash=hashed,
        description=(description or "").strip()[:2000], start_message=(start_message or "").strip()[:2000],
        buttons=normalized, status="draft", expires_at=utcnow() + timedelta(hours=24),
    )
    session.add(draft)
    await session.flush()
    await quote_draft(session, draft, user)
    return draft


async def is_trial_eligible(session: AsyncSession, user: User) -> bool:
    if user.trial_used:
        return False
    prior = (
        await session.execute(
            select(BotInstance.id).where(BotInstance.owner_id == user.id, BotInstance.is_trial.is_(True))
        )
    ).first()
    return prior is None


async def quote_draft(session: AsyncSession, draft: BotDraft, user: User) -> None:
    if draft.status == "completed":
        return
    if await is_trial_eligible(session, user):
        draft.is_trial = True
        draft.amount_som = 0
        draft.discount_som = 0
        draft.stars = 0
        return
    draft.is_trial = False
    base = await session.get(BotType, draft.bot_type)
    if base is None or not base.active:
        raise BotCreationError("Bu bot turi vaqtincha o'chirilgan")
    discount = min(draft.discount_som, base.price)
    draft.amount_som = max(0, base.price - discount)
    rate = int(await get_setting(session, "star_rate_som") or 180)
    draft.stars = stars_for(draft.amount_som, rate)


async def apply_promo_to_draft(session: AsyncSession, draft: BotDraft, code: str, user: User) -> PromoCode:
    if draft.status == "completed":
        raise BotCreationError("Bu loyiha allaqachon yakunlangan")
    if draft.is_trial:
        raise BotCreationError("Bepul sinov uchun promokod kerak emas")
    promo = await validate_promo(session, MAKER_SCOPE, code, user.id, "subscription")
    base = await session.get(BotType, draft.bot_type)
    discount, _ = promo_effect(promo, base.price, "subscription")
    draft.promo_code_id = promo.id
    draft.discount_som = discount
    await quote_draft(session, draft, user)
    return promo


async def _redeem_for_draft(session: AsyncSession, draft: BotDraft, user_id: int) -> None:
    if not draft.promo_code_id:
        return
    promo = await session.get(PromoCode, draft.promo_code_id)
    if promo is None:
        raise BotCreationError("Promokod topilmadi")
    existing = (
        await session.execute(
            select(PromoRedemption).where(
                PromoRedemption.promo_code_id == promo.id, PromoRedemption.user_id == user_id
            )
        )
    ).scalar_one_or_none()
    if existing:
        if existing.reference == f"draft:{draft.id}":
            return
        raise BotCreationError("Siz bu promokodni allaqachon ishlatgansiz")
    await redeem_promo(session, promo, user_id, f"draft:{draft.id}")


async def _seed_bot_content(session: AsyncSession, bot: BotInstance) -> None:
    if bot.bot_type == "donate":
        for i, (name, emoji) in enumerate([
            ("PUBG UC", "🔫"), ("Roblox Robux", "🟥"), ("Telegram Stars", "⭐"),
            ("Telegram Premium", "💎"), ("Telegram Gifts", "🎁"),
        ]):
            session.add(ProductCategory(bot_id=bot.id, name=name, emoji=emoji, sort_order=i))
    elif bot.bot_type == "game":
        questions = []
        pairs = [(7, 8), (9, 6), (12, 4), (15, 5), (11, 3)]
        for a, b in pairs:
            answer = a * b
            options = sorted({answer, answer + 2, max(1, answer - 3), answer + 10})
            opt_strings = [str(x) for x in options]
            questions.append({"q": f"{a} × {b} = ?", "options": opt_strings, "answer": opt_strings.index(str(answer))})
        session.add(Game(
            bot_id=bot.id, title="Tezkor matematika", emoji="🧮",
            description="5 ta misol. Har bir to'g'ri javob uchun ball oling.",
            time_per_question=20, points_per_correct=10, active=True, questions=questions,
        ))
    elif bot.bot_type == "payment":
        packages = await get_setting(session, "topup_packages") or []
        for i, pkg in enumerate(packages):
            session.add(PaymentPackage(
                bot_id=bot.id, label=pkg.get("label") or f"{pkg['som']:,} so'm".replace(",", " "),
                amount_som=int(pkg["som"]), bonus_som=int(pkg.get("bonus", 0)), sort_order=i,
            ))


async def finalize_draft(session: AsyncSession, draft: BotDraft, start_runtime: bool = True,
                         paid: bool = False) -> BotInstance:
    """Create a bot from a paid or trial draft. Commits the transaction.

    paid=True is passed only after the subscription payment has been confirmed (balance or Stars).
    """
    user = (
        await session.execute(select(User).where(User.id == draft.user_id).with_for_update())
    ).scalar_one()
    draft = (
        await session.execute(select(BotDraft).where(BotDraft.id == draft.id).with_for_update())
    ).scalar_one()
    if draft.status == "completed" and draft.bot_id:
        return await session.get(BotInstance, draft.bot_id)
    if draft.status == "canceled":
        raise BotCreationError("Loyiha bekor qilingan")
    now = utcnow()
    if paid:
        days = int(await get_setting(session, "trial_days" if draft.is_trial else "subscription_days") or (7 if draft.is_trial else 30))
    else:
        await quote_draft(session, draft, user)
        if draft.is_trial:
            if not await is_trial_eligible(session, user):
                raise BotCreationError("Bepul sinov allaqachon ishlatilgan")
            days = int(await get_setting(session, "trial_days") or 7)
        else:
            days = int(await get_setting(session, "subscription_days") or 30)
            if draft.amount_som > 0:
                raise BotCreationError("Obuna to'lovi tasdiqlanmagan")
    try:
        token = decrypt_text(draft.token_encrypted)
    except ValueError as exc:
        raise BotCreationError("Bot tokenini ochib bo'lmadi. TOKEN_ENCRYPTION_KEY ni tekshiring.") from exc
    settings_json: dict = {}
    if draft.bot_type == "builder":
        settings_json["builder"] = {
            "start_message": draft.start_message or f"👋 {draft.name} ga xush kelibsiz!",
            "description": draft.description,
            "image_url": None,
            "buttons": draft.buttons or [],
            "auto_replies": [],
            "fallback_text": "Kerakli bo'limni pastdagi 🚀 Mini App tugmasidan oching.",
        }
    elif draft.bot_type == "referral_stars":
        settings_json["stars"] = {"reward_per_referral": 2, "min_withdraw": 50, "gift_id": ""}
    bot = BotInstance(
        owner_id=user.id, bot_type=draft.bot_type, name=draft.name, username=draft.username,
        telegram_bot_id=draft.telegram_bot_id, token_encrypted=draft.token_encrypted,
        token_hash=draft.token_hash, description=draft.description, start_message=draft.start_message,
        buttons=draft.buttons or [], settings=settings_json, status="running",
        is_trial=draft.is_trial, subscription_start=now, subscription_end=now + timedelta(days=days),
        last_started_at=now,
    )
    session.add(bot)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise BotCreationError("Bu token yoki username allaqachon ishlatilgan") from exc
    if await session.get(ReferralSetting, bot_scope(bot.id)) is None:
        default_percent = int(await get_setting(session, "default_referral_percent") or 20)
        hold = int(await get_setting(session, "referral_hold_hours") or 0)
        session.add(ReferralSetting(scope=bot_scope(bot.id), percent=default_percent, enabled=True, hold_hours=hold))
    await _seed_bot_content(session, bot)
    if draft.is_trial:
        user.trial_used = True
    draft.status = "completed"
    draft.bot_id = bot.id
    draft.token_encrypted = ""
    draft.token_hash = ""
    draft.discount_som = 0
    await session.commit()
    await session.refresh(bot)
    if start_runtime:
        try:
            from app.bot import runtime
            await runtime.ensure_instance(bot.id)
        except Exception as exc:  # noqa: BLE001
            log.exception("Failed to start new bot %s: %s", bot.id, exc)
    return bot


async def start_draft_payment(session: AsyncSession, draft: BotDraft, user: User, method: str, bot) -> dict:
    """Pay for a new bot with balance or create a Stars invoice link. Returns result dict."""
    draft = (await session.execute(select(BotDraft).where(BotDraft.id == draft.id).with_for_update())).scalar_one()
    if draft.user_id != user.id:
        raise BotCreationError("Bu loyiha sizga tegishli emas")
    if draft.status == "completed":
        bot_row = await session.get(BotInstance, draft.bot_id)
        return {"status": "completed", "bot": bot_row}
    if draft.status == "canceled":
        raise BotCreationError("Loyiha bekor qilingan")
    user = (await session.execute(select(User).where(User.id == user.id).with_for_update())).scalar_one()
    await quote_draft(session, draft, user)
    if draft.is_trial:
        bot_row = await finalize_draft(session, draft)
        return {"status": "completed", "bot": bot_row}
    if draft.amount_som <= 0:
        raise BotCreationError("Narx aniqlanmadi. Bot turi narxini tekshiring.")
    base = await session.get(BotType, draft.bot_type)
    if method == "balance":
        if user.balance < draft.amount_som:
            raise InsufficientBalance(f"Balans yetarli emas. Kerak: {draft.amount_som:,} so'm.".replace(",", " "))
        await _redeem_for_draft(session, draft, user.id)
        user.balance -= draft.amount_som
        payment = Payment(
            user_id=user.id, scope=MAKER_SCOPE, purpose="new_bot", reference=str(draft.id),
            description=f"{base.name} obunasi (30 kun) — {draft.name}", amount_som=draft.amount_som,
            stars=0, provider="balance", promo_code_id=draft.promo_code_id, status="paid",
            paid_at=utcnow(), meta={"draft_id": draft.id, "bot_type": draft.bot_type},
        )
        session.add(payment)
        await session.flush()
        session.add(Transaction(user_id=user.id, scope=MAKER_SCOPE, amount=-draft.amount_som,
                                type="subscription", description=payment.description, reference=f"payment:{payment.id}"))
        bot_row = await finalize_draft(session, draft, paid=True)
        return {"status": "completed", "bot": bot_row}
    if method == "stars":
        if bot is None:
            raise BotCreationError("Telegram bot ulanmagan. Stars to'lovi vaqtincha ishlamaydi.")
        await _redeem_for_draft(session, draft, user.id)
        payment = Payment(
            user_id=user.id, scope=MAKER_SCOPE, purpose="new_bot", reference=str(draft.id),
            description=f"{base.name} obunasi (30 kun) — {draft.name}", amount_som=draft.amount_som,
            stars=draft.stars, provider="telegram_stars", promo_code_id=draft.promo_code_id,
            status="pending", meta={"draft_id": draft.id, "bot_type": draft.bot_type},
        )
        session.add(payment)
        draft.status = "awaiting_payment"
        await session.flush()
        try:
            link = await create_stars_invoice_link(
                bot, f"{base.emoji} {base.name} — 30 kun",
                f"{draft.name} boti uchun oylik obuna. Mini App avtomatik ulanadi.", f"pay:{payment.id}", draft.stars,
            )
        except Exception as exc:  # noqa: BLE001
            await session.rollback()
            raise BotCreationError("Stars hisob-fakturasini yaratib bo'lmadi. Keyinroq qayta urinib ko'ring.") from exc
        await session.commit()
        return {"status": "pending", "payment_id": payment.id, "invoice_url": link,
                "stars": draft.stars, "amount_som": draft.amount_som}
    raise BotCreationError("To'lov usuli noto'g'ri")


async def create_stars_invoice_link(bot, title: str, description: str, payload: str, stars: int) -> str:
    from aiogram.types import LabeledPrice
    return await bot.create_invoice_link(
        title=title[:32], description=description[:255], payload=payload, currency="XTR",
        prices=[LabeledPrice(label=title[:32], amount=max(1, stars))],
    )


async def send_stars_invoice(bot, chat_id: int, title: str, description: str, payload: str, stars: int):
    from aiogram.types import LabeledPrice
    return await bot.send_invoice(
        chat_id=chat_id, title=title[:32], description=description[:255], payload=payload, currency="XTR",
        prices=[LabeledPrice(label=title[:32], amount=max(1, stars))],
    )


async def start_renewal(session: AsyncSession, user: User, bot_row: BotInstance, method: str, bot,
                        promo_code: str | None = None) -> dict:
    if bot_row.deleted_at is not None:
        raise BotCreationError("Bot o'chirilgan")
    base = await session.get(BotType, bot_row.bot_type)
    if base is None:
        raise BotCreationError("Bot turi topilmadi")
    user = (await session.execute(select(User).where(User.id == user.id).with_for_update())).scalar_one()
    days = int(await get_setting(session, "subscription_days") or 30)
    rate = int(await get_setting(session, "star_rate_som") or 180)
    amount = base.price
    promo = None
    if promo_code:
        promo = await validate_promo(session, MAKER_SCOPE, promo_code, user.id, "subscription")
        discount, _ = promo_effect(promo, amount, "subscription")
        amount = max(0, amount - discount)
    if method == "balance":
        if user.balance < amount:
            raise InsufficientBalance(f"Balans yetarli emas. Kerak: {amount:,} so'm.".replace(",", " "))
        if promo:
            await redeem_promo(session, promo, user.id, f"renewal:{bot_row.id}")
        user.balance -= amount
        payment = Payment(
            user_id=user.id, scope=MAKER_SCOPE, purpose="renewal", reference=str(bot_row.id),
            description=f"{base.name} obunasi ({days} kun) — {bot_row.name}", amount_som=amount, stars=0,
            provider="balance", promo_code_id=promo.id if promo else None, status="paid", paid_at=utcnow(),
            meta={"bot_id": bot_row.id},
        )
        session.add(payment)
        await session.flush()
        session.add(Transaction(user_id=user.id, scope=MAKER_SCOPE, amount=-amount, type="subscription",
                                description=payment.description, reference=f"payment:{payment.id}"))
        await extend_subscription(session, bot_row, days)
        await session.commit()
        await _notify_renewal_after_commit(session, bot_row, payment, amount)
        return {"status": "completed", "payment_id": payment.id, "amount_som": amount, "days": days}
    if method == "stars":
        if bot is None:
            raise BotCreationError("Telegram bot ulanmagan")
        stars = stars_for(amount, rate)
        if promo:
            await redeem_promo(session, promo, user.id, f"renewal:{bot_row.id}")
        payment = Payment(
            user_id=user.id, scope=MAKER_SCOPE, purpose="renewal", reference=str(bot_row.id),
            description=f"{base.name} obunasi ({days} kun) — {bot_row.name}", amount_som=amount, stars=stars,
            provider="telegram_stars", promo_code_id=promo.id if promo else None, status="pending",
            meta={"bot_id": bot_row.id},
        )
        session.add(payment)
        await session.flush()
        try:
            link = await create_stars_invoice_link(
                bot, f"{base.emoji} {bot_row.name} — {days} kun",
                f"{base.name} obunasini {days} kunga yangilash.", f"pay:{payment.id}", stars,
            )
        except Exception as exc:  # noqa: BLE001
            await session.rollback()
            raise BotCreationError("Stars hisob-fakturasini yaratib bo'lmadi") from exc
        await session.commit()
        return {"status": "pending", "payment_id": payment.id, "invoice_url": link, "stars": stars,
                "amount_som": amount, "days": days}
    raise BotCreationError("To'lov usuli noto'g'ri")


async def extend_subscription(session: AsyncSession, bot_row: BotInstance, days: int) -> None:
    now = utcnow()
    current_end = bot_row.subscription_end
    if current_end is not None and current_end.tzinfo is None:
        from datetime import timezone
        current_end = current_end.replace(tzinfo=timezone.utc)
    start_from = current_end if current_end and current_end > now else now
    bot_row.subscription_end = start_from + timedelta(days=days)
    if bot_row.subscription_start is None or (current_end and current_end <= now):
        bot_row.subscription_start = now
    bot_row.is_trial = False
    bot_row.status = "running"
    bot_row.status_note = None
    bot_row.last_expiry_notice = None
    await session.flush()


async def _notify_renewal_after_commit(session: AsyncSession, bot_row: BotInstance, payment: Payment, amount: int) -> None:
    from app.bot import runtime
    try:
        await runtime.ensure_instance(bot_row.id)
        maker_bot = runtime.get_maker_bot()
        if maker_bot is not None:
            from app.services.common import notify_scope_channels, order_channel_text
            await notify_scope_channels(
                session, MAKER_SCOPE, "orders",
                order_channel_text(payment.id, f"{bot_row.name} obunasini yangilash", amount, "To'langan",
                                   payment.paid_at, "subscription"),
                bot=maker_bot,
            )
            owner = await session.get(User, bot_row.owner_id)
            if owner:
                try:
                    await maker_bot.send_message(
                        owner.telegram_id,
                        f"✅ <b>{bot_row.name}</b> obunasi yangilandi.\n"
                        f"📅 Amal qiladi: {bot_row.subscription_end.strftime('%d.%m.%Y %H:%M')} gacha\n"
                        f"Ish holati: {bot_row.status}",
                    )
                except Exception:  # noqa: BLE001
                    pass
    except Exception as exc:  # noqa: BLE001
        log.warning("Post-renewal actions failed: %s", exc)
