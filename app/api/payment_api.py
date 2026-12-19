from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.child_common import attach_common
from app.api.deps import Ctx, child_ctx_dep, customer_guard, err, need_bot, require_manager
from app.models import Order, PaymentPackage, User, utcnow
from app.services.common import base_config, promo_effect, validate_promo, bot_scope
from app.services.orders import ORDER_STATUS_LABELS, create_order, notify_order_update, order_public

router = APIRouter(prefix="/api/apps/payment", tags=["payment"])
dep = child_ctx_dep("payment")
attach_common(router, "payment", "To'lov Bot", "💳", "#10b981")


class PackageIn(BaseModel):
    label: str = Field(min_length=2, max_length=120)
    amount_som: int = Field(ge=1000, le=500_000_000)
    bonus_som: int = Field(default=0, ge=0, le=500_000_000)
    sort_order: int = 0
    active: bool = True


class OrderIn(BaseModel):
    package_id: int
    promo_code: str | None = None


class PromoCheckIn(BaseModel):
    code: str
    amount: int = Field(ge=0)


class StatusIn(BaseModel):
    status: str


def _pkg_public(p: PaymentPackage) -> dict:
    return {"id": p.id, "label": p.label, "amount_som": p.amount_som, "bonus_som": p.bonus_som,
            "total_credit_som": p.amount_som + p.bonus_som, "active": p.active, "sort_order": p.sort_order}


@router.get("/config")
async def config(ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    pkgs = (await ctx.session.execute(select(PaymentPackage).where(
        PaymentPackage.bot_id == ctx.bot.id, PaymentPackage.active.is_(True)
    ).order_by(PaymentPackage.sort_order, PaymentPackage.id))).scalars().all()
    data = base_config(ctx, "To'lov Bot", "💳", "#10b981")
    data["packages"] = [_pkg_public(p) for p in pkgs]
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
async def create_payment_order(body: OrderIn, ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    pkg = await ctx.session.get(PaymentPackage, body.package_id)
    if pkg is None or pkg.bot_id != ctx.bot.id or not pkg.active:
        err(404, "Paket topilmadi yoki faol emas", "package_not_found")
    bot = need_bot(ctx)
    try:
        order, invoice_url = await create_order(
            ctx.session, ctx.bot, ctx.user, "payment", pkg.label, pkg.amount_som, bot,
            category_name="Hisobni to'ldirish", details={"bonus_som": pkg.bonus_som, "package_id": pkg.id},
            quantity=1, promo_code=(body.promo_code or "").strip() or None,
        )
    except ValueError as exc:
        err(400, str(exc), "order_failed")
    result = order_public(order)
    result.update({"invoice_url": invoice_url, "stars": order.stars, "total_credit_som": pkg.amount_som + pkg.bonus_som})
    return result


@router.get("/orders")
async def my_orders(ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    rows = (await ctx.session.execute(select(Order).where(
        Order.bot_id == ctx.bot.id, Order.user_id == ctx.user.id, Order.order_type == "payment"
    ).order_by(Order.created_at.desc()).limit(100))).scalars().all()
    return {"orders": [order_public(o) for o in rows]}


@router.get("/orders/{order_id}")
async def my_order(order_id: int, ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    order = await ctx.session.get(Order, order_id)
    if order is None or order.bot_id != ctx.bot.id or order.user_id != ctx.user.id or order.order_type != "payment":
        err(404, "Buyurtma topilmadi", "order_not_found")
    return {"order": order_public(order)}


# ----------------------------- admin -----------------------------
@router.get("/admin/packages")
async def admin_packages(ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    rows = (await ctx.session.execute(select(PaymentPackage).where(PaymentPackage.bot_id == ctx.bot.id)
                                      .order_by(PaymentPackage.sort_order, PaymentPackage.id))).scalars().all()
    return {"packages": [_pkg_public(p) for p in rows]}


@router.post("/admin/packages")
async def admin_add_package(body: PackageIn, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    p = PaymentPackage(bot_id=ctx.bot.id, label=body.label, amount_som=body.amount_som,
                       bonus_som=body.bonus_som, sort_order=body.sort_order, active=body.active)
    ctx.session.add(p)
    await ctx.session.commit()
    return {"ok": True, "package": _pkg_public(p)}


@router.put("/admin/packages/{package_id}")
async def admin_edit_package(package_id: int, body: PackageIn, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    p = await ctx.session.get(PaymentPackage, package_id)
    if p is None or p.bot_id != ctx.bot.id:
        err(404, "Paket topilmadi", "package_not_found")
    p.label, p.amount_som, p.bonus_som, p.sort_order, p.active = (
        body.label, body.amount_som, body.bonus_som, body.sort_order, body.active)
    await ctx.session.commit()
    return {"ok": True, "package": _pkg_public(p)}


@router.delete("/admin/packages/{package_id}")
async def admin_delete_package(package_id: int, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    p = await ctx.session.get(PaymentPackage, package_id)
    if p is None or p.bot_id != ctx.bot.id:
        err(404, "Paket topilmadi", "package_not_found")
    await ctx.session.delete(p)
    await ctx.session.commit()
    return {"ok": True}


@router.get("/admin/orders")
async def admin_orders(ctx: Ctx = Depends(dep), status: str = ""):
    await require_manager(ctx)
    q = select(Order, User).join(User, User.id == Order.user_id).where(
        Order.bot_id == ctx.bot.id, Order.order_type == "payment").order_by(Order.created_at.desc()).limit(150)
    if status in ORDER_STATUS_LABELS:
        q = q.where(Order.status == status)
    rows = (await ctx.session.execute(q)).all()
    return {"orders": [{**order_public(o), "user_name": u.first_name, "username": u.username} for o, u in rows]}


@router.post("/admin/orders/{order_id}/status")
async def admin_order_status(order_id: int, body: StatusIn, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    order = await ctx.session.get(Order, order_id)
    if order is None or order.bot_id != ctx.bot.id or order.order_type != "payment":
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
