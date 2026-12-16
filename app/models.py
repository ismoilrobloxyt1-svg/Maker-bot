from datetime import datetime
from sqlalchemy import BigInteger, String, Integer, Boolean, DateTime, Text, JSON, Float, UniqueConstraint, Index
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column as mc

def now():
    return datetime.utcnow()

class Base(DeclarativeBase):
    pass

BI = BigInteger

class User(Base):  # platforma foydalanuvchisi
    __tablename__ = "users"
    id: Mapped[int] = mc(BI, primary_key=True)
    name: Mapped[str] = mc(String(200), default="")
    username: Mapped[str | None] = mc(String(100), nullable=True)
    balance: Mapped[int] = mc(BI, default=0)   # hamyon (to'ldirilgan)
    earn: Mapped[int] = mc(BI, default=0)      # referal daromadi (yechiladigan)
    ref_by: Mapped[int | None] = mc(BI, nullable=True)
    banned: Mapped[bool] = mc(Boolean, default=False)
    created: Mapped[datetime] = mc(DateTime, default=now)

class AdminUser(Base):
    __tablename__ = "admins"
    id: Mapped[int] = mc(BI, primary_key=True)
    perms: Mapped[list] = mc(JSON, default=list)

class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mc(String(60), primary_key=True)
    value: Mapped[str] = mc(Text, default="")

class TBot(Base):  # yaratilgan bot (tenant)
    __tablename__ = "bots"
    id: Mapped[int] = mc(Integer, primary_key=True, autoincrement=True)
    owner_id: Mapped[int] = mc(BI, index=True)
    type: Mapped[str] = mc(String(20))
    token_enc: Mapped[str] = mc(Text)
    token_hash: Mapped[str] = mc(String(64), unique=True)
    tg_id: Mapped[int] = mc(BI, default=0)
    username: Mapped[str] = mc(String(100), default="")
    name: Mapped[str] = mc(String(200), default="")
    secret: Mapped[str] = mc(String(64))
    status: Mapped[str] = mc(String(12), default="active")  # active|paused|expired|blocked
    trial_start: Mapped[datetime] = mc(DateTime, default=now)
    expires: Mapped[datetime] = mc(DateTime)
    paid_once: Mapped[bool] = mc(Boolean, default=False)
    warn2: Mapped[bool] = mc(Boolean, default=False)
    warn1: Mapped[bool] = mc(Boolean, default=False)
    sub_channel: Mapped[str | None] = mc(String(80), nullable=True)    # faqat obunani tekshirish
    promo_channel: Mapped[str | None] = mc(String(80), nullable=True)  # faqat promo e'lonlari
    order_channel: Mapped[str | None] = mc(String(80), nullable=True)  # faqat buyurtmalar
    cfg: Mapped[dict] = mc(JSON, default=dict)
    created: Mapped[datetime] = mc(DateTime, default=now)

