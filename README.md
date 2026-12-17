# ISMOIL BOT MAKER

Telegram'da 5 turdagi bot (Konkurs, Donate, Stars, SMM, Kino) yaratish platformasi.
Bitta FastAPI backend + Aiogram 3 webhook + PostgreSQL. Har bir bot alohida *tenant* (`bot_id` bilan ajratilgan).

## Tuzilma
- `main.py` — FastAPI, webhooklar (`/wh/main`, `/wh/{bot_id}`), Mini App sahifalari
- `app/tenant.py` — yaratilgan botlarning oddiy Telegram chat funksiyalari (Mini App shart emas)
- `app/mainbot.py` — platforma boti (`/newbot`, `/mybots`, `/wallet`, `/pay`, `/ref`, `/admin`)
- `app/api/user.py`, `app/api/admin.py` — Mini App API (initData server tomonida tekshiriladi)
- `static/index.html` — foydalanuvchi Mini App; `private/admin.html` — admin Mini App (faqat adminlarga)
- `app/scheduler.py` — 7 kunlik sinov ogohlantirishlari (2 kun / 1 kun), muddat tugaganda to'xtatish, konkurslarni yakunlash

## 1) Kalitlarni tayyorlash
1. @BotFather → `/newbot` → platforma boti tokeni (`BOT_TOKEN`).
2. Telegram ID ingiz: @userinfobot → `ADMIN_IDS`.
3. `ENCRYPTION_KEY` — kamida 32 belgili tasodifiy matn (har qanday harf/raqam). Telefonda o'zingiz uzun tasodifiy qator yozishingiz yoki Codespaces terminalida:
   `python3 -c "import secrets;print(secrets.token_urlsafe(48))"`
   **Bu kalitni bot yaratilgandan keyin o'zgartirmang va yo'qotmang** — bot tokenlari shu bilan shifrlangan. Kalit o'zgarsa, dastur buni aniqlab, ishga tushmaydi va aniq xabar beradi (ma'lumotlar buzilmaydi).

## 2) GitHub Codespaces orqali GitHub'ga yuklash
1. github.com → **New repository** (`ismoil-bot-maker`, Private).
2. Repo sahifasida **Code → Codespaces → Create codespace on main**.
3. Codespace'ga ZIP fayl ichidagi papkalarni sudrab tashlang (yoki `unzip ismoil-bot-maker.zip` — keyin fayllarni repo ildiziga ko'chiring: `main.py`, `app/`, `static/`, `private/` ... ).
4. Terminalda:
   ```
   git add .
   git commit -m "ISMOIL BOT MAKER"
   git push
   ```
   `.env` faylini **yuklamang** (`.gitignore` da bor).

