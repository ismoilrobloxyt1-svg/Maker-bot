import asyncio
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from app.api.deps import Ctx, err, get_admin_ctx, need_bot
from app.bot import runtime
from app.config import get_settings
from app.constants import MAKER_SCOPE, SMM_CATEGORIES
from app.models import (
    Admin, BotChannel, BotInstance, BotType, Broadcast, Order, Payment, PromoCode,
    ReferralCommission, ReferralSetting, SupportMessage, SupportTicket, SystemSetting,
    Transaction, User, utcnow,
)
from app.security import decrypt_text
from app.services import smm as smm_service
from app.services.common import (
    add_support_message, all_settings, as_utc, admin_telegram_ids, bot_public, bot_scope,
    channel_public, channels_for_scope, clear_subscription_cache, credit_balance, ensure_bot_types,
    get_referral_setting, iso, is_admin_user, order_channel_text, post_promo_announcement,
    promo_description, promo_public, public_user, referral_stats, set_setting, stars_for,
    ticket_public,
)
from app.services.orders import ORDER_STATUS_LABELS, notify_order_update, order_public
from app.services.payments import payment_public

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/admin", tags=["admin"])


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("Sana formati noto'g'ri") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _fmt(n: int) -> str:
    return f"{int(n):,}".replace(",", " ")


# ----------------------------- dashboard -----------------------------
@router.get("/config")
async def admin_config(ctx: Ctx = Depends(get_admin_ctx)):
    settings_data = await all_settings(ctx.session)
    return {
        "app": "admin", "title": "Admin Panel", "emoji": "🛡", "accent": "#38bdf8",
        "dev_mode": ctx.dev_mode, "user": public_user(ctx.user), "is_admin": True,
        "is_owner": True, "is_manager": True,
        "settings": settings_data,
        "app_url": get_settings().app_url("admin"),
        "maker_username": settings_data.get("maker_username"),
        "smm_configured": smm_service.smm_configured(),
        "ai_configured": bool(get_settings().ai_api_key),
    }


@router.get("/stats")
async def admin_stats(ctx: Ctx = Depends(get_admin_ctx)):
    s = ctx.session
    users_total = (await s.execute(select(func.count(User.id)))).scalar() or 0
    users_blocked = (await s.execute(select(func.count(User.id)).where(User.is_blocked.is_(True)))).scalar() or 0
    bots = (await s.execute(select(BotInstance))).scalars().all()
    active_bots = [b for b in bots if b.deleted_at is None and b.status == "running"]
    suspended = [b for b in bots if b.deleted_at is None and b.status == "suspended"]
    expired = [b for b in bots if b.deleted_at is None and b.status in ("expired", "stopped", "error")]
    deleted = [b for b in bots if b.deleted_at is not None]
    payments = (await s.execute(select(Payment).where(Payment.status == "paid"))).scalars().all()
    orders = (await s.execute(select(Order).where(Order.paid_at.is_not(None)))).scalars().all()
    payment_revenue = sum(p.amount_som for p in payments)
    order_revenue = sum(o.total_som for o in orders)
    commissions = (await s.execute(select(ReferralCommission))).scalars().all()
    pending_comm = [c for c in commissions if c.status == "pending"]
    tickets = (await s.execute(select(SupportTicket))).scalars().all()
    open_tickets = [t for t in tickets if t.status != "closed"]
    promos = (await s.execute(select(func.count(PromoCode.id)))).scalar() or 0
    live_instances = len(runtime.instances)
    # Last 7 days chart
    today = utcnow().date()
    days = [today - timedelta(days=i) for i in range(6, -1, -1)]
    user_by_day = {d: 0 for d in days}
    revenue_by_day = {d: 0 for d in days}
    for u in (await s.execute(select(User))).scalars().all():
        d = as_utc(u.created_at).date()
        if d in user_by_day:
            user_by_day[d] += 1
    for p in payments:
        if p.paid_at:
            d = as_utc(p.paid_at).date()
            if d in revenue_by_day:
                revenue_by_day[d] += p.amount_som
    for o in orders:
        if o.paid_at:
            d = as_utc(o.paid_at).date()
            if d in revenue_by_day:
                revenue_by_day[d] += o.total_som
    return {
        "users_total": users_total, "users_blocked": users_blocked,
        "bots_total": len([b for b in bots if b.deleted_at is None]),
        "bots_active": len(active_bots), "bots_suspended": len(suspended),
        "bots_expired": len(expired), "bots_deleted": len(deleted),
        "live_instances": live_instances,
        "payment_revenue": payment_revenue, "order_revenue": order_revenue,
        "total_revenue": payment_revenue + order_revenue,
        "payments_count": len(payments), "orders_count": len(orders),
        "orders_pending": len([o for o in orders if o.status == "processing"]),
        "commissions_total": sum(c.amount for c in commissions if c.status != "rejected"),
        "commissions_pending": sum(c.amount for c in pending_comm),
        "commissions_pending_count": len(pending_comm),
        "tickets_open": len(open_tickets), "promo_codes": promos,
        "chart": {
            "labels": [d.strftime("%d.%m") for d in days],
            "users": [user_by_day[d] for d in days],
            "revenue": [revenue_by_day[d] for d in days],
        },
    }


