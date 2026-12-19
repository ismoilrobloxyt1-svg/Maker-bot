from aiogram.types import (
    InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup,
    WebAppInfo,
)

MENU_CREATE = "🤖 Bot yaratish"
MENU_MYBOTS = "📂 Mening botlarim"
MENU_ACCOUNT = "💳 Hisobim"
MENU_PROFILE = "👤 Profil"
MAKER_MENU_LABELS = {MENU_CREATE, MENU_MYBOTS, MENU_ACCOUNT, MENU_PROFILE}
CHILD_PROFILE = "👤 Profil"


def maker_main_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=MENU_CREATE), KeyboardButton(text=MENU_MYBOTS)],
            [KeyboardButton(text=MENU_ACCOUNT), KeyboardButton(text=MENU_PROFILE)],
        ],
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="Kerakli bo'limni tanlang",
    )


def child_main_kb(app_url: str) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🚀 Mini App", web_app=WebAppInfo(url=app_url))],
            [KeyboardButton(text=CHILD_PROFILE)],
        ],
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="Mini App yoki Profil",
    )


def inline_button(text: str, callback_data: str | None = None, url: str | None = None,
                  web_app: str | None = None) -> InlineKeyboardButton:
    kwargs: dict = {"text": text}
    if callback_data is not None:
        kwargs["callback_data"] = callback_data
    if url is not None:
        kwargs["url"] = url
    if web_app is not None:
        kwargs["web_app"] = WebAppInfo(url=web_app)
    return InlineKeyboardButton(**kwargs)


def buttons_kb(buttons: list[dict], row_width: int = 2) -> InlineKeyboardMarkup | None:
    rows: list[list[InlineKeyboardButton]] = []
    for b in buttons or []:
        if isinstance(b, dict) and b.get("url"):
            rows.append([inline_button(str(b.get("label", "Ochish"))[:64], url=str(b["url"]))])
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


def subscription_gate_kb(missing: list[dict], check_callback: str) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for ch in missing[:8]:
        if ch.get("url"):
            rows.append([inline_button(f"📢 {ch['title']}"[:60], url=ch["url"])])
    rows.append([inline_button("✅ Obunani tekshirish", callback_data=check_callback[:64])])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def bot_detail_kb(bot: dict, app_url: str, admin_url: str | None = None) -> InlineKeyboardMarkup:
    rows = [
        [inline_button("🚀 Mini App'ni ochish", web_app=app_url)],
    ]
    if bot["effective_status"] in ("running",):
        rows.append([inline_button("⏸ To'xtatish", callback_data=f"m:bstop:{bot['id']}")])
    else:
        rows.append([inline_button("▶️ Ishga tushirish", callback_data=f"m:bstart:{bot['id']}")])
    rows.append([
        inline_button("🔄 Obunani yangilash", callback_data=f"m:renew:{bot['id']}"),
        inline_button("⚙️ Sozlamalar", callback_data=f"m:bset:{bot['id']}"),
    ])
    rows.append([inline_button("🗑 O'chirish", callback_data=f"m:bdel:{bot['id']}")])
    rows.append([inline_button("⬅️ Botlar ro'yxati", callback_data="m:mybots")])
    return InlineKeyboardMarkup(inline_keyboard=rows)
