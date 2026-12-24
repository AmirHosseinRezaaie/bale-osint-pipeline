# 🔮 Persian Stalker — فاز ۰۶

> Project overview and full pipeline documentation: [`../../README.md`](../../README.md).

<div align="center">

<img src="assets/images/detective.png" alt="Persian Stalker detective" width="170" />

### 🕵️‍♂️ استاکر فارسی · **PERSIAN STALKER**

**ابزار هوشمند جست‌وجو، جمع‌آوری و تحلیل ردپای دیجیتال در تلگرام؛ سریع، دقیق و کاربردی.**

**`@persianstalker_bot`** در بله

[![Open in Bale](https://img.shields.io/badge/🤖%20Open%20in%20Bale-%40persianstalker__bot-16A5A5?style=for-the-badge)](https://ble.ir/persianstalker_bot)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Product](https://img.shields.io/badge/Product-v1-F59E0B?style=for-the-badge)
![Privacy](https://img.shields.io/badge/Privacy-conscious-8B5CF6?style=for-the-badge)

</div>

---

| | |
|---|---|
| **نام محصول** | استاکر فارسی · Persian Stalker |
| **یوزرنیم بات** | [@persianstalker_bot](https://ble.ir/persianstalker_bot) |
| **پلتفرم** | بله (Bale) |
| **توضیح کوتاه** | ابزار هوشمند جست‌وجو، جمع‌آوری و تحلیل ردپای دیجیتال در تلگرام؛ سریع، دقیق و کاربردی. |
| **وضعیت** | 🚀 نسخهٔ اول محصول — جست‌وجوی سراسری فعال، شروع با استیکر، پنل مدیر و مدیریت محتوا |

> [!NOTE]
> **نسخهٔ اول:** بات با برند **Persian Stalker** ثبت شده و تجربهٔ شروع با **استیکر خوش‌آمد**، منوی کاربر، **پنل مدیر** و **جست‌وجوی سراسری** آماده است. جست‌وجو با کلمات کاربر روی همهٔ سشن‌های متصل انجام می‌شود، نتایج را گروه‌بندی و صفحه‌بندی می‌کند و هر نتیجه را به‌صورت لینک قابل‌کلیک نشان می‌دهد. ارسال گیف به کاربر فعلاً غیرفعال است تا نسخهٔ اصلاح‌شدهٔ گیف‌ها جایگزین شود؛ مدیریت گیف در پنل مدیر فعال است.

> [!WARNING]
> **استفادهٔ مسئولانه:** این بات برای بررسی آیدی‌هایی است که خودت یا سازمانت مجاز به بررسی آن‌ها هستید. استاک بدون رضایت، ذخیره‌سازی نامحدود و انتشار دادهٔ افراد خارج از محدودهٔ پروژه و ریسک حقوقی/اخلاقی است.

## 👋 خوش‌آمد بات

<div align="center">

<img src="assets/images/detective.png" alt="Persian Stalker welcome" width="380" />

</div>

```text
🕵️‍♂️ PERSIAN STALKER در حال آماده‌سازی است!

🔍 کارآگاه عزیز، هنوز همه‌چیز برای شروع این مأموریت آماده نیست!

ما داریم آخرین بخش‌های استاکر فارسی رو تکمیل می‌کنیم تا به‌زودی بتونی سریع‌تر،
هوشمندانه‌تر و دقیق‌تر، ردپاهای دیجیتال رو دنبال کنی.

⚙️ بعضی از قابلیت‌ها هنوز در حال توسعه و آزمایش هستند.

⏳ فقط کمی صبور باش...
به‌زودی هیچ ردپایی از چشممون پنهان نمی‌مونه! 🖤

*Stay Tuned, Detective!*

👇 از منوی پایین یکی از بخش‌ها را انتخاب کن.
```

## 🎯 چشم‌انداز محصول

کاربر در بات آیدی یک نفر را می‌فرستد و بات:

1. به‌صورت زنده گروه‌های مشترک آن آیدی را می‌گیرد؛
2. پیام‌های همان آیدی را در آن گروه‌ها جمع‌آوری می‌کند؛
3. خروجی را به شکل **کارت اطلاعات، خلاصهٔ گروه‌ها و پیام‌های کلیدی** نشان می‌دهد؛
4. در صورت کمبود سکه/سهمیه، وضعیت را شفاف اعلام می‌کند.

این فاز هم رابط کاربری و هم موتور جمع‌آوری زنده را در خود دارد و برای اجرا به فایل یا کد فازهای دیگر وابسته نیست.

## 🎛️ نسخهٔ اول: رفتار کاربر و مدیر

| رفتار | نتیجه |
|---|---|
| `/start` کاربر عادی | استیکر **Wellcome** + متن «در حال آماده‌سازی» + کلیدهای چهارگانه |
| `/start` مدیر | ورود مستقیم به **پنل مدیریت** (بدون استیکر و پیام کاربر عادی) |
| کلیدهای شروع | 🔍 آشنایی با قابلیت‌ها · 📖 راهنمای بات · 📡 وضعیت پروژه · 💬 ارتباط با پشتیبانی |
| منوی کاربر | ۵ قابلیت (جست‌وجو/آرشیو/گزارش‌ها/تحلیل/تنظیمات) + پشتیبانی + بازگشت |
| هر قابلیت | پیام اختصاصی همان قابلیت + دکمه‌های بازگشت و پشتیبانی |
| کاربر مسدود | پیام «دسترسی مسدود شده» و عدم استفاده از قابلیت‌ها |

**پنل مدیر** (بر اساس `ADMIN_IDS` در `.env`):

| بخش | امکانات |
|---|---|
| 💬 مدیریت پیام‌ها | ویرایش ۱۱ متن ثابت با پیش‌نمایش، تأیید، ذخیره و نسخهٔ قبلی |
| 🎞️ مدیریت گیف و استیکر | جایگزینی/حذف استیکرها و گیف‌ها با `file_id`؛ ارسال گیف به کاربر فعلاً غیرفعال |
| 📢 اطلاع‌رسانی | اطلاع‌رسانی متنی به همه، پیش‌نمایش، تأیید، ارسال دسته‌ای، توقف و تاریخچه |
| 🚀 مدیریت قابلیت‌ها | وضعیت DEVELOPMENT/ACTIVE/DISABLED + فعال/غیرفعال با تأیید + ویرایش پیام |
| 👥 مدیریت کاربران | فهرست صفحه‌بندی‌شده، جست‌وجو، مسدود/رفع مسدودیت، آمار و پیام مستقیم |

> [!IMPORTANT]
> **آیدی مدیر با آیدی پشتیبانی فرق دارد:** مدیران از `ADMIN_IDS` (عددی) شناخته می‌شوند؛ `SUPPORT_ID` فقط برای نمایش راه ارتباطی به کاربران است.

## 🔍 جست‌وجوی سراسری

با انتخاب **🔍 جست‌وجوی جدید** از منوی کاربر، بات پیام زیر را می‌فرستد:

```text
خوش اومدی به جستجوگر ردپاهای بله!
اینجام تا بهت نشون بدم که تو کل بله چه اشخاصی ، چه زمانی و کجا این کلمه ای که گفتی رو استفاده کردن...
🕵️‍♂️ پس کلمه مدنظرت رو بفرست:

قیمت هر سرچ - 1 سکه 💰
```

سپس کلمهٔ کاربر را روی **تمام توکن‌ها/سشن‌های متصل** جست‌وجو می‌کند:

- جست‌وجو با `SearchMessages` و صفحه‌بندی `SearchMessageMore` انجام می‌شود؛ ابتدا با کوئری متنی خالص (`searchPieceText`) و در صورت نیاز با `searchScopeCondition` جایگزین (۱ و ۲).
- نتایج از همهٔ سشن‌ها جمع، بر اساس `(peer, rid)` **حذف تکراری** و ابتدا بر اساس **عمومی/لینک‌دار بودن** و سپس **ارتباط و تازگی** مرتب می‌شوند؛ یعنی صفحه‌های ابتدایی همیشه پیام‌های لینک‌دار کانال‌ها/گروه‌های عمومی را نشان می‌دهند و پیام‌های بدون لینک به صفحه‌های انتهایی می‌روند.
- هر صفحه حداکثر **۱۰ نتیجه** دارد؛ هر نتیجه یک خط شامل ایموجی نوع، متن کوتاه و **لینک قابل‌کلیک** است:

```text
🖼 [متن کوتاه پیام](https://ble.ir/sample_channel/123/1790000000000)
📄 [متن کوتاه پیام](https://ble.ir/sample_channel/456/1790000000001)
```

- زیر پیام، **۱۰ دکمهٔ فیلتر** (همه + ۹ نوع) و دکمه‌های **⏪ ◀️ ▶️ ⏩** برای صفحهٔ اول/قبل/بعد/آخر قرار دارد.
- نوع هر نتیجه از ایموجی ابتدای خط مشخص می‌شود: 👥 گروه، 📢 کانال، 🤖 ربات، 🖼 تصویر، 🎬 ویدیو، 📄 متن، 🔗 وب، 🎧 صدا، 💬 گفت‌وگو.
- هر نتیجه ممکن است در چند فیلتر ظاهر شود (مثلاً یک تصویر در کانال هم در «تصویر» و هم در «کانال»).
- قالب لینک عمومی کانال و گروه به‌صورت `https://ble.ir/<username>/<rid>/<date>` است و با `SEARCH_LINK_TEMPLATE` قابل تنظیم است.
- **فقط** پیام‌های کانال‌ها و گروه‌های عمومی (یوزرنیم‌دار) لینک‌دار می‌شوند. پیام‌های گروه‌های خصوصی و گفت‌وگوهای مستقیم هیچ لینکی ندارند و در انتهای نتایج قرار می‌گیرند؛ چون مسیر خصوصی `/c/` برای کاربران دیگر قابل بازکردن نیست و خطای «این پیام وجود ندارد» می‌دهد.
- برای نتایج جست‌وجو، بات یوزرنیم واقعی کانال‌ها/گروه‌ها را با `LoadGroups` بازیابی می‌کند؛ نتیجه‌ای که یوزرنیم عمومی ندارد بدون لینک نمایش داده می‌شود. آرشیوهای قدیمی هم هنگام نمایش دوباره از روی یوزرنیم عمومی بازسازی می‌شوند تا لینک خصوصی قبلی باقی نماند.
- نتایج جست‌وجو **در دیتابیس ذخیره نمی‌شوند** و فقط در حافظهٔ بات برای صفحه‌بندی نگه داشته می‌شوند.
- هر جست‌وجو **۱ سکه** هزینه دارد. سکهٔ اولیهٔ هر کاربر با `INITIAL_COINS` تعیین می‌شود.

### اتصال سشن‌های جست‌وجو

بات برای جست‌وجو به توکن **سشن‌های کاربری** نیاز دارد (نه توکن بات). توکن‌ها به ترتیب از این منابع خوانده و یکتا می‌شوند:

1. `SEARCH_TOKEN` در `.env` (یک توکن)
2. `SEARCH_TOKENS_FILE` (یک توکن در هر خط)
3. `SEARCH_SESSIONS_FILE` (مانیفست محلی `sessions/sessions.json`)
4. `SEARCH_SESSIONS_DIR` (فایل‌های `*.token`؛ پیش‌فرض `sessions/`)

پیش‌فرض‌ها فقط داخل پوشهٔ `sessions/` خود بات هستند و هیچ فایلی از فازهای دیگر خوانده نمی‌شود. نمونهٔ محلی:

```powershell
mkdir sessions
Set-Content sessions\main.token "<user-session-token>"
# یا:
Set-Content sessions\tokens.txt "<user-session-token>"
```

هیچ‌کدام از این مسیرها و فایل‌ها در گیت نیستند.

### 📂 آرشیو و 📊 گزارش‌ها

- **آرشیو جست‌وجو:** برای هر کاربر فقط آخرین جست‌وجو (کلیدواژه، زمان و نتایج) در `state/last_searches.json` ذخیره می‌شود؛ نمایش آرشیو سکه‌ای کم نمی‌کند و صفحه‌بندی/فیلترهای همان جست‌وجو در دسترس است.
- **گزارش‌ها:** سه عملکرد آخر هر کاربر (جست‌وجو و استاک) در `state/activity.json` نگه داشته می‌شود و در بخش «گزارش‌ها» نمایش داده می‌شود.
- هر دو فایل JSON محلی و سبک‌اند؛ دیتابیس، بک‌اند یا سرویس جداگانه‌ای لازم نیست و در `.gitignore` قرار دارند.

### ⌨️ منوی داخل باکس تایپ

علاوه بر دکمه‌های شیشه‌ای، منوی دائمی در باکس تایپ قرار می‌گیرد:

- **کاربر عادی:** جست‌وجوی جدید، آرشیو، گزارش‌ها، تحلیل هوشمند، تنظیمات، پشتیبانی، منوی اصلی.
- **مدیر:** مدیریت پیام‌ها، مدیریت گیف و استیکر، اطلاع‌رسانی، مدیریت قابلیت‌ها، مدیریت کاربران، پنل اصلی.

با هر انتخاب، پیام زیرمنوی قبلی حذف می‌شود تا فقط یک زیرمنوی فعال روی صفحه بماند؛ **پیام ریشهٔ `/start` یا پنل اصلی حذف نمی‌شود**. به این ترتیب کاربر پشت سر هم با انبوهی از دکمه‌ها روبه‌رو نمی‌شود، اما تاریخچهٔ شروع گفت‌وگو باقی می‌ماند.

## 🖼️ دارایی‌ها و طراحی

| فایل | کاربرد |
|---|---|
| [`assets/images/detective.png`](assets/images/detective.png) | تصویر خوش‌آمد و هویت بصری Persian Stalker |
| [`assets/images/profile.png`](assets/images/profile.png) | تصویر پروفایل بات (از قبل ثبت شده) |

| کلید | برچسب | معنی |
|---|---|---|
| `welcome` | 1-Wellcome | خوش‌آمدگویی بعد از `/start` |
| `search` | 2-Search | در حال جست‌وجو/استاک |
| `surprise` | 3-Surprise | استاک به دلیلی متوقف شد |
| `success` | 4-Success | استاک با موفقیت انجام شد |
| `not_enough` | 5-Not Enough | سکه یا امکانات کافی نیست |

هر گیف در دو فرمت `.gif` و `.webm` و هر استیکر به‌صورت `.png` در [`assets/stickers/`](assets/stickers/) قرار دارد.

## 🎨 ارسال استیکر

بستهٔ استیکر محصول با عنوان **«استاکر بله | @persianstalker»** ساخته شده است. روش نهایی و تأییدشده:

> **ارسال با `sendSticker` و `file_id` ذخیره‌شده** — بدون آپلود مجدد و بدون نیاز به اشتراک‌گذاری بسته.

هر استیکر یک‌بار از بسته برای بات فرستاده می‌شود، `file_id` آن در دیتابیس (`bot_media`) ذخیره می‌شود و مدیر می‌تواند آن را جایگزین یا حذف کند. در حال حاضر `/start` استیکر **Wellcome** را با همان `file_id` می‌فرستد و هیچ گیفی ارسال نمی‌شود. تست واقعی ارسال هر پنج استیکر موفق بود.

| کلید | دکمه | فایل |
|---|---|---|
| `welcome` | 🎨 1-Wellcome | `assets/stickers/welcome.png` |
| `search` | 🎨 2-Search | `assets/stickers/search.png` |
| `surprise` | 🎨 3-Surprise | `assets/stickers/surprise.png` |
| `success` | 🎨 4-Success | `assets/stickers/success.png` |
| `not_enough` | 🎨 5-Not Enough | `assets/stickers/not-enough.png` |

```text
callback_query.data = sticker:<key>
  → answerCallbackQuery
  → file_id = StickerVault.get(key)
  → POST {API_BASE}/sendSticker
       chat_id=<chat>
       sticker=<file_id>
```

**اگر `file_id`ها از دست رفتند:** کافی است همان پنج استیکر را دوباره برای بات بفرست و به حالت‌ها تخصیص بدهی. یک کپی پشتیبان خصوصی از `file_id`های فعلی در `_notes/sticker-file-ids-2026-12-18.json` و `_backup/` نگه داشته شده است (هر دو git-ignored). هنگام اجرا، این شناسه‌ها به‌صورت اولیه در دیتابیس seed می‌شوند.

```powershell
# بازیابی از بکاپ محلی (در صورت پاک‌شدن state)
Copy-Item "_backup\sticker-file-ids-2026-12-18.json" "state\sticker_ids.json"
```

## 🧭 معماری

```mermaid
flowchart TD
    U[👤 User] -->|/start or button| B[🤖 Persian Stalker]
    B --> H[handlers.py<br/>menus & commands]
    H --> A[api.py<br/>Bale Bot API]
    A --> C[🎞️ assets/stickers]
    H --> L[live.py<br/>live Phase 02/03 RPC]
    L --> P2[Bale<br/>common groups]
    L --> P3[Bale<br/>message search/history]
    L --> R[📊 Stalk report]
```

```text
06-stalker-bot/
├── stalker_bot/
│   ├── __main__.py        ← python -m stalker_bot
│   ├── cli.py             ← check / list-assets / send-sticker / polling
│   ├── config.py          ← .env و تنظیمات
│   ├── api.py             ← Bale Bot API
│   ├── assets.py          ← رجیستری گیف/استیکر
│   ├── content.py         ← متن‌های پیش‌فرض و کاتالوگ‌ها
│   ├── keyboards.py       ← منوهای کاربر و مدیر
│   ├── handlers.py        ← مسیر کاربر عادی و تشخیص مدیر
│   ├── admin.py           ← پنل مدیر (پیام/رسانه/قابلیت/کاربر/اطلاع‌رسانی)
│   ├── storage.py         ← SQLite: پیام‌ها، نسخه‌ها، رسانه، کاربران
│   ├── sticker_vault.py   ← مهاجرت file_idهای محلی
│   ├── search.py          ← جست‌وجوی سراسری سشن‌ها، دسته‌بندی، حذف تکراری و رندر
│   ├── runner.py          ← long polling
│   ├── live.py            ← اجرای زندهٔ گروه‌های مشترک و جمع‌آوری پیام‌ها
│   └── stalk.py           ← ساخت/نمایش/خروجی گزارش استاک
├── assets/
│   ├── images/            ← پروفایل و نمونهٔ منوها
│   └── stickers/          ← welcome/search/surprise/success/not-enough
├── tests/
├── data/                  ← دیتابیس SQLite (خارج از گیت)
├── state/                 ← بکاپ محلی file_id (خارج از گیت)
├── _backup/               ← نسخهٔ اصلی فایل‌های تحویلی (خارج از گیت)
├── _notes/                ← یادداشت‌های خصوصی (خارج از گیت)
├── .env.example
├── .gitignore
├── README.md
└── requirements.txt
```

## 🚀 نصب

```powershell
cd "J:\TelegramShowUserMassage\Phase9_Bale_PipeLine\bale-osint-pipeline\phases\06-stalker-bot"
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

توکن بات را از BotFather بله بگیر و در `.env` بگذار:

```dotenv
BOT_TOKEN=
```

هیچ توکنی نباید در گیت، README یا لاگ قرار بگیرد.

## ▶️ اجرا

```powershell
# بررسی اتصال و توکن
python -m stalker_bot --check

# دیدن دارایی‌ها (گیف + استیکر)
python -m stalker_bot --list-assets

# ارسال یک استیکر مشخص (برای تست سریع)
python -m stalker_bot --send-sticker 123456789 success

# اجرای دائمی بات
python -m stalker_bot

# اجرای محدود برای تست (بعد از ۵ آپدیت متوقف می‌شود)
python -m stalker_bot --max-updates 5
```

اگر `python -m stalker_bot` را با پایتون دیگری اجرا کنی که `bale-sdk` ندارد، entrypoint به‌طور خودکار همان `.venv` کنار پروژه را پیدا می‌کند و با آن دوباره اجرا می‌شود. برای جست‌وجو و استاک زنده، توکن سشن کاربری را در `sessions/tokens.txt` (یک توکن در هر خط) یا `SEARCH_TOKEN` در `.env` قرار بده.

سپس در بله به بات `/start` بده و دکمه‌ها را امتحان کن.

### ☁️ اجرا روی GitHub Actions (بدون سرور)

Workflow آمادهٔ اجرای بدون VPS در [`.github/workflows/stalker-bot.yml`](../../.github/workflows/stalker-bot.yml) قرار دارد. این Workflow هر ۶ ساعت یک نوبت ۵h45m اجرا می‌کند، توکن‌ها را از GitHub Secrets می‌خواند و وضعیت را با Actions cache نگه می‌دارد. مراحل کامل Deploy و Secretهای لازم در [`docs/deploy-github-actions.md`](../../docs/deploy-github-actions.md) آمده است.

## ⚙️ تنظیمات

| متغیر | پیش‌فرض | توضیح |
|---|---:|---|
| `BOT_TOKEN` | — | توکن بات (اجباری) |
| `API_BASE` | `https://tapi.bale.ai/bot{token}` | آدرس Bot API |
| `POLL_TIMEOUT` | `30` | زمان long polling |
| `REQUEST_TIMEOUT` | `30` | تایم‌اوت درخواست‌ها |
| `ASSETS_DIR` | `assets` | مسیر دارایی‌ها |
| `STATE_DIR` | `state` | ذخیرهٔ محلی `file_id`ها (git-ignored) |
| `ADMIN_IDS` | خالی | شناسه‌های عددی مدیران، جداشده با کاما |
| `SUPPORT_ID` | خالی | آیدی پشتیبانی برای نمایش به کاربر |
| `CHANNEL_URL` | خالی | لینک کانال اخبار |
| `DATABASE_PATH` | `data/stalker.db` | دیتابیس SQLite (git-ignored) |
| `SEARCH_TOKEN` | خالی | یک توکن سشن کاربری برای جست‌وجو |
| `SEARCH_TOKENS_FILE` | `sessions/tokens.txt` | فایل توکن‌ها (یک توکن در هر خط) |
| `SEARCH_SESSIONS_FILE` | `sessions/sessions.json` | مانیفست محلی سشن‌ها |
| `SEARCH_SESSIONS_DIR` | `sessions` | پوشهٔ محلی `*.token` |
| `SEARCH_MAX_PAGES` | `5` | سقف صفحه‌ها برای هر سشن |
| `SEARCH_MAX_RESULTS` | `200` | سقف نتایج ذخیره‌شده برای هر جست‌وجو |
| `SEARCH_PAGE_SIZE` | `10` | تعداد نتیجه در هر صفحهٔ بات |
| `SEARCH_TIMEOUT` / `SEARCH_CONCURRENCY` | `20` / `4` | تایم‌اوت و هم‌زمانی سشن‌ها |
| `SEARCH_LINK_TEMPLATE` | `https://ble.ir/{nick}/{rid}/{date}` | لینک پیام‌های کانال/گروه عمومی |
| `SEARCH_PRIVATE_LINK_TEMPLATE` | `https://ble.ir/c/{peer_id}/{rid}/{date}` | قدیمی/بدون استفاده؛ برای گروه‌های خصوصی دیگر لینکی ساخته نمی‌شود |
| `INITIAL_COINS` | `10` | سکهٔ اولیهٔ هر کاربر |
| `LOG_LEVEL` | `INFO` | سطح لاگ |
| `LOG_FILE` | `logs/stalker-bot.log` | فایل لاگ چرخشی |

## 🎞️ ارسال گیف به کاربر (فعلاً غیرفعال)

در نسخهٔ فعلی بات هیچ گیفی به کاربر ارسال نمی‌کند، اما مدیر می‌تواند کتابخانهٔ گیف‌ها را در پنل ببیند، پیش‌نمایش پنج گیف موجود را دریافت کند و آن‌ها را جایگزین یا حذف کند. در صورت نبود رسانهٔ ذخیره‌شده، پیش‌نمایش از فایل محلی `assets/stickers` ارسال می‌شود. کد `send_gif` برای نسخهٔ بعدی حفظ شده است:

Bale API شبیه Telegram Bot API است، اما همهٔ methodها در همهٔ نسخه‌ها فعال نیستند. `api.py` به ترتیب تلاش می‌کند:

1. `sendAnimation` با فایل `.gif`
2. `sendVideo` با فایل `.webm`
3. `sendVideo` با همان `.gif`
4. `sendDocument` با `.gif`

اولین پاسخ موفق برنده است؛ اگر همه شکست بخورند، خطای بدون توکن ثبت و به کاربر پیام کوتاه داده می‌شود.

## 🗄️ دیتابیس و مدیریت محتوا

دیتابیس SQLite در `DATABASE_PATH` (پیش‌فرض `data/stalker.db`، git-ignored) ساخته می‌شود:

| جدول | کاربرد |
|---|---|
| `bot_messages` | متن فعلی هر پیام با کلید ثابت (`welcome`, `search`, …) |
| `bot_message_versions` | نسخهٔ قبلی هر متن برای بازگردانی |
| `bot_features` | وضعیت `DEVELOPMENT`/`ACTIVE`/`DISABLED` و کلید پیام هر قابلیت |
| `bot_media` | `file_id` استیکرها/گیف‌ها به‌ازای هر کاربرد |
| `bot_media_versions` | تاریخچهٔ تغییر رسانه |
| `bot_users` | کاربران، وضعیت مسدود، تعداد درخواست، سکه و زمان |
| `broadcasts` / `broadcast_logs` | اطلاع‌رسانی و نتیجهٔ ارسال به هر کاربر |
| `admin_logs` | ثبت عملیات مدیر |

جریان ویرایش پیام: انتخاب پیام → نمایش متن فعلی → ارسال متن جدید → **پیش‌نمایش** → تأیید/ویرایش مجدد/لغو → ذخیره در `bot_messages` و ثبت نسخهٔ قبلی در `bot_message_versions`.

جریان رسانه: مدیر یک استیکر برای بات می‌فرستد؛ `file_id` گرفته می‌شود، پیش‌نمایش ارسال می‌شود و بعد از تأیید در `bot_media` جایگزین می‌شود. حذف نیاز به تأیید دارد و در صورت نبود رسانه، بات از حالت پیش‌فرض استفاده می‌کند.

## 🧪 تست‌ها

```powershell
python -m unittest discover -s tests -v
python -m compileall -q stalker_bot tests
```

پوشش: دیتابیس و نسخه‌ها، منوهای کاربر/مدیر، `/start` عادی و مدیر، ویرایش پیام با پیش‌نمایش، تغییر وضعیت قابلیت، جایگزینی استیکر، جست‌وجوی کاربر، ساخت URL/پیلود، اجرای زندهٔ استاک و رفتار حذف/جایگزینی پیام‌ها. هیچ تستی به شبکه یا توکن واقعی نیاز ندارد.

## 🕵️ گزارش استاک زنده

دکمهٔ «🕵️‍♂️ استاک» به منوی کاربر اضافه شده است. بات پنج روش ورود دارد: یوزرنیم، فوروارد، تستی، شناسهٔ عددی و بازگشت. با دریافت شناسه، بات ابتدا استیکر موفقیت را می‌فرستد، سپس پروفایل و گروه‌های مشترک را از بله می‌گیرد و پیام‌های هدف را در آن گروه‌ها جمع‌آوری می‌کند. نتیجهٔ نهایی از همین دادهٔ زنده ساخته می‌شود.

مدیران همین بخش را از دکمهٔ **«🕵️‍♂️ گزارش استاک مجاز»** در پنل مدیریت هم در دسترس دارند. دکمه‌های «بازگشت» در جریان استاک برای مدیر به پنل مدیریت و برای کاربر عادی به منوی قابلیت‌ها برمی‌گردند.

### ورود و دسترسی

هیچ چک فهرست رضایت یا فهرست درخواست‌کنندهٔ ویژه‌ای وجود ندارد؛ هر کاربر غیرمسدود می‌تواند از منوی اصلی استاک را انتخاب کند. نمایش گزارش فقط در گفت‌وگوی خصوصی بات مجاز است. بات برای اجرای زنده به همان سشن‌های کاربری بخش جست‌وجو نیاز دارد و مستقیماً با RPCهای بله کار می‌کند؛ هیچ فایل یا ماژولی از فازهای دیگر خوانده نمی‌شود.

### منابع و تنظیمات

| تنظیم | پیش‌فرض | کاربرد |
|---|---|---|
| `STALK_PAGE_SIZE` | `6` | تعداد گروه/پیام در هر صفحه (۱ تا ۲۰) |
| `STALK_MAX_PAGES` | `10` | سقف صفحه‌های جمع‌آوری برای هر گروه |
| `STALK_MAX_MESSAGES` | `0` | سقف پیام هر گروه (۰ = بدون سقف) |
| `STALK_TIMEOUT` | `20` | تایم‌اوت RPCهای استاک |

پنل عمیق، آمار انواع پیام، صفحه‌بندی گروه‌ها و پیام‌ها، گروه‌های مشترک، گروه‌های پرتکرار و خروجی CSV/JSON/HTML/TXT از دادهٔ زندهٔ جمع‌آوری‌شده ساخته می‌شوند. فایل خروجی فقط در `state/stalk_exports/` نوشته و برای همان درخواست‌کننده ارسال می‌شود.

### قابلیت‌های نیازمند فاز تکمیلی

- هماهنگ‌سازی چندسشنی برای اجرای هم‌زمان استاک: فعلاً هر درخواست با یک سشن سالم اجرا می‌شود و در صورت خطا سشن بعدی امتحان می‌شود.
- استخراج واکنش‌ها و فهرست دوستان: هنوز پیاده‌سازی نشده و دکمه‌ها پیام «به‌زودی» نشان می‌دهند.
- تشخیص کانال‌ها: هنوز پیاده‌سازی نشده و فعلاً غیرفعال است.
- لینک مستقیم پیام: هنگام جمع‌آوری فقط برای پیام‌های کانال‌ها/گروه‌های عمومی (یوزرنیم‌دار) ساخته می‌شود؛ پیام‌های گروه‌های خصوصی بدون لینک می‌مانند و در صفحه‌های انتهایی گزارش قرار می‌گیرند. متن هر پیام عمومی هم قابل‌کلیک است و قالب لینک با `SEARCH_LINK_TEMPLATE` تنظیم می‌شود.
- بازکردن پنجرهٔ اشتراک‌گذاری بومی بله: Bot API فعلی چنین کنترل کلاینتی را ارائه نمی‌کند؛ بات خلاصهٔ قابل کپی گزارش را می‌فرستد.
- دریافت فرستنده از فوروارد: فقط وقتی کلاینت بله فرادادهٔ فرستندهٔ اصلی را همراه فوروارد ارسال کند ممکن است؛ فوروارد ناشناس پذیرفته نمی‌شود.

## 🔒 امنیت و حریم خصوصی

- `BOT_TOKEN` فقط در `.env` یا environment؛ در لاگ/پاسخ/README نمی‌آید.
- `state/`، `data/`، `_notes/`، `_backup/` و `logs/` در `.gitignore` هستند.
- دیتابیس محلی فقط شناسه/نام کاربر، وضعیت مسدودیت و متن‌های مدیریتی را نگه می‌دارد و در گیت نیست.
- ورودی آیدی اعتبارسنجی و نرمال‌سازی می‌شود؛ اطلاعات از RPCهای بله و با سشن کاربری همان بات خوانده می‌شود.
- گزارش در حافظه به شناسهٔ درخواست‌کننده متصل است و خروجی فقط برای همان درخواست‌کننده ارسال می‌شود.
- توکن‌های سشن فقط از `.env` یا پوشهٔ محلی `sessions/` خوانده می‌شوند و در گیت نیستند.
- پیام‌های منو حذف نمی‌شوند؛ فقط صفحه‌های متوالی نتیجهٔ جست‌وجو/صفحه‌بندی استاک با پیام قبلی جایگزین می‌شوند.
- ارسال نتایج استاک با `protect_content` انجام می‌شود تا در صورت پشتیبانی بله، کپی/اسکرین‌شات محدود شود؛ در صورت رد شدن توسط API، بات بدون این پارامتر دوباره تلاش می‌کند.
- فایل‌های خروجی در `state/stalk_exports/` قرار می‌گیرند؛ `state/`، `data/`، `logs/` و `sessions/` در `.gitignore` هستند.

## 🇬🇧 English Overview

**Persian Stalker** ([`@persianstalker_bot`](https://ble.ir/persianstalker_bot)) is the product
front-end for the OSINT pipeline: *"a smart tool for searching, collecting and analysing digital
footprints on Telegram — fast, precise and practical."* In its full flow, a user sends a username,
the bot runs **Phase 02 (common groups)** and **Phase 03 (message collection)** for that target, and
returns a readable report.

Version 1 now separates **admin** and **regular-user** behavior. `/start` for a regular user sends the
**Wellcome sticker** plus a "coming soon" text and four buttons (features, help, status, support).
The user menu exposes five features with dedicated messages. Admins are recognized by `ADMIN_IDS`
and land in a five-section panel: message editing (11 texts, preview/confirm/version history), media
management (stickers by stored `file_id`; GIFs paused), text broadcasts with progress/stop/history,
feature statuses (`DEVELOPMENT`/`ACTIVE`/`DISABLED`), and user management (list/search/block/stats/
direct message). All content and state live in a local SQLite database (`data/`, git-ignored).

Global search is live: the user sends a keyword, the bot queries every connected user session with
`SearchMessages`/`SearchMessageMore`, deduplicates results across sessions by `(peer, rid)`, sorts by
relevance and activity, and renders up to 10 linked results per page. Every line starts with one of
the nine type emojis (group, channel, bot, photo, video, text, web, audio, chat); filter buttons for
all nine types and first/prev/next/last page arrows sit under the message. Search result state is
memory-only; each search costs one coin from the user's balance. User session tokens are read from
`SEARCH_TOKEN`, a token file, the local session manifest, or `*.token` folders inside the bot's own
`sessions/` directory; none of them are ever logged or committed.

The stalk report runs live: after receiving an identifier, it sends the success sticker, resolves the
target profile, fetches mutual groups, collects the target's messages from each group with Bale
search/history RPCs, and renders the result. It uses no exports from other phases and no consent or
requester allowlist; reports are shown only in private chat. Each message includes its extracted
link. Stalk messages request `protect_content` where the Bale Bot API supports it. Reactions, friends
and channel membership remain follow-up work.

No GIF is sent by the bot in this version; only the Wellcome sticker is user-facing. Sticker delivery
uses **stored `file_id`s**; raw PNG/WEBP uploads, `sendDocument` and `sendPhoto` were tested and
rejected because Bale could not render them as a sticker. `--check`, `--list-assets`,
`--send-sticker CHAT_ID ASSET` and `--max-updates N` remain for manual testing.

## 📦 Backup

فایل‌های اولیه با نام‌های قدیمی در [`_backup/provided-assets/`](_backup/) نگهداری می‌شوند (از گیت حذف/ignore شده‌اند). نام‌گذاری استاندارد جدید در `assets/` است.

<div align="center">

**فاز ۰۶ · Persian Stalker · Product v1 · Ethical by design**

</div>
