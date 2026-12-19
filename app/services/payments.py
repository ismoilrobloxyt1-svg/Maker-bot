import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants import MAKER_SCOPE
from app.models import BotDraft, BotInstance, Order, Payment, Transaction, User, utcnow
from app.services.bot_factory import (
    BotCreationError, create_stars_invoice_link, extend_subscription, finalize_draft,
)
from app.services.common import (
    as_utc, bot_scope, create_commission, credit_balance, get_setting, iso,
    notify_scope_channels, order_channel_text, promo_effect, redeem_promo,
    stars_for, validate_promo,
)

log = logging.getLogger(__name__)


def payment_public(payment: Payment) -> dict:
    return {
        "id": payment.id, "purpose": payment.purpose, "reference": payment.reference,
        "description": payment.description, "amount_som": payment.amount_som,
        "bonus_som": payment.bonus_som, "stars": payment.stars, "provider": payment.provider,
        "status": payment.status, "created_at": iso(payment.created_at), "paid_at": iso(payment.paid_at),
    }


async def start_topup(session: AsyncSession, user: User, package: dict, bot, promo_code: str | None = None) -> dict:
    """Create a pending Stars top-up payment and invoice link. Commits."""
    if bot is None:
        raise BotCreationError("Telegram bot ulanmagan. To'lov vaqtincha ishlamaydi.")
    amount = int(package["som"])
    bonus = int(package.get("bonus", 0))
    stars = int(package["stars"])
    label = package.get("label") or f"{amount:,} so'm".replace(",", " ")
    promo = None
    if promo_code:
        promo = await validate_promo(session, MAKER_SCOPE, promo_code, user.id, "topup")
        _, extra_bonus = promo_effect(promo, amount, "topup")
        bonus += extra_bonus
    payment = Payment(
        user_id=user.id, scope=MAKER_SCOPE, purpose="topup", description=f"Hisobni to'ldirish: {label}",
        amount_som=amount, bonus_som=bonus, stars=stars, provider="telegram_stars",
        promo_code_id=promo.id if promo else None, status="pending",
        meta={"label": label, "promo_bonus": bonus - int(package.get("bonus", 0))},
    )
    session.add(payment)
    await session.flush()
    if promo:
        await redeem_promo(session, promo, user.id, f"payment:{payment.id}")
    try:
        link = await create_stars_invoice_link(
            bot, "Hisobni to'ldirish",
            f"{amount:,} so'm + {bonus:,} so'm bonus".replace(",", " ") if bonus
            else f"{amount:,} so'm hisob balansi".replace(",", " "),
            f"pay:{payment.id}", stars,
        )
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        raise BotCreationError("Stars hisob-fakturasini yaratib bo'lmadi. Keyinroq urinib ko'ring.") from exc
    await session.commit()
    await session.refresh(payment)
    return {"payment_id": payment.id, "invoice_url": link, "stars": stars,
            "amount_som": amount, "bonus_som": bonus}


async def _notify_maker_order(session: AsyncSession, bot, payment: Payment, status: str, amount: int | None = None) -> None:
    if bot is None:
        return
    await notify_scope_channels(
        session, MAKER_SCOPE, "orders",
        order_channel_text(payment.id, payment.description, amount if amount is not None else payment.amount_som,
                           status, payment.paid_at or payment.created_at, payment.purpose),
        bot=bot,
    )


async def _refund_maker_payment(session: AsyncSession, bot, payment_id: int, charge_id: str | None,
                                tg_user_id: int, reason: str) -> None:
    payment = await session.get(Payment, payment_id)
    if payment is None:
        return
    refunded = False
    if bot is not None and charge_id:
        try:
            await bot.refund_star_payment(user_id=tg_user_id, telegram_payment_charge_id=charge_id)
            refunded = True
        except Exception as exc:  # noqa: BLE001
            log.error("Stars refund failed payment=%s: %s", payment_id, exc)
    payment.status = "refunded" if refunded else "failed"
    payment.meta = {**(payment.meta or {}), "error": reason, "refunded": refunded}
    await session.commit()


