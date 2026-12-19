import logging
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import Ctx, err, get_maker_ctx
from app.bot import runtime
from app.config import get_settings
from app.constants import MAKER_SCOPE, TYPE_TO_SLUG
from app.models import (
    BotDraft, BotInstance, BotType, Payment, PromoCode, ReferralCommission, SupportMessage,
    SupportTicket, Transaction, User, utcnow,
)
from app.services import bot_factory
from app.services.common import (
    add_support_message, all_settings, as_utc, bind_referral, bot_is_expired, bot_public,
    clear_subscription_cache, create_support_ticket, ensure_scope_member, get_setting, iso,
    notify_scope_channels, order_channel_text, post_promo_announcement, promo_description,
    promo_effect, public_user, referral_stats, subscription_summary, ticket_public, validate_promo,
)
from app.services.payments import payment_public, start_topup

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/maker", tags=["maker"])


class BotCreateIn(BaseModel):
    bot_type: str
    token: str
    name: str = Field(default="", max_length=128)
    description: str = Field(default="", max_length=2000)
    start_message: str = Field(default="", max_length=2000)
    buttons: Any = None


class PromoIn(BaseModel):
    code: str = Field(min_length=1, max_length=40)
    purpose: str = "subscription"


class PayIn(BaseModel):
    method: str = "stars"


class PromoPayIn(BaseModel):
    method: str = "stars"
    promo_code: str | None = None


class TopupIn(BaseModel):
    package_index: int
    promo_code: str | None = None


class SupportIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    ticket_id: int | None = None


def _draft_public(draft: BotDraft, base: BotType | None = None) -> dict:
    return {
        "id": draft.id, "bot_type": draft.bot_type, "type_name": base.name if base else draft.bot_type,
        "type_emoji": base.emoji if base else "🤖", "name": draft.name, "username": draft.username,
        "description": draft.description, "start_message": draft.start_message, "buttons": draft.buttons or [],
        "is_trial": draft.is_trial, "amount_som": draft.amount_som, "discount_som": draft.discount_som,
        "stars": draft.stars, "status": draft.status, "promo_code_id": draft.promo_code_id,
        "bot_id": draft.bot_id, "created_at": iso(draft.created_at),
        "base_price": base.price if base else 0,
    }


async def _referral_info(ctx: Ctx) -> dict:
    username = await get_setting(ctx.session, "maker_username")
    stats = await referral_stats(ctx.session, MAKER_SCOPE, ctx.user, username, None)
    stats["mini_app_referral_url"] = get_settings().app_url("maker") + "?page=referral"
    return stats


@router.get("/config")
async def get_config(ctx: Ctx = Depends(get_maker_ctx)):
    types = (await ctx.session.execute(select(BotType).order_by(BotType.sort_order))).scalars().all()
    settings_data = await all_settings(ctx.session)
    eligible = await bot_factory.is_trial_eligible(ctx.session, ctx.user)
    bots_count = len((await ctx.session.execute(select(BotInstance.id).where(
        BotInstance.owner_id == ctx.user.id, BotInstance.deleted_at.is_(None)))).all())
    maker_username = await get_setting(ctx.session, "maker_username")
    return {
        "app": "maker", "title": "Telegram Maker Bot", "emoji": "🚀", "accent": "#22c55e",
        "dev_mode": ctx.dev_mode, "user": public_user(ctx.user), "is_admin": ctx.is_admin,
        "is_owner": True, "is_manager": True,
        "maker_username": maker_username,
        "maker_url": f"https://t.me/{maker_username}" if maker_username else None,
        "mini_app_url": get_settings().app_url("maker"),
        "trial_eligible": eligible, "trial_days": int(settings_data.get("trial_days", 7)),
        "subscription_days": int(settings_data.get("subscription_days", 30)),
        "star_rate_som": int(settings_data.get("star_rate_som", 180)),
        "topup_packages": settings_data.get("topup_packages", []),
        "maintenance_mode": bool(settings_data.get("maintenance_mode")),
        "maintenance_text": settings_data.get("maintenance_text", ""),
        "referral_percent": int((await referral_stats(ctx.session, MAKER_SCOPE, ctx.user, maker_username, None))["percent"]),
        "bots_count": bots_count,
        "bot_types": [
            {"key": t.key, "name": t.name, "emoji": t.emoji, "tagline": t.tagline, "price": t.price, "active": t.active}
            for t in types
        ],
    }


