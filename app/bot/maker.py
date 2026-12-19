import logging
from datetime import timedelta
from html import escape

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from app.bot.keyboards import (
    MAKER_MENU_LABELS, MENU_ACCOUNT, MENU_CREATE, MENU_MYBOTS, MENU_PROFILE,
    bot_detail_kb, inline_button, maker_main_kb, subscription_gate_kb,
)
from app.config import get_settings
from app.constants import BOT_TYPES, MAKER_SCOPE, TYPE_TO_SLUG
from app.database import SessionLocal
from app.models import (
    BotDraft, BotInstance, BotType, Payment, PromoCode, SupportTicket, Transaction, User, utcnow,
)
from app.security import encrypt_text, token_hash
from app.services import bot_factory
from app.services.common import (
    add_support_message, admin_telegram_ids, all_settings, as_utc, bind_referral,
    bot_public, clear_state, create_support_ticket, ensure_scope_member, ensure_user,
    get_referral_setting, get_setting, get_state, is_admin_user, iso, notify_scope_channels,
    order_channel_text, post_promo_announcement, promo_description, public_user,
    referral_stats, set_state, ticket_public,
)
from app.services.payments import handle_pre_checkout, process_maker_successful_payment, start_topup

log = logging.getLogger(__name__)
router = Router(name="maker")


def _welcome(name: str) -> str:
    return (
        f"👋 Salom, <b>{escape(name)}</b>!\n\n"
        "🚀 <b>Telegram Maker Bot</b> — o'z Telegram botingizni yaratish va boshqarish markazi.\n\n"
        "Quyidagi bo'limlardan birini tanlang:\n"
        "🤖 <b>Bot yaratish</b> — 10 xil turdan birini tanlab, yangi bot ishga tushiring.\n"
        "📂 <b>Mening botlarim</b> — botlarni boshqaring, to'xtating yoki obunani yangilang.\n"
        "💳 <b>Hisobim</b> — balans, to'lov tarixi va promokodlar.\n"
        "👤 <b>Profil</b> — shaxsiy ma'lumotlar, referal, yordam va adminga murojaat."
    )


async def _safe_edit(cq: CallbackQuery, text: str, reply_markup: InlineKeyboardMarkup | None = None) -> None:
    try:
        await cq.message.edit_text(text, reply_markup=reply_markup, disable_web_page_preview=True)
    except Exception:  # noqa: BLE001
        try:
            await cq.message.answer(text, reply_markup=reply_markup, disable_web_page_preview=True)
        except Exception:  # noqa: BLE001
            pass


async def _ctx(session, tg_user: dict):
    user, _ = await ensure_user(session, tg_user)
    return user


def _recent_member(member, minutes: int = 15) -> bool:
    first = as_utc(member.first_seen_at)
    return bool(first and first >= utcnow() - timedelta(minutes=minutes))


def _fmt(n: int) -> str:
    return f"{int(n):,}".replace(",", " ")


def _payment_methods_text(price: int) -> str:
    return f"💳 Narx: <b>{_fmt(price)} so'm</b> / 30 kun"


async def _notify_admins_ticket(bot: Bot, session, ticket: SupportTicket, user: User, text: str) -> None:
    settings = get_settings()
    admin_url = settings.app_url("admin")
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [inline_button("✉️ Javob berish", callback_data=f"adm:reply:{ticket.id}")],
        [inline_button("🌐 Admin Panel", web_app=admin_url)],
    ])
    payload = (
        f"📨 <b>Yangi murojaat #{ticket.id}</b>\n"
        f"👤 {escape(user.first_name or 'Foydalanuvchi')}"
        + (f" (@{user.username})" if user.username else "") + "\n"
        f"🆔 <code>{user.telegram_id}</code>\n\n"
        f"{escape(text[:3500])}"
    )
    for admin_tg in await admin_telegram_ids(session):
        try:
            await bot.send_message(admin_tg, payload, reply_markup=kb)
        except Exception as exc:  # noqa: BLE001
            log.warning("Admin notify failed %s: %s", admin_tg, exc)


async def _show_draft_payment(session, draft: BotDraft, base: BotType) -> tuple[str, InlineKeyboardMarkup]:
    text = (
        f"🧾 <b>Loyiha tayyor</b>\n\n"
        f"🤖 Bot: <b>{escape(draft.name)}</b> (@{draft.username})\n"
        f"🧩 Tur: {base.emoji} {base.name}\n"
        f"💰 Narx: {_fmt(base.price)} so'm / 30 kun\n"
    )
    if draft.discount_som:
        text += f"🎟 Chegirma: −{_fmt(draft.discount_som)} so'm\n"
    text += f"💳 To'lov: <b>{_fmt(draft.amount_som)} so'm</b> ({draft.stars} ⭐)\n\n"
    text += "To'lovdan keyin bot avtomatik ishga tushadi va Mini App URL bot menyusiga qo'shiladi."
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [inline_button(f"💳 Balansdan to'lash ({_fmt(draft.amount_som)} so'm)", callback_data=f"m:paybal:{draft.id}")],
        [inline_button(f"⭐ Stars orqali to'lash ({draft.stars} ⭐)", callback_data=f"m:paystars:{draft.id}")],
        [inline_button("🎟 Promokod kiritish", callback_data=f"m:cpromo:{draft.id}")],
        [inline_button("❌ Bekor qilish", callback_data=f"m:cdraft:{draft.id}")],
    ])
    return text, kb


async def _bot_detail(session, bot_row: BotInstance) -> tuple[str, InlineKeyboardMarkup]:
    data = bot_public(bot_row)
    base = await session.get(BotType, bot_row.bot_type)
    status_labels = {
        "running": "🟢 Ishlamoqda", "stopped": "⏸ To'xtatilgan", "expired": "🔴 Obuna tugagan",
        "error": "🟠 Xatolik", "deleted": "🗑 O'chirilgan", "suspended": "🔒 To'xtatilgan (admin)",
    }
    status = status_labels.get(data["effective_status"], data["effective_status"])
    end = as_utc(bot_row.subscription_end)
    text = (
        f"{base.emoji if base else '🤖'} <b>{escape(bot_row.name)}</b>\n"
        f"🔗 @{bot_row.username}\n"
        f"🧩 Tur: {base.name if base else bot_row.bot_type}\n"
        f"📌 Holat: {status}\n"
        f"📅 Obuna: {end.strftime('%d.%m.%Y %H:%M') if end else '—'} ({data['days_left']} kun qoldi)\n"
        f"🎁 Tarif: {'7 kunlik bepul sinov' if bot_row.is_trial else 'Oylik obuna'}\n"
        f"🚀 Mini App: {data['mini_app_url']}\n"
    )
    if bot_row.status_note:
        text += f"ℹ️ Izoh: {escape(bot_row.status_note[:300])}\n"
    slug = TYPE_TO_SLUG.get(bot_row.bot_type, "game")
    return text, bot_detail_kb(data, get_settings().app_url(slug, bot_row.id))


