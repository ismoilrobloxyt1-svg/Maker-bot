import asyncio, logging
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, HTTPException, Header
from fastapi.responses import FileResponse, JSONResponse, Response
from app import config as C, db, runtime, scheduler, security, services as S
from app.api import user as user_api, admin as admin_api

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

@asynccontextmanager
async def lifespan(app):
    security.install_log_mask()
    if not C.ENC_KEY:
        raise RuntimeError("ENCRYPTION_KEY o'rnatilmagan")
    await db.init()
    await runtime.startup()
    task = asyncio.create_task(scheduler.loop())
    yield
    task.cancel()
    await runtime.shutdown()

app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(user_api.router, prefix="/api")
app.include_router(admin_api.router, prefix="/api/admin")

@app.get("/health")
async def health():
    return {"ok": True}

@app.post("/wh/main")
async def wh_main(req: Request, x_telegram_bot_api_secret_token: str = Header("")):
    if x_telegram_bot_api_secret_token != security.hook_secret("main"):
        raise HTTPException(403)
    runtime.feed_main(await req.json())
    return {"ok": True}

@app.post("/wh/{bot_id}")
async def wh_tenant(bot_id: int, req: Request, x_telegram_bot_api_secret_token: str = Header("")):
    ok = await runtime.feed_tenant(bot_id, await req.json(), x_telegram_bot_api_secret_token)
    if not ok:
        raise HTTPException(403)
    return {"ok": True}

NOCACHE = {"Cache-Control": "no-store"}

@app.get("/")
@app.get("/app")
async def user_app():
    return FileResponse("static/index.html", headers=NOCACHE)

@app.get("/admin")
async def admin_page(t: str = ""):
    """Admin Mini App sahifasi faqat botdan berilgan imzolangan havola orqali ochiladi; aks holda 404."""
    uid = security.verify_token(t)
    if not uid:
        raise HTTPException(404)
    from app.db import SessionLocal
    async with SessionLocal() as s:
        if not await S.is_admin(s, uid):
            raise HTTPException(404)
    return FileResponse("private/admin.html", headers=NOCACHE)