@router.get("/profile")
async def get_profile(ctx: Ctx = Depends(get_maker_ctx)):
    bots_count = len((await ctx.session.execute(select(BotInstance.id).where(
        BotInstance.owner_id == ctx.user.id, BotInstance.deleted_at.is_(None)))).all())
    created_bots = len((await ctx.session.execute(select(BotInstance.id).where(
        BotInstance.owner_id == ctx.user.id))).all())
    ref = await _referral_info(ctx)
    return {"user": public_user(ctx.user), "bots_count": bots_count, "created_bots_count": created_bots,
            "referral_summary": {k: ref[k] for k in ("invited_count", "total_earned", "pending", "available",
                                                     "rating", "rating_total", "percent", "enabled", "link", "code")}}


@router.get("/referral")
async def get_referral(ctx: Ctx = Depends(get_maker_ctx)):
    return await _referral_info(ctx)


@router.get("/bots")
async def list_bots(ctx: Ctx = Depends(get_maker_ctx)):
    rows = (await ctx.session.execute(
        select(BotInstance).where(BotInstance.owner_id == ctx.user.id, BotInstance.deleted_at.is_(None))
        .order_by(BotInstance.created_at.desc())
    )).scalars().all()
    return {"bots": [bot_public(b) for b in rows]}


@router.post("/bots")
async def create_bot(body: BotCreateIn, ctx: Ctx = Depends(get_maker_ctx)):
    settings_data = await all_settings(ctx.session)
    if settings_data.get("maintenance_mode") and not ctx.is_admin:
        err(503, settings_data.get("maintenance_text") or "Texnik ish olib borilmoqda.", "maintenance")
    if ctx.user.is_blocked:
        err(403, "Hisobingiz bloklangan.", "user_blocked")
    try:
        draft = await bot_factory.create_draft(
            ctx.session, ctx.user, body.bot_type, body.token.strip(), body.name, body.description,
            body.start_message, body.buttons,
        )
        await ctx.session.commit()
    except bot_factory.BotCreationError as exc:
        await ctx.session.rollback()
        err(400, str(exc), "bot_create_failed")
    base = await ctx.session.get(BotType, draft.bot_type)
    if draft.is_trial:
        try:
            bot_row = await bot_factory.finalize_draft(ctx.session, draft)
        except bot_factory.BotCreationError as exc:
            err(400, str(exc), "bot_create_failed")
        await ctx.session.refresh(draft)
        return {"status": "completed", "trial": True, "bot": bot_public(bot_row), "draft": _draft_public(draft, base)}
    return {"status": "requires_payment", "trial": False, "draft": _draft_public(draft, base),
            "requires_payment": True}


@router.get("/drafts/{draft_id}")
async def get_draft(draft_id: int, ctx: Ctx = Depends(get_maker_ctx)):
    draft = await ctx.session.get(BotDraft, draft_id)
    if draft is None or draft.user_id != ctx.user.id:
        err(404, "Loyiha topilmadi", "draft_not_found")
    base = await ctx.session.get(BotType, draft.bot_type)
    data = {"draft": _draft_public(draft, base)}
    if draft.status == "completed" and draft.bot_id:
        bot_row = await ctx.session.get(BotInstance, draft.bot_id)
        if bot_row:
            data["bot"] = bot_public(bot_row)
    return data


