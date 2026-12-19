from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.child_common import attach_common
from app.api.deps import Ctx, child_ctx_dep, customer_guard, err, require_manager
from app.models import AIConversation, AIMessage, utcnow
from app.services import ai as ai_service
from app.services.common import base_config, iso

router = APIRouter(prefix="/api/apps/ai", tags=["ai"])
dep = child_ctx_dep("ai")
attach_common(router, "ai", "AI Yordamchi Bot", "🤖", "#6366f1")

MODES = [
    {"key": "chat", "title": "AI bilan suhbat", "emoji": "💬", "hint": "Savol bering yoki suhbatlashing"},
    {"key": "write", "title": "Matn yozish", "emoji": "✍️", "hint": "Mavzu bering — tayyor matn yozib beradi"},
    {"key": "translate", "title": "Tarjima", "emoji": "🌐", "hint": "Matnni tarjima qiling (tilni ham yozing)"},
    {"key": "rewrite", "title": "Matn tahrirlash", "emoji": "✨", "hint": "Matnni savodli va ravon qilib qayta yozadi"},
    {"key": "analyze", "title": "Rasmni tahlil qilish", "emoji": "🖼", "hint": "Rasm havolasini yuboring — tahlil qiladi"},
]
MODE_KEYS = {m["key"] for m in MODES}


class ConversationIn(BaseModel):
    mode: str = "chat"
    title: str | None = Field(default=None, max_length=160)


class MessageIn(BaseModel):
    message: str = Field(default="", max_length=8000)
    image_url: str | None = Field(default=None, max_length=2_000_000)


def _conv_public(c: AIConversation) -> dict:
    return {"id": c.id, "title": c.title, "mode": c.mode, "created_at": iso(c.created_at), "updated_at": iso(c.updated_at)}


def _msg_public(m: AIMessage) -> dict:
    return {"id": m.id, "role": m.role, "content": m.content, "image_url": m.image_url, "created_at": iso(m.created_at)}


async def _own_conv(ctx: Ctx, conv_id: int) -> AIConversation:
    c = await ctx.session.get(AIConversation, conv_id)
    if c is None or c.bot_id != ctx.bot.id or c.user_id != ctx.user.id:
        err(404, "Suhbat topilmadi", "conversation_not_found")
    return c


@router.get("/config")
async def config(ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    convs = (await ctx.session.execute(select(AIConversation).where(
        AIConversation.bot_id == ctx.bot.id, AIConversation.user_id == ctx.user.id
    ).order_by(AIConversation.updated_at.desc()).limit(50))).scalars().all()
    data = base_config(ctx, "AI Yordamchi Bot", "🤖", "#6366f1")
    data.update({"modes": MODES, "configured": ai_service.ai_configured(),
                 "conversations": [_conv_public(c) for c in convs]})
    return data


@router.get("/conversations")
async def list_conversations(ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    convs = (await ctx.session.execute(select(AIConversation).where(
        AIConversation.bot_id == ctx.bot.id, AIConversation.user_id == ctx.user.id
    ).order_by(AIConversation.updated_at.desc()).limit(100))).scalars().all()
    return {"conversations": [_conv_public(c) for c in convs]}


@router.post("/conversations")
async def create_conversation(body: ConversationIn, ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    if body.mode not in MODE_KEYS:
        err(400, "Rejim noto'g'ri", "bad_mode")
    title = (body.title or "").strip() or next(m["title"] for m in MODES if m["key"] == body.mode)
    c = AIConversation(bot_id=ctx.bot.id, user_id=ctx.user.id, title=title[:160], mode=body.mode)
    ctx.session.add(c)
    await ctx.session.commit()
    return {"ok": True, "conversation": _conv_public(c)}


@router.get("/conversations/{conv_id}")
async def get_conversation(conv_id: int, ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    c = await _own_conv(ctx, conv_id)
    msgs = (await ctx.session.execute(select(AIMessage).where(AIMessage.conversation_id == c.id)
                                      .order_by(AIMessage.id))).scalars().all()
    return {"conversation": _conv_public(c), "messages": [_msg_public(m) for m in msgs],
            "configured": ai_service.ai_configured()}


@router.delete("/conversations/{conv_id}")
async def delete_conversation(conv_id: int, ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    c = await _own_conv(ctx, conv_id)
    msgs = (await ctx.session.execute(select(AIMessage).where(AIMessage.conversation_id == c.id))).scalars().all()
    for m in msgs:
        await ctx.session.delete(m)
    await ctx.session.delete(c)
    await ctx.session.commit()
    return {"ok": True}


@router.post("/conversations/{conv_id}/messages")
async def send_message(conv_id: int, body: MessageIn, ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    c = await _own_conv(ctx, conv_id)
    text = body.message.strip()
    image_url = (body.image_url or "").strip() or None
    if c.mode == "analyze":
        if not image_url:
            err(400, "Rasm tahlili uchun rasm havolasi (URL) kerak", "image_required")
        if not (image_url.startswith("http://") or image_url.startswith("https://") or image_url.startswith("data:image/")):
            err(400, "Rasm havolasi http(s) yoki data:image bo'lishi kerak", "bad_image_url")
        if not text:
            text = "Bu rasmni tahlil qilib bering."
    elif not text:
        err(400, "Xabar bo'sh", "empty_message")
    if not ai_service.ai_configured():
        err(503, "AI hozircha sozlanmagan. Bot egasi AI_API_KEY kalitini kiritishi kerak.", "ai_not_configured")
    history_rows = (await ctx.session.execute(select(AIMessage).where(
        AIMessage.conversation_id == c.id).order_by(AIMessage.id.desc()).limit(12))).scalars().all()
    history = [{"role": m.role, "content": m.content} for m in reversed(history_rows)]
    user_msg = AIMessage(conversation_id=c.id, role="user", content=text[:8000], image_url=image_url[:2000] if image_url and not image_url.startswith("data:") else ("[rasm]" if image_url else None))
    ctx.session.add(user_msg)
    if len(history_rows) == 0:
        c.title = (text[:60] if c.mode != "analyze" else "Rasm tahlili")[:160]
    c.updated_at = utcnow()
    await ctx.session.commit()
    await ctx.session.refresh(user_msg)
    try:
        answer = await ai_service.chat_completion(c.mode, text, history=history, image_url=image_url)
    except ai_service.AIError as exc:
        err(502, str(exc), "ai_error")
    assistant = AIMessage(conversation_id=c.id, role="assistant", content=answer[:12000])
    ctx.session.add(assistant)
    c.updated_at = utcnow()
    await ctx.session.commit()
    await ctx.session.refresh(assistant)
    return {"ok": True, "user_message": _msg_public(user_msg), "assistant_message": _msg_public(assistant)}
