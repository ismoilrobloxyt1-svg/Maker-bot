"""Platforma uchun asosiy avtomatik testlar (SQLite + mock tashqi API)."""
import io
import time
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from PIL import Image
from sqlalchemy import select

from app.api.admin_api import _verify_channel
from app.api.sticker_api import image_to_sticker, text_to_sticker
from app.bot import runtime
from app.constants import TYPE_TO_SLUG
from app.database import SessionLocal
from app.models import (
    BotChannel, BotInstance, Game, Order, Payment, ReferralCommission, User, utcnow,
)
from app.security import sign_init_data, validate_init_data
from app.services import bot_factory
from app.services.common import bind_referral, check_mandatory_subscription, clear_subscription_cache, release_due_commissions
from app.services.orders import process_child_successful_payment
from app.services.payments import process_maker_successful_payment
from tests.conftest import FAKE_INVOICE

pytestmark = pytest.mark.asyncio(loop_scope="session")


def H(uid: int) -> dict:
    return {"X-Dev-User-Id": str(uid)}


async def create_bot(client, uid: int, bot_type: str, username: str):
    token = f"123456:{username}_{'x' * 30}"
    r = await client.post("/api/maker/bots", headers=H(uid), json={
        "bot_type": bot_type, "token": token, "name": f"{username} nomi",
        "description": "Test tavsif", "start_message": "Salom!",
        "buttons": [{"label": "Sayt", "url": "https://example.com"}],
    })
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ security
async def test_init_data_validation():
    now = int(time.time())
    raw = sign_init_data({"auth_date": now, "query_id": "q1",
                          "user": '{"id": 501, "first_name": "Ali", "username": "ali"}'}, "123456:TESTTOKEN")
    user = validate_init_data(raw, "123456:TESTTOKEN", max_age=3600, now_ts=now)
    assert user["id"] == 501 and user["first_name"] == "Ali"
    with pytest.raises(ValueError):
        validate_init_data(raw, "123456:OTHERTOKEN", max_age=3600, now_ts=now)
    tampered = raw.replace("q1", "q2")
    with pytest.raises(ValueError):
        validate_init_data(tampered, "123456:TESTTOKEN", max_age=3600, now_ts=now)
    with pytest.raises(ValueError):
        validate_init_data(raw, "123456:TESTTOKEN", max_age=10, now_ts=now + 1000)


# ------------------------------------------------------------------ maker
async def test_trial_only_once_and_prices(client):
    cfg = (await client.get("/api/maker/config", headers=H(1001))).json()
    assert cfg["trial_eligible"] is True
    prices = {t["key"]: t["price"] for t in cfg["bot_types"]}
    assert prices["game"] == 7000 and prices["donate"] == 9000 and prices["payment"] == 8000
    assert prices["contest"] == 5000 and prices["cinema"] == 7000 and prices["referral_stars"] == 9000
    assert prices["sticker"] == 5000 and prices["ai"] == 9000 and prices["smm"] == 9000 and prices["builder"] == 5000

    first = await create_bot(client, 1001, "game", "game1001")
    assert first["status"] == "completed" and first["trial"] is True
    bot = first["bot"]
    end = bot["subscription_end"]
    assert end

    second = await create_bot(client, 1001, "donate", "donate1001")
    assert second["status"] == "requires_payment" and second["trial"] is False
    assert second["draft"]["amount_som"] == 9000
    assert second["draft"]["stars"] == 50  # ceil(9000 / 180)

    cfg2 = (await client.get("/api/maker/config", headers=H(1001))).json()
    assert cfg2["trial_eligible"] is False


