import logging
import math
import secrets
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.constants import BOT_TYPES, DEFAULT_SETTINGS, MAKER_SCOPE, TYPE_TO_SLUG
from app.models import (
    Admin, BotChannel, BotInstance, BotType, Payment, PromoCode, PromoRedemption,
    ReferralCommission, ReferralEdge, ReferralSetting, ScopeMember, StarsReward,
    SupportMessage, SupportTicket, SystemSetting, Transaction, User, UserState,
    utcnow,
)

log = logging.getLogger(__name__)
_sub_cache: dict[tuple[str, int], tuple[float, bool]] = {}


def as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def iso(dt: datetime | None) -> str | None:
    dt = as_utc(dt)
    return dt.isoformat() if dt else None


def bot_scope(bot_id: int) -> str:
    return f"bot:{bot_id}"


def scope_bot_id(scope: str) -> int | None:
    if scope.startswith("bot:"):
        try:
            return int(scope.split(":", 1)[1])
        except ValueError:
            return None
    return None


def stars_for(amount_som: int, rate: int) -> int:
    if amount_som <= 0:
        return 0
    return max(1, math.ceil(amount_som / max(1, rate)))


# ----------------------------- settings -----------------------------
async def get_setting(session: AsyncSession, key: str):
    row = await session.get(SystemSetting, key)
    if row is None:
        return DEFAULT_SETTINGS.get(key)
    return row.value


async def set_setting(session: AsyncSession, key: str, value) -> None:
    row = await session.get(SystemSetting, key)
    if row is None:
        session.add(SystemSetting(key=key, value=value, updated_at=utcnow()))
    else:
        row.value = value
        row.updated_at = utcnow()
    await session.flush()


async def all_settings(session: AsyncSession) -> dict:
    result = dict(DEFAULT_SETTINGS)
    rows = (await session.execute(select(SystemSetting))).scalars().all()
    for row in rows:
        result[row.key] = row.value
    return result


# ----------------------------- users -----------------------------
def public_user(user: User) -> dict:
    return {
        "id": user.id,
        "telegram_id": user.telegram_id,
        "username": user.username,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "full_name": " ".join(p for p in [user.first_name, user.last_name] if p).strip() or "Foydalanuvchi",
        "photo_url": user.photo_url,
        "language": user.language,
        "balance": user.balance,
        "is_blocked": user.is_blocked,
        "trial_used": user.trial_used,
        "referral_code": user.referral_code,
        "created_at": iso(user.created_at),
    }


async def ensure_user(session: AsyncSession, tg_user: dict, commit: bool = False) -> tuple[User, bool]:
    telegram_id = int(tg_user["id"])
    user = (await session.execute(select(User).where(User.telegram_id == telegram_id))).scalar_one_or_none()
    created = False
    if user is None:
        code = secrets.token_hex(4)
        while (await session.execute(select(User.id).where(User.referral_code == code))).first():
            code = secrets.token_hex(4)
        user = User(
            telegram_id=telegram_id,
            first_name=(tg_user.get("first_name") or "Foydalanuvchi")[:128],
            last_name=(tg_user.get("last_name") or None),
            username=(tg_user.get("username") or None),
            photo_url=tg_user.get("photo_url"),
            referral_code=code,
        )
        session.add(user)
        await session.flush()
        created = True
    else:
        changed = False
        if tg_user.get("first_name") and user.first_name != tg_user["first_name"]:
            user.first_name = tg_user["first_name"][:128]
            changed = True
        if tg_user.get("last_name") is not None and user.last_name != tg_user["last_name"]:
            user.last_name = tg_user["last_name"][:128] if tg_user["last_name"] else None
            changed = True
        if tg_user.get("username") is not None and user.username != tg_user["username"]:
            user.username = tg_user["username"][:64] if tg_user["username"] else None
            changed = True
        if tg_user.get("photo_url") and user.photo_url != tg_user["photo_url"]:
            user.photo_url = tg_user["photo_url"]
            changed = True
        user.last_seen_at = utcnow()
        if changed:
            await session.flush()
    if commit:
        await session.commit()
    return user, created