async def process_maker_successful_payment(
    session: AsyncSession, bot, sp, payload: str, tg_user_id: int | None = None
) -> bool:
    """Process a successful_payment event for the Maker bot. Idempotent by charge id."""
    if not payload.startswith("pay:"):
        return False
    try:
        payment_id = int(payload.split(":", 1)[1])
    except ValueError:
        return False
    charge_id = getattr(sp, "telegram_payment_charge_id", None)
    payment = (
        await session.execute(select(Payment).where(Payment.id == payment_id).with_for_update())
    ).scalar_one_or_none()
    if payment is None:
        log.warning("Unknown Maker payment payload %s", payload)
        return False
    if payment.status == "paid":
        return True
    if payment.status not in ("pending", "failed"):
        return False
    if charge_id:
        duplicate = (await session.execute(select(Payment.id).where(Payment.charge_id == charge_id))).first()
        if duplicate and duplicate[0] != payment.id:
            return False
    if getattr(sp, "currency", "XTR") != "XTR" or int(getattr(sp, "total_amount", 0)) != payment.stars:
        log.warning("Maker payment mismatch id=%s", payment.id)
        return False
    user = (
        await session.execute(select(User).where(User.id == payment.user_id).with_for_update())
    ).scalar_one()
    if tg_user_id is not None and user.telegram_id != int(tg_user_id):
        log.warning("Maker payment user mismatch id=%s", payment.id)
        return False
    payment.status = "paid"
    payment.charge_id = charge_id
    payment.paid_at = utcnow()

    if payment.purpose == "topup":
        total_credit = payment.amount_som + payment.bonus_som
        await credit_balance(
            session, user, total_credit, "topup",
            f"Hisob to'ldirildi: {payment.description}" + (f" (+{payment.bonus_som} bonus)" if payment.bonus_som else ""),
            reference=f"payment:{payment.id}",
        )
        payment.meta = {**(payment.meta or {}), "credited": total_credit}
        await session.commit()
        await _notify_maker_order(session, bot, payment, "To'langan", total_credit)
        if bot is not None:
            try:
                await bot.send_message(
                    user.telegram_id,
                    f"✅ <b>Hisob to'ldirildi!</b>\n"
                    f"💰 Asosiy: {payment.amount_som:,} so'm\n"
                    f"🎁 Bonus: {payment.bonus_som:,} so'm\n"
                    f"💳 Balans: {user.balance:,} so'm".replace(",", " "),
                )
            except Exception:  # noqa: BLE001
                pass
        return True

    if payment.purpose == "new_bot":
        draft = await session.get(BotDraft, int(payment.reference or 0))
        if draft is None or draft.status == "canceled":
            await session.commit()
            await _refund_maker_payment(session, bot, payment.id, charge_id, user.telegram_id,
                                        "Loyiha topilmadi yoki bekor qilingan")
            return True
        try:
            bot_row = await finalize_draft(session, draft, paid=True)
        except Exception as exc:  # noqa: BLE001
            log.exception("Finalize after payment failed: %s", exc)
            await session.rollback()
            # The payment row rolled back with the session; reload and refund.
            fresh = await session.get(Payment, payment_id)
            if fresh is not None and fresh.status != "paid":
                fresh.status = "paid"
                fresh.charge_id = charge_id
                fresh.paid_at = utcnow()
                await session.commit()
            await _refund_maker_payment(session, bot, payment_id, charge_id, user.telegram_id, f"Bot yaratilmadi: {exc}")
            return True
        await session.refresh(payment)
        payment.meta = {**(payment.meta or {}), "bot_id": bot_row.id}
        await session.commit()
        await _notify_maker_order(session, bot, payment, "To'langan — bot ishga tushdi")
        if bot is not None:
            try:
                from app.bot import runtime
                url = runtime.app_url_for(bot_row)
                await bot.send_message(
                    user.telegram_id,
                    f"🎉 <b>{bot_row.name}</b> boti tayyor!\n"
                    f"🤖 @{bot_row.username}\n"
                    f"🔗 Mini App: {url}\n"
                    f"📅 Obuna: {bot_row.subscription_end.strftime('%d.%m.%Y')} gacha",
                )
            except Exception:  # noqa: BLE001
                pass
        return True

    if payment.purpose == "renewal":
        bot_row = await session.get(BotInstance, int(payment.reference or 0))
        if bot_row is None or bot_row.deleted_at is not None:
            await session.commit()
            await _refund_maker_payment(session, bot, payment.id, charge_id, user.telegram_id,
                                        "Bot topilmadi yoki o'chirilgan")
            return True
        days = int(await get_setting(session, "subscription_days") or 30)
        await extend_subscription(session, bot_row, days)
        await session.commit()
        await _notify_maker_order(session, bot, payment, "To'langan — obuna yangilandi")
        from app.bot import runtime
        try:
            await runtime.ensure_instance(bot_row.id)
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not restart renewed bot %s: %s", bot_row.id, exc)
        return True

    await session.commit()
    return True


async def handle_pre_checkout(session: AsyncSession, query, scope: str = MAKER_SCOPE) -> bool:
    """Validate pre_checkout_query. Returns True if answered ok."""
    ok = False
    error = "To'lov ma'lumotlari topilmadi."
    try:
        payload = query.invoice_payload or ""
        currency = getattr(query, "currency", "")
        total = int(getattr(query, "total_amount", 0))
        tg_id = int(getattr(query.from_user, "id", 0))
        if currency == "XTR" and payload.startswith("pay:") and scope == MAKER_SCOPE:
            payment_id = int(payload.split(":", 1)[1])
            payment = await session.get(Payment, payment_id)
            if payment is not None and payment.status in ("pending", "failed") and payment.stars == total:
                user = await session.get(User, payment.user_id)
                if user and user.telegram_id == tg_id and not user.is_blocked:
                    ok = True
                    error = ""
                else:
                    error = "Bu to'lov boshqa foydalanuvchiga tegishli."
        elif currency == "XTR" and payload.startswith("order:"):
            order_id = int(payload.split(":", 1)[1])
            order = await session.get(Order, order_id)
            from app.models import BotInstance
            bot_row = await session.get(BotInstance, order.bot_id) if order else None
            valid_scope = bot_row is not None and bot_scope(bot_row.id) == scope
            if valid_scope and order is not None and order.status == "pending_payment" and order.stars == total:
                user = await session.get(User, order.user_id)
                if user and user.telegram_id == tg_id and not user.is_blocked:
                    ok = True
                    error = ""
                else:
                    error = "Bu buyurtma boshqa foydalanuvchiga tegishli."
        else:
            error = "To'lov turi yoki valyuta noto'g'ri."
    except Exception as exc:  # noqa: BLE001
        log.warning("pre_checkout validation error: %s", exc)
        ok = False
        error = "To'lovni tekshirishda xatolik."
    try:
        await query.answer(ok=ok, error_message=None if ok else error[:200])
    except Exception as exc:  # noqa: BLE001
        log.warning("pre_checkout answer error: %s", exc)
    return ok
