import logging
import re
from html import escape

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from app.bot.keyboards import (
    CHILD_PROFILE, buttons_kb, child_main_kb, inline_button, subscription_gate_kb,
)
from app.config import get_settings
from app.constants import BOT_TYPES, TYPE_TO_SLUG
from app.database import SessionLocal
from app.models import (
    AIConversation, AIMessage, BotInstance, Contest, ContestInvite, ContestParticipant,
    Movie, MovieFavorite, User, utcnow,
)
from app.services import ai as ai_service
from app.services.common import (
    all_settings, as_utc, bind_referral, bot_scope, check_mandatory_subscription,
    clear_subscription_cache, ensure_scope_member, ensure_user, get_setting, iso,
    is_admin_user, iso as _iso,
)
from app.services.orders import process_child_successful_payment
from app.services.payments import handle_pre_checkout

log = logging.getLogger(__name__)
CONTEST_RE = re.compile(r"^c(\d+)r([A-Za-z0-9]+)$")
MOVIE_RE = re.compile(r"^movie_(\d+)$")


def build_child_router(bot_id: int) -> Router:
    router = Router(name=f"child-{bot_id}")

    async def _row(session) -> BotInstance | None:
        row = await session.get(BotInstance, bot_id)
        if row is None or row.deleted_at is not None:
            return None
        return row

    def _start_text(row: BotInstance, user: User) -> str:
        if row.bot_type == "builder":
            conf = (row.settings or {}).get("builder", {})
            return conf.get("start_message") or f"👋 {row.name} ga xush kelibsiz!"
        type_name = BOT_TYPES.get(row.bot_type, {}).get("name", "Bot")
        base = row.start_message or f"👋 <b>{escape(row.name)}</b> ga xush kelibsiz!\n\n{type_name} imkoniyatlari Mini App ichida."
        return base

    async def _welcome(session, bot: Bot, chat_id: int, row: BotInstance, user: User, note: str = "") -> None:
        text = _start_text(row, user)
        if note:
            text = text + "\n\n" + note
        slug = TYPE_TO_SLUG.get(row.bot_type, "game")
        app_url = get_settings().app_url(slug, row.id)
        inline_buttons = []
        conf = (row.settings or {}).get("builder", {}) if row.bot_type == "builder" else {}
        source_buttons = conf.get("buttons", []) if row.bot_type == "builder" else (row.buttons or [])
        kb = buttons_kb(source_buttons)
        main_kb = child_main_kb(app_url)
        photo = conf.get("image_url") if row.bot_type == "builder" else None
        try:
            if photo and photo.startswith(("http://", "https://")):
                short_caption = re.sub(r"<[^>]+>", "", text)[:1000]
                await bot.send_photo(chat_id, photo=photo, caption=short_caption, reply_markup=kb,
                                     parse_mode=None)
                await bot.send_message(chat_id, "🚀 Mini App va Profil tugmalari:", reply_markup=main_kb)
                return
            if kb is not None:
                await bot.send_message(chat_id, text, reply_markup=kb)
                await bot.send_message(chat_id, "🚀 Mini App va Profil tugmalari:", reply_markup=main_kb)
            else:
                await bot.send_message(chat_id, text, reply_markup=main_kb)
        except Exception as exc:  # noqa: BLE001
            log.warning("Welcome send failed bot=%s: %s", bot_id, exc)
            try:
                await bot.send_message(chat_id, f"👋 {row.name}", reply_markup=main_kb)
            except Exception:  # noqa: BLE001
                pass

    async def _gate(session, bot: Bot, chat_id: int, row: BotInstance, user: User, payload: str) -> bool:
        """Return True if subscribed, else send gate and return False."""
        missing = await check_mandatory_subscription(session, bot_scope(row.id), bot, user.telegram_id)
        if not missing:
            return True
        cb_payload = (payload or "none")[:38]
        await bot.send_message(
            chat_id,
            "📢 <b>Majburiy obuna</b>\n\nBotdan foydalanish uchun quyidagi kanallarga obuna bo'ling, "
            "so'ng «Obunani tekshirish» tugmasini bosing.",
            reply_markup=subscription_gate_kb(missing, f"sub:check:{row.id}:{cb_payload}"),
        )
        return False

    async def _send_movie(session, bot: Bot, chat_id: int, row: BotInstance, movie_id: int) -> bool:
        movie = await session.get(Movie, movie_id)
        if movie is None or movie.bot_id != row.id or not movie.active:
            await bot.send_message(chat_id, "🎬 Kino topilmadi yoki mavjud emas.")
            return False
        if not movie.rights_confirmed:
            await bot.send_message(chat_id, "⚠️ Bu kontent uchun tarqatish huquqi tasdiqlanmagan.")
            return False
        movie.views = (movie.views or 0) + 1
        await session.commit()
        slug = TYPE_TO_SLUG.get(row.bot_type, "cinema")
        app_url = get_settings().app_url(slug, row.id)
        caption = (
            f"🎬 <b>{escape(movie.title)}</b>"
            + (f" ({movie.year})" if movie.year else "") + "\n"
            + (f"⭐ {movie.rating} · " if movie.rating else "")
            + (f"⏱ {movie.duration}\n" if movie.duration else "\n")
            + f"\n{escape((movie.description or '')[:700])}"
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [inline_button("📂 Kino Mini App", web_app=app_url)],
        ])
        try:
            if movie.telegram_file_id:
                await bot.send_video(chat_id, video=movie.telegram_file_id, caption=caption, reply_markup=kb)
            elif movie.video_url:
                if movie.poster_url:
                    kb2 = InlineKeyboardMarkup(inline_keyboard=[
                        [inline_button("▶️ Tomosha qilish", url=movie.video_url)],
                        [inline_button("📂 Kino Mini App", web_app=app_url)],
                    ])
                    await bot.send_photo(chat_id, photo=movie.poster_url, caption=caption, reply_markup=kb2)
                else:
                    await bot.send_message(
                        chat_id, caption,
                        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                            [inline_button("▶️ Tomosha qilish", url=movie.video_url)],
                            [inline_button("📂 Kino Mini App", web_app=app_url)],
                        ]),
                    )
            else:
                await bot.send_message(chat_id, caption + "\n\nVideo manba biriktirilmagan.", reply_markup=kb)
        except Exception as exc:  # noqa: BLE001
            log.warning("Movie send failed bot=%s movie=%s: %s", row.id, movie.id, exc)
            await bot.send_message(chat_id, caption + "\n\nVideoni Mini App ichida ochib ko'ring.", reply_markup=kb)
        return True

    async def _process_payload(session, row: BotInstance, user: User, payload: str, new_member: bool) -> str:
        payload = (payload or "").strip()
        note = ""
        if payload.startswith("ref_"):
            code = payload[4:]
            edge = await bind_referral(session, bot_scope(row.id), code, user, new_member)
            if edge is not None and row.bot_type == "referral_stars":
                conf = (row.settings or {}).get("stars", {})
                reward = int(conf.get("reward_per_referral", 2) or 0)
                note = f"⭐ Referal qabul qilindi! Taklif qilganingiz uchun +{reward} Stars mukofot yozildi."
            await session.commit()
        elif CONTEST_RE.match(payload):
            m = CONTEST_RE.match(payload)
            contest_id, code = int(m.group(1)), m.group(2)
            contest = await session.get(Contest, contest_id)
            if contest is not None and contest.bot_id == row.id and contest.status == "active" and new_member:
                if contest.ends_at is None or as_utc(contest.ends_at) > utcnow():
                    referrer = (await session.execute(
                        __import__("sqlalchemy").select(User).where(User.referral_code == code)
                    )).scalar_one_or_none()
                    if referrer is not None and referrer.id != user.id:
                        exists = (await session.execute(
                            __import__("sqlalchemy").select(ContestInvite.id).where(
                                ContestInvite.contest_id == contest_id, ContestInvite.referred_id == user.id)
                        )).first()
                        if not exists:
                            session.add(ContestInvite(contest_id=contest_id, referrer_id=referrer.id, referred_id=user.id))
                            part = (await session.execute(
                                __import__("sqlalchemy").select(ContestParticipant).where(
                                    ContestParticipant.contest_id == contest_id, ContestParticipant.user_id == referrer.id)
                            )).scalar_one_or_none()
                            if part is not None:
                                part.entries = (part.entries or 1) + 1
                            await session.commit()
                            note = (
                                f"🏆 <b>{escape(contest.title)}</b> konkursiga taklif bilan keldingiz!\n"
                                f"Do'stingizga qo'shimcha imkoniyat qo'shildi. Siz ham konkursda qatnashing!"
                            )
        return note

    @router.message(CommandStart())
    async def cmd_start(message: Message, command: CommandObject, bot: Bot) -> None:
        payload = (command.args or "").strip()
        async with SessionLocal() as session:
            row = await _row(session)
            if row is None:
                return
            user, _ = await ensure_user(session, message.from_user.model_dump())
            if user.is_blocked:
                await message.answer("🚫 Hisobingiz bloklangan.")
                return
            member, created = await ensure_scope_member(session, bot_scope(row.id), user.id)
            await session.commit()
            settings_data = await all_settings(session)
            if settings_data.get("maintenance_mode") and not await is_admin_user(session, user) and user.id != row.owner_id:
                await message.answer(settings_data.get("maintenance_text") or "🛠 Texnik ish olib borilmoqda.")
                return
            if not await _gate(session, bot, message.chat.id, row, user, payload):
                return
            note = await _process_payload(session, row, user, payload, created)
            movie_match = MOVIE_RE.match(payload)
            if movie_match and row.bot_type == "cinema":
                sent = await _send_movie(session, bot, message.chat.id, row, int(movie_match.group(1)))
                if sent or note:
                    await _welcome(session, bot, message.chat.id, row, user, note)
                else:
                    await _welcome(session, bot, message.chat.id, row, user, note)
                return
            await _welcome(session, bot, message.chat.id, row, user, note)

    @router.callback_query(F.data.startswith("sub:check:"))
    async def cb_sub_check(cq: CallbackQuery, bot: Bot) -> None:
        parts = cq.data.split(":", 3)
        if len(parts) < 4:
            await cq.answer("Noto'g'ri tugma", show_alert=True)
            return
        try:
            target_bot_id = int(parts[2])
        except ValueError:
            target_bot_id = -1
        payload = "" if parts[3] == "none" else parts[3]
        if target_bot_id != bot_id:
            await cq.answer("Bu tugma boshqa botga tegishli", show_alert=True)
            return
        async with SessionLocal() as session:
            row = await _row(session)
            if row is None:
                await cq.answer("Bot mavjud emas", show_alert=True)
                return
            user, _ = await ensure_user(session, cq.from_user.model_dump())
            if user.is_blocked:
                await cq.answer("Hisobingiz bloklangan", show_alert=True)
                return
            member, _ = await ensure_scope_member(session, bot_scope(row.id), user.id)
            await session.commit()
            missing = await check_mandatory_subscription(
                session, bot_scope(row.id), bot, user.telegram_id, use_cache=False)
            if missing:
                await cq.answer("❌ Siz hali barcha kanallarga obuna emassiz.", show_alert=True)
                cb_payload = (payload or "none")[:38]
                try:
                    await cq.message.edit_text(
                        "📢 <b>Majburiy obuna</b>\n\nKanallarga obuna bo'lib, qayta tekshiring.",
                        reply_markup=subscription_gate_kb(missing, f"sub:check:{row.id}:{cb_payload}"),
                    )
                except Exception:  # noqa: BLE001
                    pass
                return
            first = as_utc(member.first_seen_at)
            from datetime import timedelta
            recent = bool(first and first >= utcnow() - timedelta(minutes=15))
            note = await _process_payload(session, row, user, payload, recent)
            await cq.answer("✅ Obuna tasdiqlandi")
            try:
                await cq.message.edit_text("✅ Obunangiz tasdiqlandi. Botdan foydalanishingiz mumkin.")
            except Exception:  # noqa: BLE001
                pass
            movie_match = MOVIE_RE.match(payload)
            if movie_match and row.bot_type == "cinema":
                await _send_movie(session, bot, cq.message.chat.id, row, int(movie_match.group(1)))
            await _welcome(session, bot, cq.message.chat.id, row, user, note)

    @router.message(Command("app"))
    async def cmd_app(message: Message) -> None:
        async with SessionLocal() as session:
            row = await _row(session)
            if row is None:
                return
            slug = TYPE_TO_SLUG.get(row.bot_type, "game")
            url = get_settings().app_url(slug, row.id)
            await message.answer(
                "🚀 <b>Mini App</b>",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[inline_button("🚀 Mini App'ni ochish", web_app=url)]]),
            )

    @router.message(Command("help"))
    async def cmd_help(message: Message) -> None:
        async with SessionLocal() as session:
            row = await _row(session)
            if row is None:
                return
            type_name = BOT_TYPES.get(row.bot_type, {}).get("name", "Bot")
            await message.answer(
                f"🆘 <b>{type_name} yordam</b>\n\n"
                "Barcha funksiyalar 🚀 <b>Mini App</b> ichida. Pastdagi tugma orqali oching.\n"
                "👤 <b>Profil</b> tugmasida referal, statistika va sozlamalar mavjud.\n"
                "Obuna bo'yicha savollar uchun bot egasiga murojaat qiling."
            )

    @router.message(F.text == CHILD_PROFILE)
    async def msg_profile(message: Message) -> None:
        async with SessionLocal() as session:
            row = await _row(session)
            if row is None:
                return
            user, _ = await ensure_user(session, message.from_user.model_dump())
            if user.is_blocked:
                await message.answer("🚫 Hisobingiz bloklangan.")
                return
            slug = TYPE_TO_SLUG.get(row.bot_type, "game")
            settings_obj = get_settings()
            ref_url = settings_obj.app_url(slug, row.id) + "&page=referral"
            prof_url = settings_obj.app_url(slug, row.id) + "&page=profile"
            created = as_utc(user.created_at)
            await message.answer(
                "👤 <b>Profil</b>\n\n"
                f"🖼 Ism: <b>{escape(user.first_name or 'Foydalanuvchi')}</b>\n"
                f"🔗 Username: {('@' + user.username) if user.username else '—'}\n"
                f"🆔 Telegram ID: <code>{user.telegram_id}</code>\n"
                f"📅 Ro'yxatdan o'tgan: {created.strftime('%d.%m.%Y') if created else '—'}\n"
                f"🤖 Bot: {escape(row.name)} (@{row.username})\n\n"
                "💰 Referal orqali pul ishlash bo'limi quyida:",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [inline_button("💰 Referal orqali pul ishlash", web_app=ref_url)],
                    [inline_button("📂 Profilni ochish", web_app=prof_url)],
                ]),
            )

    @router.pre_checkout_query()
    async def pre_checkout(query, bot: Bot) -> None:
        async with SessionLocal() as session:
            await handle_pre_checkout(session, query, scope=bot_scope(bot_id))

    @router.message(F.successful_payment)
    async def successful_payment(message: Message, bot: Bot) -> None:
        sp = message.successful_payment
        async with SessionLocal() as session:
            try:
                handled = await process_child_successful_payment(
                    session, bot, sp, sp.invoice_payload, tg_user_id=message.from_user.id)
            except Exception:  # noqa: BLE001
                log.exception("Child payment processing failed bot=%s", bot_id)
                await message.answer("⚠️ To'lov qabul qilindi, lekin amalda xatolik yuz berdi. Bot egasi tekshiradi.")
                return
            if handled:
                await message.answer(
                    f"✅ <b>To'lov qabul qilindi!</b>\n⭐ {sp.total_amount} Stars\n"
                    "Buyurtma holatini Mini App ichida kuzatib boring."
                )

    async def _guard_text(session, bot: Bot, message: Message, row: BotInstance, user: User) -> bool:
        settings_data = await all_settings(session)
        if settings_data.get("maintenance_mode") and not await is_admin_user(session, user) and user.id != row.owner_id:
            await message.answer(settings_data.get("maintenance_text") or "🛠 Texnik ish olib borilmoqda.")
            return False
        return await _gate(session, bot, message.chat.id, row, user, "")

    async def _ai_reply(session, bot: Bot, message: Message, row: BotInstance, user: User) -> None:
        prompt = (message.text or "").strip()
        if not prompt:
            return
        if not ai_service.ai_configured():
            await message.answer("⚙️ AI hozircha sozlanmagan. Bot egasi AI_API_KEY kalitini kiritishi kerak.")
            return
        conv = (await session.execute(
            __import__("sqlalchemy").select(AIConversation).where(
                AIConversation.bot_id == row.id, AIConversation.user_id == user.id,
                AIConversation.mode == "chat").order_by(AIConversation.updated_at.desc())
        )).scalars().first()
        if conv is None or (utcnow() - as_utc(conv.updated_at)).total_seconds() > 3600:
            conv = AIConversation(bot_id=row.id, user_id=user.id, title=prompt[:80], mode="chat")
            session.add(conv)
            await session.flush()
        history_rows = (await session.execute(
            __import__("sqlalchemy").select(AIMessage).where(AIMessage.conversation_id == conv.id)
            .order_by(AIMessage.id.desc()).limit(10)
        )).scalars().all()
        history = [{"role": m.role, "content": m.content} for m in reversed(history_rows)]
        session.add(AIMessage(conversation_id=conv.id, role="user", content=prompt[:8000]))
        conv.updated_at = utcnow()
        await session.commit()
        await bot.send_chat_action(message.chat.id, "typing")
        try:
            answer = await ai_service.chat_completion("chat", prompt, history=history)
        except ai_service.AIError as exc:
            await message.answer(f"⚠️ {exc}")
            return
        session.add(AIMessage(conversation_id=conv.id, role="assistant", content=answer[:12000]))
        await session.commit()
        for i in range(0, len(answer), 3900):
            await message.answer(answer[i:i + 3900], parse_mode=None)

    @router.message(F.text)
    async def any_text(message: Message, bot: Bot) -> None:
        if (message.text or "").startswith("/"):
            await message.answer("Kerakli bo'lim: 🚀 Mini App yoki 👤 Profil.")
            return
        async with SessionLocal() as session:
            row = await _row(session)
            if row is None:
                return
            user, _ = await ensure_user(session, message.from_user.model_dump())
            if user.is_blocked:
                await message.answer("🚫 Hisobingiz bloklangan.")
                return
            await ensure_scope_member(session, bot_scope(row.id), user.id)
            await session.commit()
            if not await _guard_text(session, bot, message, row, user):
                return
            if row.bot_type == "ai":
                await _ai_reply(session, bot, message, row, user)
                return
            if row.bot_type == "builder":
                conf = (row.settings or {}).get("builder", {})
                text_lower = (message.text or "").lower()
                for item in conf.get("auto_replies", []) or []:
                    keyword = str(item.get("keyword", "")).strip().lower()
                    if keyword and keyword in text_lower:
                        await message.answer(str(item.get("reply", ""))[:4000], parse_mode=None)
                        return
                fallback = conf.get("fallback_text") or "Kerakli bo'limni pastdagi 🚀 Mini App tugmasidan oching."
                await message.answer(fallback[:4000], parse_mode=None)
                return
            slug = TYPE_TO_SLUG.get(row.bot_type, "game")
            url = get_settings().app_url(slug, row.id)
            await message.answer(
                "🚀 Barcha funksiyalar Mini App ichida. Quyidagi tugmani bosing:",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[inline_button("🚀 Mini App'ni ochish", web_app=url)]]),
            )

    return router
