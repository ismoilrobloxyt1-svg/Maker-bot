import secrets
from datetime import timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.admin_api import parse_dt
from app.api.child_common import attach_common
from app.api.deps import Ctx, child_ctx_dep, customer_guard, err, require_manager
from app.models import Contest, ContestInvite, ContestParticipant, ContestWinner, User, utcnow
from app.services.common import (
    as_utc, base_config, bot_scope, iso, notify_scope_channels, public_user,
)

router = APIRouter(prefix="/api/apps/contest", tags=["contest"])
dep = child_ctx_dep("contest")
attach_common(router, "contest", "Konkurs Bot", "🏆", "#eab308")


class ContestIn(BaseModel):
    title: str = Field(min_length=2, max_length=160)
    description: str = Field(default="", max_length=3000)
    prize: str = Field(default="", max_length=200)
    emoji: str = Field(default="🏆", max_length=8)
    ends_at: str | None = None
    winners_count: int = Field(default=1, ge=1, le=20)


def _is_ended(c: Contest) -> bool:
    if c.status != "active":
        return True
    end = as_utc(c.ends_at)
    return bool(end and end <= utcnow())


async def _contest_public(ctx: Ctx, c: Contest, detailed: bool = False) -> dict:
    parts = (await ctx.session.execute(select(ContestParticipant).where(
        ContestParticipant.contest_id == c.id).order_by(ContestParticipant.entries.desc(), ContestParticipant.joined_at))).scalars().all()
    mine = next((p for p in parts if p.user_id == ctx.user.id), None)
    winners_rows = (await ctx.session.execute(select(ContestWinner, User).join(User, User.id == ContestWinner.user_id)
                                              .where(ContestWinner.contest_id == c.id).order_by(ContestWinner.place))).all()
    data = {
        "id": c.id, "title": c.title, "description": c.description, "prize": c.prize, "emoji": c.emoji,
        "ends_at": iso(c.ends_at), "status": "finished" if c.status == "active" and _is_ended(c) and c.finished_at else c.status,
        "raw_status": c.status, "is_ended": _is_ended(c), "winners_count": c.winners_count,
        "participants_count": len(parts), "my_entries": mine.entries if mine else 0,
        "joined": mine is not None, "created_at": iso(c.created_at), "finished_at": iso(c.finished_at),
        "referral_link": None if _is_ended(c) else f"https://t.me/{ctx.bot.username}?start=c{c.id}r{ctx.user.referral_code}",
        "winners": [{"place": w.place, "name": u.first_name, "username": u.username, "is_me": u.id == ctx.user.id}
                    for w, u in winners_rows],
    }
    if detailed:
        data["participants"] = []
        for p in parts[:50]:
            u = await ctx.session.get(User, p.user_id)
            if u:
                data["participants"].append({"name": u.first_name, "username": u.username, "entries": p.entries,
                                             "is_me": u.id == ctx.user.id})
    return data


async def _get_contest(ctx: Ctx, contest_id: int) -> Contest:
    c = await ctx.session.get(Contest, contest_id)
    if c is None or c.bot_id != ctx.bot.id:
        err(404, "Konkurs topilmadi", "contest_not_found")
    return c