@router.post("/drafts/{draft_id}/promo")
async def apply_draft_promo(draft_id: int, body: PromoIn, ctx: Ctx = Depends(get_maker_ctx)):
    draft = await ctx.session.get(BotDraft, draft_id)
    if draft is None or draft.user_id != ctx.user.id:
        err(404, "Loyiha topilmadi", "draft_not_found")
    try:
        promo = await bot_factory.apply_promo_to_draft(ctx.session, draft, body.code, ctx.user)
        await ctx.session.commit()
    except (bot_factory.BotCreationError, ValueError) as exc:
        await ctx.session.rollback()
        err(400, str(exc), "promo_failed")
    base = await ctx.session.get(BotType, draft.bot_type)
    return {"message": f"Promokod qo'llandi: {promo_description(promo)}", "draft": _draft_public(draft, base)}


@router.post("/drafts/{draft_id}/pay")
async def pay_draft(draft_id: int, body: PayIn, ctx: Ctx = Depends(get_maker_ctx)):
    draft = await ctx.session.get(BotDraft, draft_id)
    if draft is None or draft.user_id != ctx.user.id:
        err(404, "Loyiha topilmadi", "draft_not_found")
    if body.method not in ("balance", "stars"):
        err(400, "To'lov usuli noto'g'ri", "bad_method")
    try:
        result = await bot_factory.start_draft_payment(ctx.session, draft, ctx.user, body.method, ctx.api_bot)
    except bot_factory.InsufficientBalance as exc:
        err(400, str(exc), "insufficient_balance", balance=ctx.user.balance)
    except bot_factory.BotCreationError as exc:
        err(400, str(exc), "payment_failed")
    if result["status"] == "completed":
        bot_row = result["bot"]
        return {"status": "completed", "bot": bot_public(bot_row)}
    return result


@router.post("/drafts/{draft_id}/cancel")
async def cancel_draft(draft_id: int, ctx: Ctx = Depends(get_maker_ctx)):
    draft = await ctx.session.get(BotDraft, draft_id)
    if draft is None or draft.user_id != ctx.user.id:
        err(404, "Loyiha topilmadi", "draft_not_found")
    if draft.status == "completed":
        err(400, "Loyiha allaqachon ishga tushgan", "draft_completed")
    draft.status = "canceled"
    draft.token_encrypted = ""
    draft.token_hash = ""
    await ctx.session.commit()
    return {"ok": True, "status": "canceled"}


@router.get("/bots/{bot_id}")
async def get_bot(bot_id: int, ctx: Ctx = Depends(get_maker_ctx)):
    bot_row = await ctx.session.get(BotInstance, bot_id)
    if bot_row is None or bot_row.owner_id != ctx.user.id or bot_row.deleted_at is not None:
        err(404, "Bot topilmadi", "bot_not_found")
    data = bot_public(bot_row)
    data["subscription"] = await subscription_summary(ctx.session, bot_row)
    base = await ctx.session.get(BotType, bot_row.bot_type)
    data["monthly_price"] = base.price if base else 0
    return data


@router.post("/bots/{bot_id}/stop")
async def stop_bot(bot_id: int, ctx: Ctx = Depends(get_maker_ctx)):
    bot_row = await ctx.session.get(BotInstance, bot_id)
    if bot_row is None or bot_row.owner_id != ctx.user.id or bot_row.deleted_at is not None:
        err(404, "Bot topilmadi", "bot_not_found")
    if bot_row.status == "suspended":
        err(403, "Bot administrator tomonidan to'xtatilgan. Uni faqat admin qayta ishga tushira oladi.", "bot_suspended")
    await runtime.stop_instance(bot_id)
    bot_row.status = "stopped"
    bot_row.status_note = "Egasi tomonidan to'xtatilgan"
    await ctx.session.commit()
    return {"ok": True, "bot": bot_public(bot_row)}


