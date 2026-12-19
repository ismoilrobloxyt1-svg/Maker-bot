# Telegram Maker Bot Platform

Bitta serverda ishlaydigan to'liq platforma: **Maker bot** + **10 xil turdagi farzand botlar**, **11 ta alohida Mini App**, FastAPI backend, PostgreSQL (lokalda SQLite), aiogram 3 multi-bot polling, admin panel, Telegram Stars to'lovlari, obunalar, referal tizimi, majburiy/promokod/buyurtmalar kanallari.

---

## 1. Tarkib

| Bo'lim | Tavsif |
|---|---|
| `app/` | FastAPI ilovasi, aiogram 3 botlar, servislar, modellar |
| `static/maker`, `static/admin` | Maker Mini App va Super Admin Mini App |
| `static/game` ... `static/builder` | 10 ta farzand bot uchun alohida Mini App |
| `static/shared/` | Umumiy `tg.js`, CSS va `child_widgets.js` (har bir ilova o'z dizayni va JS'iga ega) |
| `migrations/` | Alembic migratsiyalari (`alembic upgrade head`) |
| `assets/fonts/` | Matnli stikerlar uchun Open Sans Bold shrifti (OFL litsenziya) |
| `tests/` | SQLite ustida ishlaydigan avtomatik testlar |
| `start.sh`, `Procfile`, `railway.json` | Railway uchun ishga tushirish fayllari |
| `.env.example` | Muhit o'zgaruvchilari namunasi |

## 2. 10 ta bot turi va narxlari

Narxlar Admin panelda o'zgartiriladi (har bir tur uchun alohida):

| Tur | Nomi | Oylik narx | Mini App |
|---|---|---|---|
| Game | O'yin boti | 7 000 so'm | `/app/game` |
| Donate | Donate do'kon | 9 000 so'm | `/app/donate` |
| Payment | To'lov boti | 8 000 so'm | `/app/payment` |
| Contest | Konkurs boti | 5 000 so'm | `/app/contest` |
| Cinema | Kino boti | 7 000 so'm | `/app/cinema` |
| Referral Stars | Referal Stars boti | 9 000 so'm | `/app/referral-stars` |
| Sticker | Stiker boti | 5 000 so'm | `/app/sticker` |
| AI | AI Yordamchi | 9 000 so'm | `/app/ai` |
| SMM | SMM boti | 9 000 so'm | `/app/smm` |
| Builder | Oddiy bot konstruktori | 5 000 so'm | `/app/builder` |

Qo'shimcha: **Maker** (`/app/maker`) va **Admin** (`/app/admin`) Mini App'lari.

## 3. Asosiy ishlash qoidalari