# ----------------------------- commands -----------------------------
@router.message(CommandStart())
async def cmd_start(message: Message, command: CommandObject, bot: Bot) -> None:
    async with SessionLocal() as session:
        user, _ = await ensure_user(session, message.from_user.model_dump())
        if user.is_blocked:
            await message.answer("🚫 Hisobingiz bloklangan. Adminga murojaat qiling.")
            return
        member, created = await ensure_scope_member(session, MAKER_SCOPE, user.id)
        await session.commit()
        payload = (command.args or "").strip()
        code = payload[4:] if payload.startswith("ref_") else ""
        settings_data = await all_settings(session)
        if settings_data.get("maintenance_mode") and not await is_admin_user(session, user):
            await message.answer(settings_data.get("maintenance_text") or "🛠 Texnik ish olib borilmoqda.")
            return
        missing = await _maker_missing(session, bot, user.telegram_id)
        if missing:
            cb = f"m:sub:{code or 'none'}"
            await message.answer(
                "📢 <b>Majburiy obuna</b>\n\nBotdan foydalanish uchun quyidagi kanallarga obuna bo'ling, "
                "so'ng «Obunani tekshirish» tugmasini bosing.",
                reply_markup=subscription_gate_kb(missing, cb),
            )
            return
        if code and created:
            await bind_referral(session, MAKER_SCOPE, code, user, True)
            await session.commit()
        await clear_state(session, user.id)
        await session.commit()
        await message.answer(_welcome(user.first_name), reply_markup=maker_main_kb())


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(
        "🆘 <b>Yordam</b>\n\n"
        "1. 🤖 <b>Bot yaratish</b> — turni tanlang va BotFather tokenini yuboring.\n"
        "2. Har bir bot uchun alohida Mini App avtomatik yaratiladi.\n"
        "3. Obuna 30 kunlik. Birinchi bot uchun 7 kun bepul.\n"
        "4. Referal daromadi va murojaatlar <b>Profil</b> bo'limida.\n\n"
        "Savollar bo'lsa: 👤 Profil → ✉️ Adminga murojaat."
    )


@router.message(Command("admin"))
async def cmd_admin(message: Message) -> None:
    async with SessionLocal() as session:
        user, _ = await ensure_user(session, message.from_user.model_dump())
        if not await is_admin_user(session, user):
            await message.answer("⛔ Bu bo'lim faqat administratorlar uchun.")
            return
        url = get_settings().app_url("admin")
        await message.answer(
            "🛡 <b>Admin Panel</b>",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[inline_button("🌐 Admin Panel'ni ochish", web_app=url)]]),
        )


async def _maker_missing(session, bot: Bot, telegram_id: int, use_cache: bool = True) -> list[dict]:
    from app.services.common import check_mandatory_subscription
    return await check_mandatory_subscription(session, MAKER_SCOPE, bot, telegram_id, use_cache=use_cache)


# ----------------------------- payments -----------------------------
@router.pre_checkout_query()
async def pre_checkout(query, bot: Bot) -> None:
    async with SessionLocal() as session:
        await handle_pre_checkout(session, query, scope=MAKER_SCOPE)


@router.message(F.successful_payment)
async def successful_payment(message: Message, bot: Bot) -> None:
    sp = message.successful_payment
    async with SessionLocal() as session:
        try:
            await process_maker_successful_payment(session, bot, sp, sp.invoice_payload, message.from_user.id)
        except Exception:  # noqa: BLE001
            log.exception("Maker payment processing failed")
            await message.answer("⚠️ To'lov qabul qilindi, lekin avtomatik amalda xatolik yuz berdi. Admin tez orada tekshiradi.")


# ----------------------------- main menu -----------------------------
@router.message(F.text == MENU_CREATE)
async def menu_create(message: Message, bot: Bot) -> None:
    async with SessionLocal() as session:
        user = await _ctx(session, message.from_user.model_dump())
        await clear_state(session, user.id)
        await session.commit()
        if user.is_blocked:
            await message.answer("🚫 Hisobingiz bloklangan.")
            return
        settings_data = await all_settings(session)
        if settings_data.get("maintenance_mode") and not await is_admin_user(session, user):
            await message.answer(settings_data.get("maintenance_text"))
            return
        await _send_type_picker(session, message, user)


async def _send_type_picker(session, message: Message, user: User) -> None:
    types = (await session.execute(
        __import__("sqlalchemy").select(BotType).where(BotType.active.is_(True)).order_by(BotType.sort_order)
    )).scalars().all()
    eligible = await bot_factory.is_trial_eligible(session, user)
    rows = []
    for t in types:
        rows.append([inline_button(f"{t.emoji} {t.name} — {_fmt(t.price)} so'm", callback_data=f"m:ctype:{t.key}")])
    rows.append([inline_button("❌ Yopish", callback_data="m:close")])
    note = "🎁 Sizda 7 kunlik bepul sinov mavjud!" if eligible else "💳 Har bir yangi bot uchun 30 kunlik obuna to'lanadi."
    await message.answer(
        "🤖 <b>Qanday bot yaratmoqchisiz?</b>\n\n" + note,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.message(F.text == MENU_MYBOTS)
async def menu_mybots(message: Message) -> None:
    async with SessionLocal() as session:
        user = await _ctx(session, message.from_user.model_dump())
        await clear_state(session, user.id)
        await session.commit()
        if user.is_blocked:
            await message.answer("🚫 Hisobingiz bloklangan.")
            return
        await _send_my_bots(session, message, user)


async def _send_my_bots(session, message: Message, user: User) -> None:
    bots = (await session.execute(
        __import__("sqlalchemy").select(BotInstance).where(
            BotInstance.owner_id == user.id, BotInstance.deleted_at.is_(None)
        ).order_by(BotInstance.created_at.desc())
    )).scalars().all()
    if not bots:
        await message.answer(
            "📂 Hozircha botlaringiz yo'q.\n\n🤖 <b>Bot yaratish</b> tugmasini bosib birinchi botni yarating — birinchi bot 7 kun bepul!",
        )
        return
    rows = []
    lines = ["📂 <b>Mening botlarim</b>\n"]
    for b in bots:
        data = bot_public(b)
        status = {"running": "🟢", "stopped": "⏸", "expired": "🔴", "error": "🟠"}.get(
            data["effective_status"], "⚪")
        lines.append(f"{status} <b>{escape(b.name)}</b> — @{b.username} · {data['days_left']} kun")
        rows.append([inline_button(f"{status} {b.name}"[:60], callback_data=f"m:bot:{b.id}")])
    rows.append([inline_button("➕ Yangi bot yaratish", callback_data="m:newbot")])
    await message.answer("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@router.message(F.text == MENU_ACCOUNT)
async def menu_account(message: Message) -> None:
    async with SessionLocal() as session:
        user = await _ctx(session, message.from_user.model_dump())
        await clear_state(session, user.id)
        await session.commit()
        if user.is_blocked:
            await message.answer("🚫 Hisobingiz bloklangan.")
            return
        await _send_account(session, message, user)


async def _send_account(session, target, user: User) -> None:
    bot_count = len((await session.execute(
        __import__("sqlalchemy").select(BotInstance.id).where(
            BotInstance.owner_id == user.id, BotInstance.deleted_at.is_(None))
    )).all())
    text = (
        "💳 <b>Hisobim</b>\n\n"
        f"💰 Joriy balans: <b>{_fmt(user.balance)} so'm</b>\n"
        f"🆔 Telegram ID: <code>{user.telegram_id}</code>\n"
        f"🤖 Botlar: {bot_count} ta\n"
        f"📌 Hisob holati: {'🚫 Bloklangan' if user.is_blocked else '🟢 Faol'}\n\n"
        "Balansni xizmatlar va obunalar uchun ishlatasiz. Pul yechish funksiyasi mavjud emas."
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [inline_button("➕ Hisobni to'ldirish", callback_data="m:topup")],
        [inline_button("🎟 Promokod kiritish", callback_data="m:toppromo")],
        [inline_button("🧾 To'lov tarixi", callback_data="m:payhist")],
    ])
    if isinstance(target, Message):
        await target.answer(text, reply_markup=kb)
    else:
        await _safe_edit(target, text, kb)


@router.message(F.text == MENU_PROFILE)
async def menu_profile(message: Message) -> None:
    async with SessionLocal() as session:
        user = await _ctx(session, message.from_user.model_dump())
        await clear_state(session, user.id)
        await session.commit()
        if user.is_blocked:
            await message.answer("🚫 Hisobingiz bloklangan.")
            return
        await _send_profile(session, message, user)


async def _send_profile(session, message: Message, user: User) -> None:
    count = len((await session.execute(
        __import__("sqlalchemy").select(BotInstance.id).where(
            BotInstance.owner_id == user.id, BotInstance.deleted_at.is_(None))
    )).all())
    created = as_utc(user.created_at)
    name = " ".join(p for p in [user.first_name, user.last_name] if p).strip() or "Foydalanuvchi"
    text = (
        "👤 <b>Profil</b>\n\n"
        f"🖼 Ism: <b>{escape(name)}</b>\n"
        f"🔗 Username: {('@' + user.username) if user.username else '—'}\n"
        f"🆔 Telegram ID: <code>{user.telegram_id}</code>\n"
        f"📅 Ro'yxatdan o'tgan: {created.strftime('%d.%m.%Y') if created else '—'}\n"
        f"🤖 Yaratilgan botlar: <b>{count} ta</b>\n\n"
        "💰 Referal orqali pul ishlash, yordam va adminga murojaat quyida."
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [inline_button("💰 Referal orqali pul ishlash", callback_data="m:ref")],
        [inline_button("📊 Referal statistikasi", web_app=get_settings().app_url("maker") + "?page=referral")],
        [inline_button("🆘 Yordam", callback_data="m:help")],
        [inline_button("✉️ Adminga murojaat", callback_data="m:support")],
    ])
    if user.photo_url:
        try:
            await message.answer_photo(user.photo_url, caption=text, reply_markup=kb)
            return
        except Exception:  # noqa: BLE001
            pass
    await message.answer(text, reply_markup=kb)


