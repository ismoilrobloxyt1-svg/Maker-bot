from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.child_common import attach_common
from app.api.deps import Ctx, child_ctx_dep, customer_guard, err, need_bot, require_manager
from app.models import Order, Product, ProductCategory, User, utcnow
from app.services.common import (
    as_utc, base_config, bot_scope, get_setting, iso, promo_effect, stars_for, validate_promo,
)
from app.services.orders import ORDER_STATUS_LABELS, notify_order_update, order_public, create_order

router = APIRouter(prefix="/api/apps/donate", tags=["donate"])
dep = child_ctx_dep("donate")
attach_common(router, "donate", "Donate Bot", "🎁", "#f59e0b")


class CategoryIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    emoji: str = Field(default="🎁", max_length=8)
    sort_order: int = 0
    active: bool = True


class ProductIn(BaseModel):
    category_id: int
    name: str = Field(min_length=2, max_length=140)
    description: str = Field(default="", max_length=2000)
    price_som: int = Field(ge=1000, le=500_000_000)
    image_url: str | None = None
    stock: int | None = Field(default=None, ge=0, le=1_000_000)
    sort_order: int = 0
    active: bool = True


class OrderIn(BaseModel):
    product_id: int
    promo_code: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class PromoCheckIn(BaseModel):
    code: str
    amount: int = Field(ge=0)


class StatusIn(BaseModel):
    status: str


def _clean_url(url: str | None) -> str | None:
    if not url:
        return None
    url = url.strip()
    if not (url.startswith("http://") or url.startswith("https://")) or len(url) > 500:
        err(400, "Rasm havolasi http(s) bilan boshlanishi va 500 belgidan oshmasligi kerak", "bad_url")
    return url


def _clean_details(details: dict) -> dict:
    if len(details) > 6:
        err(400, "Ko'pi bilan 6 ta qo'shimcha maydon", "bad_details")
    result = {}
    for k, v in details.items():
        key = str(k).strip()[:40]
        if not key:
            continue
        result[key] = str(v).strip()[:300]
    return result


async def _catalog(ctx: Ctx) -> list[dict]:
    cats = (await ctx.session.execute(select(ProductCategory).where(
        ProductCategory.bot_id == ctx.bot.id, ProductCategory.active.is_(True)
    ).order_by(ProductCategory.sort_order, ProductCategory.id))).scalars().all()
    products = (await ctx.session.execute(select(Product).where(
        Product.bot_id == ctx.bot.id, Product.active.is_(True)
    ).order_by(Product.sort_order, Product.id))).scalars().all()
    result = []
    for c in cats:
        items = [p for p in products if p.category_id == c.id]
        if items:
            result.append({"id": c.id, "name": c.name, "emoji": c.emoji, "products": [
                {"id": p.id, "name": p.name, "description": p.description, "price_som": p.price_som,
                 "image_url": p.image_url, "stock": p.stock, "in_stock": p.stock is None or p.stock > 0}
                for p in items
            ]})
    return result