async def test_second_bot_paid_from_balance(client):
    uid = 1003
    first = await create_bot(client, uid, "payment", "pay1003")
    assert first["status"] == "completed" and first["trial"] is True
    user_id = (await client.get("/api/maker/profile", headers=H(uid))).json()["user"]["id"]
    adj = await client.post(f"/api/admin/users/{user_id}/balance", headers=H(777), json={"amount": 50000, "reason": "test"})
    assert adj.status_code == 200 and adj.json()["balance"] == 50000

    draft_res = await create_bot(client, uid, "smm", "smm1003")
    assert draft_res["status"] == "requires_payment"
    draft_id = draft_res["draft"]["id"]
    pay = await client.post(f"/api/maker/drafts/{draft_id}/pay", headers=H(uid), json={"method": "balance"})
    assert pay.status_code == 200, pay.text
    assert pay.json()["status"] == "completed"
    prof = (await client.get("/api/maker/profile", headers=H(uid))).json()
    assert prof["user"]["balance"] == 41000
    assert prof["created_bots_count"] == 2

    # Stars payment method returns invoice link (server-created) and keeps draft awaiting.
    draft2 = (await create_bot(client, uid, "ai", "ai1003"))["draft"]
    stars_pay = await client.post(f"/api/maker/drafts/{draft2['id']}/pay", headers=H(uid), json={"method": "stars"})
    assert stars_pay.status_code == 200, stars_pay.text
    data = stars_pay.json()
    assert data["invoice_url"] == FAKE_INVOICE
    # Balance is not enough for the 9000 bot now (41000 left after smm? ai costs 9000 -> would be enough), so test overspend separately.
    assert data["status"] in ("pending", "awaiting_payment", "invoice_created", "requires_payment") or "payment_id" in data


async def test_maker_stars_topup_idempotent(client):
    uid = 1004
    r = await client.post("/api/maker/topup", headers=H(uid), json={"package_index": 0})
    assert r.status_code == 200, r.text
    data = r.json()
    pid, stars = data["payment_id"], data["stars"]
    amount, bonus = data["amount_som"], data["bonus_som"]
    sp = SimpleNamespace(currency="XTR", total_amount=stars, telegram_payment_charge_id="charge-topup-1004")
    async with SessionLocal() as session:
        ok1 = await process_maker_successful_payment(session, None, sp, f"pay:{pid}", tg_user_id=uid)
        ok2 = await process_maker_successful_payment(session, None, sp, f"pay:{pid}", tg_user_id=uid)
    assert ok1 is True and ok2 is True
    prof = (await client.get("/api/maker/profile", headers=H(uid))).json()
    assert prof["user"]["balance"] == amount + bonus
    async with SessionLocal() as session:
        payment = await session.get(Payment, pid)
        assert payment.status == "paid" and payment.charge_id == "charge-topup-1004"
    # Wrong amount must not be accepted.
    r2 = await client.post("/api/maker/topup", headers=H(1004), json={"package_index": 0})
    bad = SimpleNamespace(currency="XTR", total_amount=1, telegram_payment_charge_id="charge-bad")
    async with SessionLocal() as session:
        assert await process_maker_successful_payment(session, None, bad, f"pay:{r2.json()['payment_id']}", tg_user_id=1004) is False
    prof2 = (await client.get("/api/maker/profile", headers=H(1004))).json()
    assert prof2["user"]["balance"] == amount + bonus