# ----------------------------- callbacks: subscription, menu -----------------------------
@router.callback_query(F.data.startswith("m:sub:"))
async def cb_sub_check(cq: CallbackQuery, bot: Bot) -> None:
    code = cq.data.split(":", 2)[2]
    code = "" if code == "none" else code
    async with SessionLocal() as session:
        user = await _ctx(session, cq.from_user.model_dump())
        missing = await _maker_missing(session, bot, user.telegram_id, use_cache=False)
        if missing:
            await cq.answer("❌ Siz hali barcha kanallarga obuna emassiz.", show_alert=True)
            await _safe_edit(cq, "📢 <b>Majburiy obuna</b>\n\nKanallarga obuna bo'lib, qayta tekshiring.",
                             subscription_gate_kb(missing, f"m:sub:{code or 'none'}"))
            return
        member, _ = await ensure_scope_member(session, MAKER_SCOPE, user.id)
        if code and _recent_member(member):
            await bind_referral(session, MAKER_SCOPE, code, user, True)
        await session.commit()
        await cq.answer("✅ Obuna tasdiqlandi")
        await _safe_edit(cq, _welcome(user.first_name))
        await cq.message.answer("Menyu yangilandi 👇", reply_markup=maker_main_kb())


@router.callback_query(F.data.in_(["m:close", "m:mybots"]))
async def cb_close_or_mybots(cq: CallbackQuery) -> None:
    await cq.answer()
    async with SessionLocal() as session:
        user = await _ctx(session, cq.from_user.model_dump())
        if cq.data == "m:close":
            await _safe_edit(cq, "Menyu: pastdagi tugmalardan foydalaning 👇")
        else:
            bots = (await session.execute(
                __import__("sqlalchemy").select(BotInstance).where(
                    BotInstance.owner_id == user.id, BotInstance.deleted_at.is_(None)
                ).order_by(BotInstance.created_at.desc())
            )).scalars().all()
            if not bots:
                await _safe_edit(cq, "📂 Hozircha botlaringiz yo'q.")
                return
            rows = [[inline_button(f"{'🟢' if bot_public(b)['effective_status'] == 'running' else '⏸'} {b.name}"[:60], callback_data=f"m:bot:{b.id}")] for b in bots]
            rows.append([inline_button("➕ Yangi bot yaratish", callback_data="m:newbot")])
            await _safe_edit(cq, "📂 <b>Mening botlarim</b>\n\nBotni tanlang:", InlineKeyboardMarkup(inline_keyboard=rows))


@router.callback_query(F.data == "m:newbot")
async def cb_newbot(cq: CallbackQuery) -> None:
    await cq.answer()
    async with SessionLocal() as session:
        user = await _ctx(session, cq.from_user.model_dump())
        types = (await session.execute(
            __import__("sqlalchemy").select(BotType).where(BotType.active.is_(True)).order_by(BotType.sort_order)
        )).scalars().all()
        eligible = await bot_factory.is_trial_eligible(session, user)
        rows = [[inline_button(f"{t.emoji} {t.name} — {_fmt(t.price)} so'm", callback_data=f"m:ctype:{t.key}")] for t in types]
        rows.append([inline_button("❌ Yopish", callback_data="m:close")])
        note = "🎁 Sizda 7 kunlik bepul sinov mavjud!" if eligible else "💳 Har bir yangi bot uchun 30 kunlik obuna to'lanadi."
        await _safe_edit(cq, "🤖 <b>Qanday bot yaratmoqchisiz?</b>\n\n" + note,
                         InlineKeyboardMarkup(inline_keyboard=rows))


@router.callback_query(F.data.startswith("m:ctype:"))
async def cb_choose_type(cq: CallbackQuery) -> None:
    key = cq.data.split(":", 2)[2]
    async with SessionLocal() as session:
        user = await _ctx(session, cq.from_user.model_dump())
        if user.is_blocked:
            await cq.answer("Hisobingiz bloklangan", show_alert=True)
            return
        t = await session.get(BotType, key)
        if t is None or not t.active:
            await cq.answer("Bu bot turi mavjud emas", show_alert=True)
            return
        await set_state(session, user.id, "create_token", {"bot_type": key})
        await session.commit()
        await cq.answer()
        await _safe_edit(
            cq,
            f"{t.emoji} <b>{t.name}</b> tanlandi.\n\n"
            "1️⃣ Endi @BotFather'dan olingan <b>bot tokenini</b> yuboring.\n"
            "Token <code>123456789:AA...</code> ko'rinishida bo'ladi.\n\n"
            "⚠️ Tokenni hech kimga bermang. Biz uni shifrlab saqlaymiz.",
            InlineKeyboardMarkup(inline_keyboard=[[inline_button("❌ Bekor qilish", callback_data="m:cancel")]]),
        )


