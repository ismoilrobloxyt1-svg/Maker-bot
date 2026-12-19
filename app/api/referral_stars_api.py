import asyncio
from datetime import datetime

import httpx
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.child_common import attach_common
from app.api.deps import Ctx, child_ctx_dep, customer_guard, err, need_bot, require_manager
from app.config import get_settings
from app.models import StarsReward, StarsWithdrawal, User, utcnow
from app.services.common import base_config, iso, public_user, referral_stats

router = APIRouter(prefix="/api/apps/referral-stars", tags=["referral_stars"])
dep = child_ctx_dep("referral-stars")
attach_common(router, "referral-stars", "Referal Stars Bot", "⭐", "#06b6d4")
_locks: dict[int, asyncio.Lock] = {}


class SettingsIn(BaseModel):
    reward_per_referral: int | None = Field(default=None, ge=0, le=100)
    min_withdraw: int | None = Field(default=None, ge=1, le=10000)
    gift_id: str | None = Field(default=None, max_length=128)


class NoteIn(BaseModel):
    note: str = Field(default="", max_length=500)


def _stars_conf(ctx: Ctx) -> dict:
    conf = (ctx.bot.settings or {}).get("stars", {})
    return {"reward_per_referral": int(conf.get("reward_per_referral", 2)),
            "min_withdraw": int(conf.get("min_withdraw", 50)), "gift_id": str(conf.get("gift_id", "") or "")}


async def _summary(ctx: Ctx) -> dict:
    rewards = (await ctx.session.execute(select(StarsReward).where(
        StarsReward.bot_id == ctx.bot.id, StarsReward.user_id == ctx.user.id).order_by(StarsReward.created_at.desc()))).scalars().all()
    withdrawals = (await ctx.session.execute(select(StarsWithdrawal).where(
        StarsWithdrawal.bot_id == ctx.bot.id, StarsWithdrawal.user_id == ctx.user.id)
        .order_by(StarsWithdrawal.requested_at.desc()))).scalars().all()
    earned = sum(r.stars for r in rewards)
    pending = sum(w.stars for w in withdrawals if w.status == "pending")
    delivered = sum(w.stars for w in withdrawals if w.status == "delivered")
    available = max(0, earned - pending - delivered)
    ref = await referral_stats(ctx.session, ctx.scope, ctx.user, ctx.bot.username, ctx.bot.id)
    history = []
    for r in rewards[:100]:
        u = await ctx.session.get(User, r.referred_user_id)
        history.append({"stars": r.stars, "status": r.status, "referred_name": u.first_name if u else "Foydalanuvchi",
                        "referred_username": u.username if u else None, "created_at": iso(r.created_at)})
    return {
        "earned": earned, "pending_withdrawals": pending, "delivered": delivered, "available": available,
        "rewards": history,
        "withdrawals": [{"id": w.id, "stars": w.stars, "status": w.status, "delivery_method": w.delivery_method,
                         "note": w.note, "requested_at": iso(w.requested_at), "delivered_at": iso(w.delivered_at)} for w in withdrawals],
        "referral": {k: ref[k] for k in ("invited_count", "percent", "enabled", "link", "code", "rating",
                                         "rating_total", "top_earned", "total_earned") if k in ref},
        "top": ref["top"], "invited": ref["invited"][:50],
    }


