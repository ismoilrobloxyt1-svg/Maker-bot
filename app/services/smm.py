import logging

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Order, SMMService, utcnow

log = logging.getLogger(__name__)

PROVIDER_STATUS_MAP = {
    "pending": "processing",
    "in progress": "processing",
    "processing": "processing",
    "completed": "completed",
    "partial": "partial",
    "canceled": "canceled",
    "cancelled": "canceled",
    "refunded": "canceled",
}


def smm_configured() -> bool:
    s = get_settings()
    return bool(s.smm_api_url and s.smm_api_key)


async def provider_request(action: str, **params) -> dict:
    settings = get_settings()
    if not smm_configured():
        raise RuntimeError("SMM_API_URL yoki SMM_API_KEY sozlanmagan")
    payload = {"key": settings.smm_api_key, "action": action, **params}
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(settings.smm_api_url, data=payload)
        response.raise_for_status()
        data = response.json()
    if isinstance(data, dict) and data.get("error"):
        raise RuntimeError(str(data["error"]))
    return data


async def submit_order(session: AsyncSession, order: Order, service: SMMService | None, bot_api_bot=None) -> None:
    if service is None or service.delivery_mode != "auto":
        order.status = "processing"
        order.status_note = "Buyurtma qabul qilindi. Yetkazib berishni bot egasi amalga oshiradi."
        order.updated_at = utcnow()
        await session.commit()
        return
    if not smm_configured():
        order.status = "processing"
        order.status_note = "SMM API sozlanmagan. Buyurtma qo'lda bajarilishi kerak."
        order.updated_at = utcnow()
        await session.commit()
        return
    if not service.provider_service_id:
        order.status = "processing"
        order.status_note = "Xizmatga provider ID biriktirilmagan."
        order.updated_at = utcnow()
        await session.commit()
        return
    try:
        data = await provider_request(
            "add", service=service.provider_service_id, link=order.link or "",
            quantity=order.quantity,
        )
        provider_order_id = data.get("order") if isinstance(data, dict) else None
        if not provider_order_id:
            raise RuntimeError(f"Provider javobi noto'g'ri: {str(data)[:200]}")
        order.provider_order_id = str(provider_order_id)
        order.status = "processing"
        order.status_note = "Provider'ga yuborildi. Holat avtomatik kuzatiladi."
    except Exception as exc:  # noqa: BLE001
        log.warning("SMM submit failed order=%s: %s", order.id, exc)
        order.status = "processing"
        order.status_note = f"API xatosi: {str(exc)[:180]}"
    order.updated_at = utcnow()
    await session.commit()


async def sync_smm_orders(session: AsyncSession) -> int:
    if not smm_configured():
        return 0
    orders = (
        await session.execute(
            select(Order).where(
                Order.order_type == "smm", Order.status == "processing",
                Order.provider_order_id.is_not(None),
            ).limit(50)
        )
    ).scalars().all()
    changed = 0
    for order in orders:
        try:
            data = await provider_request("status", order=order.provider_order_id)
            provider_status = str((data or {}).get("status", "")).lower()
            new_status = PROVIDER_STATUS_MAP.get(provider_status)
            if not new_status or new_status == order.status:
                continue
            order.status = new_status
            order.status_note = f"Provider holati: {provider_status}"
            order.updated_at = utcnow()
            changed += 1
            await session.commit()
            from app.services.orders import notify_order_update
            await notify_order_update(session, order)
        except Exception as exc:  # noqa: BLE001
            log.warning("SMM status sync failed order=%s: %s", order.id, exc)
    return changed
