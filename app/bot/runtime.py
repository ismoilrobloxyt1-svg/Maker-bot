import asyncio
import contextlib
import logging
from dataclasses import dataclass

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand, MenuButtonWebApp, WebAppInfo
from sqlalchemy import select, update

from app.bot.child import build_child_router
from app.bot.maker import router as maker_router
from app.config import get_settings
from app.constants import TYPE_TO_SLUG
from app.database import SessionLocal
from app.models import BotDraft, BotInstance, ReferralCommission, User, utcnow
from app.security import decrypt_text
from app.services.common import as_utc, get_setting, set_setting

log = logging.getLogger(__name__)


@dataclass
class InstanceHandle:
    bot: Bot
    dp: Dispatcher
    task: asyncio.Task


class BotRuntime:
    def __init__(self) -> None:
        self.maker_bot: Bot | None = None
        self.maker_dp: Dispatcher | None = None
        self.maker_task: asyncio.Task | None = None
        self.instances: dict[int, InstanceHandle] = {}
        self.locks: dict[int, asyncio.Lock] = {}
        self.scheduler_task: asyncio.Task | None = None
        self._maker_lock = asyncio.Lock()

    def _lock(self, bot_id: int) -> asyncio.Lock:
        if bot_id not in self.locks:
            self.locks[bot_id] = asyncio.Lock()
        return self.locks[bot_id]

    def get_maker_bot(self) -> Bot | None:
        return self.maker_bot

    def get_instance_bot(self, bot_id: int) -> Bot | None:
        handle = self.instances.get(bot_id)
        return handle.bot if handle else None

    def app_url_for(self, row: BotInstance) -> str:
        return get_settings().app_url(TYPE_TO_SLUG.get(row.bot_type, "game"), row.id)

    def build_bot_from_row(self, row: BotInstance) -> Bot:
        token = decrypt_text(row.token_encrypted)
        return Bot(token=token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))

    async def _configure_menu(self, bot: Bot, text: str, url: str, commands: list[BotCommand]) -> None:
        try:
            await bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(text=text, web_app=WebAppInfo(url=url))
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("set_chat_menu_button failed: %s", exc)
        try:
            await bot.set_my_commands(commands)
        except Exception as exc:  # noqa: BLE001
            log.warning("set_my_commands failed: %s", exc)

    async def _run_polling(self, label: str, bot_id: int | None, dp: Dispatcher, bot: Bot) -> None:
        try:
            await dp.start_polling(bot, handle_signals=False, close_bot_session=True)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("Polling crashed for %s: %s", label, exc)
            if bot_id is not None:
                handle = self.instances.get(bot_id)
                if handle is not None and handle.task is asyncio.current_task():
                    try:
                        async with SessionLocal() as session:
                            row = await session.get(BotInstance, bot_id)
                            if row is not None and row.status == "running":
                                row.status = "error"
                                row.status_note = f"Polling xatosi: {str(exc)[:250]}"
                                await session.commit()
                    except Exception:  # noqa: BLE001
                        pass

    # ----------------------------- Maker bot -----------------------------
    async def start_maker(self) -> bool:
        settings = get_settings()
        if settings.disable_bots:
            log.info("Bots disabled by DISABLE_BOTS")
            return False
        if not settings.bot_token:
            log.error("BOT_TOKEN is not set; Maker bot is not running")
            return False
        async with self._maker_lock:
            if self.maker_bot is not None:
                return True
            bot = Bot(token=settings.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
            try:
                me = await bot.get_me()
            except Exception as exc:  # noqa: BLE001
                log.error("Maker bot token invalid: %s", exc)
                await bot.session.close()
                return False
            dp = Dispatcher()
            dp.include_router(maker_router)
            await self._configure_menu(
                bot, "🚀 Maker Mini App", settings.app_url("maker"),
                [BotCommand(command="start", description="Boshlash"),
                 BotCommand(command="help", description="Yordam"),
                 BotCommand(command="admin", description="Admin panel")],
            )
            async with SessionLocal() as session:
                await set_setting(session, "maker_username", me.username)
                await session.commit()
            self.maker_bot = bot
            self.maker_dp = dp
            self.maker_task = asyncio.create_task(self._run_polling("maker", None, dp, bot))
            log.info("Maker bot started as @%s", me.username)
            return True

    async def stop_maker(self) -> None:
        async with self._maker_lock:
            task, bot = self.maker_task, self.maker_bot
            self.maker_task = None
            self.maker_bot = None
            self.maker_dp = None
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
            if bot is not None:
                with contextlib.suppress(Exception):
                    await bot.session.close()

    # ----------------------------- child bots -----------------------------
    async def start_instance(self, bot_id: int, row: BotInstance | None = None) -> tuple[bool, str | None]:
        async with self._lock(bot_id):
            existing = self.instances.get(bot_id)
            if existing is not None and not existing.task.done():
                return True, None
            if existing is not None:
                self.instances.pop(bot_id, None)
            if row is None:
                async with SessionLocal() as session:
                    row = await session.get(BotInstance, bot_id)
            if row is None or row.deleted_at is not None or not row.token_encrypted:
                return False, "Bot topilmadi yoki o'chirilgan"
            try:
                token = decrypt_text(row.token_encrypted)
            except Exception as exc:  # noqa: BLE001
                log.error("Cannot decrypt token for bot %s: %s", bot_id, exc)
                await self._mark_error(bot_id, "Token shifrini ochib bo'lmadi. TOKEN_ENCRYPTION_KEY ni tekshiring.")
                return False, "Token shifrini ochib bo'lmadi"
            bot = Bot(token=token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
            try:
                await bot.get_me()
            except Exception as exc:  # noqa: BLE001
                with contextlib.suppress(Exception):
                    await bot.session.close()
                log.error("Child bot %s token check failed: %s", bot_id, exc)
                await self._mark_error(bot_id, "Telegram tokenini tekshirib bo'lmadi")
                return False, "Telegram tokenini tekshirib bo'lmadi"
            dp = Dispatcher()
            dp.include_router(build_child_router(bot_id))
            url = self.app_url_for(row)
            await self._configure_menu(
                bot, "🚀 Mini App", url,
                [BotCommand(command="start", description="Boshlash"),
                 BotCommand(command="app", description="Mini App"),
                 BotCommand(command="help", description="Yordam")],
            )
            task = asyncio.create_task(self._run_polling(f"bot:{bot_id}", bot_id, dp, bot))
            self.instances[bot_id] = InstanceHandle(bot=bot, dp=dp, task=task)
            async with SessionLocal() as session:
                fresh = await session.get(BotInstance, bot_id)
                if fresh is not None:
                    fresh.last_started_at = utcnow()
                    if fresh.status == "error":
                        fresh.status = "running"
                        fresh.status_note = None
                    await session.commit()
            log.info("Started bot instance %s (@%s)", bot_id, row.username)
            return True, None

    async def _mark_error(self, bot_id: int, note: str) -> None:
        try:
            async with SessionLocal() as session:
                row = await session.get(BotInstance, bot_id)
                if row is not None and row.status == "running":
                    row.status = "error"
                    row.status_note = note
                    await session.commit()
        except Exception:  # noqa: BLE001
            log.exception("Could not mark bot %s as error", bot_id)

    async def stop_instance(self, bot_id: int) -> None:
        async with self._lock(bot_id):
            handle = self.instances.pop(bot_id, None)
            if handle is None:
                return
            handle.task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await handle.task
            with contextlib.suppress(Exception):
                await handle.bot.session.close()
            log.info("Stopped bot instance %s", bot_id)

    async def ensure_instance(self, bot_id: int) -> tuple[bool, str | None]:
        """Start the bot if it should run, stop it otherwise. Never raises."""
        try:
            async with SessionLocal() as session:
                row = await session.get(BotInstance, bot_id)
                if row is None or row.deleted_at is not None:
                    await self.stop_instance(bot_id)
                    return False, "Bot topilmadi"
                if row.status != "running":
                    await self.stop_instance(bot_id)
                    return False, None
                if row.subscription_end is None or as_utc(row.subscription_end) <= utcnow():
                    await self.stop_instance(bot_id)
                    row.status = "expired"
                    row.status_note = "Obuna muddati tugagan"
                    await session.commit()
                    return False, "Obuna muddati tugagan"
                row = row
                return await self.start_instance(bot_id, row=row)
        except Exception as exc:  # noqa: BLE001
            log.exception("ensure_instance failed bot=%s: %s", bot_id, exc)
            return False, str(exc)

    async def load_instances(self) -> None:
        settings = get_settings()
        if settings.disable_bots or not settings.bot_token:
            return
        async with SessionLocal() as session:
            rows = (await session.execute(
                select(BotInstance).where(BotInstance.status == "running", BotInstance.deleted_at.is_(None))
            )).scalars().all()
        started = 0
        for row in rows:
            ok, _ = await self.ensure_instance(row.id)
            started += 1 if ok else 0
        log.info("Loaded %s/%s bot instances", started, len(rows))

    async def stop_all(self) -> None:
        for bot_id in list(self.instances.keys()):
            await self.stop_instance(bot_id)

    # ----------------------------- scheduler -----------------------------
    def start_scheduler(self) -> None:
        if self.scheduler_task is None:
            self.scheduler_task = asyncio.create_task(self._scheduler_loop())

    async def stop_scheduler(self) -> None:
        if self.scheduler_task is not None:
            self.scheduler_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self.scheduler_task
            self.scheduler_task = None

    async def _scheduler_loop(self) -> None:
        interval = max(15, get_settings().scheduler_interval)
        while True:
            try:
                await self.run_maintenance()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                log.exception("Scheduler iteration failed")
            await asyncio.sleep(interval)

    async def run_maintenance(self) -> None:
        from app.services.common import release_due_commissions
        from app.services.smm import sync_smm_orders

        # 1) Expire subscriptions
        async with SessionLocal() as session:
            now = utcnow()
            rows = (await session.execute(
                select(BotInstance).where(
                    BotInstance.status == "running", BotInstance.deleted_at.is_(None),
                    BotInstance.subscription_end.is_not(None), BotInstance.subscription_end <= now,
                )
            )).scalars().all()
            for row in rows:
                await self.stop_instance(row.id)
                row.status = "expired"
                row.status_note = "Obuna muddati tugagan. Yangilang va bot qayta ishga tushadi."
                row.last_expiry_notice = now
                await session.commit()
                await self._notify_expired(row)

        # 2) Release pending referral commissions
        async with SessionLocal() as session:
            await release_due_commissions(session)

        # 3) Sync SMM orders
        async with SessionLocal() as session:
            try:
                await sync_smm_orders(session)
            except Exception as exc:  # noqa: BLE001
                log.warning("SMM sync failed: %s", exc)

        # 4) Cleanup stale drafts (tokens removed)
        async with SessionLocal() as session:
            now = utcnow()
            drafts = (await session.execute(
                select(BotDraft).where(
                    BotDraft.status.in_(["draft", "awaiting_payment"]),
                    BotDraft.expires_at.is_not(None), BotDraft.expires_at <= now,
                )
            )).scalars().all()
            for draft in drafts:
                draft.status = "canceled"
                draft.token_encrypted = ""
                draft.token_hash = ""
            if drafts:
                await session.commit()

    async def _notify_expired(self, row: BotInstance) -> None:
        bot = self.maker_bot
        if bot is None:
            return
        try:
            async with SessionLocal() as session:
                owner = await session.get(User, row.owner_id)
                if owner is None:
                    return
                await bot.send_message(
                    owner.telegram_id,
                    f"🔴 <b>{row.name}</b> botining obunasi tugadi va bot vaqtincha to'xtatildi.\n\n"
                    "🔄 «Mening botlarim» → bot → «Obunani yangilash» orqali to'lov qiling. "
                    "To'lovdan keyin bot avtomatik qayta ishga tushadi."
                )
        except Exception as exc:  # noqa: BLE001
            log.warning("Expiry notification failed bot=%s: %s", row.id, exc)


runtime = BotRuntime()