# ----------------------------- users & admins -----------------------------
@router.get("/users")
async def admin_users(ctx: Ctx = Depends(get_admin_ctx), query: str = "", limit: int = Query(30, le=100),
                      offset: int = Query(0, ge=0)):
    q = select(User).order_by(User.created_at.desc())
    q = q.where(User.is_blocked.is_(True) if query == "__blocked__" else
                (User.is_blocked.is_(False) if query == "__active__" else True))
    if query and not query.startswith("__"):
        like = f"%{query.strip()}%"
        conditions = [User.username.ilike(like), User.first_name.ilike(like), User.last_name.ilike(like)]
        if query.strip().lstrip("-").isdigit():
            conditions.append(User.telegram_id == int(query.strip().lstrip("-")))
        q = q.where(or_(*conditions))
    total = len((await ctx.session.execute(q)).all())
    rows = (await ctx.session.execute(q.offset(offset).limit(limit))).scalars().all()
    admin_ids = {a.user_id for a in (await ctx.session.execute(select(Admin))).scalars().all()}
    env_ids = set(get_settings().admin_ids)
    bot_counts = dict((await ctx.session.execute(
        select(BotInstance.owner_id, func.count(BotInstance.id)).where(BotInstance.deleted_at.is_(None)).group_by(BotInstance.owner_id)
    )).all())
    return {"users": [
        {**public_user(u), "bots_count": int(bot_counts.get(u.id, 0)),
         "is_admin": u.id in admin_ids or u.telegram_id in env_ids,
         "is_super_admin": u.telegram_id in env_ids}
        for u in rows
    ], "total": total}


@router.post("/users/{user_id}/block")
async def block_user(user_id: int, body: dict, ctx: Ctx = Depends(get_admin_ctx)):
    user = await ctx.session.get(User, user_id)
    if user is None:
        err(404, "Foydalanuvchi topilmadi", "user_not_found")
    block = bool(body.get("blocked", True))
    if block and user.telegram_id in get_settings().admin_ids:
        err(400, "Bosh adminni bloklab bo'lmaydi", "cannot_block_admin")
    if block and user.id == ctx.user.id:
        err(400, "O'zingizni bloklay olmaysiz", "cannot_block_self")
    user.is_blocked = block
    await ctx.session.commit()
    return {"ok": True, "user": public_user(user)}


@router.post("/users/{user_id}/balance")
async def adjust_balance(user_id: int, body: dict, ctx: Ctx = Depends(get_admin_ctx)):
    user = await ctx.session.get(User, user_id)
    if user is None:
        err(404, "Foydalanuvchi topilmadi", "user_not_found")
    try:
        amount = int(body.get("amount", 0))
    except (TypeError, ValueError):
        err(400, "Summa noto'g'ri", "bad_amount")
    reason = str(body.get("reason", "") or "Admin tomonidan balans tuzatildi")[:200]
    if amount == 0:
        err(400, "Summa 0 bo'lishi mumkin emas", "bad_amount")
    if user.balance + amount < 0:
        err(400, "Balans manfiy bo'lib qoladi", "negative_balance")
    if amount > 0:
        await credit_balance(ctx.session, user, amount, "admin_adjustment", reason, reference=f"admin:{ctx.user.id}")
    else:
        user.balance += amount
        ctx.session.add(Transaction(user_id=user.id, scope=MAKER_SCOPE, amount=amount, type="admin_adjustment",
                                    description=reason, reference=f"admin:{ctx.user.id}"))
    await ctx.session.commit()
    return {"ok": True, "balance": user.balance}


@router.get("/admins")
async def admin_list(ctx: Ctx = Depends(get_admin_ctx)):
    env_ids = get_settings().admin_ids
    result = []
    for tg_id in env_ids:
        u = (await ctx.session.execute(select(User).where(User.telegram_id == tg_id))).scalar_one_or_none()
        result.append({"telegram_id": tg_id, "user_id": u.id if u else None,
                       "name": (u.first_name if u else "Bosh admin"), "username": u.username if u else None,
                       "role": "super_admin", "removable": False})
    rows = (await ctx.session.execute(select(Admin, User).join(User, User.id == Admin.user_id))).all()
    for admin, u in rows:
        if u.telegram_id in env_ids:
            continue
        result.append({"telegram_id": u.telegram_id, "user_id": u.id, "name": u.first_name,
                       "username": u.username, "role": admin.role, "removable": True})
    return {"admins": result}


@router.post("/admins")
async def admin_add(body: dict, ctx: Ctx = Depends(get_admin_ctx)):
    raw = str(body.get("telegram_id", "")).strip().lstrip("@")
    user = None
    if raw.isdigit():
        user = (await ctx.session.execute(select(User).where(User.telegram_id == int(raw)))).scalar_one_or_none()
    else:
        user = (await ctx.session.execute(select(User).where(User.username == raw))).scalar_one_or_none()
    if user is None:
        err(404, "Foydalanuvchi topilmadi. U avval Maker Mini App yoki botni ochishi kerak.", "user_not_found")
    existing = (await ctx.session.execute(select(Admin).where(Admin.user_id == user.id))).scalar_one_or_none()
    if existing is None:
        ctx.session.add(Admin(user_id=user.id, role="admin"))
        await ctx.session.commit()
    return {"ok": True, "user": public_user(user)}


@router.delete("/admins/{user_id}")
async def admin_remove(user_id: int, ctx: Ctx = Depends(get_admin_ctx)):
    user = await ctx.session.get(User, user_id)
    if user is None:
        err(404, "Foydalanuvchi topilmadi", "user_not_found")
    if user.telegram_id in get_settings().admin_ids:
        err(400, "Bosh adminni o'chirib bo'lmaydi", "cannot_remove_super_admin")
    admin = (await ctx.session.execute(select(Admin).where(Admin.user_id == user_id))).scalar_one_or_none()
    if admin is None:
        err(404, "Admin topilmadi", "admin_not_found")
    await ctx.session.delete(admin)
    await ctx.session.commit()
    return {"ok": True}