- **Trial:** faqat birinchi bot uchun 7 kunlik bepul sinov, har bir foydalanuvchiga bir marta. Keyingi botlar faqat balans yoki Telegram Stars orqali.
- **Obuna:** muddati tugagan bot to'xtaydi (scheduler har daqiqada tekshiradi). To'lovdan keyin obuna uzayadi va bot avtomatik qayta ishga tushadi.
- **Referal:** Maker bot va har bir farzand bot uchun alohida referal sozlamalari, foiz, havola. Mukofot **faqat ichki balansga** tushadi — naqd pul yechish hech qayerda yo'q. Anti-fraud: o'zini taklif qilish, takroriy hisob, bloklangan foydalanuvchi va minimal to'lov chegarasi tekshiriladi. Komissiya `pending` holatda saqlanadi va scheduler orqali anti-fraud muddati o'tgach balansga o'tadi.
- **Kanallar:** Maker va har bir bot uchun alohida 3 turdagi kanal: `mandatory` (majburiy obuna), `promo` (yangi promokod e'loni), `orders` (buyurtmalar holati). Bot kanalda admin bo'lishi kerak; tekshiruv `getChat` + `getChatMember` orqali.
- **To'lovlar:** faqat **Telegram Stars (XTR)** — real provayder. Invoice link serverda yaratiladi, to'lov `successful_payment` orqali serverda tasdiqlanadi. Idempotentlik: `charge_id` unikal, takroriy to'lov ikkinchi marta hisoblanmaydi. Xatolik bo'lsa `refundStarPayment` orqali qaytarish mantiqi mavjud.
- **Mini App URL:** har bir bot yaratilganda uning turiga mos `/app/<slug>?bot=<id>` havolasi tuziladi va botning menu button'iga avtomatik o'rnatiladi.

## 4. Railway'ga joylash (qadam-baqadam)

1. Ushbu ZIP ni GitHub repositoriyasiga yuklang (yoki `git push`).
2. Railway'da **New Project → Deploy from GitHub repo** tanlang.
3. **+ New → Database → PostgreSQL** qo'shing.
4. Web servis → **Variables** bo'limida quyidagilarni kiriting:

| Variable | Qiymat / izoh |
|---|---|
| `BOT_TOKEN` | @BotFather dan olingan Maker bot tokeni (majburiy) |
| `ADMIN_ID` | Sizning Telegram ID raqamingiz (bir nechta bo'lsa vergul bilan) |
| `TOKEN_ENCRYPTION_KEY` | Uzun tasodifiy maxfiy satr (majburiy, o'zgartirmang — o'zgartirsangiz eski bot tokenlari ochilmaydi) |
| `WEBAPP_URL` | Railway bergan ommaviy domen, masalan `https://your-app.up.railway.app` (HTTPS, oxirida `/` yo'q) |
| `DATABASE_URL` | `${{Postgres.DATABASE_URL}}` (Railway PostgreSQL referensi) |
| `DEV_MODE` | `false` (majburiy!) |
| `DISABLE_BOTS` | `false` |
| `AI_API_URL` | Ixtiyoriy, standart `https://api.openai.com/v1` |
| `AI_API_KEY` | AI bot ishlashi uchun (ixtiyoriy) |
| `AI_MODEL` | Ixtiyoriy, standart `gpt-4o-mini` |
| `SMM_API_URL` | SMM panel API manzili (ixtiyoriy) |
| `SMM_API_KEY` | SMM panel API kaliti (ixtiyoriy) |
| `LOG_LEVEL` | `INFO` |

5. **Settings → Networking → Generate Domain** — domenni `WEBAPP_URL` ga yozing va redeploy qiling.
6. `start.sh` avtomatik `alembic upgrade head` bajaradi va `PORT` da `uvicorn` ishga tushiradi. Healthcheck: `/healthz`.
7. @BotFather da: bot uchun `/setmenubutton` shart emas — Maker bot ishga tushganda menu button avtomatik o'rnatiladi. `/setcommands` ham avtomatik.

> **Muhim:** Railway web servisi bitta nusxada (replica = 1) ishlasin. Polling qiluvchi botlar bir nechta nusxada ikki marta javob berishi mumkin.

## 5. BotFather'da sozlash

1. @BotFather → `/newbot` → Maker bot tokenini oling → `BOT_TOKEN`.
2. Botni Railway'dagi `WEBAPP_URL` bilan oching: `https://<domen>/app/maker` yoki Telegram ichida `/start`.
3. Maker botni `/start` qilgach, u foydalanuvchini ro'yxatga oladi va asosiy menyuni ko'rsatadi: 🤖 Bot yaratish, 📂 Mening botlarim, 💳 Hisobim, 👤 Profil. Referal, yordam va qo'llab-quvvatlash faqat Profil ichida.
4. Foydalanuvchi o'z botini yaratishi uchun @BotFather'dan **o'z bot tokenini** olib keladi. Token serverda `getMe` orqali tekshiriladi va shifrlangan holda saqlanadi (ochiq matnda saqlanmaydi).
5. Har bir yaratilgan bot uchun majburiy obuna kanallarini qo'shishdan oldin o'sha botni kanalga **admin** qiling (aks holda tekshiruv `bot_not_admin` qaytaradi).

## 6. To'lov tizimi (Telegram Stars)

- Maker balansini to'ldirish, yangi bot va obunani uzaytirish, farzand botlardagi barcha buyurtmalar Stars hisobida.
- `createInvoiceLink` → foydalanuvchi Telegram to'lov oynasida to'laydi → `pre_checkout_query` → `successful_payment`.
- Payload'lar: `topup:<payment_id>`, `botnew:<draft_id>`, `renew:<bot_id>:<payment_id>`, `order:<order_id>`.
- `charge_id` takroriy yozilishining oldi olinadi. Obuna uzaytirishda nosozlik bo'lsa — Stars qaytariladi.
- Admin panel: to'lovlar, buyurtmalar, botlarni to'xtatish/uzaytirish/o'chirish, foydalanuvchilar, balans tuzatish, kanallar, promokodlar, adminlar, umumiy statistika.

## 7. AI va SMM integratsiyasi (halol cheklovlar)

- **AI:** OpenAI-mos `chat/completions` API. `AI_API_KEY` bo'lmasa foydalanuvchiga aniq "AI sozlanmagan" xatosi qaytadi; **soxta javob berilmaydi**. Rasm tahlili uchun rasm URL yuboriladi.
- **SMM:** `SMM_API_URL` + `SMM_API_KEY` (`action=add`, `action=status`). Kalit bo'lmasa "Avtomatik" buyurtmalar to'lovdan keyin `processing` holatida qoladi va bot egasi ularni qo'lda bajaradi. "Qo'lda" xizmatlar har doim ishlaydi. Provider ID xizmat sozlamalarida kiritiladi.
- **Referal Stars:** Telegram Bot API foydalanuvchiga to'g'ridan-to'g'ri Stars o'tkaza olmaydi. Shuning uchun mukofot **ichki Stars balansida** hisoblanadi; yechish so'rovi Telegram Gift (`sendGift`, `gift_id` bot sozlamalarida) orqali avtomatik yuboriladi, agar Gift ID yo'q yoki yuborib bo'lmasa — so'rov bot egasiga tushadi va admin uni "Yuborildi" yoki "Rad etish" qiladi. Gift ID ni `getAvailableGifts` orqali tekshirish tugmasi mavjud. Naqd pul yechish yo'q.
- **Kino:** faqat `rights_confirmed` (huquq tasdiqlangan) kinolar foydalanuvchilarga ko'rinadi. Video URL yoki Telegram `file_id` orqali ishlaydi.
- **Stiker:** rasm serverda 512×512 WebP ga aylantiriladi, matn esa serverda Pillow + Open Sans shrifti bilan rasmga chiziladi. Telegram cheklovi: to'plamda 120 ta stiker, foydalanuvchi botga `/start` bosgan bo'lishi shart.

## 8. Lokal ishga tushirish

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                 # qiymatlarni to'ldiring
alembic upgrade head
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Lokal sinov uchun `.env` da `DEV_MODE=true`, `ADMIN_ID=777`, `DISABLE_BOTS=true` qo'ying va brauzerda oching:

- `http://localhost:8000/app/maker`
- `http://localhost:8000/app/admin`

`DEV_MODE=true` bo'lganda frontend `X-Dev-User-Id: 777` header yuboradi (yoki URL ga `?dev=12345` qo'shiladi). **Bu rejim faqat lokal sinov uchun; Railway'da `DEV_MODE=false` bo'lishi shart.**

## 9. Testlar

```bash
DEV_MODE=true DISABLE_BOTS=true TOKEN_ENCRYPTION_KEY=test-key ... pytest -q
```

Testlar SQLite'da alohida baza yaratadi va tashqi tarmoq chaqiruvlarini (Telegram API, AI, SMM) monkeypatch qiladi. Qamrov: initData HMAC tekshiruvi, trial bir marta, referal anti-fraud va komissiya chiqarish, Maker Stars to'lovi idempotentligi, farzand bot buyurtmasi idempotentligi, o'yin javobi serverda tekshirilishi (javob klientga yuborilmaydi), kanal obunasi tekshiruvi, 11 ta Mini App va asosiy API oqimlari, stiker generatsiyasi.

## 10. Arxitektura

```
Telegram
  ├── Maker bot (aiogram 3, polling) ──┐
  └── Farzand botlar (har biri alohida polling task) ──┤
                                                      ▼
WebApp (11 Mini App) ──► FastAPI REST API ──► PostgreSQL (SQLAlchemy async + Alembic)
                               │
                               ├── Telegram Bot API (Stars, getChat, sendMessage, gifts)
                               ├── AI provayder (OpenAI-mos)
                               └── SMM panel API
```

- `app/bot/runtime.py` — Maker va farzand botlarni dinamik ishga tushirish/to'xtatish, scheduler (obuna muddati, kechiktirilgan komissiyalar, SMM holati, eski draftlar).
- `app/services/` — bot yaratish, to'lovlar, buyurtmalar, AI, SMM, umumiy sozlamalar.
- `app/api/` — REST endpointlar (`/api/maker`, `/api/admin`, `/api/apps/<slug>`).

## 11. Xavfsizlik

- Telegram WebApp `initData` har bir bot tokeni bilan HMAC-SHA256 orqali tekshiriladi; `auth_date` muddati tekshiriladi.
- Bot tokenlari Fernet (AES) bilan shifrlanadi; kalit `TOKEN_ENCRYPTION_KEY` muhit o'zgaruvchisida, kodda emas.
- Barcha to'lovlar serverda tekshiriladi (klientdadagi "to'landi" holatiga ishonilmaydi).
- Admin va bot egasi huquqlari har bir endpointda tekshiriladi; boshqa botning resurslariga kirish bloklangan.
- `.env`, baza fayllari va haqiqiy kalitlar ZIP ichida yo'q.

## 12. Ma'lum cheklovlar

- Haqiqiy Telegram bot tokenlari, Railway akkaunti, Postgres serveri, AI/SMM kalitlari mavjud bo'lmaganda jonli Telegram, Stars va tashqi API chaqiruvlari sinovdan o'tkazilmagan (testlarda ular mock qilingan).
- SMM va AI provayderlarining aniq API formatlari ularning standart spetsifikatsiyasiga moslashtirilgan; provayderingiz boshqa format talab qilsa, `app/services/smm.py` yoki `app/services/ai.py` ni moslang.
- Kino botida video fayllar serverga yuklanmaydi — tashqi URL yoki Telegram `file_id` ishlatiladi.
- Telegram Gift orqali Stars yuborish uchun bot egasi Gift ID kiritishi kerak; aks holda yechish so'rovlari qo'lda bajariladi.