async def ensure_scope_member(session: AsyncSession, scope: str, user_id: int) -> tuple[ScopeMember, bool]:
    member = (
        await session.execute(
            select(ScopeMember).where(ScopeMember.scope == scope, ScopeMember.user_id == user_id)
        )
    ).scalar_one_or_none()
    if member is None:
        member = ScopeMember(scope=scope, user_id=user_id)
        session.add(member)
        await session.flush()
        return member, True
    return member, False


async def get_user(session: AsyncSession, user_id: int) -> User | None:
    return await session.get(User, user_id)


async def get_bot(session: AsyncSession, bot_id: int) -> BotInstance | None:
    return await session.get(BotInstance, bot_id)


async def get_bot_by_scope(session: AsyncSession, scope: str) -> BotInstance | None:
    bot_id = scope_bot_id(scope)
    return await get_bot(session, bot_id) if bot_id else None


async def get_state(session: AsyncSession, user_id: int, scope: str = MAKER_SCOPE) -> UserState | None:
    return (
        await session.execute(
            select(UserState).where(UserState.user_id == user_id, UserState.scope == scope)
        )
    ).scalar_one_or_none()


async def set_state(session: AsyncSession, user_id: int, state: str, data: dict | None = None,
                    scope: str = MAKER_SCOPE) -> UserState:
    row = await get_state(session, user_id, scope)
    if row is None:
        row = UserState(user_id=user_id, scope=scope)
        session.add(row)
    row.state = state
    row.data = data or {}
    row.updated_at = utcnow()
    await session.flush()
    return row


async def clear_state(session: AsyncSession, user_id: int, scope: str = MAKER_SCOPE) -> None:
    row = await get_state(session, user_id, scope)
    if row is not None:
        row.state = ""
        row.data = {}
        row.updated_at = utcnow()


# ----------------------------- admins -----------------------------
async def is_admin_user(session: AsyncSession, user: User) -> bool:
    if user.telegram_id in get_settings().admin_ids:
        return True
    return (await session.execute(select(Admin.id).where(Admin.user_id == user.id))).first() is not None


async def admin_telegram_ids(session: AsyncSession) -> list[int]:
    ids = list(dict.fromkeys(get_settings().admin_ids))
    rows = (
        await session.execute(select(User.telegram_id).join(Admin, Admin.user_id == User.id))
    ).scalars().all()
    for tg_id in rows:
        if tg_id not in ids:
            ids.append(tg_id)
    return ids


async def is_bot_manager(session: AsyncSession, user: User, bot: BotInstance) -> bool:
    return bot.owner_id == user.id or await is_admin_user(session, user)


# ----------------------------- channels -----------------------------
async def channels_for_scope(session: AsyncSession, scope: str, kind: str | None = None) -> list[BotChannel]:
    bot_id = scope_bot_id(scope)
    query = select(BotChannel).where(
        BotChannel.bot_instance_id.is_(None) if bot_id is None else BotChannel.bot_instance_id == bot_id
    )
    if kind:
        query = query.where(BotChannel.kind == kind)
    return list((await session.execute(query.order_by(BotChannel.id))).scalars().all())


def channel_public(ch: BotChannel) -> dict:
    return {
        "id": ch.id, "kind": ch.kind, "chat_id": ch.chat_id, "username": ch.username,
        "title": ch.title, "enabled": ch.enabled, "created_at": iso(ch.created_at),
        "invite_link": ch.invite_link,
    }


async def check_mandatory_subscription(
    session: AsyncSession, scope: str, bot, telegram_user_id: int, use_cache: bool = True
) -> list[dict]:
    channels = [c for c in await channels_for_scope(session, scope, "mandatory") if c.enabled]
    if not channels:
        return []
    missing: list[dict] = []
    now = time.monotonic()
    for ch in channels:
        key = (ch.chat_id, telegram_user_id)
        cached = _sub_cache.get(key)
        subscribed: bool
        if use_cache and cached and cached[0] > now:
            subscribed = cached[1]
        else:
            subscribed = False
            if bot is not None:
                try:
                    member = await bot.get_chat_member(chat_id=ch.chat_id, user_id=telegram_user_id)
                    status = str(member.status)
                    subscribed = status in ("member", "administrator", "creator") or (
                        status == "restricted" and bool(getattr(member, "is_member", False))
                    )
                except Exception as exc:  # noqa: BLE001
                    log.warning("Channel check failed chat=%s user=%s: %s", ch.chat_id, telegram_user_id, exc)
            _sub_cache[key] = (now + 45, subscribed)
        if not subscribed:
            missing.append({
                "id": ch.id, "title": ch.title or ch.username or ch.chat_id,
                "username": ch.username, "chat_id": ch.chat_id,
                "url": (f"https://t.me/{ch.username.lstrip('@')}" if ch.username else ch.invite_link),
            })
    return missing


