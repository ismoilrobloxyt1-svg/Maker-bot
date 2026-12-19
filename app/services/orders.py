import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Order, Product, SMMService, User, utcnow
from app.services.common import (
    bot_scope, create_commission, get_setting, iso, notify_scope_channels,
    order_channel_text, promo_effect, redeem_promo, stars_for, validate_promo,
)
from app.services.bot_factory import create_stars_invoice_link

log = logging.getLogger(__name__)

ORDER_STATUS_LABELS = {
    "pending_payment": "To'lov kutilmoqda",
    "paid": "To'langan",
    "processing": "Bajarilmoqda",
    "completed": "Bajarildi",
    "partial": "Qisman bajarildi",
    "canceled": "Bekor qilindi",
    "rejected": "Rad etildi",
}


def order_public(order: Order) -> dict:
    return {
        "id": order.id, "order_type": order.order_type, "item_name": order.item_name,
        "category_name": order.category_name, "details": order.details or {}, "link": order.link,
        "quantity": order.quantity, "amount_som": order.amount_som, "discount_som": order.discount_som,
        "total_som": order.total_som, "stars": order.stars, "status": order.status,
        "status_label": ORDER_STATUS_LABELS.get(order.status, order.status),
        "status_note": order.status_note, "created_at": iso(order.created_at),
        "paid_at": iso(order.paid_at), "updated_at": iso(order.updated_at),
    }


async def create_order(
    session: AsyncSession, bot_row, user: User, order_type: str, item_name: str, amount_som: int,
    bot_api_bot, category_name: str | None = None, product_id: int | None = None,
    service_id: int | None = None, details: dict | None = None, link: str | None = None,
    quantity: int = 1, promo_code: str | None = None,
) -> tuple[Order, str]:
    if amount_som <= 0:
        raise ValueError("Buyurtma summasi noto'g'ri")
    if bot_api_bot is None:
        raise ValueError("Telegram bot ulanmagan. To'lov vaqtincha ishlamaydi.")
    scope = bot_scope(bot_row.id)
    promo = None
    discount = 0
    if promo_code:
        promo = await validate_promo(session, scope, promo_code, user.id, "order")
        discount, _ = promo_effect(promo, amount_som, "order")
    total = max(0, amount_som - discount)
    rate = int(await get_setting(session, "star_rate_som") or 180)
    stars = stars_for(total, rate)
    order = Order(
        bot_id=bot_row.id, user_id=user.id, order_type=order_type, item_name=item_name[:200],
        category_name=category_name, product_id=product_id, service_id=service_id,
        details=details or {}, link=link, quantity=quantity, amount_som=amount_som,
        discount_som=discount, total_som=total, stars=stars,
        promo_code_id=promo.id if promo else None, status="pending_payment",
    )
    session.add(order)
    await session.flush()
    if promo:
        await redeem_promo(session, promo, user.id, f"order:{order.id}")
    try:
        invoice_url = await create_stars_invoice_link(
            bot_api_bot, f"Buyurtma #{order.id}", f"{item_name[:100]} — {total:,} so'm".replace(",", " "),
            f"order:{order.id}", stars,
        )
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        log.warning("Invoice creation failed: %s", exc)
        raise ValueError("To'lov hisob-fakturasini yaratib bo'lmadi. Keyinroq urinib ko'ring.") from exc
    await session.commit()
    await session.refresh(order)
    await notify_scope_channels(
        session, scope, "orders",
        order_channel_text(order.id, order.item_name, order.total_som, "To'lov kutilmoqda",
                           order.created_at, order_type),
        bot=bot_api_bot,
    )
    return order, invoice_url