@router.post("/bots/{bot_id}/start")
async def start_bot(bot_id: int, ctx: Ctx = Depends(get_maker_ctx)):
    bot_row = await ctx.session.get(BotInstance, bot_id)
    if bot_row is None or bot_row.owner_id != ctx.user.id or bot_row.deleted_at is not None:
        err(404, "Bot topilmadi", "bot_not_found")
    if bot_row.status == "suspended":
        err(403, "Bot administrator tomonidan to'xtatilgan.", "bot_suspended")
    if bot_is_expired(bot_row):
        err(402, "Obuna muddati tugagan. Avval obunani yangilang.", "subscription_expired")
    bot_row.status = "running"
    bot_row.status_note = None
    await ctx.session.commit()
    ok, error = await runtime.ensure_instance(bot_id)
    await ctx.session.refresh(bot_row)
    if not ok:
        err(400, error or "Botni ishga tushirib bo'lmadi", "bot_start_failed")
    return {"ok": True, "bot": bot_public(bot_row)}


@router.delete("/bots/{bot_id}")
async def delete_bot(bot_id: int, ctx: Ctx = Depends(get_maker_ctx)):
    bot_row = await ctx.session.get(BotInstance, bot_id)
    if bot_row is None or bot_row.owner_id != ctx.user.id or bot_row.deleted_at is not None:
        err(404, "Bot topilmadi", "bot_not_found")
    await runtime.stop_instance(bot_id)
    old_username = bot_row.username
    bot_row.deleted_at = utcnow()
    bot_row.status = "deleted"
    bot_row.status_note = "Egasi tomonidan o'chirilgan"
    bot_row.token_encrypted = None
    bot_row.token_hash = None
    bot_row.username = f"deleted_{bot_id}_{old_username}"[:64]
    await ctx.session.commit()
    clear_subscription_cache()
    return {"ok": True}


@router.post("/bots/{bot_id}/renew")
async def renew_bot(bot_id: int, body: PromoPayIn, ctx: Ctx = Depends(get_maker_ctx)):
    bot_row = await ctx.session.get(BotInstance, bot_id)
    if bot_row is None or bot_row.owner_id != ctx.user.id or bot_row.deleted_at is not None:
        err(404, "Bot topilmadi", "bot_not_found")
    if body.method not in ("balance", "stars"):
        err(400, "To'lov usuli noto'g'ri", "bad_method")
    try:
        result = await bot_factory.start_renewal(
            ctx.session, ctx.user, bot_row, body.method, ctx.api_bot, promo_code=(body.promo_code or "").strip() or None
        )
    except bot_factory.InsufficientBalance as exc:
        err(400, str(exc), "insufficient_balance", balance=ctx.user.balance)
    except bot_factory.BotCreationError as exc:
        err(400, str(exc), "payment_failed")
    if result["status"] == "completed":
        await ctx.session.refresh(bot_row)
        return {"status": "completed", "bot": bot_public(bot_row), "days": result.get("days", 30)}
    return result


@router.get("/account")
async def get_account(ctx: Ctx = Depends(get_maker_ctx)):
    payments = (await ctx.session.execute(
        select(Payment).where(Payment.user_id == ctx.user.id).order_by(Payment.created_at.desc()).limit(50)
    )).scalars().all()
    txs = (await ctx.session.execute(
        select(Transaction).where(Transaction.user_id == ctx.user.id).order_by(Transaction.created_at.desc()).limit(50)
    )).scalars().all()
    ref_stats = await _referral_info(ctx)
    settings_data = await all_settings(ctx.session)
    referral_income = sum(c.amount for c in (await ctx.session.execute(
        select(ReferralCommission).where(ReferralCommission.referrer_id == ctx.user.id)
    )).scalars().all() if c.status != "rejected")
    return {
        "user": public_user(ctx.user), "balance": ctx.user.balance,
        "transactions": [
            {"id": t.id, "amount": t.amount, "type": t.type, "description": t.description,
             "reference": t.reference, "scope": t.scope, "created_at": iso(t.created_at)} for t in txs
        ],
        "payments": [payment_public(p) for p in payments],
        "referral_income": referral_income, "referral_pending": ref_stats["pending"],
        "topup_packages": settings_data.get("topup_packages", []),
        "star_rate_som": int(settings_data.get("star_rate_som", 180)),
    }