@router.get("/config")
async def config(ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    rows = (await ctx.session.execute(select(Contest).where(Contest.bot_id == ctx.bot.id)
                                      .order_by(Contest.created_at.desc()))).scalars().all()
    data = base_config(ctx, "Konkurs Bot", "🏆", "#eab308")
    data["contests"] = [await _contest_public(ctx, c) for c in rows]
    return data


@router.get("/contests/{contest_id}")
async def contest_detail(contest_id: int, ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    c = await _get_contest(ctx, contest_id)
    return {"contest": await _contest_public(ctx, c, detailed=True)}


@router.post("/contests/{contest_id}/join")
async def join_contest(contest_id: int, ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    c = (await ctx.session.execute(select(Contest).where(Contest.id == contest_id).with_for_update())).scalar_one_or_none()
    if c is None or c.bot_id != ctx.bot.id:
        err(404, "Konkurs topilmadi", "contest_not_found")
    if c.status != "active":
        err(400, "Konkurs yakunlangan yoki bekor qilingan", "contest_closed")
    end = as_utc(c.ends_at)
    if end and end <= utcnow():
        err(400, "Konkurs muddati tugagan", "contest_ended")
    part = (await ctx.session.execute(select(ContestParticipant).where(
        ContestParticipant.contest_id == c.id, ContestParticipant.user_id == ctx.user.id))).scalar_one_or_none()
    already = part is not None
    if part is None:
        part = ContestParticipant(contest_id=c.id, user_id=ctx.user.id, entries=1)
        ctx.session.add(part)
        await ctx.session.commit()
        await ctx.session.refresh(part)
    link = f"https://t.me/{ctx.bot.username}?start=c{c.id}r{ctx.user.referral_code}"
    return {"ok": True, "already_joined": already, "joined": True, "entries": part.entries,
            "my_entries": part.entries, "referral_link": link,
            "message": "Siz allaqachon qatnashyapsiz. Har bir yangi do'st uchun +1 imkoniyat olasiz." if already
            else "Konkursga muvaffaqiyatli qo'shildingiz! Do'stlarni taklif qilib imkoniyatingizni oshiring."}


@router.get("/contests/{contest_id}/participants")
async def public_participants(contest_id: int, ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    c = await _get_contest(ctx, contest_id)
    data = await _contest_public(ctx, c, detailed=True)
    return {"participants": data["participants"], "winners": data["winners"]}


# ----------------------------- admin -----------------------------
@router.get("/admin/contests")
async def admin_contests(ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    rows = (await ctx.session.execute(select(Contest).where(Contest.bot_id == ctx.bot.id)
                                      .order_by(Contest.created_at.desc()))).scalars().all()
    return {"contests": [await _contest_public(ctx, c) for c in rows]}


@router.post("/admin/contests")
async def admin_create_contest(body: ContestIn, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    try:
        ends_at = parse_dt(body.ends_at)
    except ValueError as exc:
        err(400, str(exc) + " (YYYY-MM-DDTHH:MM formatida)", "bad_date")
    if ends_at is not None and ends_at <= utcnow():
        err(400, "Tugash sanasi kelajakda bo'lsin", "bad_date")
    c = Contest(bot_id=ctx.bot.id, title=body.title, description=body.description, prize=body.prize,
                emoji=body.emoji, ends_at=ends_at, winners_count=body.winners_count, status="active")
    ctx.session.add(c)
    await ctx.session.commit()
    return {"ok": True, "contest": await _contest_public(ctx, c)}


@router.put("/admin/contests/{contest_id}")
async def admin_update_contest(contest_id: int, body: ContestIn, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    c = await _get_contest(ctx, contest_id)
    if c.status != "active":
        err(400, "Yakunlangan yoki bekor qilingan konkursni tahrirlab bo'lmaydi", "contest_closed")
    try:
        ends_at = parse_dt(body.ends_at)
    except ValueError as exc:
        err(400, str(exc) + " (YYYY-MM-DDTHH:MM formatida)", "bad_date")
    if ends_at is not None and ends_at <= utcnow():
        err(400, "Tugash sanasi kelajakda bo'lsin", "bad_date")
    c.title, c.description, c.prize, c.emoji = body.title, body.description, body.prize, body.emoji
    c.ends_at, c.winners_count = ends_at, body.winners_count
    await ctx.session.commit()
    return {"ok": True, "contest": await _contest_public(ctx, c)}


@router.delete("/admin/contests/{contest_id}")
async def admin_delete_contest(contest_id: int, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    c = await _get_contest(ctx, contest_id)
    parts = len((await ctx.session.execute(select(ContestParticipant.id).where(ContestParticipant.contest_id == c.id))).all())
    if parts:
        c.status = "canceled"
        await ctx.session.commit()
        return {"ok": True, "canceled": True, "message": "Qatnashchilar borligi uchun konkurs o'chirilmay bekor qilindi."}
    await ctx.session.delete(c)
    await ctx.session.commit()
    return {"ok": True, "canceled": False}


@router.get("/admin/contests/{contest_id}/participants")
async def admin_participants(contest_id: int, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    c = await _get_contest(ctx, contest_id)
    rows = (await ctx.session.execute(select(ContestParticipant, User).join(User, User.id == ContestParticipant.user_id)
                                      .where(ContestParticipant.contest_id == c.id)
                                      .order_by(ContestParticipant.entries.desc()))).all()
    return {"participants": [
        {"user_id": p.user_id, "telegram_id": u.telegram_id, "name": u.first_name, "username": u.username,
         "entries": p.entries, "joined_at": iso(p.joined_at)} for p, u in rows
    ], "participants_count": len(rows)}


@router.post("/admin/contests/{contest_id}/finish")
async def admin_finish_contest(contest_id: int, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    c = (await ctx.session.execute(select(Contest).where(Contest.id == contest_id).with_for_update())).scalar_one_or_none()
    if c is None or c.bot_id != ctx.bot.id:
        err(404, "Konkurs topilmadi", "contest_not_found")
    if c.status != "active":
        err(400, "Konkurs allaqachon yakunlangan yoki bekor qilingan", "contest_closed")
    parts = (await ctx.session.execute(select(ContestParticipant).where(ContestParticipant.contest_id == c.id))).scalars().all()
    if not parts:
        err(400, "Konkursda qatnashchilar yo'q", "no_participants")
    rng = secrets.SystemRandom()
    tickets: list[int] = []
    for p in parts:
        tickets.extend([p.user_id] * max(1, min(int(p.entries or 1), 500)))
    winners: list[int] = []
    want = min(c.winners_count, len(parts))
    # Weighted draw without replacement among users.
    while len(winners) < want and tickets:
        pick = rng.choice(tickets)
        if pick not in winners:
            winners.append(pick)
        tickets = [t for t in tickets if t != pick]
    c.status, c.finished_at = "finished", utcnow()
    for place, uid in enumerate(winners, 1):
        ctx.session.add(ContestWinner(contest_id=c.id, user_id=uid, place=place))
    await ctx.session.commit()
    lines = [f"🏆 <b>Konkurs yakunlandi: {c.title}</b>", f"🎁 Sovrin: {c.prize or '—'}", ""]
    for place, uid in enumerate(winners, 1):
        u = await ctx.session.get(User, uid)
        lines.append(f"{place}. {u.first_name if u else 'Foydalanuvchi'}" + (f" (@{u.username})" if u and u.username else ""))
    await notify_scope_channels(ctx.session, bot_scope(ctx.bot.id), "orders", "\n".join(lines), bot=ctx.api_bot)
    for uid in winners:
        u = await ctx.session.get(User, uid)
        if u and ctx.api_bot is not None:
            try:
                await ctx.api_bot.send_message(u.telegram_id, f"🎉 <b>Tabriklaymiz!</b>\nSiz «{c.title}» konkursida g'olib bo'ldingiz!\n🎁 Sovrin: {c.prize or '—'}")
            except Exception:  # noqa: BLE001
                pass
    return {"ok": True, "winners": [{"place": i + 1, "user_id": uid} for i, uid in enumerate(winners)],
            "contest": await _contest_public(ctx, c)}