@router.callback_query(F.data == "m:cancel")
async def cb_cancel(cq: CallbackQuery) -> None:
    async with SessionLocal() as session:
        user = await _ctx(session, cq.from_user.model_dump())
        await clear_state(session, user.id)
        await session.commit()
        await cq.answer("Bekor qilindi")
        await _safe_edit(cq, "❌ Amal bekor qilindi. Pastdagi menyudan davom eting.")


async def _get_owned_bot(session, user: User, bot_id: int) -> BotInstance | None:
    bot_row = await session.get(BotInstance, bot_id)
    if bot_row is None or bot_row.deleted_at is not None or bot_row.owner_id != user.id:
        return None
    return bot_row


@router.callback_query(F.data.startswith("m:bot:"))
async def cb_bot_detail(cq: CallbackQuery) -> None:
    bot_id = int(cq.data.split(":")[2])
    async with SessionLocal() as session:
        user = await _ctx(session, cq.from_user.model_dump())
        bot_row = await _get_owned_bot(session, user, bot_id)
        if bot_row is None:
            await cq.answer("Bot topilmadi", show_alert=True)
            return
        text, kb = await _bot_detail(session, bot_row)
        await cq.answer()
        await _safe_edit(cq, text, kb)


@router.callback_query(F.data.startswith("m:bstop:"))
async def cb_bot_stop(cq: CallbackQuery) -> None:
    bot_id = int(cq.data.split(":")[2])
    async with SessionLocal() as session:
        user = await _ctx(session, cq.from_user.model_dump())
        bot_row = await _get_owned_bot(session, user, bot_id)
        if bot_row is None:
            await cq.answer("Bot topilmadi", show_alert=True)
            return
        from app.bot import runtime
        await runtime.stop_instance(bot_id)
        bot_row.status = "stopped"
        await session.commit()
        text, kb = await _bot_detail(session, bot_row)
        await cq.answer("⏸ Bot to'xtatildi")
        await _safe_edit(cq, text, kb)


@router.callback_query(F.data.startswith("m:bstart:"))
async def cb_bot_start(cq: CallbackQuery) -> None:
    bot_id = int(cq.data.split(":")[2])
    async with SessionLocal() as session:
        user = await _ctx(session, cq.from_user.model_dump())
        bot_row = await _get_owned_bot(session, user, bot_id)
        if bot_row is None:
            await cq.answer("Bot topilmadi", show_alert=True)
            return
        if bot_row.status == "suspended" or (bot_row.status_note and "admin" in bot_row.status_note.lower() and "to'xtat" in bot_row.status_note.lower()):
            await cq.answer("Bot administrator tomonidan to'xtatilgan. Faqat admin qayta ishga tushira oladi.", show_alert=True)
            return
        if bot_row.subscription_end is None or as_utc(bot_row.subscription_end) <= utcnow():
            await cq.answer("Obuna muddati tugagan. Avval obunani yangilang.", show_alert=True)
            return
        bot_row.status = "running"
        bot_row.status_note = None
        await session.commit()
        from app.bot import runtime
        ok, err = await runtime.ensure_instance(bot_id)
        await session.refresh(bot_row)
        text, kb = await _bot_detail(session, bot_row)
        await cq.answer("▶️ Bot ishga tushdi" if ok else f"Xatolik: {err or 'bot ulanmadi'}"[:190],
                        show_alert=not ok)
        await _safe_edit(cq, text, kb)


@router.callback_query(F.data.startswith("m:bset:"))
async def cb_bot_settings(cq: CallbackQuery) -> None:
    bot_id = int(cq.data.split(":")[2])
    async with SessionLocal() as session:
        user = await _ctx(session, cq.from_user.model_dump())
        bot_row = await _get_owned_bot(session, user, bot_id)
        if bot_row is None:
            await cq.answer("Bot topilmadi", show_alert=True)
            return
        data = bot_public(bot_row)
        slug = TYPE_TO_SLUG.get(bot_row.bot_type, "game")
        app_url = get_settings().app_url(slug, bot_row.id) + "&page=admin" if "?" in data["mini_app_url"] else get_settings().app_url(slug, bot_row.id) + "?page=admin"
        await cq.answer()
        await _safe_edit(
            cq,
            f"⚙️ <b>{escape(bot_row.name)} sozlamalari</b>\n\n"
            "Kontent, majburiy obuna kanallari, promokod kanali, buyurtmalar kanali va referal foizlarini "
            "botning Mini App'idagi <b>Admin</b> bo'limida boshqarasiz.\n\n"
            f"🔗 @{bot_row.username}\n"
            f"📝 Tavsif: {escape((bot_row.description or '—')[:200])}\n"
            f"💬 Start xabari: {escape((bot_row.start_message or 'Standart')[:200])}\n"
            f"🔘 Tugmalar: {len(bot_row.buttons or [])} ta",
            InlineKeyboardMarkup(inline_keyboard=[
                [inline_button("🛠 Admin sozlamalarini ochish", web_app=app_url)],
                [inline_button("⬅️ Botga qaytish", callback_data=f"m:bot:{bot_id}")],
            ]),
        )


@router.callback_query(F.data.startswith("m:bdel:"))
async def cb_bot_delete(cq: CallbackQuery) -> None:
    bot_id = int(cq.data.split(":")[2])
    async with SessionLocal() as session:
        user = await _ctx(session, cq.from_user.model_dump())
        bot_row = await _get_owned_bot(session, user, bot_id)
        if bot_row is None:
            await cq.answer("Bot topilmadi", show_alert=True)
            return
        await cq.answer()
        await _safe_edit(
            cq,
            f"🗑 <b>{escape(bot_row.name)}</b> botini o'chirasizmi?\n\n"
            "Bot jarayoni to'xtatiladi va token xavfsiz o'chiriladi. Bu amalni qaytarib bo'lmaydi.\n"
            "Boshqa botlaringizga ta'sir qilmaydi.",
            InlineKeyboardMarkup(inline_keyboard=[
                [inline_button("✅ Ha, o'chirish", callback_data=f"m:bdelok:{bot_id}")],
                [inline_button("❌ Yo'q, qaytish", callback_data=f"m:bot:{bot_id}")],
            ]),
        )


