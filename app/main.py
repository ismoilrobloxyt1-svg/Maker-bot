import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.bot import runtime
from app.config import get_settings
from app.constants import APP_SLUGS, BOT_TYPES, TYPE_TO_SLUG
from app.database import SessionLocal, engine
from app.services.common import all_settings, ensure_bot_types

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if settings.dev_mode:
        log.warning("DEV_MODE is ON: Telegram initData checks are bypassed with X-Dev-User-Id. NEVER use in production.")
    if not settings.dev_mode and not settings.token_encryption_key:
        raise RuntimeError("TOKEN_ENCRYPTION_KEY is required. Set it in Railway Variables.")
    async with SessionLocal() as session:
        await ensure_bot_types(session)
        await session.commit()
    if not settings.disable_bots:
        started = await runtime.start_maker()
        if started:
            await runtime.load_instances()
        else:
            log.warning("Maker bot did not start. Set a valid BOT_TOKEN and check WEBAPP_URL.")
        runtime.start_scheduler()
    yield
    await runtime.stop_scheduler()
    await runtime.stop_all()
    await runtime.stop_maker()
    await engine.dispose()


app = FastAPI(title="Telegram Maker Bot Platform", version="1.0.0", lifespan=lifespan,
              docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json")


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    detail = exc.detail
    if isinstance(detail, dict):
        content = detail
    else:
        content = {"message": str(detail), "code": "error"}
    return JSONResponse(status_code=exc.status_code, content=content, headers=getattr(exc, "headers", None))


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    first = exc.errors()[0] if exc.errors() else {}
    loc = ".".join(str(x) for x in first.get("loc", []) if x not in ("body", "query", "path"))
    msg = first.get("msg", "Noto'g'ri qiymat")
    return JSONResponse(status_code=422, content={
        "message": f"Kiritilgan ma'lumot noto'g'ri: {loc + ' — ' if loc else ''}{msg}",
        "code": "validation_error",
    })


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    log.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={
        "message": "Serverda kutilmagan xatolik yuz berdi. Keyinroq qayta urinib ko'ring.",
        "code": "internal_error",
    })


# ----------------------------- API routers -----------------------------
from app.api import admin_api, ai_api, builder_api, cinema_api, contest_api, donate_api, game_api  # noqa: E402
from app.api import maker_api, payment_api, referral_stars_api, smm_api, sticker_api  # noqa: E402

for _router in (
    maker_api.router, admin_api.router, game_api.router, donate_api.router,
    payment_api.router, contest_api.router, cinema_api.router, referral_stars_api.router,
    sticker_api.router, ai_api.router, smm_api.router, builder_api.router,
):
    app.include_router(_router)


@app.get("/healthz")
async def healthz():
    db_ok = True
    try:
        async with SessionLocal() as session:
            await session.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001
        db_ok = False
    return {"ok": db_ok, "service": "telegram-maker-bot", "db": db_ok,
            "maker_bot": runtime.get_maker_bot() is not None, "live_bots": len(runtime.instances)}


@app.get("/api/public/config")
async def public_config():
    settings = get_settings()
    async with SessionLocal() as session:
        values = await all_settings(session)
        types = []
        from app.models import BotType
        from sqlalchemy import select
        rows = (await session.execute(select(BotType).order_by(BotType.sort_order))).scalars().all()
        for t in rows:
            types.append({"key": t.key, "name": t.name, "emoji": t.emoji, "tagline": t.tagline,
                          "price": t.price, "slug": TYPE_TO_SLUG.get(t.key), "active": t.active})
    return {
        "title": "Telegram Maker Bot", "dev_mode": settings.dev_mode,
        "maker_username": values.get("maker_username"),
        "maintenance_mode": bool(values.get("maintenance_mode")),
        "maintenance_text": values.get("maintenance_text"),
        "trial_days": values.get("trial_days"), "bot_types": types,
        "apps": [{"slug": slug, "url": settings.app_url(slug)} for slug in APP_SLUGS],
    }


# ----------------------------- Mini Apps -----------------------------
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def root():
    return RedirectResponse(url="/app/maker")


@app.get("/app/{slug}")
async def mini_app(slug: str):
    if slug not in APP_SLUGS:
        return JSONResponse(status_code=404, content={"message": "Mini App topilmadi"})
    index = STATIC_DIR / slug / "index.html"
    if not index.exists():
        return JSONResponse(status_code=404, content={"message": "Mini App fayli topilmadi"})
    return FileResponse(str(index), media_type="text/html", headers={"Cache-Control": "no-cache"})


@app.get("/favicon.ico")
async def favicon():
    return JSONResponse(status_code=204, content=None)
