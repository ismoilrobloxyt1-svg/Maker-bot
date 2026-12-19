from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.child_common import attach_common
from app.api.deps import Ctx, child_ctx_dep, customer_guard, err, need_bot, require_manager
from app.constants import SMM_CATEGORIES
from app.models import Order, SMMService, User, utcnow
from app.services import smm as smm_service
from app.services.common import base_config, bot_scope, promo_effect, validate_promo
from app.services.orders import ORDER_STATUS_LABELS, create_order, notify_order_update, order_public

router = APIRouter(prefix="/api/apps/smm", tags=["smm"])
dep = child_ctx_dep("smm")
attach_common(router, "smm", "SMM Bot", "📱", "#0ea5e9")


class ServiceIn(BaseModel):
    category: str
    name: str = Field(min_length=2, max_length=180)
    description: str = Field(default="", max_length=1500)
    price_per_1000_som: int = Field(ge=100, le=1_000_000_000)
    min_quantity: int = Field(default=100, ge=1, le=10_000_000)
    max_quantity: int = Field(default=100000, ge=1, le=100_000_000)
    delivery_mode: str = "auto"
    provider_service_id: str | None = Field(default=None, max_length=64)
    active: bool = True
    sort_order: int = 0


class OrderIn(BaseModel):
    service_id: int
    link: str = Field(min_length=1, max_length=600)
    quantity: int = Field(ge=1)
    promo_code: str | None = None


class PromoCheckIn(BaseModel):
    code: str
    amount: int = Field(ge=0)


class StatusIn(BaseModel):
    status: str


def _service_public(s: SMMService) -> dict:
    return {"id": s.id, "category": s.category, "name": s.name, "description": s.description,
            "price_per_1000_som": s.price_per_1000_som, "min_quantity": s.min_quantity,
            "max_quantity": s.max_quantity, "delivery_mode": s.delivery_mode,
            "provider_service_id": s.provider_service_id, "active": s.active, "sort_order": s.sort_order}


def _validate_service(body: ServiceIn, ctx: Ctx):
    if body.category not in SMM_CATEGORIES:
        err(400, "Kategoriya noto'g'ri", "bad_category")
    if body.min_quantity > body.max_quantity:
        err(400, "Minimal miqdor maksimaldan katta bo'lmasin", "bad_quantity")
    if body.delivery_mode not in ("auto", "manual"):
        err(400, "Yetkazib berish rejimi noto'g'ri", "bad_mode")
    if body.delivery_mode == "auto" and not (body.provider_service_id or "").strip():
        err(400, "Avtomatik xizmat uchun SMM panel provider service ID kiriting", "provider_id_required")