@router.callback_query(F.data.startswith("m:bdelok:"))
async def cb_bot_delete_ok(cq: CallbackQuery) -> None:
    bot_id = int(cq.data.split(":")[2])
    async with SessionLocal() as session:
        user = await _ctx(session, cq.from_user.model_dump())
        bot_row = await _get_owned_bot(session, user, bot_id)
        if bot_row is None:
            await cq.answer("Bot allaqachon o'chirilgan", show_alert=True)
            return
        from app.bot import runtime
        await runtime.stop_instance(bot_id)
        bot_row.deleted_at = utcnow()
        bot_row.status = "deleted"
        bot_row.token_encrypted = None
        bot_row.token_hash = None
        bot_row.username = f"deleted_{bot_id}_{bot_row.username}"[:64]
        bot_row.status_note = "O'chirilgan"
        await session.commit()
        from app.services.common import clear_subscription_cache
        clear_subscription_cache()
        await cq.answer("🗑 Bot o'chirildi")
        await _safe_edit(cq, f"🗑 <b>{escape(bot_row.name)}</b> o'chirildi. Token xavfsiz o'chirildi.\n\nBoshqa botlaringiz ishlashda davom etadi.")


# ----------------------------- callbacks: payments / renewal -----------------------------
@router.callback_query(F.data.startswith("m:paybal:") | F.data.startswith("m:paystars:"))
async def cb_pay_draft(cq: CallbackQuery, bot: Bot) -> None:
    parts = cq.data.split(":")
    method = "balance" if parts[1] == "paybal" else "stars"
    draft_id = int(parts[2])
    if not cq.message.chat.type == "private":
        await cq.answer("Faqat shaxsiy chatda", show_alert=True)
        return
    await cq.answer("⏳ To'lov tayyorlanmoqda...")
    async with SessionLocal() as session:
        user = await _ctx(session, cq.from_user.model_dump())
        draft = await session.get(BotDraft, draft_id)
        if draft is None or draft.user_id != user.id:
            await cq.message.answer("Loyiha topilmadi.")
            return
        try:
            result = await bot_factory.start_draft_payment(session, draft, user, method, bot)
        except bot_factory.InsufficientBalance as exc:
            await cq.message.answer(f"❌ {exc}\n\n💳 Hisobim → Hisobni to'ldirish orqali balansni to'ldiring.")
            return
        except bot_factory.BotCreationError as exc:
            await cq.message.answer(f"❌ {exc}")
            return
    if result["status"] == "completed":
        bot_row = result["bot"]
        await cq.message.answer(
            f"✅ <b>{escape(bot_row.name)}</b> boti ishga tushdi!\n"
            f"🔗 @{bot_row.username}\n🚀 Mini App: {bot_public(bot_row)['mini_app_url']}\n"
            f"📅 Obuna: {as_utc(bot_row.subscription_end).strftime('%d.%m.%Y %H:%M')} gacha",
            reply_markup=maker_main_kb(),
        )
    else:
        await cq.message.answer(
            f"⭐ <b>To'lovni yakunlang</b>\n\n{draft.name} uchun {result['stars']} Stars to'lang. "
            "To'lovdan keyin bot avtomatik ishga tushadi.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [inline_button(f"⭐ {result['stars']} Stars to'lash", url=result["invoice_url"])],
            ]),
        )


@router.callback_query(F.data.startswith("m:cpromo:"))
async def cb_draft_promo(cq: CallbackQuery) -> None:
    draft_id = int(cq.data.split(":")[2])
    async with SessionLocal() as session:
        user = await _ctx(session, cq.from_user.model_dump())
        draft = await session.get(BotDraft, draft_id)
        if draft is None or draft.user_id != user.id or draft.status == "completed":
            await cq.answer("Loyiha topilmadi", show_alert=True)
            return
        await set_state(session, user.id, "create_promo", {"draft_id": draft_id})
        await session.commit()
        await cq.answer()
        await cq.message.answer("🎟 Promokod kodini yuboring (bekor qilish uchun /start bosing):")


@router.callback_query(F.data.startswith("m:cdraft:"))
async def cb_cancel_draft(cq: CallbackQuery) -> None:
    draft_id = int(cq.data.split(":")[2])
    async with SessionLocal() as session:
        user = await _ctx(session, cq.from_user.model_dump())
        draft = await session.get(BotDraft, draft_id)
        if draft is None or draft.user_id != user.id:
            await cq.answer("Loyiha topilmadi", show_alert=True)
            return
        if draft.status == "completed":
            await cq.answer("Loyiha allaqachon ishga tushgan", show_alert=True)
            return
        draft.status = "canceled"
        draft.token_encrypted = ""
        draft.token_hash = ""
        await session.commit()
        await cq.answer("Bekor qilindi")
        await _safe_edit(cq, "❌ Loyiha bekor qilindi.")


@router.callback_query(F.data.startswith("m:renew:"))
async def cb_renew(cq: CallbackQuery) -> None:
    bot_id = int(cq.data.split(":")[2])
    async with SessionLocal() as session:
        user = await _ctx(session, cq.from_user.model_dump())
        bot_row = await _get_owned_bot(session, user, bot_id)
        if bot_row is None:
            await cq.answer("Bot topilmadi", show_alert=True)
            return
        await cq.answer()
        await _safe_edit(cq, *await _renew_screen(session, bot_row, 0))


async def _renew_screen(session, bot_row: BotInstance, promo_id: int) -> tuple[str, InlineKeyboardMarkup]:
    base = await session.get(BotType, bot_row.bot_type)
    price = base.price
    promo_note = ""
    promo = await session.get(PromoCode, promo_id) if promo_id else None
    if promo is not None:
        from app.services.common import promo_effect
        discount, _ = promo_effect(promo, price, "subscription")
        price = max(0, price - discount)
        promo_note = f"\n🎟 Promokod: <code>{promo.code}</code> (−{_fmt(discount)} so'm)"
    rate = int(await get_setting(session, "star_rate_som") or 180)
    stars = bot_factory.stars_for(price, rate)
    end = as_utc(bot_row.subscription_end)
    text = (
        f"🔄 <b>{escape(bot_row.name)} obunasini yangilash</b>\n\n"
        f"📅 Amaldagi tugash: {end.strftime('%d.%m.%Y %H:%M') if end else '—'}\n"
        f"⏳ Yangi muddat: +30 kun\n"
        f"💰 Narx: <b>{_fmt(price)} so'm</b> ({stars} ⭐){promo_note}\n\n"
        "To'lov usulini tanlang:"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [inline_button(f"💳 Balansdan to'lash ({_fmt(price)} so'm)", callback_data=f"m:renbal:{bot_row.id}:{promo_id}")],
        [inline_button(f"⭐ Stars orqali to'lash ({stars} ⭐)", callback_data=f"m:renstars:{bot_row.id}:{promo_id}")],
        [inline_button("🎟 Promokod kiritish", callback_data=f"m:renpromo:{bot_row.id}")],
        [inline_button("⬅️ Botga qaytish", callback_data=f"m:bot:{bot_row.id}")],
    ])
    return text, kb


@router.callback_query(F.data.startswith("m:renpromo:"))
async def cb_renew_promo(cq: CallbackQuery) -> None:
    bot_id = int(cq.data.split(":")[2])
    async with SessionLocal() as session:
        user = await _ctx(session, cq.from_user.model_dump())
        bot_row = await _get_owned_bot(session, user, bot_id)
        if bot_row is None:
            await cq.answer("Bot topilmadi", show_alert=True)
            return
        await set_state(session, user.id, "renew_promo", {"bot_id": bot_id})
        await session.commit()
        await cq.answer()
        await cq.message.answer("🎟 Promokod kodini yuboring:")