class Payment(Base):
    __tablename__ = "payments"
    id: Mapped[int] = mc(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mc(BI, index=True)
    bot_id: Mapped[int | None] = mc(Integer, nullable=True, index=True)
    kind: Mapped[str] = mc(String(10))      # topup|sub
    method: Mapped[str] = mc(String(10), default="card")  # card|wallet
    amount: Mapped[int] = mc(BI)
    months: Mapped[int] = mc(Integer, default=1)
    status: Mapped[str] = mc(String(10), default="pending")  # pending|approved|rejected|refunded
    note: Mapped[str] = mc(String(200), default="")
    created: Mapped[datetime] = mc(DateTime, default=now)
    decided: Mapped[datetime | None] = mc(DateTime, nullable=True)

class Commission(Base):
    __tablename__ = "commissions"
    id: Mapped[int] = mc(Integer, primary_key=True, autoincrement=True)
    referrer_id: Mapped[int] = mc(BI, index=True)
    payer_id: Mapped[int] = mc(BI)
    payment_id: Mapped[int] = mc(Integer, unique=True)
    amount: Mapped[int] = mc(BI)
    status: Mapped[str] = mc(String(10), default="active")  # active|canceled
    created: Mapped[datetime] = mc(DateTime, default=now)

class Withdraw(Base):
    __tablename__ = "withdraws"
    id: Mapped[int] = mc(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mc(BI, index=True)
    amount: Mapped[int] = mc(BI)
    card: Mapped[str] = mc(String(100))
    status: Mapped[str] = mc(String(10), default="pending")  # pending|approved|rejected
    created: Mapped[datetime] = mc(DateTime, default=now)

class Promo(Base):  # bot_id NULL = platforma promo-kodi
    __tablename__ = "promos"
    id: Mapped[int] = mc(Integer, primary_key=True, autoincrement=True)
    bot_id: Mapped[int | None] = mc(Integer, nullable=True, index=True)
    code: Mapped[str] = mc(String(40))
    kind: Mapped[str] = mc(String(10))  # percent|fixed|bonus
    value: Mapped[int] = mc(BI)
    expires: Mapped[datetime | None] = mc(DateTime, nullable=True)
    max_uses: Mapped[int] = mc(Integer, default=0)   # 0 = cheksiz
    per_user: Mapped[int] = mc(Integer, default=1)
    used: Mapped[int] = mc(Integer, default=0)
    active: Mapped[bool] = mc(Boolean, default=True)
    created: Mapped[datetime] = mc(DateTime, default=now)

class PromoUse(Base):
    __tablename__ = "promo_uses"
    id: Mapped[int] = mc(Integer, primary_key=True, autoincrement=True)
    promo_id: Mapped[int] = mc(Integer, index=True)
    user_id: Mapped[int] = mc(BI)
    created: Mapped[datetime] = mc(DateTime, default=now)

# ---------- Tenant jadvallari (hammasida bot_id bor) ----------
class BUser(Base):
    __tablename__ = "bot_users"
    __table_args__ = (UniqueConstraint("bot_id", "tg_id"),)
    id: Mapped[int] = mc(Integer, primary_key=True, autoincrement=True)
    bot_id: Mapped[int] = mc(Integer, index=True)
    tg_id: Mapped[int] = mc(BI)
    name: Mapped[str] = mc(String(200), default="")
    username: Mapped[str | None] = mc(String(100), nullable=True)
    balance: Mapped[int] = mc(BI, default=0)
    points: Mapped[int] = mc(BI, default=0)
    ref_by: Mapped[int | None] = mc(BI, nullable=True)
    ref_paid: Mapped[bool] = mc(Boolean, default=False)
    banned: Mapped[bool] = mc(Boolean, default=False)
    state: Mapped[str] = mc(String(40), default="")
    promo: Mapped[str] = mc(String(40), default="")
    last_daily: Mapped[str] = mc(String(10), default="")
    joined: Mapped[datetime] = mc(DateTime, default=now)

class Category(Base):
    __tablename__ = "categories"
    id: Mapped[int] = mc(Integer, primary_key=True, autoincrement=True)
    bot_id: Mapped[int] = mc(Integer, index=True)
    title: Mapped[str] = mc(String(120))
    image: Mapped[str | None] = mc(Text, nullable=True)

class Item(Base):  # product|gift|nft|movie|task
    __tablename__ = "items"
    id: Mapped[int] = mc(Integer, primary_key=True, autoincrement=True)
    bot_id: Mapped[int] = mc(Integer, index=True)
    kind: Mapped[str] = mc(String(10), index=True)
    cat_id: Mapped[int | None] = mc(Integer, nullable=True)
    title: Mapped[str] = mc(String(200))
    descr: Mapped[str] = mc(Text, default="")
    price: Mapped[float] = mc(Float, default=0)  # so'm | TON | task uchun ball
    qty: Mapped[int] = mc(Integer, default=0)
    image: Mapped[str | None] = mc(Text, nullable=True)
    extra: Mapped[dict] = mc(JSON, default=dict)
    active: Mapped[bool] = mc(Boolean, default=True)
    created: Mapped[datetime] = mc(DateTime, default=now)

class Order(Base):  # order|rent|reward|topup
    __tablename__ = "orders"
    id: Mapped[int] = mc(Integer, primary_key=True, autoincrement=True)
    bot_id: Mapped[int] = mc(Integer, index=True)
    user_id: Mapped[int] = mc(BI, index=True)
    kind: Mapped[str] = mc(String(10), default="order")
    item_id: Mapped[int | None] = mc(Integer, nullable=True)
    title: Mapped[str] = mc(String(250), default="")
    amount: Mapped[int] = mc(BI, default=0)
    status: Mapped[str] = mc(String(10), default="new")  # new|work|done|canceled
    extra: Mapped[dict] = mc(JSON, default=dict)
    starts: Mapped[datetime | None] = mc(DateTime, nullable=True)
    ends: Mapped[datetime | None] = mc(DateTime, nullable=True)
    chan_msg: Mapped[int | None] = mc(BI, nullable=True)
    created: Mapped[datetime] = mc(DateTime, default=now)

class Tx(Base):
    __tablename__ = "txs"
    id: Mapped[int] = mc(Integer, primary_key=True, autoincrement=True)
    bot_id: Mapped[int] = mc(Integer, index=True)
    user_id: Mapped[int] = mc(BI, index=True)
    kind: Mapped[str] = mc(String(10))  # balance|points
    amount: Mapped[int] = mc(BI)
    note: Mapped[str] = mc(String(200), default="")
    created: Mapped[datetime] = mc(DateTime, default=now)

class Contest(Base):
    __tablename__ = "contests"
    id: Mapped[int] = mc(Integer, primary_key=True, autoincrement=True)
    bot_id: Mapped[int] = mc(Integer, index=True)
    title: Mapped[str] = mc(String(200))
    prize: Mapped[str] = mc(String(300), default="")
    winners: Mapped[int] = mc(Integer, default=1)
    ends: Mapped[datetime] = mc(DateTime)
    status: Mapped[str] = mc(String(10), default="active")
    result: Mapped[list] = mc(JSON, default=list)

class Entry(Base):
    __tablename__ = "contest_entries"
    __table_args__ = (UniqueConstraint("contest_id", "user_id"),)
    id: Mapped[int] = mc(Integer, primary_key=True, autoincrement=True)
    contest_id: Mapped[int] = mc(Integer, index=True)
    bot_id: Mapped[int] = mc(Integer)
    user_id: Mapped[int] = mc(BI)

class TaskDone(Base):
    __tablename__ = "task_done"
    __table_args__ = (UniqueConstraint("bot_id", "user_id", "item_id", "day"),)
    id: Mapped[int] = mc(Integer, primary_key=True, autoincrement=True)
    bot_id: Mapped[int] = mc(Integer)
    user_id: Mapped[int] = mc(BI)
    item_id: Mapped[int] = mc(Integer)
    day: Mapped[str] = mc(String(10))

class Fav(Base):
    __tablename__ = "favs"
    __table_args__ = (UniqueConstraint("bot_id", "user_id", "item_id"),)
    id: Mapped[int] = mc(Integer, primary_key=True, autoincrement=True)
    bot_id: Mapped[int] = mc(Integer)
    user_id: Mapped[int] = mc(BI)
    item_id: Mapped[int] = mc(Integer)

TENANT_TABLES = [BUser, Category, Item, Order, Tx, Contest, Entry, TaskDone, Fav]