# ------------------------------------------------------------------ child order + referral
async def test_child_order_payment_idempotent_and_referral_commission(client):
    owner_uid, buyer_uid = 1005, 1006
    bot = (await create_bot(client, owner_uid, "donate", "donate1005"))["bot"]
    bot_id = bot["id"]

    cat = await client.post("/api/apps/donate/admin/categories", headers=H(owner_uid),
                            params={"bot": bot_id}, json={"name": "Test kat", "emoji": "🎮"})
    assert cat.status_code == 200, cat.text
    cat_id = cat.json()["category"]["id"] if "category" in cat.json() else cat.json()["id"]
    prod = await client.post("/api/apps/donate/admin/products", headers=H(owner_uid),
                             params={"bot": bot_id}, json={"category_id": cat_id, "name": "Test mahsulot", "price_som": 100000})
    assert prod.status_code == 200, prod.text
    product_id = prod.json()["product"]["id"] if "product" in prod.json() else prod.json()["id"]

    # Buyer opens Maker Mini App first (creates the user row).
    assert (await client.get("/api/maker/config", headers=H(buyer_uid))).status_code == 200
    # Referral bind: owner 1005 invited buyer 1006 to the donate bot.
    async with SessionLocal() as session:
        owner = (await session.execute(select(User).where(User.telegram_id == owner_uid))).scalar_one()
        buyer = (await session.execute(select(User).where(User.telegram_id == buyer_uid))).scalar_one()
        edge = await bind_referral(session, f"bot:{bot_id}", owner.referral_code, buyer, True)
        await session.commit()
    assert edge is not None

    cfg = await client.get("/api/apps/donate/config", headers=H(buyer_uid), params={"bot": bot_id})
    assert cfg.status_code == 200, cfg.text
    assert cfg.json()["catalog"][0]["products"][0]["id"] == product_id

    r = await client.post("/api/apps/donate/orders", headers=H(buyer_uid), params={"bot": bot_id},
                          json={"product_id": product_id, "details": {"O'yin ID": "12345"}})
    assert r.status_code == 200, r.text
    order = r.json()
    assert order["invoice_url"] == FAKE_INVOICE and order["status"] == "pending_payment"
    order_id, order_stars = order["id"], order["stars"]

    sp = SimpleNamespace(currency="XTR", total_amount=order_stars, telegram_payment_charge_id="charge-order-1006")
    async with SessionLocal() as session:
        ok1 = await process_child_successful_payment(session, None, sp, f"order:{order_id}", tg_user_id=buyer_uid)
        ok2 = await process_child_successful_payment(session, None, sp, f"order:{order_id}", tg_user_id=buyer_uid)
    assert ok1 is True and ok2 is True

    async with SessionLocal() as session:
        db_order = await session.get(Order, order_id)
        assert db_order.status == "processing"
        assert db_order.status_note and "tasdiqlandi" in db_order.status_note.lower()
        commissions = (await session.execute(
            select(ReferralCommission).where(ReferralCommission.scope == f"bot:{bot_id}")
        )).scalars().all()
        assert len(commissions) == 1
        commission = commissions[0]
        assert commission.amount == 20000 and commission.status == "pending"
        commission.available_at = utcnow() - timedelta(hours=1)
        await session.commit()
        released = await release_due_commissions(session)
        assert released >= 1
        owner = (await session.execute(select(User).where(User.telegram_id == owner_uid))).scalar_one()
        assert owner.balance == 20000
        commission = await session.get(ReferralCommission, commission.id)
        assert commission.status == "available"

    orders = (await client.get("/api/apps/donate/orders", headers=H(buyer_uid), params={"bot": bot_id})).json()["orders"]
    assert orders[0]["status"] == "processing"
    # Admin can move the order to completed.
    st = await client.post(f"/api/apps/donate/admin/orders/{order_id}/status", headers=H(owner_uid),
                           params={"bot": bot_id}, json={"status": "completed"})
    assert st.status_code == 200, st.text


# ------------------------------------------------------------------ game
async def test_game_answers_are_server_side(client):
    uid = 1011
    bot = (await create_bot(client, uid, "game", "game1011"))["bot"]
    bot_id = bot["id"]
    cfg = (await client.get("/api/apps/game/config", headers=H(uid), params={"bot": bot_id})).json()
    assert len(cfg["games"]) >= 1
    game_id = cfg["games"][0]["id"]
    start = await client.post(f"/api/apps/game/games/{game_id}/session", headers=H(uid), params={"bot": bot_id})
    assert start.status_code == 200, start.text
    sid = start.json()["session_id"]

    cur = (await client.get(f"/api/apps/game/sessions/{sid}", headers=H(uid), params={"bot": bot_id})).json()
    assert set(cur["question"].keys()) == {"text", "options"}
    assert "answer" not in str(cur["question"])

    async with SessionLocal() as session:
        game = await session.get(Game, game_id)
        answers = [int(q["answer"]) for q in (game.questions or [])]

    total = cur["total"]
    for i in range(total):
        res = await client.post(f"/api/apps/game/sessions/{sid}/answer", headers=H(uid), params={"bot": bot_id},
                                json={"option_index": answers[i], "question_index": i})
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["correct"] is True
        assert "correct_index" in body  # returned only AFTER the answer is accepted
        if i < total - 1:
            assert body["finished"] is False
            assert "answer" not in str(body["question"])
    final = body
    assert final["finished"] is True and final["correct_count"] == total
    assert final["profile_points"] == total * 10
    # Re-answering a finished session must fail.
    again = await client.post(f"/api/apps/game/sessions/{sid}/answer", headers=H(uid), params={"bot": bot_id},
                              json={"option_index": 0, "question_index": 0})
    assert again.status_code == 400


