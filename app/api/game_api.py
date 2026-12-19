import random
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.child_common import attach_common
from app.api.deps import (
    Ctx, child_ctx_dep, customer_guard, err, require_manager, require_subscribed,
)
from app.models import Game, GameProfile, GameSession, User, utcnow
from app.services.common import as_utc, base_config, bot_scope, iso, public_user

router = APIRouter(prefix="/api/apps/game", tags=["game"])
dep = child_ctx_dep("game")
attach_common(router, "game", "Game Bot", "🎮", "#22c55e")
TZ = timezone(timedelta(hours=5))


class AnswerIn(BaseModel):
    option_index: int


class GameIn(BaseModel):
    title: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=1000)
    emoji: str = Field(default="🎮", max_length=8)
    time_per_question: int = Field(default=20, ge=5, le=120)
    points_per_correct: int = Field(default=10, ge=1, le=100)
    active: bool = True
    questions: list[dict[str, Any]]


class GameSettingsIn(BaseModel):
    daily_bonus: int | None = Field(default=None, ge=0, le=10000)
    questions_per_game: int | None = Field(default=None, ge=1, le=20)


def _game_conf(ctx: Ctx) -> dict:
    conf = (ctx.bot.settings or {}).get("game", {})
    return {"daily_bonus": int(conf.get("daily_bonus", 50)), "questions_per_game": int(conf.get("questions_per_game", 5))}


async def _profile(ctx: Ctx) -> GameProfile:
    prof = (await ctx.session.execute(select(GameProfile).where(
        GameProfile.bot_id == ctx.bot.id, GameProfile.user_id == ctx.user.id))).scalar_one_or_none()
    if prof is None:
        prof = GameProfile(bot_id=ctx.bot.id, user_id=ctx.user.id)
        ctx.session.add(prof)
        await ctx.session.flush()
    return prof


def _validate_questions(questions: list[dict]) -> list[dict]:
    if not questions or len(questions) > 30:
        err(400, "1–30 ta savol kiriting", "bad_questions")
    cleaned = []
    for i, item in enumerate(questions, 1):
        if not isinstance(item, dict):
            err(400, f"{i}-savol formati noto'g'ri", "bad_questions")
        q = str(item.get("q", "")).strip()
        options = item.get("options")
        answer = item.get("answer")
        if not q or len(q) > 300:
            err(400, f"{i}-savol matni 1-300 belgi bo'lsin", "bad_questions")
        if not isinstance(options, list) or not (2 <= len(options) <= 4):
            err(400, f"{i}-savolda 2-4 ta variant bo'lsin", "bad_questions")
        opts = [str(o).strip() for o in options]
        if any(not o or len(o) > 120 for o in opts):
            err(400, f"{i}-savol variantlari bo'sh yoki juda uzun", "bad_questions")
        try:
            ans = int(answer)
        except (TypeError, ValueError):
            err(400, f"{i}-savolda to'g'ri javob indeksi ko'rsatilmagan", "bad_questions")
        if ans < 0 or ans >= len(opts):
            err(400, f"{i}-savol javob indeksi noto'g'ri", "bad_questions")
        cleaned.append({"q": q, "options": opts, "answer": ans})
    return cleaned


def _game_public(g: Game, with_questions: bool = False) -> dict:
    data = {"id": g.id, "title": g.title, "description": g.description, "emoji": g.emoji,
            "time_per_question": g.time_per_question, "points_per_correct": g.points_per_correct,
            "active": g.active, "questions_count": len(g.questions or [])}
    if with_questions:
        data["questions"] = g.questions or []
    return data