@router.callback_query(F.data.startswith("m:renbal:") | F.data.startswith("m:renstars:"))
async def cb_renew_pay(cq: CallbackQuery, bot: Bot) -> None:
    parts = cq.data.split(":")
    method = "balance" if parts[1] == "renbal" else "stars"
    bot_id = int(parts[2])
    promo_id = int(parts[3]) if len(parts) > 3 else 0
    await cq.answer("⏳ To'lov tayyorlanmoqda...")
    async with SessionLocal() as session:
        user = await _ctx(session, cq.from_user.model_dump())
        bot_row = await _get_owned_bot(session, user, bot_id)
        if bot_row is None:
            await cq.message.answer("Bot topilmadi.")
            return
        promo_code = None
        if promo_id:
            p = await session.get(PromoCode, promo_id)
            promo_code = p.code if p else None
        try:
            result = await bot_factory.start_renewal(session, user, bot_row, method, bot, promo_code=promo_code)
        except bot_factory.InsufficientBalance as exc:
            await cq.message.answer(f"❌ {exc}\n\n💳 Hisobim → Hisobni to'ldirish orqali balansni to'ldiring.")
            return
        except bot_factory.BotCreationError as exc:
            await cq.message.answer(f"❌ {exc}")
            return
    if result["status"] == "completed":
        end = as_utc(bot_row.subscription_end)
        await cq.message.answer(
            f"✅ Obuna yangilandi!\n📅 Amal qiladi: {end.strftime('%d.%m.%Y %H:%M')} gacha\n📌 Bot holati: ishga tushirildi."
        )
    else:
        await cq.message.answer(
            f"⭐ <b>Obunani yangilash</b>\n\n{result['stars']} Stars to'lang. To'lovdan keyin bot avtomatik ishga tushadi.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [inline_button(f"⭐ {result['stars']} Stars to'lash", url=result["invoice_url"])],
            ]),
        )


# ----------------------------- callbacks: account / profile -----------------------------
@router.callback_query(F.data == "m:topup")
async def cb_topup(cq: CallbackQuery) -> None:
    await cq.answer()
    async with SessionLocal() as session:
        user = await _ctx(session, cq.from_user.model_dump())
        packages = await get_setting(session, "topup_packages") or []
        rows = []
        for i, p in enumerate(packages):
            bonus = int(p.get("bonus", 0))
            label = f"💳 {_fmt(p['som'])} so'm" + (f" +{_fmt(bonus)} bonus" if bonus else "") + f" · {p['stars']} ⭐"
            rows.append([inline_button(label, callback_data=f"m:tpkg:{i}:0")])
        rows.append([inline_button("🎟 Promokod bilan to'ldirish", callback_data="m:toppromo")])
        rows.append([inline_button("⬅️ Hisobim", callback_data="m:account")])
        await _safe_edit(cq, "➕ <b>Hisobni to'ldirish</b>\n\nPaketni tanlang. To'lov Telegram Stars orqali amalga oshiriladi va server tomonidan tekshiriladi.", InlineKeyboardMarkup(inline_keyboard=rows))


@router.callback_query(F.data == "m:account")
async def cb_account(cq: CallbackQuery) -> None:
    await cq.answer()
    async with SessionLocal() as session:
        user = await _ctx(session, cq.from_user.model_dump())
        await _send_account(session, cq, user)


@router.callback_query(F.data == "m:toppromo")
async def cb_toppromo(cq: CallbackQuery) -> None:
    async with SessionLocal() as session:
        user = await _ctx(session, cq.from_user.model_dump())
        await set_state(session, user.id, "topup_promo", {})
        await session.commit()
        await cq.answer()
        await cq.message.answer("🎟 Bonus promokod kodini yuboring (bekor qilish uchun /start):")


@router.callback_query(F.data.startswith("m:tpkg:"))
async def cb_topup_package(cq: CallbackQuery, bot: Bot) -> None:
    _, _, idx, promo_id = cq.data.split(":")
    await cq.answer("⏳ Hisob-faktura yaratilmoqda...")
    async with SessionLocal() as session:
        user = await _ctx(session, cq.from_user.model_dump())
        packages = await get_setting(session, "topup_packages") or []
        try:
            package = packages[int(idx)]
        except (ValueError, IndexError):
            await cq.message.answer("Paket topilmadi.")
            return
        promo_code = None
        if int(promo_id):
            promo = await session.get(PromoCode, int(promo_id))
            promo_code = promo.code if promo else None
        try:
            result = await start_topup(session, user, package, bot, promo_code=promo_code)
        except Exception as exc:  # noqa: BLE001
            await cq.message.answer(f"❌ {exc}")
            return
    await cq.message.answer(
        f"⭐ <b>To'lovni yakunlang</b>\n\n{_fmt(result['amount_som'])} so'm"
        + (f" + {_fmt(result['bonus_som'])} so'm bonus" if result["bonus_som"] else "")
        + f"\nTo'lov: <b>{result['stars']} Stars</b>\n\nTo'lovdan keyin balans avtomatik to'ladi.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [inline_button(f"⭐ {result['stars']} Stars to'lash", url=result["invoice_url"])],
        ]),
    )