# ------------------------------------------------------------------ all 11 apps
async def test_all_mini_apps_load_and_config(client, monkeypatch):
    async def fake_verify(bot, raw_chat_id):
        return {"chat_id": "-1001234567890", "username": "test_kanal", "title": "Test kanal", "invite_link": None}
    monkeypatch.setattr("app.api.child_common._verify_channel", fake_verify)
    # Static pages for maker, admin and all 10 bot types.
    for slug in ["maker", "admin"] + list(TYPE_TO_SLUG.values()):
        html = await client.get(f"/app/{slug}")
        assert html.status_code == 200, slug
        assert "<title>" in html.text and "telegram-web-app.js" in html.text
    assert (await client.get("/app/unknown-slug")).status_code == 404

    maker_cfg = await client.get("/api/maker/config", headers=H(777))
    assert maker_cfg.status_code == 200
    admin_cfg = await client.get("/api/admin/config", headers=H(777))
    assert admin_cfg.status_code == 200

    created = {}
    for i, (type_key, slug) in enumerate(TYPE_TO_SLUG.items()):
        uid = 1100 + i
        uname = f"{slug.replace('-', '')}11{i}"
        res = await create_bot(client, uid, type_key, uname)
        assert res["status"] == "completed", (type_key, res)
        bot_id = res["bot"]["id"]
        created[slug] = (uid, bot_id)
        cfg = await client.get(f"/api/apps/{slug}/config", headers=H(uid), params={"bot": bot_id})
        assert cfg.status_code == 200, (slug, cfg.text)
        assert cfg.json()["app"] == slug and cfg.json()["bot"]["id"] == bot_id
        prof = await client.get(f"/api/apps/{slug}/profile", headers=H(uid), params={"bot": bot_id})
        assert prof.status_code == 200, (slug, prof.text)
        ref = await client.get(f"/api/apps/{slug}/referral", headers=H(uid), params={"bot": bot_id})
        assert ref.status_code == 200, (slug, ref.text)
        ov = await client.get(f"/api/apps/{slug}/admin/overview", headers=H(uid), params={"bot": bot_id})
        assert ov.status_code == 200, (slug, ov.text)

    # Non-owner cannot open admin endpoints of another user's bot.
    uid, bot_id = created["game"]
    forbidden = await client.get("/api/apps/game/admin/channels", headers=H(1199), params={"bot": bot_id})
    assert forbidden.status_code == 403

    # Gate: channels with mandatory subscription block config until subscription is met.
    res = await client.post("/api/apps/game/admin/channels", headers=H(uid), params={"bot": bot_id},
                            json={"kind": "mandatory", "chat_id": "@test_kanal"})
    assert res.status_code == 200, res.text
    monkeypatch_bot = SimpleNamespace(get_chat_member=AsyncMock(return_value=SimpleNamespace(status="left")))
    runtime.get_instance_bot = lambda _id: monkeypatch_bot  # type: ignore[assignment]
    try:
        clear_subscription_cache()
        gated = await client.get("/api/apps/game/config", headers=H(uid), params={"bot": bot_id})
        assert gated.status_code == 403
        assert gated.json()["code"] == "subscription_required"
        assert gated.json()["channels"]
        monkeypatch_bot.get_chat_member = AsyncMock(return_value=SimpleNamespace(status="member"))
        clear_subscription_cache()
        open_again = await client.get("/api/apps/game/config", headers=H(uid), params={"bot": bot_id})
        assert open_again.status_code == 200
    finally:
        runtime.get_instance_bot = lambda bot_id: None  # type: ignore[assignment]
        clear_subscription_cache()


