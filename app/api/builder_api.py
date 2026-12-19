from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.api.child_common import attach_common
from app.api.deps import Ctx, child_ctx_dep, customer_guard, err, require_manager
from app.services import bot_factory
from app.services.common import base_config

router = APIRouter(prefix="/api/apps/builder", tags=["builder"])
dep = child_ctx_dep("builder")
attach_common(router, "builder", "Oddiy Bot Konstruktor", "🛠", "#f97316")


class AutoReplyIn(BaseModel):
    keyword: str = Field(min_length=1, max_length=100)
    reply: str = Field(min_length=1, max_length=1000)


class BuilderIn(BaseModel):
    start_message: str = Field(min_length=1, max_length=2000)
    description: str = Field(default="", max_length=2000)
    image_url: str | None = Field(default=None, max_length=1000)
    buttons: list[dict] = Field(default_factory=list)
    auto_replies: list[AutoReplyIn] = Field(default_factory=list)
    fallback_text: str = Field(default="", max_length=1000)


def _conf(ctx: Ctx) -> dict:
    c = (ctx.bot.settings or {}).get("builder", {})
    return {
        "start_message": c.get("start_message") or ctx.bot.start_message or f"👋 {ctx.bot.name} ga xush kelibsiz!",
        "description": c.get("description", ctx.bot.description or ""),
        "image_url": c.get("image_url"),
        "buttons": c.get("buttons", ctx.bot.buttons or []),
        "auto_replies": c.get("auto_replies", []),
        "fallback_text": c.get("fallback_text", "Kerakli bo'limni pastdagi 🚀 Mini App tugmasidan oching."),
    }


def _public_conf(ctx: Ctx) -> dict:
    conf = _conf(ctx)
    conf["bot_name"] = ctx.bot.name
    conf["bot_username"] = ctx.bot.username
    conf["app_url"] = f"/app/builder?bot={ctx.bot.id}"
    return conf


@router.get("/config")
async def config(ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    data = base_config(ctx, "Oddiy Bot Konstruktor", "🛠", "#f97316")
    data["builder"] = _public_conf(ctx)
    return data


@router.get("/admin/config")
async def admin_get_config(ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    return {"builder": _public_conf(ctx)}


@router.put("/admin/config")
async def admin_put_config(body: BuilderIn, ctx: Ctx = Depends(dep)):
    await require_manager(ctx)
    image_url = (body.image_url or "").strip() or None
    if image_url and not (image_url.startswith("http://") or image_url.startswith("https://")):
        err(400, "Rasm havolasi http(s) bilan boshlanishi kerak", "bad_image_url")
    try:
        buttons = bot_factory.normalize_buttons(body.buttons)
    except bot_factory.BotCreationError as exc:
        err(400, str(exc), "bad_buttons")
    replies = []
    if len(body.auto_replies) > 50:
        err(400, "Ko'pi bilan 50 ta avtojavob qo'shing", "bad_auto_replies")
    for item in body.auto_replies:
        kw, rp = item.keyword.strip(), item.reply.strip()
        if not kw or not rp:
            err(400, "Avtojavob kaliti va matni bo'sh bo'lmasin", "bad_auto_replies")
        replies.append({"keyword": kw, "reply": rp})
    fallback = body.fallback_text.strip() or "Kerakli bo'limni pastdagi 🚀 Mini App tugmasidan oching."
    conf = {
        "start_message": body.start_message.strip(), "description": body.description.strip(),
        "image_url": image_url, "buttons": buttons, "auto_replies": replies, "fallback_text": fallback,
    }
    ctx.bot.start_message = conf["start_message"]
    ctx.bot.description = conf["description"]
    ctx.bot.buttons = buttons
    ctx.bot.settings = {**(ctx.bot.settings or {}), "builder": conf}
    await ctx.session.commit()
    return {"ok": True, "builder": _public_conf(ctx),
            "message": "Sozlamalar saqlandi. Bot darhol yangi start xabari, tugmalar va avtojavoblardan foydalanadi."}