async def _notify_after_change(session: AsyncSession, order: Order) -> None:
    from app.bot import runtime
    bot_row = None
    temp_bot = None
    try:
        from app.models import BotInstance
        bot_row = await session.get(BotInstance, order.bot_id)
        if bot_row is None or bot_row.token_encrypted is None:
            return
        bot_api_bot = await runtime.get_instance_bot(order.bot_id)
        if bot_api_bot is None:
            bot_api_bot = runtime.build_bot_from_row(bot_row)
            temp_bot = bot_api_bot
        await notify_scope_channels(
            session, bot_scope(order.bot_id), "orders",
            order_channel_text(order.id, order.item_name, order.total_som,
                               ORDER_STATUS_LABELS.get(order.status, order.status), order.created_at, order.order_type),
            bot=bot_api_bot,
        )
        user = await session.get(User, order.user_id)
        if user:
            try:
                await bot_api_bot.send_message(
                    user.telegram_id,
                    f"🔔 <b>Buyurtma #{order.id}</b>\n"
                    f"📦 {order.item_name}\n"
                    f"📌 Holat: {ORDER_STATUS_LABELS.get(order.status, order.status)}\n"
                    f"💰 {order.total_som:,} so'm".replace(",", " "),
                )
            except Exception:  # noqa: BLE001
                pass
    except Exception as exc:  # noqa: BLE001
        log.warning("Order notification failed order=%s: %s", order.id, exc)
    finally:
        if temp_bot is not None:
            try:
                await temp_bot.session.close()
            except Exception:  # noqa: BLE001
                pass


async def notify_order_update(session: AsyncSession, order: Order) -> None:
    await _notify_after_change(session, order)


async def process_child_successful_payment(
    session: AsyncSession, bot_api_bot, sp, payload: str, tg_user_id: int | None = None
) -> bool:
    """Handle a Telegram Stars successful_payment for a child bot order. Idempotent."""
    if not payload.startswith("order:"):
        return False
    try:
        order_id = int(payload.split(":", 1)[1])
    except ValueError:
        return False
    charge_id = getattr(sp, "telegram_payment_charge_id", None)
    order = (
        await session.execute(select(Order).where(Order.id == order_id).with_for_update())
    ).scalar_one_or_none()
    if order is None:
        log.warning("Unknown order payload %s", payload)
        return False
    if order.charge_id:
        return order.charge_id == charge_id
    if charge_id:
        duplicate = (await session.execute(select(Order.id).where(Order.charge_id == charge_id))).first()
        if duplicate:
            return False
    if tg_user_id is not None and order.user_id:
        buyer = await session.get(User, order.user_id)
        if buyer is None or buyer.telegram_id != int(tg_user_id):
            log.warning("Order payment user mismatch id=%s", order.id)
            return False
    if order.status != "pending_payment":
        return False
    currency = getattr(sp, "currency", "XTR")
    total_amount = int(getattr(sp, "total_amount", 0))
    if currency != "XTR" or total_amount != order.stars:
        log.warning("Order payment mismatch id=%s currency=%s amount=%s expected=%s",
                    order.id, currency, total_amount, order.stars)
        return False
    order.paid_at = utcnow()
    order.charge_id = charge_id
    order.status = "processing"
    order.status_note = "To'lov Telegram tomonidan tasdiqlandi."
    order.updated_at = utcnow()
    if order.order_type == "donate" and order.product_id:
        product = (await session.execute(select(Product).where(Product.id == order.product_id).with_for_update())).scalar_one_or_none()
        if product is not None and product.stock is not None:
            if product.stock >= order.quantity:
                product.stock -= order.quantity
            else:
                order.status_note = "Diqqat: mahsulot zaxirasi yetarli emas."
    await session.flush()
    await create_commission(
        session, bot_scope(order.bot_id), order.user_id, "order", order.id, order.total_som,
        f"Buyurtma #{order.id}: {order.item_name}",
    )
    await session.commit()
    await session.refresh(order)
    await _notify_after_change(session, order)
    if order.order_type == "smm":
        from app.models import BotInstance
        from app.services.smm import submit_order
        bot_row = await session.get(BotInstance, order.bot_id)
        service = await session.get(SMMService, order.service_id) if order.service_id else None
        await submit_order(session, order, service, bot_api_bot)
        await session.refresh(order)
        await _notify_after_change(session, order)
    return True

