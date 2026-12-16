from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from .security import dec
from . import config as C

_cache: dict = {}
main_bot: Bot | None = None

def make(token: str) -> Bot:
    return Bot(token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))

def get_main() -> Bot:
    global main_bot
    if main_bot is None:
        main_bot = make(C.BOT_TOKEN)
    return main_bot

def tenant_bot(row) -> Bot:
    b = _cache.get(row.id)
    if b is None:
        b = _cache[row.id] = make(dec(row.token_enc))
    return b

async def drop(row_id: int):
    b = _cache.pop(row_id, None)
    if b:
        try:
            await b.session.close()
        except Exception:
            pass

async def notify(uid: int, text: str, markup=None):
    try:
        await get_main().send_message(uid, text, reply_markup=markup)
        return True
    except Exception:
        return False