@router.get("/config")
async def config(ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    data = base_config(ctx, "Donate Bot", "🎁", "#f59e0b")
    data["catalog"] = await _catalog(ctx)
    return data


@router.get("/catalog")
async def catalog(ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    return {"catalog": await _catalog(ctx)}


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
async def create_donate_order(body: OrderIn, ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    product = await ctx.session.get(Product, body.product_id)
    if product is None or product.bot_id != ctx.bot.id or not product.active:
        err(404, "Mahsulot topilmadi yoki sotuvda yo'q", "product_not_found")
    if product.stock is not None and product.stock <= 0:
        err(400, "Mahsulot zaxirasi tugagan", "out_of_stock")
    category = await ctx.session.get(ProductCategory, product.category_id)
    if category is None or not category.active:
        err(400, "Kategoriya faol emas", "category_inactive")
    bot = need_bot(ctx)
    try:
        order, invoice_url = await create_order(
            ctx.session, ctx.bot, ctx.user, "donate", product.name, product.price_som, bot,
            category_name=category.name, product_id=product.id, details=_clean_details(body.details),
            quantity=1, promo_code=(body.promo_code or "").strip() or None,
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
        Order.bot_id == ctx.bot.id, Order.user_id == ctx.user.id, Order.order_type == "donate"
    ).order_by(Order.created_at.desc()).limit(100))).scalars().all()
    return {"orders": [order_public(o) for o in rows]}


@router.get("/orders/{order_id}")
async def my_order(order_id: int, ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    order = await ctx.session.get(Order, order_id)
    if order is None or order.bot_id != ctx.bot.id or order.user_id != ctx.user.id:
        err(404, "Buyurtma topilmadi", "order_not_found")
    return {"order": order_public(order)}


# ----------------------------- admin -----------------------------
@router.get("/admin/catalog")
async def admin_catalog(ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    cats = (await ctx.session.execute(select(ProductCategory).where(ProductCategory.bot_id == ctx.bot.id)
                                      .order_by(ProductCategory.sort_order, ProductCategory.id))).scalars().all()
    products = (await ctx.session.execute(select(Product).where(Product.bot_id == ctx.bot.id)
                                          .order_by(Product.sort_order, Product.id))).scalars().all()
    return {
        "categories": [{"id": c.id, "name": c.name, "emoji": c.emoji, "sort_order": c.sort_order, "active": c.active} for c in cats],
        "products": [{"id": p.id, "category_id": p.category_id, "name": p.name, "description": p.description,
                      "price_som": p.price_som, "image_url": p.image_url, "stock": p.stock,
                      "sort_order": p.sort_order, "active": p.active} for p in products],
    }


@router.post("/admin/categories")
async def admin_add_category(body: CategoryIn, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    c = ProductCategory(bot_id=ctx.bot.id, name=body.name, emoji=body.emoji, sort_order=body.sort_order, active=body.active)
    ctx.session.add(c)
    await ctx.session.commit()
    return {"ok": True, "category": {"id": c.id, "name": c.name, "emoji": c.emoji, "sort_order": c.sort_order, "active": c.active}}


@router.put("/admin/categories/{cat_id}")
async def admin_edit_category(cat_id: int, body: CategoryIn, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    c = await ctx.session.get(ProductCategory, cat_id)
    if c is None or c.bot_id != ctx.bot.id:
        err(404, "Kategoriya topilmadi", "category_not_found")
    c.name, c.emoji, c.sort_order, c.active = body.name, body.emoji, body.sort_order, body.active
    await ctx.session.commit()
    return {"ok": True}


@router.delete("/admin/categories/{cat_id}")
async def admin_delete_category(cat_id: int, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    c = await ctx.session.get(ProductCategory, cat_id)
    if c is None or c.bot_id != ctx.bot.id:
        err(404, "Kategoriya topilmadi", "category_not_found")
    count = len((await ctx.session.execute(select(Product.id).where(Product.category_id == cat_id))).all())
    if count:
        err(400, "Avval bu kategoriyadagi mahsulotlarni o'chiring yoki boshqa kategoriyaga o'tkazing", "category_not_empty")
    await ctx.session.delete(c)
    await ctx.session.commit()
    return {"ok": True}


def _product_fields(body: ProductIn, ctx: Ctx):
    return {"category_id": body.category_id, "name": body.name, "description": body.description,
            "price_som": body.price_som, "image_url": _clean_url(body.image_url), "stock": body.stock,
            "sort_order": body.sort_order, "active": body.active}


@router.post("/admin/products")
async def admin_add_product(body: ProductIn, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    cat = await ctx.session.get(ProductCategory, body.category_id)
    if cat is None or cat.bot_id != ctx.bot.id:
        err(400, "Kategoriya topilmadi", "category_not_found")
    p = Product(bot_id=ctx.bot.id, **_product_fields(body, ctx))
    ctx.session.add(p)
    await ctx.session.commit()
    return {"ok": True, "id": p.id}


@router.put("/admin/products/{product_id}")
async def admin_edit_product(product_id: int, body: ProductIn, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    p = await ctx.session.get(Product, product_id)
    if p is None or p.bot_id != ctx.bot.id:
        err(404, "Mahsulot topilmadi", "product_not_found")
    cat = await ctx.session.get(ProductCategory, body.category_id)
    if cat is None or cat.bot_id != ctx.bot.id:
        err(400, "Kategoriya topilmadi", "category_not_found")
    for k, v in _product_fields(body, ctx).items():
        setattr(p, k, v)
    await ctx.session.commit()
    return {"ok": True}


@router.delete("/admin/products/{product_id}")
async def admin_delete_product(product_id: int, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    p = await ctx.session.get(Product, product_id)
    if p is None or p.bot_id != ctx.bot.id:
        err(404, "Mahsulot topilmadi", "product_not_found")
    await ctx.session.delete(p)
    await ctx.session.commit()
    return {"ok": True}


@router.get("/admin/orders")
async def admin_orders(ctx: Ctx = Depends(dep), status: str = ""):
    await require_manager(ctx)
    q = select(Order, User).join(User, User.id == Order.user_id).where(
        Order.bot_id == ctx.bot.id, Order.order_type == "donate").order_by(Order.created_at.desc()).limit(150)
    if status in ORDER_STATUS_LABELS:
        q = q.where(Order.status == status)
    rows = (await ctx.session.execute(q)).all()
    return {"orders": [{**order_public(o), "user_name": u.first_name, "username": u.username} for o, u in rows]}


@router.post("/admin/orders/{order_id}/status")
async def admin_order_status(order_id: int, body: StatusIn, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    order = await ctx.session.get(Order, order_id)
    if order is None or order.bot_id != ctx.bot.id or order.order_type != "donate":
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