@router.post("/promo/validate")
async def promo_validate(body: PromoIn, ctx: Ctx = Depends(get_maker_ctx)):
    purpose = body.purpose if body.purpose in ("topup", "subscription") else "subscription"
    try:
        promo = await validate_promo(ctx.session, MAKER_SCOPE, body.code, ctx.user.id, purpose)
    except ValueError as exc:
        err(400, str(exc), "promo_failed")
    dummy_amount = 10000 if purpose == "topup" else 5000
    discount, bonus = promo_effect(promo, dummy_amount, purpose)
    return {"promo": {"code": promo.code, "kind": promo.kind, "value": promo.value,
                      "description": promo_description(promo)}, "effect": {"discount": discount, "bonus": bonus}}


@router.post("/topup")
async def topup(body: TopupIn, ctx: Ctx = Depends(get_maker_ctx)):
    packages = await get_setting(ctx.session, "topup_packages") or []
    if body.package_index < 0 or body.package_index >= len(packages):
        err(400, "Paket topilmadi", "package_not_found")
    if ctx.api_bot is None:
        err(503, "Telegram bot tokeni sozlanmagan. To'lov vaqtincha ishlamaydi.", "bot_not_configured")
    try:
        result = await start_topup(ctx.session, ctx.user, packages[body.package_index], ctx.api_bot,
                                   promo_code=(body.promo_code or "").strip() or None)
    except (bot_factory.BotCreationError, ValueError) as exc:
        err(400, str(exc), "topup_failed")
    return result


@router.get("/payments/{payment_id}")
async def get_payment(payment_id: int, ctx: Ctx = Depends(get_maker_ctx)):
    payment = await ctx.session.get(Payment, payment_id)
    if payment is None or payment.user_id != ctx.user.id:
        err(404, "To'lov topilmadi", "payment_not_found")
    data = {"payment": payment_public(payment), "balance": ctx.user.balance}
    if payment.status == "paid" and payment.purpose == "new_bot" and payment.meta.get("bot_id"):
        bot_row = await ctx.session.get(BotInstance, int(payment.meta["bot_id"]))
        if bot_row:
            data["bot"] = bot_public(bot_row)
    return data


# ----------------------------- support -----------------------------
@router.get("/support")
async def list_support(ctx: Ctx = Depends(get_maker_ctx)):
    tickets = (await ctx.session.execute(
        select(SupportTicket).where(SupportTicket.user_id == ctx.user.id).order_by(SupportTicket.updated_at.desc()).limit(30)
    )).scalars().all()
    return {"tickets": [await ticket_public(ctx.session, t, include_messages=True) for t in tickets]}


@router.post("/support")
async def send_support(body: SupportIn, ctx: Ctx = Depends(get_maker_ctx)):
    text = body.message.strip()
    if not text:
        err(400, "Xabar bo'sh", "empty_message")
    ticket = None
    if body.ticket_id:
        ticket = await ctx.session.get(SupportTicket, body.ticket_id)
        if ticket is None or ticket.user_id != ctx.user.id:
            err(404, "Murojaat topilmadi", "ticket_not_found")
        await add_support_message(ctx.session, ticket, "user", text, ctx.user.id)
    else:
        ticket, _ = await create_support_ticket(ctx.session, ctx.user, text)
    await ctx.session.commit()
    if ctx.api_bot is not None:
        from app.bot.maker import _notify_admins_ticket
        await _notify_admins_ticket(ctx.api_bot, ctx.session, ticket, ctx.user, text)
    return {"ok": True, "ticket": await ticket_public(ctx.session, ticket, include_messages=True)}