@router.get("/config")
async def config(ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    conf = _stars_conf(ctx)
    data = base_config(ctx, "Referal Stars Bot", "⭐", "#06b6d4")
    data["stars_settings"] = {"reward_per_referral": conf["reward_per_referral"], "min_withdraw": conf["min_withdraw"],
                              "auto_gift": bool(conf["gift_id"])}
    data["summary"] = await _summary(ctx)
    return data


@router.post("/withdraw")
async def request_withdraw(ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    bot = need_bot(ctx)
    lock = _locks.setdefault(ctx.user.id, asyncio.Lock())
    async with lock:
        conf = _stars_conf(ctx)
        amount = conf["min_withdraw"]
        summary = await _summary(ctx)
        if summary["available"] < amount:
            err(400, f"Minimal yechish miqdori {amount} ⭐. Sizda {summary['available']} ⭐ mavjud.", "insufficient_stars")
        if any(w["status"] == "pending" for w in summary["withdrawals"]):
            err(400, "Sizda kutilayotgan so'rov bor. U bajarilgach yangi so'rov yuborishingiz mumkin.", "withdraw_pending")
        gift_id = conf["gift_id"]
        method = "send_gift" if gift_id else "manual"
        w = StarsWithdrawal(bot_id=ctx.bot.id, user_id=ctx.user.id, stars=amount, status="pending",
                            delivery_method=method, gift_id=gift_id or None,
                            note="Telegram Gift yuborilmoqda..." if gift_id else "Bot egasi Telegram orqali yuboradi.")
        ctx.session.add(w)
        await ctx.session.commit()
        await ctx.session.refresh(w)
        token = getattr(bot, "token", "") or ""
        if gift_id and token:
            ok, info = await send_gift(token, ctx.user.telegram_id, gift_id)
            if ok:
                w.status, w.delivery_method, w.note = "delivered", "send_gift", "Telegram Gift avtomatik yuborildi."
                w.delivered_at = utcnow()
            else:
                w.status, w.delivery_method, w.note = "pending", "manual", f"Avtomatik yuborish amalga oshmadi: {info[:150]}. Bot egasi qo'lda yuboradi."
            await ctx.session.commit()
        owner = await ctx.session.get(User, ctx.bot.owner_id)
        if owner is not None:
            try:
                await bot.send_message(owner.telegram_id,
                                       f"⭐ <b>Stars mukofot so'rovi #{w.id}</b>\n👤 {ctx.user.first_name}"
                                       + (f" (@{ctx.user.username})" if ctx.user.username else "")
                                       + f"\n💫 {amount} Stars\nHolat: {w.status}\n\nMini App Admin bo'limida boshqaring.")
            except Exception:  # noqa: BLE001
                pass
    return {"ok": True, "status": w.status, "stars": w.stars, "id": w.id, "note": w.note,
            "message": "✅ Telegram Gift avtomatik yuborildi!" if w.status == "delivered"
            else "⏳ So'rov qabul qilindi. Bot egasi tez orada yuboradi."}


async def send_gift(bot_token: str, user_id: int, gift_id: str) -> tuple[bool, str]:
    """Send a Telegram Gift via Bot API sendGift (the real Bot API cannot transfer Stars directly)."""
    base = get_settings()
    url = f"https://api.telegram.org/bot{bot_token}/sendGift"
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(url, json={"user_id": user_id, "gift_id": gift_id,
                                             "text": "⭐ Referal mukofotingiz uchun rahmat!"})
            data = r.json()
        if data.get("ok"):
            return True, "ok"
        return False, str(data.get("description", "Telegram xatosi"))[:200]
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)[:200]


async def _available_gifts(bot_token: str) -> tuple[bool, object]:
    url = f"https://api.telegram.org/bot{bot_token}/getAvailableGifts"
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.post(url, json={})
            data = r.json()
        if data.get("ok"):
            return True, data.get("result", {})
        return False, data.get("description", "Telegram xatosi")
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


# ----------------------------- admin -----------------------------
@router.get("/admin/withdrawals")
async def admin_withdrawals(ctx: Ctx = Depends(dep), status: str = ""):
    await require_manager(ctx)
    q = select(StarsWithdrawal, User).join(User, User.id == StarsWithdrawal.user_id).where(
        StarsWithdrawal.bot_id == ctx.bot.id).order_by(StarsWithdrawal.requested_at.desc()).limit(200)
    if status in ("pending", "delivered", "rejected"):
        q = q.where(StarsWithdrawal.status == status)
    rows = (await ctx.session.execute(q)).all()
    stats = (await ctx.session.execute(select(StarsReward).where(StarsReward.bot_id == ctx.bot.id))).scalars().all()
    return {
        "settings": _stars_conf(ctx),
        "summary": {"rewards_total": sum(r.stars for r in stats), "rewards_count": len(stats),
                    "pending_count": len([1 for w, _ in rows if w.status == "pending"])},
        "withdrawals": [
            {"id": w.id, "stars": w.stars, "status": w.status, "delivery_method": w.delivery_method,
             "gift_id": w.gift_id, "note": w.note, "requested_at": iso(w.requested_at),
             "delivered_at": iso(w.delivered_at), "user_id": u.id, "user_name": u.first_name,
             "username": u.username, "telegram_id": u.telegram_id}
            for w, u in rows
        ],
    }


@router.put("/admin/settings")
async def admin_update_settings(body: SettingsIn, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    conf = _stars_conf(ctx)
    if body.reward_per_referral is not None:
        conf["reward_per_referral"] = body.reward_per_referral
    if body.min_withdraw is not None:
        conf["min_withdraw"] = body.min_withdraw
    if body.gift_id is not None:
        conf["gift_id"] = body.gift_id.strip()
    ctx.bot.settings = {**(ctx.bot.settings or {}), "stars": conf}
    await ctx.session.commit()
    return {"ok": True, "settings": conf}


@router.post("/admin/validate-gift")
async def admin_validate_gift(body: dict, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    gift_id = str(body.get("gift_id", "")).strip()
    if not gift_id:
        err(400, "Gift ID kiriting", "bad_gift")
    bot = need_bot(ctx)
    ok, result = await _available_gifts(bot.token)
    if not ok:
        err(400, f"Telegram Gift ro'yxatini olib bo'lmadi: {str(result)[:180]}", "gift_check_failed")
    gifts = result.get("gifts", []) if isinstance(result, dict) else []
    ids = [str(g.get("id")) for g in gifts if isinstance(g, dict)]
    if gift_id not in ids:
        err(400, "Bu gift_id Telegram'ning mavjud giftlari ro'yxatida yo'q. Bot API getAvailableGifts ro'yxatidan ID oling.", "gift_not_found")
    return {"ok": True, "message": "Gift ID Telegram tomonidan tasdiqlandi."}


@router.post("/admin/withdrawals/{withdrawal_id}/deliver")
async def admin_deliver(withdrawal_id: int, body: NoteIn, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    w = await ctx.session.get(StarsWithdrawal, withdrawal_id)
    if w is None or w.bot_id != ctx.bot.id:
        err(404, "So'rov topilmadi", "withdrawal_not_found")
    if w.status != "pending":
        err(400, "Bu so'rov allaqachon yakunlangan", "withdrawal_closed")
    w.status, w.delivery_method, w.delivered_at = "delivered", "manual", utcnow()
    w.note = (body.note.strip() or "Bot egasi tomonidan qo'lda yuborildi.")[:500]
    await ctx.session.commit()
    user = await ctx.session.get(User, w.user_id)
    if user is not None and ctx.api_bot is not None:
        try:
            await ctx.api_bot.send_message(user.telegram_id,
                                           f"✅ <b>Stars mukofotingiz yuborildi!</b>\n💫 {w.stars} Stars\n{body.note or ''}")
        except Exception:  # noqa: BLE001
            pass
    return {"ok": True, "withdrawal": {"id": w.id, "status": w.status, "note": w.note}}


@router.post("/admin/withdrawals/{withdrawal_id}/reject")
async def admin_reject(withdrawal_id: int, body: NoteIn, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    w = await ctx.session.get(StarsWithdrawal, withdrawal_id)
    if w is None or w.bot_id != ctx.bot.id:
        err(404, "So'rov topilmadi", "withdrawal_not_found")
    if w.status != "pending":
        err(400, "Bu so'rov allaqachon yakunlangan", "withdrawal_closed")
    w.status, w.note = "rejected", (body.note.strip() or "Rad etildi.")[:500]
    await ctx.session.commit()
    user = await ctx.session.get(User, w.user_id)
    if user is not None and ctx.api_bot is not None:
        try:
            await ctx.api_bot.send_message(user.telegram_id,
                                           f"⚠️ Stars mukofot so'rovingiz rad etildi.\nSabab: {w.note}")
        except Exception:  # noqa: BLE001
            pass
    return {"ok": True, "withdrawal": {"id": w.id, "status": w.status, "note": w.note}}