# ----------------------------- bots -----------------------------
@router.get("/bots")
async def admin_bots(ctx: Ctx = Depends(get_admin_ctx)):
    rows = (await ctx.session.execute(
        select(BotInstance, User).join(User, User.id == BotInstance.owner_id).order_by(BotInstance.created_at.desc())
    )).all()
    return {"bots": [
        {**bot_public(b), "owner": {"id": u.id, "name": u.first_name, "username": u.username,
                                   "telegram_id": u.telegram_id},
         "deleted": b.deleted_at is not None}
        for b, u in rows
    ]}


async def _owned_or_404(ctx: Ctx, bot_id: int) -> BotInstance:
    row = await ctx.session.get(BotInstance, bot_id)
    if row is None or row.deleted_at is not None:
        err(404, "Bot topilmadi", "bot_not_found")
    return row


@router.post("/bots/{bot_id}/suspend")
async def admin_suspend_bot(bot_id: int, ctx: Ctx = Depends(get_admin_ctx)):
    row = await _owned_or_404(ctx, bot_id)
    await runtime.stop_instance(bot_id)
    row.status = "suspended"
    row.status_note = "Administrator tomonidan vaqtincha to'xtatilgan"
    await ctx.session.commit()
    return {"ok": True, "bot": bot_public(row)}


@router.post("/bots/{bot_id}/resume")
async def admin_resume_bot(bot_id: int, ctx: Ctx = Depends(get_admin_ctx)):
    row = await _owned_or_404(ctx, bot_id)
    if row.status == "suspended":
        row.status = "running"
        row.status_note = None
    await ctx.session.commit()
    ok, error = await runtime.ensure_instance(bot_id)
    await ctx.session.refresh(row)
    return {"ok": True, "started": ok, "error": error, "bot": bot_public(row)}


@router.post("/bots/{bot_id}/extend")
async def admin_extend_bot(bot_id: int, body: dict, ctx: Ctx = Depends(get_admin_ctx)):
    row = await _owned_or_404(ctx, bot_id)
    try:
        days = int(body.get("days", 0))
    except (TypeError, ValueError):
        err(400, "Kunlar soni noto'g'ri", "bad_days")
    if days < 1 or days > 3650:
        err(400, "Kunlar soni 1-3650 oralig'ida bo'lsin", "bad_days")
    now = utcnow()
    end = as_utc(row.subscription_end)
    row.subscription_end = (end if end and end > now else now) + timedelta(days=days)
    if row.status in ("suspended", "expired", "error") and bool(body.get("start", True)):
        row.status = "running"
        row.status_note = None
    if body.get("trial_reset") and bool(body.get("trial_reset")):
        pass
    await ctx.session.flush()
    ctx.session.add(Payment(
        user_id=row.owner_id, scope=MAKER_SCOPE, purpose="renewal", reference=str(row.id),
        description=f"Admin tomonidan +{days} kun — {row.name}", amount_som=0, stars=0,
        provider="admin", status="paid", paid_at=now, meta={"bot_id": row.id, "admin_id": ctx.user.id},
    ))
    await ctx.session.commit()
    started, error = await runtime.ensure_instance(bot_id) if row.status == "running" else (False, None)
    await ctx.session.refresh(row)
    return {"ok": True, "started": started, "error": error, "bot": bot_public(row)}


@router.delete("/bots/{bot_id}")
async def admin_delete_bot(bot_id: int, ctx: Ctx = Depends(get_admin_ctx)):
    row = await _owned_or_404(ctx, bot_id)
    await runtime.stop_instance(bot_id)
    old = row.username
    row.deleted_at = utcnow()
    row.status = "deleted"
    row.status_note = "Administrator tomonidan o'chirilgan"
    row.token_encrypted = None
    row.token_hash = None
    row.username = f"deleted_{bot_id}_{old}"[:64]
    await ctx.session.commit()
    clear_subscription_cache()
    return {"ok": True}


# ----------------------------- payments & orders -----------------------------
@router.get("/payments")
async def admin_payments(ctx: Ctx = Depends(get_admin_ctx), limit: int = Query(100, le=300)):
    rows = (await ctx.session.execute(
        select(Payment, User).join(User, User.id == Payment.user_id).order_by(Payment.created_at.desc()).limit(limit)
    )).all()
    return {"payments": [
        {**payment_public(p), "username": u.username, "user_name": u.first_name, "telegram_id": u.telegram_id}
        for p, u in rows
    ]}


@router.get("/orders")
async def admin_orders(ctx: Ctx = Depends(get_admin_ctx), order_type: str = "", limit: int = Query(100, le=300)):
    q = select(Order, User, BotInstance).join(User, User.id == Order.user_id).join(BotInstance, BotInstance.id == Order.bot_id)
    if order_type in ("donate", "payment", "smm"):
        q = q.where(Order.order_type == order_type)
    rows = (await ctx.session.execute(q.order_by(Order.created_at.desc()).limit(limit))).all()
    return {"orders": [
        {**order_public(o), "username": u.username, "user_name": u.first_name, "bot_name": b.name,
         "bot_username": b.username}
        for o, u, b in rows
    ]}


class OrderStatusIn(BaseModel):
    status: str


