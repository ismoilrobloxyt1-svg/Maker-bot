import base64
import binascii
import io
import re
import secrets
import unicodedata
from pathlib import Path

from aiogram.types import BufferedInputFile, InputSticker
from fastapi import APIRouter, Depends
from PIL import Image, ImageDraw, ImageFont, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.child_common import attach_common
from app.api.deps import Ctx, child_ctx_dep, customer_guard, err, need_bot
from app.models import StickerPack
from app.services.common import base_config, iso

router = APIRouter(prefix="/api/apps/sticker", tags=["sticker"])
dep = child_ctx_dep("sticker")
attach_common(router, "sticker", "Stiker Bot", "🎨", "#ec4899")

FONT_PATH = Path(__file__).resolve().parents[2] / "assets" / "fonts" / "OpenSans-Bold.ttf"
EMOJIS = ["😀", "😂", "🥰", "😎", "🤩", "😍", "🤔", "😴", "😡", "😭", "🔥", "❤️", "💚", "💙", "✨", "🎉", "👍", "👏", "🙏", "💪"]
STYLES = [
    {"key": "dark", "title": "Qorong'i", "colors": ("#0f172a", "#1e293b"), "text": "#f8fafc", "accent": "#22c55e"},
    {"key": "green", "title": "Yashil", "colors": ("#052e16", "#16a34a"), "text": "#ffffff", "accent": "#bbf7d0"},
    {"key": "blue", "title": "Ko'k", "colors": ("#0c1a3a", "#2563eb"), "text": "#ffffff", "accent": "#bfdbfe"},
    {"key": "sunset", "title": "Quyosh", "colors": ("#7c2d12", "#f97316"), "text": "#ffffff", "accent": "#fde68a"},
    {"key": "candy", "title": "Konfet", "colors": ("#831843", "#ec4899"), "text": "#ffffff", "accent": "#fbcfe8"},
]
STYLE_MAP = {s["key"]: s for s in STYLES}


class ImageStickerIn(BaseModel):
    image_base64: str = Field(min_length=20)
    emoji: str = Field(default="😀", max_length=16)
    pack_id: int | None = None
    pack_title: str = Field(default="", max_length=64)


class TextStickerIn(BaseModel):
    text: str = Field(min_length=1, max_length=120)
    emoji: str = Field(default="😀", max_length=16)
    style: str = "dark"
    pack_id: int | None = None
    pack_title: str = Field(default="", max_length=64)


def _pack_public(p: StickerPack) -> dict:
    return {"id": p.id, "name": p.name, "title": p.title, "emoji": p.emoji, "count": p.count,
            "link": f"https://t.me/addstickers/{p.name}", "created_at": iso(p.created_at)}


def _font(size: int) -> ImageFont.ImageFont:
    try:
        font = ImageFont.truetype(str(FONT_PATH), size)
        try:
            font.set_variation_by_name("Bold")
        except Exception:  # noqa: BLE001
            pass
        return font
    except Exception:  # noqa: BLE001
        return ImageFont.load_default()


def _to_webp(img: Image.Image) -> bytes:
    img = img.convert("RGBA")
    img = ImageOps.fit(img, (512, 512), method=Image.Resampling.LANCZOS)
    for quality in (90, 82, 72, 60):
        buf = io.BytesIO()
        img.save(buf, format="WEBP", quality=quality, method=6)
        data = buf.getvalue()
        if len(data) <= 512 * 1024:
            return data
    return data


def image_to_sticker(data_url: str) -> bytes:
    raw = data_url.strip()
    if raw.startswith("data:"):
        if "," not in raw:
            err(400, "Rasm formati noto'g'ri", "bad_image")
        raw = raw.split(",", 1)[1]
    if len(raw) > 8_000_000:
        err(400, "Rasm juda katta. 4 MB dan kichik rasm yuklang.", "image_too_large")
    try:
        blob = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        err(400, "Rasm base64 formati noto'g'ri", "bad_image")
    if len(blob) > 6_000_000:
        err(400, "Rasm juda katta", "image_too_large")
    try:
        img = Image.open(io.BytesIO(blob))
        img.seek(0)
        img = ImageOps.exif_transpose(img)
        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
            img = img.convert("RGBA")
        else:
            img = img.convert("RGB").convert("RGBA")
    except (UnidentifiedImageError, OSError, ValueError):
        err(400, "Rasmni o'qib bo'lmadi. PNG, JPG yoki WEBP yuklang.", "bad_image")
    return _to_webp(img)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    lines: list[str] = []
    for paragraph in text.split("\n"):
        words = paragraph.split()
        if not words:
            lines.append("")
            continue
        current = words[0]
        for word in words[1:]:
            candidate = current + " " + word
            if draw.textlength(candidate, font=font) <= max_width:
                current = candidate
            else:
                lines.append(current)
                current = word
        lines.append(current)
    return lines[:8]