# ------------------------------------------------------------------ channels unit
async def test_channel_verification_and_subscription_check():
    class FakeChat:
        id = -1001234567890
        username = "test_kanal"
        title = "Test kanal"

    class FakeBot:
        def __init__(self, member_status="administrator", fail_chat=False):
            self.status = member_status
            self.fail_chat = fail_chat

        async def get_chat(self, ref):
            if self.fail_chat:
                raise RuntimeError("not found")
            return FakeChat()

        async def get_me(self):
            return SimpleNamespace(id=555, username="mybot")

        async def get_chat_member(self, chat_id, user_id):
            return SimpleNamespace(status=self.status)

        async def create_chat_invite_link(self, chat_id):
            return SimpleNamespace(invite_link="https://t.me/+invite")

    ok = await _verify_channel(FakeBot(), "@test_kanal")
    assert ok["chat_id"] == "-1001234567890" and ok["username"] == "test_kanal"
    assert ok["invite_link"] is None  # public channel needs no invite

    with pytest.raises(HTTPException) as e:
        await _verify_channel(FakeBot("left"), "@test_kanal")
    assert e.value.detail["code"] == "bot_not_admin"
    with pytest.raises(HTTPException) as e2:
        await _verify_channel(FakeBot(fail_chat=True), "@nope_kanal")
    assert e2.value.detail["code"] == "channel_not_found"
    with pytest.raises(HTTPException):
        await _verify_channel(None, "@test_kanal")

    # check_mandatory_subscription against a real DB row (maker scope).
    async with SessionLocal() as session:
        ch = BotChannel(bot_instance_id=None, kind="mandatory", chat_id="-1009999", title="Maker kanal", enabled=True)
        session.add(ch)
        await session.commit()
        await session.refresh(ch)
        try:
            missing = await check_mandatory_subscription(session, "maker", FakeBot("left"), 424242, use_cache=False)
            assert len(missing) == 1 and missing[0]["title"] == "Maker kanal"
            clear = await check_mandatory_subscription(session, "maker", FakeBot("member"), 424242, use_cache=False)
            assert clear == []
        finally:
            await session.delete(ch)
            await session.commit()


# ------------------------------------------------------------------ stickers
async def test_sticker_generation_image_and_text(client):
    # Unit: text sticker is a 512x512 WebP under the 512 KB limit.
    data = text_to_sticker("Salom dunyo!", "blue")
    assert data[:4] == b"RIFF" and b"WEBP" in data[:16]
    assert len(data) <= 512 * 1024
    img = Image.open(io.BytesIO(data))
    assert img.size == (512, 512)

    buf = io.BytesIO()
    Image.new("RGB", (300, 200), (30, 144, 255)).save(buf, format="PNG")
    img_bytes = image_to_sticker("data:image/png;base64," + __import__("base64").b64encode(buf.getvalue()).decode())
    assert img_bytes[:4] == b"RIFF" and Image.open(io.BytesIO(img_bytes)).size == (512, 512)
    with pytest.raises(HTTPException):
        image_to_sticker("data:image/png;base64,AAAA")

    # API: publish via fake Telegram bot.
    from aiogram import Bot
    Bot.create_new_sticker_set = AsyncMock(return_value=True)  # type: ignore[assignment]
    Bot.add_sticker_to_set = AsyncMock(return_value=True)  # type: ignore[assignment]
    uid = 1012
    bot = (await create_bot(client, uid, "sticker", "sticker1012"))["bot"]
    bot_id = bot["id"]
    r = await client.post("/api/apps/sticker/stickers/text", headers=H(uid), params={"bot": bot_id},
                          json={"text": "Test stiker", "emoji": "🔥", "style": "sunset"})
    assert r.status_code == 200, r.text
    pack = r.json()["pack"]
    assert pack["count"] == 1 and pack["link"] == f"https://t.me/addstickers/{pack['name']}"
    # Add a second sticker into the same pack.
    r2 = await client.post("/api/apps/sticker/stickers/text", headers=H(uid), params={"bot": bot_id},
                           json={"text": "Ikkinchi", "emoji": "😎", "style": "dark", "pack_id": pack["id"]})
    assert r2.status_code == 200, r2.text
    assert r2.json()["pack"]["count"] == 2
    cfg = (await client.get("/api/apps/sticker/config", headers=H(uid), params={"bot": bot_id})).json()
    assert len(cfg["packs"]) == 1 and cfg["packs"][0]["count"] == 2