@router.post("/orders/{order_id}/status")
async def admin_order_status(order_id: int, body: OrderStatusIn, ctx: Ctx = Depends(get_admin_ctx)):
    order = await ctx.session.get(Order, order_id)
    if order is None:
        err(404, "Buyurtma topilmadi", "order_not_found")
    if body.status not in ORDER_STATUS_LABELS:
        err(400, "Holat noto'g'ri", "bad_status")
    if body.status == "pending_payment" and order.paid_at:
        err(400, "To'langan buyurtmani 'to'lov kutilmoqda' holatiga qaytarib bo'lmaydi", "bad_status")
    order.status = body.status
    order.updated_at = utcnow()
    await ctx.session.commit()
    await notify_order_update(ctx.session, order)
    return {"ok": True, "order": order_public(order)}


@router.post("/orders/{order_id}/retry-smm")
async def admin_retry_smm(order_id: int, ctx: Ctx = Depends(get_admin_ctx)):
    order = await ctx.session.get(Order, order_id)
    if order is None or order.order_type != "smm":
        err(404, "SMM buyurtmasi topilmadi", "order_not_found")
    if order.status in ("pending_payment", "canceled", "rejected"):
        err(400, "Bu buyurtmani qayta yuborib bo'lmaydi", "bad_status")
    from app.models import SMMService
    service = await ctx.session.get(SMMService, order.service_id) if order.service_id else None
    await smm_service.submit_order(ctx.session, order, service)
    await notify_order_update(ctx.session, order)
    return {"ok": True, "order": order_public(order)}


# ----------------------------- bot types & settings -----------------------------
@router.get("/bot-types")
async def admin_bot_types(ctx: Ctx = Depends(get_admin_ctx)):
    rows = (await ctx.session.execute(select(BotType).order_by(BotType.sort_order))).scalars().all()
    return {"bot_types": [
        {"key": t.key, "name": t.name, "emoji": t.emoji, "tagline": t.tagline, "price": t.price,
         "active": t.active, "sort_order": t.sort_order} for t in rows
    ]}


@router.put("/bot-types/{key}")
async def admin_update_bot_type(key: str, body: dict, ctx: Ctx = Depends(get_admin_ctx)):
    t = await ctx.session.get(BotType, key)
    if t is None:
        err(404, "Bot turi topilmadi", "type_not_found")
    if "price" in body:
        try:
            price = int(body["price"])
        except (TypeError, ValueError):
            err(400, "Narx noto'g'ri", "bad_price")
        if price < 1000 or price > 10_000_000:
            err(400, "Narx 1 000 – 10 000 000 so'm oralig'ida bo'lsin", "bad_price")
        t.price = price
    if "active" in body:
        t.active = bool(body["active"])
    await ctx.session.commit()
    return {"ok": True, "bot_type": {"key": t.key, "name": t.name, "price": t.price, "active": t.active}}


@router.get("/settings")
async def admin_settings(ctx: Ctx = Depends(get_admin_ctx)):
    return {"settings": await all_settings(ctx.session)}


@router.put("/settings")
async def admin_update_settings(body: dict, ctx: Ctx = Depends(get_admin_ctx)):
    allowed = {
        "trial_days": (1, 90), "subscription_days": (1, 365), "default_referral_percent": (0, 80),
        "referral_hold_hours": (0, 720), "star_rate_som": (50, 1000),
    }
    for key, (lo, hi) in allowed.items():
        if key in body:
            try:
                val = int(body[key])
            except (TypeError, ValueError):
                err(400, f"{key} butun son bo'lishi kerak", "bad_setting")
            if val < lo or val > hi:
                err(400, f"{key} {lo}–{hi} oralig'ida bo'lsin", "bad_setting")
            await set_setting(ctx.session, key, val)
    if "maintenance_mode" in body:
        await set_setting(ctx.session, "maintenance_mode", bool(body["maintenance_mode"]))
    if "maintenance_text" in body:
        text = str(body["maintenance_text"]).strip()
        if not text or len(text) > 500:
            err(400, "Texnik ish matni 1-500 belgi bo'lsin", "bad_setting")
        await set_setting(ctx.session, "maintenance_text", text)
    await ctx.session.commit()
    return {"ok": True, "settings": await all_settings(ctx.session)}


# ----------------------------- referral settings & reports -----------------------------
@router.get("/referrals")
async def admin_referrals(ctx: Ctx = Depends(get_admin_ctx), scope: str = MAKER_SCOPE):
    if scope != MAKER_SCOPE:
        row = await ctx.session.get(BotInstance, int(scope.split(":")[1])) if scope.startswith("bot:") and scope.split(":")[1].isdigit() else None
        if row is None or row.deleted_at is not None:
            err(404, "Bot topilmadi", "bot_not_found")
    setting = await get_referral_setting(ctx.session, scope)
    await ctx.session.commit()
    commissions = (await ctx.session.execute(
        select(ReferralCommission, User).join(User, User.id == ReferralCommission.referrer_id)
        .where(ReferralCommission.scope == scope).order_by(ReferralCommission.created_at.desc()).limit(200)
    )).all()
    user_names = {u.id: u for u in (await ctx.session.execute(select(User))).scalars().all()}
    total = sum(c.amount for c, _ in commissions if c.status != "rejected")
    pending = sum(c.amount for c, _ in commissions if c.status == "pending")
    bots = (await ctx.session.execute(
        select(BotInstance).where(BotInstance.deleted_at.is_(None)).order_by(BotInstance.created_at.desc())
    )).scalars().all()
    return {
        "scope": scope, "setting": {"scope": setting.scope, "percent": setting.percent,
                                    "enabled": setting.enabled, "hold_hours": setting.hold_hours},
        "summary": {"total": total, "pending": pending, "available": total - pending, "count": len(commissions)},
        "commissions": [
            {"id": c.id, "scope": c.scope, "referrer": u.first_name, "referrer_username": u.username,
             "referrer_id": c.referrer_id, "referred": (user_names.get(c.referred_id).first_name if user_names.get(c.referred_id) else "—"),
             "referred_id": c.referred_id, "base_amount": c.base_amount, "percent": c.percent,
             "amount": c.amount, "status": c.status, "description": c.description,
             "created_at": iso(c.created_at), "available_at": iso(c.available_at),
             "released_at": iso(c.released_at)}
            for c, u in commissions
        ],
        "scopes": [{"scope": MAKER_SCOPE, "name": "Maker Bot"}] + [
            {"scope": bot_scope(b.id), "name": f"{b.name} (@{b.username})"} for b in bots
        ],
    }


