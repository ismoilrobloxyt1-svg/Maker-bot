from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.child_common import attach_common
from app.api.deps import Ctx, child_ctx_dep, customer_guard, err, require_manager
from app.models import Movie, MovieFavorite, User
from app.services.common import base_config, iso

router = APIRouter(prefix="/api/apps/cinema", tags=["cinema"])
dep = child_ctx_dep("cinema")
attach_common(router, "cinema", "Kino Bot", "🎬", "#8b5cf6")


class MovieIn(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    description: str = Field(default="", max_length=5000)
    category: str = Field(default="Boshqa", max_length=80)
    poster_url: str | None = None
    video_url: str | None = None
    telegram_file_id: str | None = None
    year: int | None = Field(default=None, ge=1900, le=2100)
    country: str | None = Field(default=None, max_length=80)
    duration: str | None = Field(default=None, max_length=32)
    rating: str | None = Field(default=None, max_length=16)
    active: bool = True
    rights_confirmed: bool = False


def _url_or_none(value: str | None, label: str, max_len: int = 1000) -> str | None:
    if value is None or not value.strip():
        return None
    value = value.strip()
    if not (value.startswith("http://") or value.startswith("https://")) or len(value) > max_len:
        err(400, f"{label} http(s) havola bo'lishi kerak", "bad_url")
    return value


def _movie_public(m: Movie, fav: bool = False) -> dict:
    return {
        "id": m.id, "title": m.title, "description": m.description, "category": m.category,
        "poster_url": m.poster_url, "video_url": m.video_url, "has_file": bool(m.telegram_file_id),
        "year": m.year, "country": m.country, "duration": m.duration, "rating": m.rating,
        "views": m.views, "active": m.active, "rights_confirmed": m.rights_confirmed,
        "is_favorite": fav, "created_at": iso(m.created_at),
        "deep_link": f"https://t.me/{m._bot_username if hasattr(m, '_bot_username') else ''}",
    }


async def _fav_ids(ctx: Ctx) -> set[int]:
    rows = (await ctx.session.execute(select(MovieFavorite.movie_id).where(MovieFavorite.user_id == ctx.user.id))).scalars().all()
    return set(rows)


def _public(ctx: Ctx, m: Movie, fav_ids: set[int]) -> dict:
    data = _movie_public(m, m.id in fav_ids)
    data["deep_link"] = f"https://t.me/{ctx.bot.username}?start=movie_{m.id}"
    return data


@router.get("/config")
async def config(ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    rows = (await ctx.session.execute(select(Movie).where(
        Movie.bot_id == ctx.bot.id, Movie.active.is_(True), Movie.rights_confirmed.is_(True)
    ).order_by(Movie.created_at.desc()))).scalars().all()
    fav_ids = await _fav_ids(ctx)
    categories = sorted({m.category for m in rows})
    data = base_config(ctx, "Kino Bot", "🎬", "#8b5cf6")
    data["movies"] = [_public(ctx, m, fav_ids) for m in rows]
    data["categories"] = categories
    return data


@router.get("/movies")
async def movies(ctx: Ctx = Depends(dep), q: str = "", category: str = "", favorites: int = 0):
    await customer_guard(ctx)
    query = select(Movie).where(Movie.bot_id == ctx.bot.id, Movie.active.is_(True), Movie.rights_confirmed.is_(True))
    if category:
        query = query.where(Movie.category == category)
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.where(Movie.title.ilike(like) | Movie.description.ilike(like))
    rows = (await ctx.session.execute(query.order_by(Movie.created_at.desc()))).scalars().all()
    fav_ids = await _fav_ids(ctx)
    if favorites:
        rows = [m for m in rows if m.id in fav_ids]
    return {"movies": [_public(ctx, m, fav_ids) for m in rows]}


@router.get("/movies/{movie_id}")
async def movie_detail(movie_id: int, ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    m = await ctx.session.get(Movie, movie_id)
    if m is None or m.bot_id != ctx.bot.id or not m.active or not m.rights_confirmed:
        err(404, "Kino topilmadi", "movie_not_found")
    m.views = (m.views or 0) + 1
    await ctx.session.commit()
    fav_ids = await _fav_ids(ctx)
    data = _public(ctx, m, fav_ids)
    data["file_note"] = "Video Telegram fayli sifatida saqlangan. Uni bot ichida oching." if m.telegram_file_id and not m.video_url else None
    return {"movie": data}


@router.post("/movies/{movie_id}/favorite")
async def toggle_favorite(movie_id: int, ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    m = await ctx.session.get(Movie, movie_id)
    if m is None or m.bot_id != ctx.bot.id or not m.active or not m.rights_confirmed:
        err(404, "Kino topilmadi", "movie_not_found")
    fav = (await ctx.session.execute(select(MovieFavorite).where(
        MovieFavorite.movie_id == movie_id, MovieFavorite.user_id == ctx.user.id))).scalar_one_or_none()
    if fav is None:
        ctx.session.add(MovieFavorite(movie_id=movie_id, user_id=ctx.user.id))
        is_fav = True
    else:
        await ctx.session.delete(fav)
        is_fav = False
    await ctx.session.commit()
    return {"ok": True, "is_favorite": is_fav}


# ----------------------------- admin -----------------------------
@router.get("/admin/movies")
async def admin_movies(ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    rows = (await ctx.session.execute(select(Movie).where(Movie.bot_id == ctx.bot.id)
                                      .order_by(Movie.created_at.desc()))).scalars().all()
    return {"movies": [{**_movie_public(m), "telegram_file_id": m.telegram_file_id, "deep_link": None} for m in rows]}


def _apply_movie(m: Movie, body: MovieIn):
    if not body.rights_confirmed:
        err(400, "Faqat tarqatishga ruxsat berilgan kontentni qo'shish mumkin. Huquqni tasdiqlang.", "rights_required")
    m.title = body.title
    m.description = body.description
    m.category = (body.category or "Boshqa").strip()[:80] or "Boshqa"
    m.poster_url = _url_or_none(body.poster_url, "Poster")
    m.video_url = _url_or_none(body.video_url, "Video havolasi", 2000)
    m.telegram_file_id = (body.telegram_file_id or "").strip()[:1000] or None
    m.year, m.country, m.duration, m.rating = body.year, body.country, body.duration, body.rating
    m.active, m.rights_confirmed = body.active, body.rights_confirmed


@router.post("/admin/movies")
async def admin_add_movie(body: MovieIn, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    m = Movie(bot_id=ctx.bot.id, title=body.title)
    _apply_movie(m, body)
    ctx.session.add(m)
    await ctx.session.commit()
    return {"ok": True, "movie": _movie_public(m)}


@router.put("/admin/movies/{movie_id}")
async def admin_edit_movie(movie_id: int, body: MovieIn, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    m = await ctx.session.get(Movie, movie_id)
    if m is None or m.bot_id != ctx.bot.id:
        err(404, "Kino topilmadi", "movie_not_found")
    _apply_movie(m, body)
    await ctx.session.commit()
    return {"ok": True, "movie": _movie_public(m)}


@router.delete("/admin/movies/{movie_id}")
async def admin_delete_movie(movie_id: int, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    m = await ctx.session.get(Movie, movie_id)
    if m is None or m.bot_id != ctx.bot.id:
        err(404, "Kino topilmadi", "movie_not_found")
    favs = (await ctx.session.execute(select(MovieFavorite).where(MovieFavorite.movie_id == m.id))).scalars().all()
    for f in favs:
        await ctx.session.delete(f)
    await ctx.session.delete(m)
    await ctx.session.commit()
    return {"ok": True}