# ------------------------------------------------------------------ builder / AI / SMM
async def test_builder_config_update_and_public_preview(client):
    uid = 1013
    bot = (await create_bot(client, uid, "builder", "builder1013"))["bot"]
    bot_id = bot["id"]
    put = await client.put("/api/apps/builder/admin/config", headers=H(uid), params={"bot": bot_id}, json={
        "start_message": "Yangi start xabari", "description": "Tavsif", "image_url": None,
        "buttons": [{"label": "Kanal", "url": "https://t.me/test"}],
        "auto_replies": [{"keyword": "narx", "reply": "Narx 10 000 so'm"}],
        "fallback_text": "Topilmadi",
    })
    assert put.status_code == 200, put.text
    cfg = (await client.get("/api/apps/builder/config", headers=H(uid), params={"bot": bot_id})).json()["builder"]
    assert cfg["start_message"] == "Yangi start xabari"
    assert cfg["buttons"] == [{"label": "Kanal", "url": "https://t.me/test"}]
    assert cfg["auto_replies"][0]["keyword"] == "narx"
    # Invalid button URL rejected.
    bad = await client.put("/api/apps/builder/admin/config", headers=H(uid), params={"bot": bot_id}, json={
        "start_message": "X", "buttons": [{"label": "Yomon", "url": "javascript:alert(1)"}], "auto_replies": []})
    assert bad.status_code == 400


async def test_ai_returns_honest_error_when_not_configured(client):
    from app.services import ai as ai_service
    assert ai_service.ai_configured() is False
    uid = 1014
    bot = (await create_bot(client, uid, "ai", "ai1014"))["bot"]
    bot_id = bot["id"]
    cfg = (await client.get("/api/apps/ai/config", headers=H(uid), params={"bot": bot_id})).json()
    assert cfg["configured"] is False and len(cfg["modes"]) == 5
    conv = await client.post("/api/apps/ai/conversations", headers=H(uid), params={"bot": bot_id}, json={"mode": "chat"})
    assert conv.status_code == 200, conv.text
    cid = conv.json()["conversation"]["id"]
    msg = await client.post(f"/api/apps/ai/conversations/{cid}/messages", headers=H(uid), params={"bot": bot_id},
                            json={"message": "Salom"})
    assert msg.status_code == 503
    assert msg.json()["code"] == "ai_not_configured"


async def test_smm_manual_service_order_and_completion(client):
    owner_uid, buyer_uid = 1015, 1016
    bot = (await create_bot(client, owner_uid, "smm", "smm1015"))["bot"]
    bot_id = bot["id"]
    bad = await client.post("/api/apps/smm/admin/services", headers=H(owner_uid), params={"bot": bot_id},
                            json={"category": "Instagram", "name": "Auto xizmat", "price_per_1000_som": 5000,
                                  "delivery_mode": "auto"})
    assert bad.status_code == 400  # provider_service_id required
    svc = await client.post("/api/apps/smm/admin/services", headers=H(owner_uid), params={"bot": bot_id},
                            json={"category": "Instagram", "name": "Obunachilar (qo'lda)", "price_per_1000_som": 10000,
                                  "min_quantity": 100, "max_quantity": 10000, "delivery_mode": "manual"})
    assert svc.status_code == 200, svc.text
    svc_id = svc.json()["service"]["id"]
    cfg = (await client.get("/api/apps/smm/config", headers=H(buyer_uid), params={"bot": bot_id})).json()
    assert len(cfg["public_services"]) == 1 and "provider_service_id" not in cfg["public_services"][0]

    order = await client.post("/api/apps/smm/orders", headers=H(buyer_uid), params={"bot": bot_id},
                              json={"service_id": svc_id, "link": "https://instagram.com/test", "quantity": 500})
    assert order.status_code == 200, order.text
    o = order.json()
    assert o["total_som"] == 5000 and o["invoice_url"] == FAKE_INVOICE
    sp = SimpleNamespace(currency="XTR", total_amount=o["stars"], telegram_payment_charge_id="charge-smm-1016")
    async with SessionLocal() as session:
        assert await process_child_successful_payment(session, None, sp, f"order:{o['id']}", tg_user_id=buyer_uid) is True
        db_order = await session.get(Order, o["id"])
        assert db_order.status == "processing"
        assert "qo'lda" in (db_order.status_note or "").lower() or "egasi" in (db_order.status_note or "").lower()
    done = await client.post(f"/api/apps/smm/admin/orders/{o['id']}/status", headers=H(owner_uid),
                             params={"bot": bot_id}, json={"status": "completed"})
    assert done.status_code == 200
    mine = (await client.get("/api/apps/smm/orders", headers=H(buyer_uid), params={"bot": bot_id})).json()["orders"]
    assert mine[0]["status"] == "completed"