@router.put("/referrals/settings")
async def admin_update_referral_settings(body: dict, ctx: Ctx = Depends(get_admin_ctx)):
    scope = str(body.get("scope", MAKER_SCOPE))
    if scope != MAKER_SCOPE:
        if not (scope.startswith("bot:") and scope.split(":")[1].isdigit()):
            err(400, "Scope noto'g'ri", "bad_scope")
        row = await ctx.session.get(BotInstance, int(scope.split(":")[1]))
        if row is None:
            err(404, "Bot topilmadi", "bot_not_found")
    setting = await get_referral_setting(ctx.session, scope)
    if "percent" in body:
        try:
            percent = int(body["percent"])
        except (TypeError, ValueError):
            err(400, "Foiz noto'g'ri", "bad_percent")
        if percent < 0 or percent > 80:
            err(400, "Foiz 0–80 oralig'ida bo'lsin", "bad_percent")
        setting.percent = percent
    if "enabled" in body:
        setting.enabled = bool(body["enabled"])
    if "hold_hours" in body:
        try:
            hold = int(body["hold_hours"])
        except (TypeError, ValueError):
            err(400, "Kutish soati noto'g'ri", "bad_hold")
        if hold < 0 or hold > 720:
            err(400, "Kutish soati 0–720 oralig'ida bo'lsin", "bad_hold")
        setting.hold_hours = hold
    setting.updated_at = utcnow()
    await ctx.session.commit()
    return {"ok": True, "setting": {"scope": setting.scope, "percent": setting.percent,
                                    "enabled": setting.enabled, "hold_hours": setting.hold_hours}}


