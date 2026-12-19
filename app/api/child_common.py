import secrets
import logging
from datetime import timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select

from app.api.admin_api import _verify_channel, parse_dt
from app.api.deps import (
    Ctx, child_ctx_dep, err, need_bot, require_active, require_manager, require_subscribed,
)
from app.models import (
    BotChannel, BotInstance, Order, PromoCode, ReferralCommission, ReferralSetting,
    ScopeMember, User, utcnow,
)
from app.services.common import (
    as_utc, bot_public, bot_scope, channel_public, clear_subscription_cache, get_referral_setting,
    iso, post_promo_announcement, promo_public, public_user, referral_stats, subscription_summary,
)

log = logging.getLogger(__name__)


async def _referral_info(ctx: Ctx) -> dict:
    await require_active(ctx)
    return await referral_stats(ctx.session, ctx.scope, ctx.user, ctx.bot.username if ctx.bot else None,
                                ctx.bot.id if ctx.bot else None)


def attach_common(router: APIRouter, slug: str, title: str, emoji: str, accent: str) -> None:
    dep = child_ctx_dep(slug)

    @router.get("/profile")
    async def profile(ctx: Ctx = Depends(dep)):
        await require_active(ctx)
        ref = await referral_stats(ctx.session, ctx.scope, ctx.user, ctx.bot.username, ctx.bot.id)
        member = (await ctx.session.execute(select(ScopeMember).where(
            ScopeMember.scope == ctx.scope, ScopeMember.user_id == ctx.user.id))).scalar_one_or_none()
        return {
            "user": public_user(ctx.user), "bot": {"id": ctx.bot.id, "name": ctx.bot.name, "username": ctx.bot.username},
            "joined_at": iso(member.first_seen_at) if member else iso(ctx.user.created_at),
            "referral_summary": {k: ref[k] for k in ("invited_count", "total_earned", "pending", "available",
                                                     "rating", "rating_total", "percent", "enabled", "link", "code")},
            "is_manager": ctx.manager, "is_owner": ctx.is_owner, "is_admin": ctx.is_admin,
        }

    @router.get("/referral")
    async def referral(ctx: Ctx = Depends(dep)):
        data = await _referral_info(ctx)
        data["mini_app_referral_url"] = f"/app/{slug}?bot={ctx.bot.id}&page=referral"
        return data

    # ------------------------- manager: overview & subscription -------------------------
    @router.get("/admin/overview")
    async def admin_overview(ctx: Ctx = Depends(dep)):
        await require_manager(ctx)
        data = bot_public(ctx.bot)
        data["subscription"] = await subscription_summary(ctx.session, ctx.bot)
        data["is_owner"] = ctx.is_owner
        data["members_count"] = (await ctx.session.execute(select(func.count(ScopeMember.id)).where(
            ScopeMember.scope == ctx.scope))).scalar() or 0
        data["channels_count"] = (await ctx.session.execute(select(func.count(BotChannel.id)).where(
            BotChannel.bot_instance_id == ctx.bot.id))).scalar() or 0
        data["orders_count"] = (await ctx.session.execute(select(func.count(Order.id)).where(
            Order.bot_id == ctx.bot.id))).scalar() or 0
        paid_orders = (await ctx.session.execute(select(Order).where(
            Order.bot_id == ctx.bot.id, Order.paid_at.is_not(None)))).scalars().all()
        data["orders_revenue"] = sum(o.total_som for o in paid_orders)
        data["orders_processing"] = len([o for o in paid_orders if o.status == "processing"])
        return data

    # ------------------------- manager: channels -------------------------
    @router.get("/admin/channels")
    async def list_channels(ctx: Ctx = Depends(dep), kind: str = ""):
        await require_manager(ctx)
        q = select(BotChannel).where(BotChannel.bot_instance_id == ctx.bot.id).order_by(BotChannel.kind, BotChannel.id)
        if kind in ("mandatory", "promo", "orders"):
            q = q.where(BotChannel.kind == kind)
        rows = (await ctx.session.execute(q)).scalars().all()
        return {"channels": [channel_public(c) for c in rows]}

    @router.post("/admin/channels")
    async def add_channel(body: dict, ctx: Ctx = Depends(dep)):
        await require_manager(ctx)
        kind = str(body.get("kind", ""))
        if kind not in ("mandatory", "promo", "orders"):
            err(400, "Kanal turi noto'g'ri", "bad_kind")
        bot = need_bot(ctx)
        info = await _verify_channel(bot, str(body.get("chat_id", "")))
        ch = BotChannel(bot_instance_id=ctx.bot.id, kind=kind, chat_id=info["chat_id"], username=info["username"],
                        invite_link=info["invite_link"], title=info["title"], enabled=True, added_by_id=ctx.user.id)
        ctx.session.add(ch)
        await ctx.session.commit()
        await ctx.session.refresh(ch)
        clear_subscription_cache(chat_id=ch.chat_id)
        return {"ok": True, "channel": channel_public(ch)}

    async def _own_channel(ctx: Ctx, channel_id: int) -> BotChannel:
        ch = await ctx.session.get(BotChannel, channel_id)
        if ch is None or ch.bot_instance_id != ctx.bot.id:
            err(404, "Kanal topilmadi", "channel_not_found")
        return ch

    @router.patch("/admin/channels/{channel_id}")
    async def edit_channel(channel_id: int, body: dict, ctx: Ctx = Depends(dep)):
        await require_manager(ctx)
        ch = await _own_channel(ctx, channel_id)
        if "chat_id" in body and str(body["chat_id"]).strip() and str(body["chat_id"]).strip() != ch.chat_id:
            info = await _verify_channel(need_bot(ctx), str(body["chat_id"]))
            ch.chat_id, ch.username, ch.invite_link, ch.title = info["chat_id"], info["username"], info["invite_link"], info["title"]
            clear_subscription_cache(chat_id=ch.chat_id)
        if "enabled" in body:
            ch.enabled = bool(body["enabled"])
        await ctx.session.commit()
        return {"ok": True, "channel": channel_public(ch)}

    @router.delete("/admin/channels/{channel_id}")
    async def delete_channel(channel_id: int, ctx: Ctx = Depends(dep)):
        await require_manager(ctx)
        ch = await _own_channel(ctx, channel_id)
        clear_subscription_cache(chat_id=ch.chat_id)
        await ctx.session.delete(ch)
        await ctx.session.commit()
        return {"ok": True}

    @router.post("/admin/channels/{channel_id}/test")
    async def test_channel(channel_id: int, ctx: Ctx = Depends(dep)):
        await require_manager(ctx)
        ch = await _own_channel(ctx, channel_id)
        info = await _verify_channel(need_bot(ctx), ch.chat_id)
        ch.title, ch.username, ch.invite_link = info["title"], info["username"], info["invite_link"]
        await ctx.session.commit()
        return {"ok": True, "message": f"Ulanish ishlaydi: {info['title']}", "channel_id": info["chat_id"]}

    # ------------------------- manager: promo codes -------------------------
    @router.get("/admin/promo-codes")
    async def list_promos(ctx: Ctx = Depends(dep)):
        await require_manager(ctx)
        rows = (await ctx.session.execute(select(PromoCode).where(PromoCode.scope == ctx.scope)
                                          .order_by(PromoCode.created_at.desc()).limit(200))).scalars().all()
        return {"promo_codes": [promo_public(p) for p in rows]}

    @router.post("/admin/promo-codes")
    async def create_promo(body: dict, ctx: Ctx = Depends(dep)):
        await require_manager(ctx)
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
            err(400, "Limit 1–1 000 000 oralig'ida bo'lsin", "bad_promo")
        code = str(body.get("code", "")).strip().upper() or ("PROMO" + secrets.token_hex(3).upper())
        if len(code) > 30 or any(c.isspace() for c in code):
            err(400, "Promokod 1-30 belgi, bo'sh joysiz bo'lsin", "bad_promo")
        try:
            expires_at = parse_dt(body.get("expires_at"))
        except ValueError as exc:
            err(400, str(exc), "bad_promo")
        if expires_at and expires_at <= utcnow():
            err(400, "Muddat kelajakda bo'lishi kerak", "bad_promo")
        if (await ctx.session.execute(select(PromoCode).where(
                PromoCode.scope == ctx.scope, PromoCode.code == code))).scalar_one_or_none():
            err(400, "Bunday promokod allaqachon bor", "promo_exists")
        promo = PromoCode(scope=ctx.scope, code=code, kind=kind, value=value, max_uses=max_uses,
                          expires_at=expires_at, active=True)
        ctx.session.add(promo)
        await ctx.session.commit()
        await ctx.session.refresh(promo)
        announced = 0
        if ctx.api_bot is not None:
            announced = await post_promo_announcement(ctx.session, promo, bot=ctx.api_bot)
        return {"ok": True, "promo": promo_public(promo), "announcement_sent": announced,
                "note": None if announced else "Promokod kanali sozlanmagan — e'lon yuborilmadi."}

    @router.patch("/admin/promo-codes/{promo_id}")
    async def edit_promo(promo_id: int, body: dict, ctx: Ctx = Depends(dep)):
        await require_manager(ctx)
        promo = await ctx.session.get(PromoCode, promo_id)
        if promo is None or promo.scope != ctx.scope:
            err(404, "Promokod topilmadi", "promo_not_found")
        if "active" in body:
            promo.active = bool(body["active"])
        if "max_uses" in body:
            try:
                mx = int(body["max_uses"])
            except (TypeError, ValueError):
                err(400, "Limit noto'g'ri", "bad_promo")
            if mx < promo.used_count:
                err(400, "Limit ishlatilganlar sonidan kam bo'lmasin", "bad_promo")
            promo.max_uses = mx
        if "expires_at" in body:
            try:
                promo.expires_at = parse_dt(body.get("expires_at"))
            except ValueError as exc:
                err(400, str(exc), "bad_promo")
        await ctx.session.commit()
        return {"ok": True, "promo": promo_public(promo)}

    @router.delete("/admin/promo-codes/{promo_id}")
    async def delete_promo(promo_id: int, ctx: Ctx = Depends(dep)):
        await require_manager(ctx)
        promo = await ctx.session.get(PromoCode, promo_id)
        if promo is None or promo.scope != ctx.scope:
            err(404, "Promokod topilmadi", "promo_not_found")
        await ctx.session.delete(promo)
        await ctx.session.commit()
        return {"ok": True}

    # ------------------------- manager: referral settings -------------------------
    @router.get("/admin/referral")
    async def get_referral_admin(ctx: Ctx = Depends(dep)):
        await require_manager(ctx)
        setting = await get_referral_setting(ctx.session, ctx.scope)
        await ctx.session.commit()
        commissions = (await ctx.session.execute(
            select(ReferralCommission).where(ReferralCommission.scope == ctx.scope)
            .order_by(ReferralCommission.created_at.desc()).limit(100)
        )).scalars().all()
        total = sum(c.amount for c in commissions if c.status != "rejected")
        pending = sum(c.amount for c in commissions if c.status == "pending")
        return {
            "setting": {"scope": setting.scope, "percent": setting.percent, "enabled": setting.enabled,
                        "hold_hours": setting.hold_hours},
            "summary": {"total": total, "pending": pending, "available": total - pending, "count": len(commissions)},
            "commissions": [
                {"id": c.id, "base_amount": c.base_amount, "percent": c.percent, "amount": c.amount,
                 "status": c.status, "description": c.description, "created_at": iso(c.created_at)}
                for c in commissions
            ],
        }

    @router.put("/admin/referral")
    async def put_referral_admin(body: dict, ctx: Ctx = Depends(dep)):
        await require_manager(ctx)
        setting = await get_referral_setting(ctx.session, ctx.scope)
        if "percent" in body:
            try:
                p = int(body["percent"])
            except (TypeError, ValueError):
                err(400, "Foiz noto'g'ri", "bad_percent")
            if not 0 <= p <= 80:
                err(400, "Foiz 0–80 oralig'ida bo'lsin", "bad_percent")
            setting.percent = p
        if "enabled" in body:
            setting.enabled = bool(body["enabled"])
        if "hold_hours" in body:
            try:
                h = int(body["hold_hours"])
            except (TypeError, ValueError):
                err(400, "Kutish soati noto'g'ri", "bad_hold")
            if not 0 <= h <= 720:
                err(400, "Kutish soati 0–720 oralig'ida bo'lsin", "bad_hold")
            setting.hold_hours = h
        setting.updated_at = utcnow()
        await ctx.session.commit()
        return {"ok": True, "setting": {"scope": setting.scope, "percent": setting.percent,
                                        "enabled": setting.enabled, "hold_hours": setting.hold_hours}}