def text_to_sticker(text: str, style_key: str) -> bytes:
    style = STYLE_MAP.get(style_key, STYLE_MAP["dark"])
    top, bottom = style["colors"]
    img = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
    grad = Image.new("RGBA", (512, 512))
    gd = ImageDraw.Draw(grad)
    for y in range(512):
        t = y / 511
        c1 = tuple(int(top[i:i + 2], 16) for i in (1, 3, 5))
        c2 = tuple(int(bottom[i:i + 2], 16) for i in (1, 3, 5))
        col = tuple(int(c1[k] + (c2[k] - c1[k]) * t) for k in range(3)) + (255,)
        gd.line([(0, y), (512, y)], fill=col)
    mask = Image.new("L", (512, 512), 0)
    ImageDraw.Draw(mask).rounded_rectangle([16, 16, 496, 496], radius=92, fill=255)
    img.paste(grad, (0, 0), mask)
    draw = ImageDraw.Draw(img)
    accent = style["accent"]
    draw.ellipse([48, 48, 86, 86], fill=accent)
    draw.ellipse([426, 426, 464, 464], outline=accent, width=6)
    draw.arc([330, 420, 480, 560], 200, 330, fill=accent, width=6)
    max_text_width = 400
    chosen = None
    for size in range(90, 23, -4):
        font = _font(size)
        lines = _wrap(draw, text, font, max_text_width)
        line_h = int(size * 1.18)
        if len(lines) * line_h <= 360:
            chosen = (font, lines, line_h)
            break
    if chosen is None:
        font = _font(26)
        chosen = (font, _wrap(draw, text, font, max_text_width)[:8], 32)
    font, lines, line_h = chosen
    total_h = len(lines) * line_h
    y = (512 - total_h) // 2 - 6
    for line in lines:
        w = draw.textlength(line, font=font)
        x = (512 - w) / 2
        draw.text((x + 4, y + 5), line, font=font, fill=(0, 0, 0, 120))
        draw.text((x, y), line, font=font, fill=style["text"])
        y += line_h
    return _to_webp(img)


def _ascii_slug(value: str) -> str:
    norm = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "_", norm).strip("_")
    return slug or "stickers"


def _new_pack_name(title: str, bot_username: str) -> str:
    suffix = f"_by_{re.sub(r'[^a-z0-9_]', '', bot_username.lower())}"
    base = _ascii_slug(title)[:30] or "stickers"
    rand = secrets.token_hex(3)
    room = 64 - len(suffix) - len(rand) - 1
    return f"{base[:max(3, room)]}_{rand}{suffix}"


def _tg_error(exc: Exception) -> str:
    text = str(getattr(exc, "message", "") or exc)
    low = text.lower()
    if "too much stickers" in low or "pack_limit" in low or "limit" in low and "sticker" in low:
        return "Stiker to'plami limiti tugagan yoki juda ko'p stiker. Boshqa nom bilan yangi to'plam yarating."
    if "user not found" in low:
        return "Foydalanuvchi topilmadi. Botni Telegram'da bir marta ochib /start bosing."
    if "invalid sticker" in low or "sticker" in low and "invalid" in low:
        return "Telegram stikerni qabul qilmadi. Boshqa rasm yoki matn bilan urinib ko'ring."
    return f"Telegram xatosi: {text[:200]}"


async def _publish(ctx: Ctx, data: bytes, emoji: str, pack_id: int | None, pack_title: str) -> dict:
    emoji = (emoji or "😀").strip()[:8] or "😀"
    bot = need_bot(ctx)
    sticker = InputSticker(sticker=BufferedInputFile(data, filename="sticker.webp"), format="static", emoji_list=[emoji])
    try:
        if pack_id:
            pack = await ctx.session.get(StickerPack, pack_id)
            if pack is None or pack.bot_id != ctx.bot.id or pack.user_id != ctx.user.id:
                err(404, "Stiker to'plami topilmadi", "pack_not_found")
            if pack.count >= 120:
                err(400, "Bu to'plamda 120 ta stiker to'ldi. Yangi to'plam yarating.", "pack_full")
            await bot.add_sticker_to_set(user_id=ctx.user.telegram_id, name=pack.name, sticker=sticker)
            pack.count += 1
            pack.emoji = emoji
            await ctx.session.commit()
            return {"pack": _pack_public(pack), "message": "Stiker to'plamga qo'shildi!"}
        title = (pack_title or "").strip() or f"{ctx.user.first_name[:24]} stikerlari"
        title = title[:64]
        name = _new_pack_name(title, ctx.bot.username)
        await bot.create_new_sticker_set(user_id=ctx.user.telegram_id, name=name, title=title, stickers=[sticker])
        pack = StickerPack(bot_id=ctx.bot.id, user_id=ctx.user.id, name=name, title=title, emoji=emoji, count=1)
        ctx.session.add(pack)
        await ctx.session.commit()
        await ctx.session.refresh(pack)
        return {"pack": _pack_public(pack), "message": "Yangi stiker to'plami yaratildi!"}
    except Exception as exc:  # noqa: BLE001
        await ctx.session.rollback()
        if getattr(exc, "status_code", None):
            raise
        err(400, _tg_error(exc), "telegram_sticker_error")


@router.get("/config")
async def config(ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    packs = (await ctx.session.execute(select(StickerPack).where(
        StickerPack.bot_id == ctx.bot.id, StickerPack.user_id == ctx.user.id
    ).order_by(StickerPack.created_at.desc()))).scalars().all()
    data = base_config(ctx, "Stiker Bot", "🎨", "#ec4899")
    data.update({"packs": [_pack_public(p) for p in packs], "emojis": EMOJIS, "styles": [
        {k: s[k] for k in ("key", "title", "colors")} for s in STYLES]})
    return data


@router.post("/stickers/image")
async def sticker_from_image(body: ImageStickerIn, ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    data = image_to_sticker(body.image_base64)
    return await _publish(ctx, data, body.emoji, body.pack_id, body.pack_title)


@router.post("/stickers/text")
async def sticker_from_text(body: TextStickerIn, ctx: Ctx = Depends(dep)):
    await customer_guard(ctx)
    text = body.text.strip()
    if not text:
        err(400, "Matn bo'sh", "empty_text")
    if not re.search(r"\w", text, flags=re.UNICODE):
        err(400, "Matnda kamida bitta harf yoki raqam bo'lsin", "empty_text")
    data = text_to_sticker(text, body.style)
    return await _publish(ctx, data, body.emoji, body.pack_id, body.pack_title)