# ----------------------------- channels -----------------------------
async def _scope_chat_bot(ctx: Ctx, scope: str):
    """Return (bot, temp_bot, bot_row_or_None)."""
    if scope == MAKER_SCOPE:
        return ctx.api_bot, None, None
    if not (scope.startswith("bot:") and scope.split(":", 1)[1].isdigit()):
        err(400, "Scope noto'g'ri", "bad_scope")
    bot_id = int(scope.split(":", 1)[1])
    row = await ctx.session.get(BotInstance, bot_id)
    if row is None or row.deleted_at is not None or not row.token_encrypted:
        err(404, "Bot topilmadi", "bot_not_found")
    live = runtime.get_instance_bot(bot_id)
    if live is not None:
        return live, None, row
    try:
        token = decrypt_text(row.token_encrypted)
    except Exception as exc:  # noqa: BLE001
        err(503, "Bot tokenini ochib bo'lmadi", "token_decrypt_failed")
    temp = Bot(token=token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    return temp, temp, row


async def _close_temp(temp) -> None:
    if temp is not None:
        try:
            await temp.session.close()
        except Exception:  # noqa: BLE001
            pass


async def _verify_channel(bot, raw_chat_id: str) -> dict:
    chat_ref = (raw_chat_id or "").strip()
    if not chat_ref:
        err(400, "Kanal ID yoki username kiriting", "bad_channel")
    if not chat_ref.startswith("@") and not chat_ref.startswith("-") and not chat_ref.lstrip("-").isdigit():
        chat_ref = "@" + chat_ref
    if bot is None:
        err(503, "Telegram bot tokeni sozlanmagan. Kanalni tekshirib bo'lmaydi.", "bot_not_configured")
    try:
        chat = await bot.get_chat(chat_ref)
    except Exception as exc:  # noqa: BLE001
        err(400, "Kanal topilmadi. ID yoki @username ni tekshiring, bot kanalga qo'shilgan bo'lsin.", "channel_not_found")
    try:
        me = await bot.get_me()
        member = await bot.get_chat_member(chat.id, me.id)
        status = str(member.status)
        if status not in ("administrator", "creator"):
            err(400, "Bot kanalda administrator emas. Botni kanalga qo'shib, admin huquqlarini bering.", "bot_not_admin")
    except Exception as exc:  # noqa: BLE001
        if getattr(exc, "status_code", None) == 400:
            raise
        err(400, "Botning kanaldagi admin huquqlarini tekshirib bo'lmadi.", "bot_not_admin")
    invite_link = None
    username = getattr(chat, "username", None)
    if not username:
        try:
            link = await bot.create_chat_invite_link(chat.id)
            invite_link = getattr(link, "invite_link", None)
        except Exception:  # noqa: BLE001
            invite_link = None
    return {"chat_id": str(chat.id), "username": username, "title": getattr(chat, "title", None) or username or str(chat.id),
            "invite_link": invite_link}


@router.get("/channels")
async def admin_channels(ctx: Ctx = Depends(get_admin_ctx), scope: str = Query(MAKER_SCOPE)):
    bot_id = scope_bot_id(scope)
    query = select(BotChannel).where(
        BotChannel.bot_instance_id.is_(None) if bot_id is None else BotChannel.bot_instance_id == bot_id
    ).order_by(BotChannel.kind, BotChannel.id)
    rows = (await ctx.session.execute(query)).scalars().all()
    scopes = await _channel_scopes(ctx)
    return {"channels": [channel_public(c) for c in rows], "scope": scope, "scopes": scopes}


async def _channel_scopes(ctx: Ctx) -> list[dict]:
    bots = (await ctx.session.execute(
        select(BotInstance).where(BotInstance.deleted_at.is_(None)).order_by(BotInstance.created_at.desc())
    )).scalars().all()
    return [{"scope": MAKER_SCOPE, "name": "Maker Bot"}] + [{"scope": bot_scope(b.id), "name": f"{b.name} (@{b.username})"} for b in bots]


@router.post("/channels")
async def admin_add_channel(body: dict, ctx: Ctx = Depends(get_admin_ctx)):
    scope = str(body.get("scope", MAKER_SCOPE))
    kind = str(body.get("kind", ""))
    if kind not in ("mandatory", "promo", "orders"):
        err(400, "Kanal turi noto'g'ri", "bad_kind")
    bot, temp, bot_row = await _scope_chat_bot(ctx, scope)
    try:
        info = await _verify_channel(bot, str(body.get("chat_id", "")))
    finally:
        await _close_temp(temp)
    ch = BotChannel(
        bot_instance_id=bot_row.id if bot_row else None, kind=kind, chat_id=info["chat_id"],
        username=info["username"], invite_link=info["invite_link"], title=info["title"], enabled=True,
        added_by_id=ctx.user.id,
    )
    ctx.session.add(ch)
    await ctx.session.commit()
    await ctx.session.refresh(ch)
    clear_subscription_cache(chat_id=ch.chat_id)
    return {"ok": True, "channel": channel_public(ch)}


@router.patch("/channels/{channel_id}")
async def admin_edit_channel(channel_id: int, body: dict, ctx: Ctx = Depends(get_admin_ctx)):
    ch = await ctx.session.get(BotChannel, channel_id)
    if ch is None:
        err(404, "Kanal topilmadi", "channel_not_found")
    if "chat_id" in body and str(body["chat_id"]).strip() and str(body["chat_id"]).strip() != ch.chat_id:
        bot_id = ch.bot_instance_id
        scope = bot_scope(bot_id) if bot_id else MAKER_SCOPE
        bot, temp, _ = await _scope_chat_bot(ctx, scope)
        try:
            info = await _verify_channel(bot, str(body["chat_id"]))
        finally:
            await _close_temp(temp)
        ch.chat_id = info["chat_id"]
        ch.username = info["username"]
        ch.invite_link = info["invite_link"]
        ch.title = info["title"]
        clear_subscription_cache(chat_id=ch.chat_id)
    if "enabled" in body:
        ch.enabled = bool(body["enabled"])
    await ctx.session.commit()
    return {"ok": True, "channel": channel_public(ch)}


@router.delete("/channels/{channel_id}")
async def admin_delete_channel(channel_id: int, ctx: Ctx = Depends(get_admin_ctx)):
    ch = await ctx.session.get(BotChannel, channel_id)
    if ch is None:
        err(404, "Kanal topilmadi", "channel_not_found")
    clear_subscription_cache(chat_id=ch.chat_id)
    await ctx.session.delete(ch)
    await ctx.session.commit()
    return {"ok": True}


@router.post("/channels/{channel_id}/test")
async def admin_test_channel(channel_id: int, ctx: Ctx = Depends(get_admin_ctx)):
    ch = await ctx.session.get(BotChannel, channel_id)
    if ch is None:
        err(404, "Kanal topilmadi", "channel_not_found")
    scope = bot_scope(ch.bot_instance_id) if ch.bot_instance_id else MAKER_SCOPE
    bot, temp, _ = await _scope_chat_bot(ctx, scope)
    try:
        info = await _verify_channel(bot, ch.chat_id)
        result = {"ok": True, "message": f"Ulanish ishlaydi: {info['title']}", "channel_id": info["chat_id"]}
        ch.title = info["title"]
        ch.username = info["username"]
        ch.invite_link = info["invite_link"]
        await ctx.session.commit()
    finally:
        await _close_temp(temp)
    return result


# ----------------------------- promo codes -----------------------------
@router.get("/promo-codes")
async def admin_promos(ctx: Ctx = Depends(get_admin_ctx), scope: str = ""):
    q = select(PromoCode).order_by(PromoCode.created_at.desc()).limit(200)
    if scope:
        q = q.where(PromoCode.scope == scope)
    rows = (await ctx.session.execute(q)).scalars().all()
    return {"promo_codes": [promo_public(p) for p in rows], "scopes": await _channel_scopes(ctx)}


@router.post("/promo-codes")
async def admin_create_promo(body: dict, ctx: Ctx = Depends(get_admin_ctx)):
    scope = str(body.get("scope", MAKER_SCOPE))
    bot_id = scope_bot_id(scope)
    if scope != MAKER_SCOPE:
        row = await ctx.session.get(BotInstance, bot_id) if bot_id else None
        if row is None or row.deleted_at is not None:
            err(404, "Bot topilmadi", "bot_not_found")
    kind = str(body.get("kind", "percent"))
    if kind not in ("percent", "fixed", "bonus"):
        err(400, "Promokod turi noto'g'ri", "bad_kind")
    try:
        value = int(body.get("value", 0))
        max_uses = int(body.get("max_uses", 100))
    except (TypeError, ValueError):
        err(400, "Qiymat yoki limit noto'g'ri", "bad_promo")
    if kind == "percent" and not (1 <= value <= 90):
        err(400, "Chegirma foizi 1–90 oralig'ida bo'lsin", "bad_promo")
    if kind == "fixed" and not (1000 <= value <= 10_000_000):
        err(400, "Chegirma summasi 1 000–10 000 000 so'm oralig'ida bo'lsin", "bad_promo")
    if kind == "bonus" and not (1 <= value <= 100):
        err(400, "Bonus foizi 1–100 oralig'ida bo'lsin", "bad_promo")
    if max_uses < 1 or max_uses > 1_000_000:
        err(400, "Foydalanish limiti 1–1 000 000 oralig'ida bo'lsin", "bad_promo")
    code = str(body.get("code", "")).strip().upper()
    if not code:
        code = "PROMO" + secrets.token_hex(3).upper()
    if len(code) > 30 or any(c.isspace() for c in code):
        err(400, "Promokod 1-30 belgi, bo'sh joysiz bo'lsin", "bad_promo")
    try:
        expires_at = parse_dt(body.get("expires_at"))
    except ValueError as exc:
        err(400, str(exc), "bad_promo")
    if expires_at and expires_at <= utcnow():
        err(400, "Muddat kelajakda bo'lishi kerak", "bad_promo")
    existing = (await ctx.session.execute(select(PromoCode).where(PromoCode.scope == scope, PromoCode.code == code))).scalar_one_or_none()
    if existing:
        err(400, "Bu scope'da bunday promokod allaqachon bor", "promo_exists")
    promo = PromoCode(scope=scope, code=code, kind=kind, value=value, max_uses=max_uses,
                      expires_at=expires_at, active=True)
    ctx.session.add(promo)
    await ctx.session.commit()
    await ctx.session.refresh(promo)
    bot, temp, _ = await _scope_chat_bot(ctx, scope)
    announced = 0
    try:
        announced = await post_promo_announcement(ctx.session, promo, bot=bot)
    except Exception as exc:  # noqa: BLE001
        log.warning("Promo announcement failed: %s", exc)
    finally:
        await _close_temp(temp)
    return {"ok": True, "promo": promo_public(promo), "announcement_sent": announced,
            "note": None if announced else "Promo kanali sozlanmagan yoki bot ulanmagan — e'lon yuborilmadi."}


@router.patch("/promo-codes/{promo_id}")
async def admin_edit_promo(promo_id: int, body: dict, ctx: Ctx = Depends(get_admin_ctx)):
    promo = await ctx.session.get(PromoCode, promo_id)
    if promo is None:
        err(404, "Promokod topilmadi", "promo_not_found")
    if "active" in body:
        promo.active = bool(body["active"])
    if "max_uses" in body:
        try:
            max_uses = int(body["max_uses"])
        except (TypeError, ValueError):
            err(400, "Limit noto'g'ri", "bad_promo")
        if max_uses < promo.used_count:
            err(400, "Limit ishlatilganlar sonidan kam bo'lishi mumkin emas", "bad_promo")
        promo.max_uses = max_uses
    if "expires_at" in body:
        try:
            promo.expires_at = parse_dt(body.get("expires_at"))
        except ValueError as exc:
            err(400, str(exc), "bad_promo")
    await ctx.session.commit()
    return {"ok": True, "promo": promo_public(promo)}


@router.delete("/promo-codes/{promo_id}")
async def admin_delete_promo(promo_id: int, ctx: Ctx = Depends(get_admin_ctx)):
    promo = await ctx.session.get(PromoCode, promo_id)
    if promo is None:
        err(404, "Promokod topilmadi", "promo_not_found")
    await ctx.session.delete(promo)
    await ctx.session.commit()
    return {"ok": True}


# ----------------------------- broadcast -----------------------------
@router.get("/broadcasts")
async def admin_broadcasts(ctx: Ctx = Depends(get_admin_ctx)):
    rows = (await ctx.session.execute(select(Broadcast).order_by(Broadcast.created_at.desc()).limit(20))).scalars().all()
    return {"broadcasts": [
        {"id": b.id, "text": b.text, "status": b.status, "total": b.total, "sent": b.sent,
         "failed": b.failed, "created_at": iso(b.created_at), "finished_at": iso(b.finished_at)} for b in rows
    ]}


async def _run_broadcast(broadcast_id: int) -> None:
    from app.database import SessionLocal
    bot = runtime.get_maker_bot()
    async with SessionLocal() as session:
        broadcast = await session.get(Broadcast, broadcast_id)
        if broadcast is None or bot is None:
            if broadcast is not None:
                broadcast.status = "failed"
                await session.commit()
            return
        users = (await session.execute(select(User).where(User.is_blocked.is_(False)))).scalars().all()
        broadcast.total = len(users)
        await session.commit()
        sent = failed = 0
        for u in users:
            try:
                await bot.send_message(u.telegram_id, broadcast.text)
                sent += 1
            except Exception:  # noqa: BLE001
                failed += 1
            if (sent + failed) % 20 == 0:
                broadcast.sent, broadcast.failed = sent, failed
                await session.commit()
            await asyncio.sleep(0.05)
        broadcast.sent, broadcast.failed, broadcast.status = sent, failed, "done"
        broadcast.finished_at = utcnow()
        await session.commit()


@router.post("/broadcast")
async def admin_broadcast(body: dict, ctx: Ctx = Depends(get_admin_ctx)):
    text = str(body.get("text", "")).strip()
    if not text or len(text) > 4000:
        err(400, "Xabar 1-4000 belgidan iborat bo'lsin", "bad_broadcast")
    if runtime.get_maker_bot() is None and not ctx.dev_mode:
        err(503, "Maker bot ishlamayapti. Ommaviy xabar yuborib bo'lmaydi.", "bot_not_configured")
    total = (await ctx.session.execute(select(func.count(User.id)).where(User.is_blocked.is_(False)))).scalar() or 0
    b = Broadcast(admin_user_id=ctx.user.id, text=text, total=total, status="running")
    ctx.session.add(b)
    await ctx.session.commit()
    await ctx.session.refresh(b)
    if runtime.get_maker_bot() is not None:
        asyncio.create_task(_run_broadcast(b.id))
    else:
        # Dev mode without a bot: mark as done with zero sent so the UI stays consistent.
        b.status = "failed"
        b.finished_at = utcnow()
        await ctx.session.commit()
        err(503, "Maker bot ishlamayapti (DEV_MODE). Ommaviy xabar yuborilmadi.", "bot_not_configured")
    return {"ok": True, "broadcast_id": b.id, "total": total, "status": b.status}


# ----------------------------- support tickets -----------------------------
@router.get("/support")
async def admin_support(ctx: Ctx = Depends(get_admin_ctx), status: str = ""):
    q = select(SupportTicket, User).join(User, User.id == SupportTicket.user_id).order_by(SupportTicket.updated_at.desc()).limit(100)
    if status in ("open", "answered", "closed"):
        q = q.where(SupportTicket.status == status)
    rows = (await ctx.session.execute(q)).all()
    tickets = []
    for t, u in rows:
        data = await ticket_public(ctx.session, t, include_messages=True)
        data["user"] = public_user(u)
        tickets.append(data)
    return {"tickets": tickets}


@router.post("/support/{ticket_id}/reply")
async def admin_support_reply(ticket_id: int, body: dict, ctx: Ctx = Depends(get_admin_ctx)):
    ticket = await ctx.session.get(SupportTicket, ticket_id)
    if ticket is None:
        err(404, "Murojaat topilmadi", "ticket_not_found")
    text = str(body.get("message", "")).strip()
    if not text:
        err(400, "Javob bo'sh", "empty_message")
    await add_support_message(ctx.session, ticket, "admin", text[:4000], ctx.user.id)
    await ctx.session.commit()
    delivered = False
    target = await ctx.session.get(User, ticket.user_id)
    bot = ctx.api_bot
    if target is not None and bot is not None:
        try:
            await bot.send_message(target.telegram_id, f"✉️ <b>Admindan javob</b> (#{ticket.id})\n\n{text[:3900]}")
            delivered = True
        except Exception as exc:  # noqa: BLE001
            log.warning("Support reply delivery failed: %s", exc)
    return {"ok": True, "delivered": delivered, "ticket": await ticket_public(ctx.session, ticket, include_messages=True)}


@router.post("/support/{ticket_id}/close")
async def admin_support_close(ticket_id: int, ctx: Ctx = Depends(get_admin_ctx)):
    ticket = await ctx.session.get(SupportTicket, ticket_id)
    if ticket is None:
        err(404, "Murojaat topilmadi", "ticket_not_found")
    ticket.status = "closed"
    ticket.updated_at = utcnow()
    await ctx.session.commit()
    return {"ok": True, "ticket": await ticket_public(ctx.session, ticket, include_messages=True)}


# ----------------------------- system -----------------------------
@router.get("/system")
async def admin_system(ctx: Ctx = Depends(get_admin_ctx)):
    settings = get_settings()
    db_ok = True
    try:
        await ctx.session.execute(select(func.count(User.id)))
    except Exception:  # noqa: BLE001
        db_ok = False
    bots = (await ctx.session.execute(select(BotInstance).where(BotInstance.deleted_at.is_(None)))).scalars().all()
    return {
        "db_ok": db_ok, "maker_bot_running": runtime.get_maker_bot() is not None,
        "maker_username": await all_settings_get(ctx.session, "maker_username"),
        "live_instances": len(runtime.instances),
        "registered_bots": len(bots),
        "bots_running": len([b for b in bots if b.status == "running"]),
        "scheduler_running": runtime.scheduler_task is not None and not runtime.scheduler_task.done(),
        "ai_configured": bool(settings.ai_api_key), "smm_configured": smm_service.smm_configured(),
        "smm_categories": SMM_CATEGORIES,
        "webapp_url": settings.public_url, "dev_mode": settings.dev_mode,
        "encryption_key_set": bool(settings.token_encryption_key),
        "bot_token_set": bool(settings.bot_token),
        "database_dialect": ctx.session.bind.dialect.name if ctx.session.bind is not None else "unknown",
        "version": "1.0.0",
    }


async def all_settings_get(session, key: str):
    row = await session.get(SystemSetting, key)
    return row.value if row else None