def clear_subscription_cache(chat_id: str | None = None, user_id: int | None = None) -> None:
    for key in list(_sub_cache.keys()):
        if (chat_id is None or key[0] == chat_id) and (user_id is None or key[1] == user_id):
            _sub_cache.pop(key, None)


async def notify_scope_channels(session: AsyncSession, scope: str, kind: str, text: str, bot=None) -> int:
    """Send a message to every enabled channel of the given kind. Never raises."""
    channels = [c for c in await channels_for_scope(session, scope, kind) if c.enabled]
    if not channels or bot is None:
        return 0
    sent = 0
    for ch in channels:
        try:
            await bot.send_message(chat_id=ch.chat_id, text=text, disable_web_page_preview=True)
            sent += 1
        except Exception as exc:  # noqa: BLE001
            log.warning("Channel notify failed scope=%s kind=%s chat=%s: %s", scope, kind, ch.chat_id, exc)
    return sent


def order_channel_text(order_id: int, item_name: str, amount_som: int, status: str,
                       created_at: datetime | None, order_type: str = "order") -> str:
    created = as_utc(created_at) or utcnow()
    return (
        f"🧾 <b>Yangi buyurtma #{order_id}</b>\n"
        f"📦 Xizmat: {item_name}\n"
        f"💰 Summa: {amount_som:,} so'm\n"
        f"📅 Sana: {created.strftime('%d.%m.%Y %H:%M')}\n"
        f"📌 Holat: {status}\n"
        f"🏷 Tur: {order_type}"
    ).replace(",", " ")


# ----------------------------- promo codes -----------------------------
def promo_description(promo: PromoCode) -> str:
    if promo.kind == "percent":
        val = f"{promo.value}% chegirma"
    elif promo.kind == "fixed":
        val = f"{promo.value:,} so'm chegirma".replace(",", " ")
    else:
        val = f"hisobni to'ldirishga +{promo.value}% bonus"
    expiry = as_utc(promo.expires_at)
    until = f", muddati {expiry.strftime('%d.%m.%Y %H:%M')}" if expiry else ""
    return f"{val}{until}, limit {promo.used_count}/{promo.max_uses}"


def promo_public(promo: PromoCode) -> dict:
    return {
        "id": promo.id, "scope": promo.scope, "code": promo.code, "kind": promo.kind,
        "value": promo.value, "max_uses": promo.max_uses, "used_count": promo.used_count,
        "expires_at": iso(promo.expires_at), "active": promo.active, "created_at": iso(promo.created_at),
        "description": promo_description(promo),
    }


async def validate_promo(session: AsyncSession, scope: str, code: str, user_id: int,
                         purpose: str) -> PromoCode:
    code = (code or "").strip().upper()
    if not code:
        raise ValueError("Promokodni kiriting")
    promo = (
        await session.execute(select(PromoCode).where(PromoCode.scope == scope, PromoCode.code == code))
    ).scalar_one_or_none()
    if promo is None or not promo.active:
        raise ValueError("Promokod topilmadi yoki faol emas")
    expires = as_utc(promo.expires_at)
    if expires and expires <= utcnow():
        raise ValueError("Promokod muddati tugagan")
    if promo.used_count >= promo.max_uses:
        raise ValueError("Promokod limiti tugagan")
    used = (
        await session.execute(
            select(PromoRedemption.id).where(
                PromoRedemption.promo_code_id == promo.id, PromoRedemption.user_id == user_id
            )
        )
    ).first()
    if used:
        raise ValueError("Siz bu promokodni allaqachon ishlatgansiz")
    if purpose == "topup" and promo.kind != "bonus":
        raise ValueError("Bu promokod hisobni to'ldirishga mos emas")
    if purpose in ("subscription", "order") and promo.kind == "bonus":
        raise ValueError("Bonus promokod faqat hisobni to'ldirish uchun")
    return promo