## 3) Railway'ga ulash
1. railway.app → **New Project → Deploy from GitHub repo** → repongizni tanlang.
2. Loyihada **+ New → Database → PostgreSQL** qo'shing.
3. Bot xizmatini oching → **Variables**:
   | Nom | Qiymat |
   |---|---|
   | `BOT_TOKEN` | BotFather tokeni |
   | `ADMIN_IDS` | `123456789` (vergul bilan bir nechta) |
   | `DATABASE_URL` | **Add Reference** → Postgres → `DATABASE_URL` |
   | `ENCRYPTION_KEY` | yuqorida yaratilgan kalit (qo'shtirnoqsiz) |
   | `WEBHOOK_BASE_URL` | **Kiritmang** — Railway domeni avtomatik olinadi (faqat o'z domeningiz bo'lsa yozing) |
   | `PAYMENT_CARD` | (ixtiyoriy) to'lov kartasi matni |
4. **Settings → Networking → Generate Domain** → `https://xxxx.up.railway.app` ni `WEBHOOK_BASE_URL` ga yozing → xizmat qayta deploy bo'ladi.
5. Tekshirish: brauzerda `https://xxxx.up.railway.app/health` → `{"ok":true}`.
6. Botingizga `/start` yozing. Admin panel: botda `/admin` → **Admin Mini App** tugmasi (faqat `ADMIN_IDS` va qo'shilgan adminlarga; boshqalar uchun `/admin` umuman javob bermaydi, URL ham 404 qaytaradi).
7. (Ixtiyoriy) BotFather → `/mybots` → bot → **Bot Settings → Menu Button** → URL: `WEBHOOK_BASE_URL/`

## Ishlatish
- Foydalanuvchi: Mini App yoki chatda `/newbot konkurs TOKEN` (turlari: konkurs, donate, stars, smm, kino). Har bir bot uchun alohida 7 kun bepul sinov.
- Bot egasi o'z botida `/admin` yuboradi — barcha boshqaruv buyruqlari (katalog, promo, kanallar, buyurtmalar, konkurs, vazifalar, kino, Gift/NFT) chiqadi.
- **3 ta alohida kanal**: majburiy obuna (faqat tekshirish, hech qachon post yuborilmaydi), promo-kod, buyurtmalar. Bot har bir kanalda admin bo'lishi shart; bitta kanalni ikki vazifaga bog'lab bo'lmaydi.
- To'lovlar: karta orqali o'tkazma → admin Mini App'da tasdiqlaydi (server tomonida). Hamyondan to'lov avtomatik. To'lov qaytarilsa (admin → "Qaytarish") referal komissiyasi bekor qilinadi va muddat qisqartiriladi.
- Narx chegarasi 1 000–10 000 so'm; admin "Narxlar" bo'limida o'zgartiradi.

## Lokal sinov (Codespaces)
```
pip install -r requirements.txt
cp .env.example .env   # to'ldiring, keyin: export $(grep -v '^#' .env | xargs)
sh start.sh
```
Telegram webhook uchun ommaviy HTTPS kerak (Codespaces port 8000 ni **Public** qilib, uning URL ini `WEBHOOK_BASE_URL` ga bering). `DATABASE_URL` bo'sh bo'lsa SQLite (`dev.db`) ishlatiladi.

## Eslatmalar
- Kino botda faqat tarqatishga ruxsat etilgan havolalardan foydalaning.
- Gift/NFT narxi TON da; so'mga o'tkazish kursi: bot ichida `/cfg ton_rate 60000`.
- Tokenlar Fernet bilan shifrlanadi, loglarda `[TOKEN]` bilan yashiriladi.

## Railway build xatosi: "Railpack failed to prepare the build"
Bu xato Railway fayllarni topa olmaganda chiqadi. GitHub repo **bosh sahifasida** (papka ichida emas) quyidagilar ko'rinishi shart:
`main.py`, `Dockerfile`, `requirements.txt`, `railway.toml`, `start.sh`, papkalar: `app`, `static`, `private`.
Agar ular `ismoil-bot-maker` kabi ichki papka ichida bo'lsa — yoki fayllarni repo ildiziga ko'chiring,
yoki Railway → Service → Settings → Source → **Root Directory** ga o'sha papka nomini yozing.

## Railway Variables (hammasi shu nomda, katta harf bilan)
`BOT_TOKEN`, `ADMIN_IDS`, `DATABASE_URL`, `ENCRYPTION_KEY` (+ ixtiyoriy `PAYMENT_CARD`).
Muhim: o'zgaruvchilar **bot xizmatiga** (GitHub'dan deploy bo'lgan service) kiritiladi, Postgres xizmatiga emas.
Biror o'zgaruvchi yo'q yoki xato bo'lsa, ilova qulamaydi: Deploy Logs'da "sozlamalarni tuzating" ro'yxati chiqadi, domeningizni brauzerda ochsangiz ham nima yetishmayotgani ko'rinadi, `/health` esa `missing` ro'yxatini qaytaradi.

## Ishga tushirishdan oldin tekshiruv (ixtiyoriy, Codespaces'da 1 daqiqa)
```
bash setup_dev.sh
```
Barcha qatorlar ✅ bo'lsa, kod to'g'ri ishlayapti (baza mantig'i, referal komissiyasi, promo-kod, kanallarni ajratish, admin himoyasi, API). Telegram'ga ulanmaydi.

## /start javob bermasa
Brauzerda `https://DOMENINGIZ/health` oching: `webhook_url` sizning haqiqiy domeningiz + `/wh/main` bo'lishi, `bot` — bot username'i, `webhook_error` bo'sh bo'lishi kerak.
`webhook_url` da `your-app` ko'rinsa — Railway Variables'dan `WEBHOOK_BASE_URL` ni o'chiring va qayta deploy qiling.

## ⭐ Stars do'koni (SMM bot)
SMM botda «⭐ Stars olish» tugmasi zamonaviy Mini App ochadi: username + tekshirish, miqdor (50–100 000) va tezkor tugmalar, jami summa, tasdiqlash oynasi, hisobni to'ldirish va profil.
Bot egasi sozlaydi (o'z botida): `/cfg star_price 220` (1 Stars narxi, so'm), `/cfg card 8600 ... Ism` (to'lov kartasi), `/cfg contact @admin`.
Narx, chegara va balans faqat server tomonida hisoblanadi; majburiy obuna Mini App'da ham har so'rovda tekshiriladi.

## Webhook 404 Not Found bo'lsa
1. Brauzerda `https://DOMENINGIZ/wh/main` oching. `{"ok":true,"app":"ismoil-bot-maker","endpoint":"/wh/main"...}` chiqishi kerak (Telegram bu manzilga POST yuboradi).
   `{"detail":"Not Found"}` yoki "Application not found" chiqsa — domen BOSHQA ilovaga/eski deployga ulangan.
2. `https://DOMENINGIZ/health` da `app` = `ismoil-bot-maker`, `build.commit` — GitHub'dagi oxirgi commit boshlanishi, `webhook_error` bo'sh, `selfcheck` = `ok` bo'lishi kerak.
3. Railway → shu servis → **Settings** da tekshiring:
   - **Source**: Repo `Maker-bot`, Branch `main` (kodni push qilgan branch), **Root Directory** bo'sh (fayllar repo ildizida bo'lsa).
   - **Deploy → Custom Start Command**: bo'sh qoldiring (yoki `sh start.sh`).
   - **Networking**: domen aynan shu servisga tegishli, boshqa servis/loyiha domeni emas.
4. Deployments → oxirgi deploy "Active" va commit nomi yangi ekanini tekshiring.

## Python va kutubxona versiyalari (muhim)
Loyiha **Python 3.11** da (Railway: `.python-version` + Dockerfile) ishlaydi; 3.11–3.13 mos. Python 3.14 va undan yangisida `pydantic-core` uchun tayyor wheel yo'q,
`pip` uni Rust bilan qurishga urinadi va **"Failed building wheel for pydantic-core"** xatosi chiqadi.
Codespaces'da Python versiyasi yangi bo'lsa: `bash setup_dev.sh` — u 3.11/3.12/3.13 ni topadi (yo'q bo'lsa `uv` orqali o'zi o'rnatadi), `.venv` yaratadi, kutubxonalarni o'rnatadi va `smoke_test.py` ni ishga tushiradi.
(Yoki Codespace'ni `.devcontainer` bilan qayta qurish: Command Palette → "Codespaces: Rebuild Container".)