@router.get("/config")
async def config(ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    prof = await _profile(ctx)
    await ctx.session.commit()
    games = (await ctx.session.execute(select(Game).where(Game.bot_id == ctx.bot.id, Game.active.is_(True)).order_by(Game.id))).scalars().all()
    conf = _game_conf(ctx)
    data = base_config(ctx, "Game Bot", "🎮", "#22c55e")
    data.update({
        "games": [_game_public(g) for g in games],
        "profile": {"points": prof.points, "games_played": prof.games_played, "correct_answers": prof.correct_answers,
                    "total_answers": prof.total_answers, "last_bonus_date": prof.last_bonus_date,
                    "bonus_available": prof.last_bonus_date != datetime.now(TZ).strftime("%Y-%m-%d")},
        "daily_bonus": conf["daily_bonus"], "questions_per_game": conf["questions_per_game"],
    })
    return data


@router.get("/leaderboard")
async def leaderboard(ctx: Ctx = Depends(dep)):
    await require_subscribed(ctx)
    rows = (await ctx.session.execute(
        select(GameProfile, User).join(User, User.id == GameProfile.user_id)
        .where(GameProfile.bot_id == ctx.bot.id, GameProfile.points > 0)
        .order_by(GameProfile.points.desc(), GameProfile.id.asc()).limit(50)
    )).all()
    return {"leaderboard": [
        {"rank": i + 1, "name": u.first_name, "username": u.username, "points": p.points,
         "games_played": p.games_played, "is_me": u.id == ctx.user.id}
        for i, (p, u) in enumerate(rows)
    ]}


@router.post("/bonus")
async def claim_bonus(ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    prof = await _profile(ctx)
    today = datetime.now(TZ).strftime("%Y-%m-%d")
    if prof.last_bonus_date == today:
        err(400, "Kunlik bonus allaqachon olingan. Ertaga qayta urinib ko'ring.", "bonus_claimed")
    conf = _game_conf(ctx)
    bonus = conf["daily_bonus"]
    prof.last_bonus_date = today
    prof.points += bonus
    await ctx.session.commit()
    return {"ok": True, "bonus": bonus, "points": prof.points}


@router.post("/games/{game_id}/session")
async def start_session(game_id: int, ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    game = await ctx.session.get(Game, game_id)
    if game is None or game.bot_id != ctx.bot.id or not game.active:
        err(404, "O'yin topilmadi yoki faol emas", "game_not_found")
    questions = game.questions or []
    if not questions:
        err(400, "O'yinda savollar yo'q", "no_questions")
    conf = _game_conf(ctx)
    count = min(len(questions), conf["questions_per_game"])
    order = secrets.SystemRandom().sample(range(len(questions)), count)
    sess = GameSession(bot_id=ctx.bot.id, user_id=ctx.user.id, game_id=game.id, order=order)
    ctx.session.add(sess)
    await ctx.session.commit()
    await ctx.session.refresh(sess)
    return {"session_id": sess.id, "game": _game_public(game), "total": len(order), "index": 0}


async def _own_session(ctx: Ctx, sid: int) -> GameSession:
    sess = await ctx.session.get(GameSession, sid)
    if sess is None or sess.bot_id != ctx.bot.id or sess.user_id != ctx.user.id:
        err(404, "O'yin sessiyasi topilmadi", "session_not_found")
    return sess


def _current_payload(sess: GameSession, game: Game, questions: list[dict]) -> dict:
    if sess.current_index >= len(sess.order):
        return {"finished": True, "index": len(sess.order), "total": len(sess.order), "score": sess.score}
    q = questions[sess.order[sess.current_index]]
    return {"finished": False, "index": sess.current_index, "total": len(sess.order),
            "question": {"text": q["q"], "options": q["options"]},
            "time_per_question": game.time_per_question, "points_per_correct": game.points_per_correct,
            "score": sess.score}


@router.get("/sessions/{session_id}")
async def get_session(session_id: int, ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    sess = await _own_session(ctx, session_id)
    game = await ctx.session.get(Game, sess.game_id)
    if game is None:
        err(404, "O'yin topilmadi", "game_not_found")
    data = _current_payload(sess, game, game.questions or [])
    data["status"] = sess.status
    data["correct_count"] = sess.correct_count
    return data


@router.post("/sessions/{session_id}/answer")
async def answer(session_id: int, body: AnswerIn, ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    sess = (await ctx.session.execute(select(GameSession).where(GameSession.id == session_id).with_for_update())).scalar_one_or_none()
    if sess is None or sess.bot_id != ctx.bot.id or sess.user_id != ctx.user.id:
        err(404, "O'yin sessiyasi topilmadi", "session_not_found")
    game = await ctx.session.get(Game, sess.game_id)
    if game is None:
        err(404, "O'yin topilmadi", "game_not_found")
    if sess.status != "active":
        err(400, "Bu sessiya yakunlangan", "session_finished")
    questions = game.questions or []
    if sess.current_index >= len(sess.order):
        err(400, "Savollar tugagan", "session_finished")
    q = questions[sess.order[sess.current_index]]
    correct_index = int(q.get("answer", -1))
    is_correct = 0 <= body.option_index < len(q.get("options", [])) and body.option_index == correct_index
    if is_correct:
        sess.correct_count += 1
        sess.score += game.points_per_correct
    sess.current_index += 1
    finished = sess.current_index >= len(sess.order)
    if finished:
        sess.status = "completed"
        sess.completed_at = utcnow()
        prof = await _profile(ctx)
        prof.points += sess.score
        prof.games_played += 1
        prof.correct_answers += sess.correct_count
        prof.total_answers += len(sess.order)
    await ctx.session.commit()
    result = {"correct": is_correct, "correct_index": correct_index, "score": sess.score,
              "correct_count": sess.correct_count, "finished": finished, "index": sess.current_index,
              "total": len(sess.order), "points_awarded": sess.score if finished else 0}
    if not finished:
        result.update(_current_payload(sess, game, questions))
    else:
        prof = await _profile(ctx)
        result["profile_points"] = prof.points
    return result


# ----------------------------- admin -----------------------------
@router.get("/admin/games")
async def admin_games(ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    rows = (await ctx.session.execute(select(Game).where(Game.bot_id == ctx.bot.id).order_by(Game.id))).scalars().all()
    return {"games": [_game_public(g, with_questions=True) for g in rows], "settings": _game_conf(ctx)}


@router.post("/admin/games")
async def admin_create_game(body: GameIn, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    game = Game(bot_id=ctx.bot.id, title=body.title, description=body.description, emoji=body.emoji,
                time_per_question=body.time_per_question, points_per_correct=body.points_per_correct,
                active=body.active, questions=_validate_questions(body.questions))
    ctx.session.add(game)
    await ctx.session.commit()
    return {"ok": True, "game": _game_public(game, with_questions=True)}


@router.put("/admin/games/{game_id}")
async def admin_update_game(game_id: int, body: GameIn, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    game = await ctx.session.get(Game, game_id)
    if game is None or game.bot_id != ctx.bot.id:
        err(404, "O'yin topilmadi", "game_not_found")
    game.title, game.description, game.emoji = body.title, body.description, body.emoji
    game.time_per_question, game.points_per_correct, game.active = body.time_per_question, body.points_per_correct, body.active
    game.questions = _validate_questions(body.questions)
    await ctx.session.commit()
    return {"ok": True, "game": _game_public(game, with_questions=True)}


@router.delete("/admin/games/{game_id}")
async def admin_delete_game(game_id: int, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    game = await ctx.session.get(Game, game_id)
    if game is None or game.bot_id != ctx.bot.id:
        err(404, "O'yin topilmadi", "game_not_found")
    await ctx.session.delete(game)
    await ctx.session.commit()
    return {"ok": True}


@router.put("/admin/settings")
async def admin_settings(body: GameSettingsIn, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    conf = {**_game_conf(ctx)}
    if body.daily_bonus is not None:
        conf["daily_bonus"] = body.daily_bonus
    if body.questions_per_game is not None:
        conf["questions_per_game"] = body.questions_per_game
    ctx.bot.settings = {**(ctx.bot.settings or {}), "game": conf}
    await ctx.session.commit()
    return {"ok": True, "settings": conf}