def promo_effect(promo: PromoCode, amount_som: int, purpose: str) -> tuple[int, int]:
    """Return (discount_som, bonus_som)."""
    if promo.kind == "percent":
        return min(amount_som, amount_som * promo.value // 100), 0
    if promo.kind == "fixed":
        return min(amount_som, promo.value), 0
    if promo.kind == "bonus" and purpose == "topup":
        return 0, amount_som * promo.value // 100
    return 0, 0


async def redeem_promo(session: AsyncSession, promo: PromoCode, user_id: int, reference: str | None = None) -> None:
    result = await session.execute(
        update(PromoCode)
        .where(PromoCode.id == promo.id, PromoCode.active.is_(True), PromoCode.used_count < PromoCode.max_uses)
        .values(used_count=PromoCode.used_count + 1)
    )
    if result.rowcount != 1:
        raise ValueError("Promokod limiti tugagan")
    existing = (
        await session.execute(
            select(PromoRedemption.id).where(
                PromoRedemption.promo_code_id == promo.id, PromoRedemption.user_id == user_id
            )
        )
    ).first()
    if existing:
        raise ValueError("Promokod allaqachon ishlatilgan")
    session.add(PromoRedemption(promo_code_id=promo.id, user_id=user_id, scope=promo.scope, reference=reference))
    await session.flush()
    await session.refresh(promo)


async def post_promo_announcement(session: AsyncSession, promo: PromoCode, bot=None) -> int:
    if bot is None:
        return 0
    text = (
        "🎟 <b>YANGI PROMOKOD</b>\n\n"
        f"Code: <code>{promo.code}</code>\n"
        f"🎁 {promo_description(promo)}\n\n"
        "Promokodni bot ichidagi Promokod bo'limida kiriting!"
    )
    return await notify_scope_channels(session, promo.scope, "promo", text, bot=bot)


# ----------------------------- referral -----------------------------
async def get_referral_setting(session: AsyncSession, scope: str, create: bool = True) -> ReferralSetting:
    row = await session.get(ReferralSetting, scope)
    if row is None:
        default_percent = int(await get_setting(session, "default_referral_percent") or 20)
        hold = int(await get_setting(session, "referral_hold_hours") or 0)
        row = ReferralSetting(scope=scope, percent=default_percent, enabled=True, hold_hours=hold)
        if create:
            session.add(row)
            await session.flush()
    return row


async def bind_referral(
    session: AsyncSession, scope: str, code: str, referred_user: User, is_new_scope_user: bool
) -> ReferralEdge | None:
    """Bind a new scope user to a referrer. Returns the edge if a new valid bind happened."""
    code = (code or "").strip()
    if not code or not is_new_scope_user:
        return None
    referrer = (await session.execute(select(User).where(User.referral_code == code))).scalar_one_or_none()
    if referrer is None or referrer.id == referred_user.id or referrer.is_blocked:
        return None
    existing = (
        await session.execute(
            select(ReferralEdge.id).where(ReferralEdge.scope == scope, ReferralEdge.referred_id == referred_user.id)
        )
    ).first()
    if existing:
        return None
    edge = ReferralEdge(scope=scope, referrer_id=referrer.id, referred_id=referred_user.id)
    session.add(edge)
    await session.flush()

    # Referral Stars bot: credit an internal star reward for every valid referral.
    bot_id = scope_bot_id(scope)
    if bot_id:
        bot = await session.get(BotInstance, bot_id)
        if bot and bot.bot_type == "referral_stars" and bot.owner_id != referrer.id:
            conf = (bot.settings or {}).get("stars", {})
            reward = int(conf.get("reward_per_referral", 2) or 0)
            if reward > 0:
                session.add(StarsReward(
                    bot_id=bot_id, user_id=referrer.id, referred_user_id=referred_user.id, stars=reward
                ))
                await session.flush()
    return edge


async def create_commission(
    session: AsyncSession, scope: str, referred_user_id: int, source_type: str, source_id: int | None,
    base_amount: int, description: str
) -> ReferralCommission | None:
    edge = (
        await session.execute(
            select(ReferralEdge).where(ReferralEdge.scope == scope, ReferralEdge.referred_id == referred_user_id)
        )
    ).scalar_one_or_none()
    if edge is None or base_amount <= 0:
        return None
    setting = await get_referral_setting(session, scope)
    if not setting.enabled or setting.percent <= 0:
        return None
    amount = base_amount * setting.percent // 100
    if amount <= 0:
        return None
    commission = ReferralCommission(
        scope=scope, referrer_id=edge.referrer_id, referred_id=referred_user_id,
        source_type=source_type, source_id=source_id, base_amount=base_amount,
        percent=setting.percent, amount=amount, status="pending",
        description=description, available_at=utcnow() + timedelta(hours=max(0, setting.hold_hours)),
    )
    session.add(commission)
    await session.flush()
    if setting.hold_hours <= 0:
        await release_commission(session, commission)
    return commission


async def release_commission(session: AsyncSession, commission: ReferralCommission) -> None:
    if commission.status != "pending":
        return
    referrer = await session.get(User, commission.referrer_id)
    if referrer is None or referrer.is_blocked:
        commission.status = "rejected"
        commission.description = (commission.description + " | referrer bloklangan")[:255]
        return
    commission.status = "available"
    commission.released_at = utcnow()
    referrer.balance += commission.amount
    session.add(Transaction(
        user_id=referrer.id, scope=commission.scope, amount=commission.amount,
        type="referral_commission", reference=f"commission:{commission.id}",
        description=f"Referal daromadi: {commission.description}"[:255],
    ))
    await session.flush()


async def release_due_commissions(session: AsyncSession, now: datetime | None = None) -> int:
    now = now or utcnow()
    rows = (
        await session.execute(
            select(ReferralCommission).where(
                ReferralCommission.status == "pending", ReferralCommission.available_at <= now
            )
        )
    ).scalars().all()
    released = 0
    for commission in rows:
        await release_commission(session, commission)
        if commission.status == "available":
            released += 1
    if released:
        await session.commit()
    return released


def make_referral_link(bot_username: str | None, code: str) -> str | None:
    if not bot_username:
        return None
    return f"https://t.me/{bot_username.lstrip('@')}?start=ref_{code}"


async def referral_stats(session: AsyncSession, scope: str, user: User, bot_username: str | None,
                         bot_id: int | None) -> dict:
    setting = await get_referral_setting(session, scope)
    edges = (
        await session.execute(
            select(ReferralEdge, User)
            .join(User, User.id == ReferralEdge.referred_id)
            .where(ReferralEdge.scope == scope, ReferralEdge.referrer_id == user.id)
            .order_by(ReferralEdge.created_at.desc())
        )
    ).all()
    commissions = (
        await session.execute(
            select(ReferralCommission)
            .where(ReferralCommission.scope == scope, ReferralCommission.referrer_id == user.id)
            .order_by(ReferralCommission.created_at.desc())
        )
    ).scalars().all()
    total = sum(c.amount for c in commissions if c.status != "rejected")
    pending = sum(c.amount for c in commissions if c.status == "pending")
    available = sum(c.amount for c in commissions if c.status == "available")
    # Rating: total commission per referrer in this scope.
    totals_rows = (
        await session.execute(
            select(ReferralCommission.referrer_id, func.coalesce(func.sum(ReferralCommission.amount), 0))
            .where(ReferralCommission.scope == scope, ReferralCommission.status != "rejected")
            .group_by(ReferralCommission.referrer_id)
            .order_by(func.coalesce(func.sum(ReferralCommission.amount), 0).desc())
        )
    ).all()
    rated = [(rid, int(amt)) for rid, amt in totals_rows if int(amt) > 0 or rid == user.id]
    if not any(rid == user.id for rid, _ in rated):
        rated.append((user.id, 0))
    rated.sort(key=lambda item: item[1], reverse=True)
    rank = next((i + 1 for i, (rid, _) in enumerate(rated) if rid == user.id), len(rated))
    top = []
    for rid, amt in rated[:5]:
        u = await session.get(User, rid)
        if u:
            top.append({"rank": len(top) + 1, "name": (u.first_name or "Foydalanuvchi"),
                        "username": u.username, "total": amt, "is_me": rid == user.id})
    return {
        "scope": scope, "bot_id": bot_id, "enabled": setting.enabled, "percent": setting.percent,
        "hold_hours": setting.hold_hours, "code": user.referral_code,
        "link": make_referral_link(bot_username, user.referral_code),
        "invited_count": len(edges), "total_earned": total, "pending": pending, "available": available,
        "rating": rank, "rating_total": len(rated), "top": top,
        "invited": [
            {"name": (u.first_name or "Foydalanuvchi"), "username": u.username,
             "joined_at": iso(edge.created_at)}
            for edge, u in edges[:100]
        ],
        "history": [
            {"id": c.id, "amount": c.amount, "percent": c.percent, "base_amount": c.base_amount,
             "status": c.status, "description": c.description, "created_at": iso(c.created_at),
             "available_at": iso(c.available_at), "released_at": iso(c.released_at)}
            for c in commissions[:100]
        ],
    }


# ----------------------------- balance -----------------------------
async def credit_balance(session: AsyncSession, user: User, amount: int, tx_type: str, description: str,
                         scope: str = MAKER_SCOPE, reference: str | None = None) -> Transaction:
    if amount <= 0:
        raise ValueError("Summa musbat bo'lishi kerak")
    user.balance += amount
    tx = Transaction(user_id=user.id, scope=scope, amount=amount, type=tx_type,
                     description=description[:255], reference=reference)
    session.add(tx)
    await session.flush()
    return tx


# ----------------------------- support -----------------------------
async def create_support_ticket(session: AsyncSession, user: User, text: str, subject: str = "Murojaat") -> tuple[SupportTicket, SupportMessage]:
    text = (text or "").strip()
    if not text:
        raise ValueError("Xabar bo'sh")
    ticket = SupportTicket(user_id=user.id, subject=(subject or "Murojaat")[:160], status="open")
    session.add(ticket)
    await session.flush()
    message = SupportMessage(ticket_id=ticket.id, sender="user", sender_user_id=user.id, text=text[:4000])
    session.add(message)
    await session.flush()
    return ticket, message


async def add_support_message(session: AsyncSession, ticket: SupportTicket, sender: str, text: str,
                              sender_user_id: int | None = None) -> SupportMessage:
    text = (text or "").strip()
    if not text:
        raise ValueError("Xabar bo'sh")
    message = SupportMessage(ticket_id=ticket.id, sender=sender, sender_user_id=sender_user_id, text=text[:4000])
    session.add(message)
    ticket.updated_at = utcnow()
    ticket.status = "answered" if sender == "admin" else "open"
    await session.flush()
    return message


async def ticket_public(session: AsyncSession, ticket: SupportTicket, include_messages: bool = False) -> dict:
    msgs = (
        await session.execute(
            select(SupportMessage).where(SupportMessage.ticket_id == ticket.id).order_by(SupportMessage.id)
        )
    ).scalars().all()
    data = {
        "id": ticket.id, "subject": ticket.subject, "status": ticket.status,
        "created_at": iso(ticket.created_at), "updated_at": iso(ticket.updated_at),
        "last_message": msgs[-1].text if msgs else "",
    }
    if include_messages:
        data["messages"] = [
            {"id": m.id, "sender": m.sender, "text": m.text, "created_at": iso(m.created_at)} for m in msgs
        ]
    return data


# ----------------------------- bot subscription -----------------------------
def bot_is_expired(bot: BotInstance, now: datetime | None = None) -> bool:
    now = now or utcnow()
    end = as_utc(bot.subscription_end)
    return end is None or end <= now


def bot_public(bot: BotInstance) -> dict:
    now = utcnow()
    end = as_utc(bot.subscription_end)
    days_left = max(0, math.ceil((end - now).total_seconds() / 86400)) if end else 0
    slug = TYPE_TO_SLUG.get(bot.bot_type, "game")
    settings = get_settings()
    return {
        "id": bot.id, "owner_id": bot.owner_id, "bot_type": bot.bot_type,
        "type_name": BOT_TYPES[bot.bot_type]["name"], "type_emoji": BOT_TYPES[bot.bot_type]["emoji"],
        "name": bot.name, "username": bot.username, "telegram_bot_id": bot.telegram_bot_id,
        "description": bot.description, "start_message": bot.start_message, "buttons": bot.buttons or [],
        "status": bot.status, "status_note": bot.status_note,
        "effective_status": "expired" if bot_is_expired(bot) and bot.status == "running" else bot.status,
        "is_trial": bot.is_trial, "subscription_start": iso(bot.subscription_start),
        "subscription_end": iso(bot.subscription_end), "days_left": days_left,
        "mini_app_url": settings.app_url(slug, bot.id) if bot.deleted_at is None else None,
        "created_at": iso(bot.created_at), "last_started_at": iso(bot.last_started_at),
        "settings": bot.settings or {},
    }


async def subscription_summary(session: AsyncSession, bot: BotInstance) -> dict:
    payments = (
        await session.execute(
            select(Payment).where(
                Payment.purpose.in_(["new_bot", "renewal"]),
                Payment.status == "paid",
                Payment.meta["bot_id"].as_string() == str(bot.id),
            ).order_by(Payment.created_at.desc())
        )
    ).scalars().all()
    # JSON filtering differs on SQLite/Postgres; filter safely in Python if needed.
    if not payments:
        all_paid = (
            await session.execute(
                select(Payment).where(Payment.status == "paid", Payment.purpose.in_(["new_bot", "renewal"]))
                .order_by(Payment.created_at.desc())
            )
        ).scalars().all()
        payments = [p for p in all_paid if str((p.meta or {}).get("bot_id")) == str(bot.id)]
    return {
        "subscription_start": iso(bot.subscription_start), "subscription_end": iso(bot.subscription_end),
        "is_trial": bot.is_trial, "history": [
            {"id": p.id, "description": p.description, "amount_som": p.amount_som, "stars": p.stars,
             "paid_at": iso(p.paid_at)} for p in payments
        ],
    }


def base_config(ctx, title: str, emoji: str, accent: str) -> dict:
    """Shared Mini App config block. ctx is an app.api.deps.Ctx (duck-typed to avoid circular imports)."""
    settings = get_settings()
    data = {
        "app": ctx.slug, "title": title, "emoji": emoji, "accent": accent, "dev_mode": ctx.dev_mode,
        "user": public_user(ctx.user), "is_admin": ctx.is_admin, "is_owner": ctx.is_owner,
        "is_manager": ctx.manager,
        "referral_url": settings.app_url(ctx.slug, ctx.bot.id) + "&page=referral" if ctx.bot else settings.app_url("maker") + "?page=referral",
    }
    if ctx.bot is not None:
        data["bot"] = {
            "id": ctx.bot.id, "name": ctx.bot.name, "username": ctx.bot.username,
            "type": ctx.bot.bot_type, "type_name": BOT_TYPES[ctx.bot.bot_type]["name"],
            "type_emoji": BOT_TYPES[ctx.bot.bot_type]["emoji"],
            "description": ctx.bot.description, "start_message": ctx.bot.start_message,
            "buttons": ctx.bot.buttons or [], "settings": ctx.bot.settings or {},
            "status": ctx.bot.status, "expired": bot_is_expired(ctx.bot),
            "subscription_end": iso(ctx.bot.subscription_end),
            "mini_app_url": settings.app_url(ctx.slug, ctx.bot.id),
        }
    return data


async def ensure_bot_types(session: AsyncSession) -> None:
    for order, (key, info) in enumerate(BOT_TYPES.items()):
        row = await session.get(BotType, key)
        if row is None:
            session.add(BotType(key=key, name=info["name"], emoji=info["emoji"], tagline=info["tagline"],
                                price=info["price"], sort_order=order, active=True))
        else:
            # Keep admin-edited price, but restore deleted types and refresh static labels.
            row.name = info["name"]
            row.emoji = info["emoji"]
            row.tagline = info["tagline"]
            row.sort_order = order
    for key, value in DEFAULT_SETTINGS.items():
        if await session.get(SystemSetting, key) is None:
            session.add(SystemSetting(key=key, value=value))
    await session.flush()