@router.callback_query(F.data == "m:payhist")
async def cb_payhist(cq: CallbackQuery) -> None:
    await cq.answer()
    async with SessionLocal() as session:
        user = await _ctx(session, cq.from_user.model_dump())
        payments = (await session.execute(
            __import__("sqlalchemy").select(Payment).where(Payment.user_id == user.id).order_by(Payment.created_at.desc()).limit(10)
        )).scalars().all()
        txs = (await session.execute(
            __import__("sqlalchemy").select(Transaction).where(Transaction.user_id == user.id).order_by(Transaction.created_at.desc()).limit(10)
        )).scalars().all()
        lines = ["🧾 <b>To'lov va tranzaksiya tarixi</b>\n", "<b>To'lovlar:</b>"]
        if not payments:
            lines.append("Hozircha to'lovlar yo'q.")
        for p in payments:
            lines.append(f"#{p.id} · {_fmt(p.amount_som)} so'm · {p.status} · {p.purpose}")
        lines.append("\n<b>Tranzaksiyalar:</b>")
        if not txs:
            lines.append("Hozircha tranzaksiyalar yo'q.")
        for t in txs:
            sign = "+" if t.amount >= 0 else "−"
            lines.append(f"{sign}{_fmt(abs(t.amount))} so'm · {t.type} · {escape(t.description[:60])}")
        await _safe_edit(cq, "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=[[inline_button("⬅️ Hisobim", callback_data="m:account")]]))


@router.callback_query(F.data == "m:profile")
async def cb_profile(cq: CallbackQuery) -> None:
    await cq.answer()
    async with SessionLocal() as session:
        user = await _ctx(session, cq.from_user.model_dump())
        await _send_profile(session, cq.message, user) if False else None
        await _safe_edit(cq, "👤 Profil ma'lumotlari yangilandi. Pastdagi <b>👤 Profil</b> tugmasini qayta bosing.")


@router.callback_query(F.data == "m:ref")
async def cb_ref(cq: CallbackQuery) -> None:
    await cq.answer()
    async with SessionLocal() as session:
        user = await _ctx(session, cq.from_user.model_dump())
        username = await get_setting(session, "maker_username")
        stats = await referral_stats(session, MAKER_SCOPE, user, username, None)
        link = stats["link"] or "Bot ishga tushgach havola paydo bo'ladi"
        text = (
            "💰 <b>Referal orqali pul ishlash</b>\n\n"
            f"🔗 Shaxsiy havolangiz:\n<code>{escape(link)}</code>\n\n"
            f"👥 Taklif qilinganlar: <b>{stats['invited_count']} ta</b>\n"
            f"💵 Jami daromad: <b>{_fmt(stats['total_earned'])} so'm</b>\n"
            f"⏳ Kutilayotgan daromad: <b>{_fmt(stats['pending'])} so'm</b>\n"
            f"✅ Balansga qo'shilgan: <b>{_fmt(stats['available'])} so'm</b>\n"
            f"📊 Reyting: <b>{stats['rating']}-o'rin</b> ({stats['rating_total']} ta referal egasi ichida)\n"
            f"📈 Komissiya: <b>{stats['percent']}%</b>\n\n"
            "Daromad ichki balansga qo'shiladi va xizmatlar hamda obunalarga ishlatiladi. "
            "Pul yechish funksiyasi mavjud emas.\n"
            "Hisobga qo'shilish muddati: " + f"{stats['hold_hours']} soat."
        )
        await _safe_edit(cq, text, InlineKeyboardMarkup(inline_keyboard=[
            [inline_button("📊 To'liq statistika", web_app=get_settings().app_url("maker") + "?page=referral")],
            [inline_button("⬅️ Profilga qaytish", callback_data="m:backprofile")],
        ]))


@router.callback_query(F.data == "m:backprofile")
async def cb_backprofile(cq: CallbackQuery) -> None:
    await cq.answer()
    await _safe_edit(cq, "👤 Profil bo'limi pastdagi <b>👤 Profil</b> tugmasida.")


@router.callback_query(F.data == "m:help")
async def cb_help(cq: CallbackQuery) -> None:
    await cq.answer()
    await _safe_edit(
        cq,
        "🆘 <b>Yordam</b>\n\n"
        "• Bot yaratish uchun @BotFather'dan token oling.\n"
        "• Har bir bot uchun Mini App avtomatik ulanadi.\n"
        "• Obuna 30 kunlik, birinchi bot 7 kun bepul.\n"
        "• Majburiy obuna, promokod va buyurtmalar kanallarini botning Admin bo'limida sozlang.\n"
        "• Referal daromadi faqat Profil ichida.\n\n"
        "Muammo bo'lsa, adminga murojaat qiling.",
        InlineKeyboardMarkup(inline_keyboard=[[inline_button("✉️ Adminga murojaat", callback_data="m:support")]]),
    )


@router.callback_query(F.data == "m:support")
async def cb_support(cq: CallbackQuery) -> None:
    async with SessionLocal() as session:
        user = await _ctx(session, cq.from_user.model_dump())
        await set_state(session, user.id, "support_new", {})
        await session.commit()
        await cq.answer()
        await cq.message.answer(
            "✉️ <b>Adminga murojaat</b>\n\nXabaringizni bitta xabar qilib yozib yuboring. "
            "Admin javobi shu chatga qaytadi. Barcha yozishmalar tarixda saqlanadi.\n\nBekor qilish: /start"
        )


# ----------------------------- admin reply callback -----------------------------
@router.callback_query(F.data.startswith("adm:reply:"))
async def cb_admin_reply(cq: CallbackQuery) -> None:
    ticket_id = int(cq.data.split(":")[2])
    async with SessionLocal() as session:
        user = await _ctx(session, cq.from_user.model_dump())
        if not await is_admin_user(session, user):
            await cq.answer("⛔ Ruxsat yo'q", show_alert=True)
            return
        ticket = await session.get(SupportTicket, ticket_id)
        if ticket is None:
            await cq.answer("Murojaat topilmadi", show_alert=True)
            return
        await set_state(session, user.id, "admin_reply", {"ticket_id": ticket_id})
        await session.commit()
        await cq.answer()
        await cq.message.answer(f"✉️ #{ticket_id} murojaatga javobingizni yozib yuboring (bekor: /start).")


# ----------------------------- state text handlers -----------------------------
@router.message(F.text)
async def text_router(message: Message, bot: Bot) -> None:
    tg_user = message.from_user.model_dump()
    text = (message.text or "").strip()
    async with SessionLocal() as session:
        user, _ = await ensure_user(session, tg_user)
        if user.is_blocked:
            await message.answer("🚫 Hisobingiz bloklangan.")
            return
        row = await get_state(session, user.id)
        state = row.state if row else ""
        data = dict(row.data or {}) if row else {}

        if text in MAKER_MENU_LABELS:
            await clear_state(session, user.id)
            await session.commit()
            # Re-dispatch through the same handlers by calling directly.
            if text == MENU_CREATE:
                await menu_create(message, bot)
            elif text == MENU_MYBOTS:
                await menu_mybots(message)
            elif text == MENU_ACCOUNT:
                await menu_account(message)
            else:
                await menu_profile(message)
            return

        if not state:
            await message.answer("Kerakli bo'limni pastdagi menyudan tanlang 👇", reply_markup=maker_main_kb())
            return

        if state == "support_new":
            ticket, _ = await create_support_ticket(session, user, text)
            await clear_state(session, user.id)
            await session.commit()
            await message.answer(f"✅ Murojaatingiz qabul qilindi (#{ticket.id}). Admin javobi shu chatga keladi.", reply_markup=maker_main_kb())
            await _notify_admins_ticket(bot, session, ticket, user, text)
            return

        if state == "admin_reply":
            if not await is_admin_user(session, user):
                await clear_state(session, user.id)
                await session.commit()
                await message.answer("⛔ Ruxsat yo'q.")
                return
            ticket = await session.get(SupportTicket, int(data.get("ticket_id", 0)))
            if ticket is None:
                await clear_state(session, user.id)
                await session.commit()
                await message.answer("Murojaat topilmadi.")
                return
            await add_support_message(session, ticket, "admin", text, user.id)
            await clear_state(session, user.id)
            await session.commit()
            target = await session.get(User, ticket.user_id)
            delivered = False
            if target:
                try:
                    await bot.send_message(
                        target.telegram_id,
                        f"✉️ <b>Admindan javob</b> (#{ticket.id})\n\n{escape(text)}",
                    )
                    delivered = True
                except Exception as exc:  # noqa: BLE001
                    log.warning("Support reply delivery failed ticket=%s: %s", ticket.id, exc)
            await message.answer(
                f"✅ Javob saqlandi (#{ticket.id})." + (" Foydalanuvchiga yuborildi." if delivered else " Foydalanuvchiga yuborib bo'lmadi."),
                reply_markup=maker_main_kb(),
            )
            return

        if state == "create_promo":
            draft = await session.get(BotDraft, int(data.get("draft_id", 0)))
            if draft is None or draft.user_id != user.id or draft.status == "completed":
                await clear_state(session, user.id)
                await session.commit()
                await message.answer("Loyiha topilmadi.")
                return
            try:
                await bot_factory.apply_promo_to_draft(session, draft, text, user)
                await session.commit()
                base = await session.get(BotType, draft.bot_type)
                await clear_state(session, user.id)
                await session.commit()
                await message.answer("✅ Promokod qo'llandi!")
                await message.answer(*await _show_draft_payment(session, draft, base))
            except Exception as exc:  # noqa: BLE001
                await session.rollback()
                await message.answer(f"❌ {exc}\n\nBoshqa kod yuboring yoki /start bosing.")
            return

        if state == "renew_promo":
            bot_row = await _get_owned_bot(session, user, int(data.get("bot_id", 0)))
            if bot_row is None:
                await clear_state(session, user.id)
                await session.commit()
                await message.answer("Bot topilmadi.")
                return
            try:
                from app.services.common import validate_promo
                promo = await validate_promo(session, MAKER_SCOPE, text, user.id, "subscription")
                await clear_state(session, user.id)
                await session.commit()
                await message.answer("✅ Promokod qo'llandi!")
                await message.answer(*await _renew_screen(session, bot_row, promo.id))
            except Exception as exc:  # noqa: BLE001
                await session.rollback()
                await message.answer(f"❌ {exc}\n\nBoshqa kod yuboring yoki /start bosing.")
            return

        if state == "topup_promo":
            try:
                from app.services.common import validate_promo
                promo = await validate_promo(session, MAKER_SCOPE, text, user.id, "topup")
                await clear_state(session, user.id)
                await session.commit()
                packages = await get_setting(session, "topup_packages") or []
                rows = []
                for i, p in enumerate(packages):
                    _, extra = __import__("app.services.common", fromlist=["promo_effect"]).promo_effect(promo, int(p["som"]), "topup")
                    rows.append([inline_button(
                        f"💳 {_fmt(p['som'])} so'm" + (f" +{_fmt(int(p.get('bonus', 0)) + extra)} bonus" if (int(p.get('bonus', 0)) + extra) else "") + f" · {p['stars']} ⭐",
                        callback_data=f"m:tpkg:{i}:{promo.id}",
                    )])
                await message.answer(
                    f"🎟 Promokod <code>{promo.code}</code> qabul qilindi: {promo_description(promo)}.\nPaketni tanlang:",
                    reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
                )
            except Exception as exc:  # noqa: BLE001
                await session.rollback()
                await message.answer(f"❌ {exc}\n\nBoshqa kod yuboring yoki /start bosing.")
            return

        # ---------- bot creation dialogue ----------
        if state == "create_token":
            from app.services.bot_factory import BotCreationError, validate_bot_token
            try:
                me = await validate_bot_token(text)
                hashed = token_hash(text)
                if await bot_factory.token_in_use(session, hashed):
                    raise BotCreationError("Bu token allaqachon boshqa botga ulangan.")
                username_taken = (await session.execute(
                    __import__("sqlalchemy").select(BotInstance.id).where(
                        BotInstance.username == me["username"].lower(), BotInstance.deleted_at.is_(None))
                )).first()
                if username_taken:
                    raise BotCreationError("Bu bot allaqachon tizimda mavjud.")
                data.update({
                    "token_encrypted": encrypt_text(text), "token_hash": hashed,
                    "telegram_bot_id": me["id"], "username": me["username"].lower(),
                    "first_name": me.get("first_name") or "",
                })
                await set_state(session, user.id, "create_name", data)
                await session.commit()
                await message.answer(
                    f"✅ Token tasdiqlandi: @{me['username']}\n\n2️⃣ Endi bot uchun <b>nomi</b> kiriting:",
                )
            except Exception as exc:  # noqa: BLE001
                await message.answer(f"❌ {exc}\n\nTokenni qayta yuboring yoki /start bosing.")
            return

        if state == "create_name":
            if len(text) < 2 or len(text) > 64:
                await message.answer("Bot nomi 2-64 belgidan iborat bo'lsin. Qayta kiriting:")
                return
            data["name"] = text
            await set_state(session, user.id, "create_desc", data)
            await session.commit()
            await message.answer("3️⃣ Bot <b>tavsifini</b> kiriting (yoki /skip):")
            return

        if state == "create_desc":
            data["description"] = "" if text == "/skip" else text[:2000]
            await set_state(session, user.id, "create_start", data)
            await session.commit()
            await message.answer("4️⃣ <b>Start xabarini</b> kiriting (yoki /skip — standart xabar ishlatiladi):")
            return

        if state == "create_start":
            data["start_message"] = "" if text == "/skip" else text[:2000]
            await set_state(session, user.id, "create_buttons", data)
            await session.commit()
            await message.answer(
                "5️⃣ <b>Tugmalarni</b> kiriting. Har bir qatorda bitta tugma:\n"
                "<code>Tugma nomi - https://havola.uz</code>\n\n"
                "Tugmalar kerak bo'lmasa /skip yuboring."
            )
            return

        if state == "create_buttons":
            try:
                buttons = [] if text == "/skip" else bot_factory.normalize_buttons(text)
                draft = await bot_factory.create_draft(
                    session, user, data["bot_type"], None, data.get("name", ""), data.get("description", ""),
                    data.get("start_message", ""), buttons,
                    me={"id": data.get("telegram_bot_id"), "username": data.get("username"),
                        "first_name": data.get("first_name", "")},
                    token_encrypted=data["token_encrypted"], hashed=data["token_hash"],
                )
                await clear_state(session, user.id)
                await session.commit()
            except Exception as exc:  # noqa: BLE001
                await session.rollback()
                await message.answer(f"❌ {exc}\n\nQayta kiriting yoki /skip yuboring.")
                return
            base = await session.get(BotType, draft.bot_type)
            if draft.is_trial:
                try:
                    bot_row = await bot_factory.finalize_draft(session, draft)
                except Exception as exc:  # noqa: BLE001
                    await message.answer(f"❌ Botni ishga tushirishda xatolik: {exc}")
                    return
                await message.answer(
                    f"🎉 <b>{escape(bot_row.name)}</b> boti 7 kunlik bepul sinov bilan ishga tushdi!\n\n"
                    f"🔗 @{bot_row.username}\n🚀 Mini App: {bot_public(bot_row)['mini_app_url']}\n"
                    f"📅 Sinov tugashi: {as_utc(bot_row.subscription_end).strftime('%d.%m.%Y %H:%M')}\n\n"
                    "Botni @%s da ochib /start bosing." % bot_row.username,
                    reply_markup=maker_main_kb(),
                )
            else:
                await message.answer("✅ Loyiha tayyor! To'lov usulini tanlang:", reply_markup=maker_main_kb())
                await message.answer(*await _show_draft_payment(session, draft, base))
            return

        await message.answer("Kerakli bo'limni pastdagi menyudan tanlang 👇", reply_markup=maker_main_kb())