@router.get("/config")
async def config(ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    services = (await ctx.session.execute(select(SMMService).where(
        SMMService.bot_id == ctx.bot.id, SMMService.active.is_(True)
    ).order_by(SMMService.category, SMMService.sort_order, SMMService.id))).scalars().all()
    data = base_config(ctx, "SMM Bot", "📱", "#0ea5e9")
    data.update({"public_services": [
                     {k: v for k, v in _service_public(s).items() if k != "provider_service_id"}
                     for s in services
                 ],
                 "categories": SMM_CATEGORIES, "provider_configured": smm_service.smm_configured()})
    return data


@router.post("/promo/check")
async def promo_check(body: PromoCheckIn, ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    try:
        promo = await validate_promo(ctx.session, bot_scope(ctx.bot.id), body.code, ctx.user.id, "order")
    except ValueError as exc:
        err(400, str(exc), "promo_failed")
    discount, _ = promo_effect(promo, body.amount, "order")
    return {"code": promo.code, "kind": promo.kind, "value": promo.value, "discount": discount,
            "total": max(0, body.amount - discount)}


@router.post("/orders")
async def create_smm_order(body: OrderIn, ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    service = await ctx.session.get(SMMService, body.service_id)
    if service is None or service.bot_id != ctx.bot.id or not service.active:
        err(404, "Xizmat topilmadi yoki faol emas", "service_not_found")
    if body.quantity < service.min_quantity or body.quantity > service.max_quantity:
        err(400, f"Miqdor {service.min_quantity:,}–{service.max_quantity:,} oralig'ida bo'lsin".replace(",", " "), "bad_quantity")
    link = body.link.strip()
    if not link or len(link) > 500:
        err(400, "Havola yoki username kiriting (500 belgigacha)", "bad_link")
    amount = (service.price_per_1000_som * body.quantity + 999) // 1000
    bot = need_bot(ctx)
    try:
        order, invoice_url = await create_order(
            ctx.session, ctx.bot, ctx.user, "smm", service.name, amount, bot,
            category_name=service.category, service_id=service.id, link=link, quantity=body.quantity,
            details={"price_per_1000_som": service.price_per_1000_som},
            promo_code=(body.promo_code or "").strip() or None,
        )
    except ValueError as exc:
        err(400, str(exc), "order_failed")
    result = order_public(order)
    result.update({"invoice_url": invoice_url, "stars": order.stars})
    return result


@router.get("/orders")
async def my_orders(ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    rows = (await ctx.session.execute(select(Order).where(
        Order.bot_id == ctx.bot.id, Order.user_id == ctx.user.id, Order.order_type == "smm"
    ).order_by(Order.created_at.desc()).limit(100))).scalars().all()
    return {"orders": [order_public(o) for o in rows]}


@router.get("/orders/{order_id}")
async def my_order(order_id: int, ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    order = await ctx.session.get(Order, order_id)
    if order is None or order.bot_id != ctx.bot.id or order.user_id != ctx.user.id or order.order_type != "smm":
        err(404, "Buyurtma topilmadi", "order_not_found")
    return {"order": order_public(order)}


# ----------------------------- admin -----------------------------
@router.get("/admin/services")
async def admin_services(ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    rows = (await ctx.session.execute(select(SMMService).where(SMMService.bot_id == ctx.bot.id)
                                      .order_by(SMMService.category, SMMService.sort_order, SMMService.id))).scalars().all()
    return {"services": [_service_public(s) for s in rows], "categories": SMM_CATEGORIES,
            "provider_configured": smm_service.smm_configured()}


@router.post("/admin/services")
async def admin_add_service(body: ServiceIn, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    _validate_service(body, ctx)
    s = SMMService(bot_id=ctx.bot.id, category=body.category, name=body.name, description=body.description,
                   price_per_1000_som=body.price_per_1000_som, min_quantity=body.min_quantity,
                   max_quantity=body.max_quantity, delivery_mode=body.delivery_mode,
                   provider_service_id=(body.provider_service_id or "").strip() or None,
                   active=body.active, sort_order=body.sort_order)
    ctx.session.add(s)
    await ctx.session.commit()
    return {"ok": True, "service": _service_public(s)}


@router.put("/admin/services/{service_id}")
async def admin_edit_service(service_id: int, body: ServiceIn, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    s = await ctx.session.get(SMMService, service_id)
    if s is None or s.bot_id != ctx.bot.id:
        err(404, "Xizmat topilmadi", "service_not_found")
    _validate_service(body, ctx)
    s.category, s.name, s.description = body.category, body.name, body.description
    s.price_per_1000_som, s.min_quantity, s.max_quantity = body.price_per_1000_som, body.min_quantity, body.max_quantity
    s.delivery_mode = body.delivery_mode
    s.provider_service_id = (body.provider_service_id or "").strip() or None
    s.active, s.sort_order = body.active, body.sort_order
    await ctx.session.commit()
    return {"ok": True, "service": _service_public(s)}


@router.delete("/admin/services/{service_id}")
async def admin_delete_service(service_id: int, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    s = await ctx.session.get(SMMService, service_id)
    if s is None or s.bot_id != ctx.bot.id:
        err(404, "Xizmat topilmadi", "service_not_found")
    await ctx.session.delete(s)
    await ctx.session.commit()
    return {"ok": True}


@router.get("/admin/orders")
async def admin_orders(ctx: Ctx = Depends(dep), status: str = ""):
    await require_manager(ctx)
    q = select(Order, User).join(User, User.id == Order.user_id).where(
        Order.bot_id == ctx.bot.id, Order.order_type == "smm").order_by(Order.created_at.desc()).limit(150)
    if status in ORDER_STATUS_LABELS:
        q = q.where(Order.status == status)
    rows = (await ctx.session.execute(q)).all()
    return {"orders": [{**order_public(o), "user_name": u.first_name, "username": u.username} for o, u in rows]}


@router.post("/admin/orders/{order_id}/retry")
async def admin_retry_order(order_id: int, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    order = await ctx.session.get(Order, order_id)
    if order is None or order.bot_id != ctx.bot.id or order.order_type != "smm":
        err(404, "Buyurtma topilmadi", "order_not_found")
    if order.status in ("pending_payment", "canceled", "rejected"):
        err(400, "Bu buyurtmani qayta yuborib bo'lmaydi", "bad_status")
    service = await ctx.session.get(SMMService, order.service_id) if order.service_id else None
    await smm_service.submit_order(ctx.session, order, service, ctx.api_bot)
    await notify_order_update(ctx.session, order)
    return {"ok": True, "order": order_public(order)}


@router.post("/admin/orders/{order_id}/status")
async def admin_order_status(order_id: int, body: StatusIn, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    order = await ctx.session.get(Order, order_id)
    if order is None or order.bot_id != ctx.bot.id or order.order_type != "smm":
        err(404, "Buyurtma topilmadi", "order_not_found")
    if body.status not in ORDER_STATUS_LABELS:
        err(400, "Holat noto'g'ri", "bad_status")
    if body.status == "pending_payment" and order.paid_at:
        err(400, "To'langan buyurtmani to'lov kutilmoqda holatiga qaytarib bo'lmaydi", "bad_status")
    order.status = body.status
    order.updated_at = utcnow()
    await ctx.session.commit()
    await notify_order_update(ctx.session, order)
    return {"ok": True, "order": order_public(order)}