async def test_referral_stars_withdraw_requires_minimum(client):
    uid = 1017
    bot = (await create_bot(client, uid, "referral_stars", "stars1017"))["bot"]
    bot_id = bot["id"]
    cfg = (await client.get("/api/apps/referral-stars/config", headers=H(uid), params={"bot": bot_id})).json()
    assert cfg["summary"]["available"] == 0
    assert cfg["stars_settings"]["min_withdraw"] == 50
    r = await client.post("/api/apps/referral-stars/withdraw", headers=H(uid), params={"bot": bot_id})
    assert r.status_code == 400
    assert r.json()["code"] == "insufficient_stars"


async def test_cinema_requires_rights_confirmation(client):
    uid = 1018
    bot = (await create_bot(client, uid, "cinema", "cinema1018"))["bot"]
    bot_id = bot["id"]
    no_rights = await client.post("/api/apps/cinema/admin/movies", headers=H(uid), params={"bot": bot_id}, json={
        "title": "Ruxsatsiz kino", "video_url": "https://example.com/v.mp4", "rights_confirmed": False})
    assert no_rights.status_code == 400
    ok = await client.post("/api/apps/cinema/admin/movies", headers=H(uid), params={"bot": bot_id}, json={
        "title": "Ruxsatli kino", "description": "Tavsif", "category": "Jangari",
        "video_url": "https://example.com/v.mp4", "rights_confirmed": True, "year": 2024})
    assert ok.status_code == 200, ok.text
    cfg = (await client.get("/api/apps/cinema/config", headers=H(uid), params={"bot": bot_id})).json()
    assert [m["title"] for m in cfg["movies"]] == ["Ruxsatli kino"]
    mid = cfg["movies"][0]["id"]
    fav = await client.post(f"/api/apps/cinema/movies/{mid}/favorite", headers=H(uid), params={"bot": bot_id})
    assert fav.status_code == 200 and fav.json()["is_favorite"] is True
    detail = await client.get(f"/api/apps/cinema/movies/{mid}", headers=H(uid), params={"bot": bot_id})
    assert detail.status_code == 200 and detail.json()["movie"]["views"] == 1


async def test_contest_join_and_finish(client):
    owner_uid, player_uid = 1019, 1020
    bot = (await create_bot(client, owner_uid, "contest", "contest1019"))["bot"]
    bot_id = bot["id"]
    c = await client.post("/api/apps/contest/admin/contests", headers=H(owner_uid), params={"bot": bot_id}, json={
        "title": "Test konkurs", "description": "Sovrin o'yini", "prize": "Premium", "winners_count": 1})
    assert c.status_code == 200, c.text
    cid = c.json()["contest"]["id"]
    cfg = (await client.get("/api/apps/contest/config", headers=H(player_uid), params={"bot": bot_id})).json()
    assert len(cfg["contests"]) == 1
    join = await client.post(f"/api/apps/contest/contests/{cid}/join", headers=H(player_uid), params={"bot": bot_id})
    assert join.status_code == 200, join.text
    assert join.json()["joined"] is True and join.json()["my_entries"] == 1
    # Same user cannot join twice: the API stays idempotent and does not add another entry.
    join2 = await client.post(f"/api/apps/contest/contests/{cid}/join", headers=H(player_uid), params={"bot": bot_id})
    assert join2.status_code == 200 and join2.json()["already_joined"] is True and join2.json()["my_entries"] == 1
    fin = await client.post(f"/api/apps/contest/admin/contests/{cid}/finish", headers=H(owner_uid), params={"bot": bot_id})
    assert fin.status_code == 200, fin.text
    assert len(fin.json()["winners"]) == 1
    cfg2 = (await client.get("/api/apps/contest/config", headers=H(player_uid), params={"bot": bot_id})).json()
    assert cfg2["contests"][0]["status"] == "finished"
