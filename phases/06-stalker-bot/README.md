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
| **وضعیت** | 🚀 نسخهٔ اول محصول — تجربهٔ شروع، منو و پنج حالت گیف · ✅ ارسال گیف تست‌شده |

> [!NOTE]
> **نسخهٔ اول:** بات با برند **Persian Stalker** ثبت شده و تجربهٔ شروع، منوی دکمه‌ای و پنج گیف حالت (خوش‌آمد، جست‌وجو، توقف، موفقیت، کمبود سکه) آماده است. اتصال کامل موتور استاک (فاز ۰۲ و ۰۳) در گام بعدی محصول انجام می‌شود.

> [!WARNING]
> **استفادهٔ مسئولانه:** این بات برای بررسی آیدی‌هایی است که خودت یا سازمانت مجاز به بررسی آن‌ها هستید. استاک بدون رضایت، ذخیره‌سازی نامحدود و انتشار دادهٔ افراد خارج از محدودهٔ پروژه و ریسک حقوقی/اخلاقی است.

## 👋 خوش‌آمد بات

<div align="center">

<img src="assets/images/detective.png" alt="Persian Stalker welcome" width="380" />

</div>

```text
👋 به *PERSIAN STALKER* خوش اومدی!

🕵️‍♂️ اینجا ردپاها گم نمی‌شن!

با Persian Stalker می‌تونی پیام‌های عمومی رو در گروه‌های تلگرام جست‌وجو کنی،
ردپاهای دیجیتال رو پیدا کنی و اطلاعات به‌دست‌اومده رو یکجا بررسی کنی.

⚡ سریع، هوشمند و یکپارچه.

🔍 آماده‌ای جست‌وجو رو شروع کنی؟

*Let's Find The Footprints!* 🖤
```

## 🎯 چشم‌انداز محصول

کاربر در بات آیدی یک نفر را می‌فرستد و بات:

1. با **فاز ۰۲** گروه‌های مشترک آن آیدی را می‌گیرد؛
2. با **فاز ۰۳** پیام‌های همان آیدی را در آن گروه‌ها استخراج می‌کند؛
3. خروجی را به شکل **کارت اطلاعات، خلاصهٔ گروه‌ها و پیام‌های کلیدی** نشان می‌دهد؛
4. در صورت کمبود سکه/سهمیه، وضعیت را شفاف اعلام می‌کند.

این فاز، **لایهٔ رابط کاربری** آن پایپ‌لاین است؛ موتور جمع‌آوری در فازهای قبلی می‌ماند.

## 🎛️ نسخهٔ اول: تجربهٔ شروع و منو

| رفتار | نتیجه |
|---|---|
| `/start` | ارسال گیف **1-Wellcome** + پیام خوش‌آمد + منوی دکمه‌ای |
| دکمه‌های منو | ارسال همان گیف مربوطه (Search / Surprise / Success / Not Enough) |
| نوشتن نام گیف | `4-Success`، `success` یا `4` هم همان گیف را می‌فرستد |
| `/menu` | نمایش دوبارهٔ منوی تست |
| `/help` | راهنما |
| پیام ناشناس | پیام راهنما + منو |

<div align="center">

| | | |
|:---:|:---:|:---:|
| 👋 **1-Wellcome** | 🔎 **2-Search** | 😮 **3-Surprise** |
| ✅ **4-Success** | 🪙 **5-Not Enough** | |

</div>

## 🖼️ دارایی‌ها و طراحی

| فایل | کاربرد |
|---|---|
| [`assets/images/detective.png`](assets/images/detective.png) | تصویر خوش‌آمد و هویت بصری Persian Stalker |
| [`assets/images/profile.png`](assets/images/profile.png) | تصویر پروفایل بات (از قبل ثبت شده) |
| [`assets/images/user-menu-example.jpg`](assets/images/user-menu-example.jpg) | نمونهٔ منوی کاربر در طراحی نهایی |
| [`assets/images/stalk-menu-example.jpg`](assets/images/stalk-menu-example.jpg) | نمونهٔ منوی استاک در طراحی نهایی |

| کلید | برچسب | معنی |
|---|---|---|
| `welcome` | 1-Wellcome | خوش‌آمدگویی بعد از `/start` |
| `search` | 2-Search | در حال جست‌وجو/استاک |
| `surprise` | 3-Surprise | استاک به دلیلی متوقف شد |
| `success` | 4-Success | استاک با موفقیت انجام شد |
| `not_enough` | 5-Not Enough | سکه یا امکانات کافی نیست |

هر گیف در دو فرمت `.gif` و `.webm` در [`assets/stickers/`](assets/stickers/) قرار دارد تا هم برای انیمیشن و هم برای ویدیو/سند قابل استفاده باشد.

## 🧭 معماری

```mermaid
flowchart TD
    U[👤 User] -->|/start or button| B[🤖 Persian Stalker]
    B --> H[handlers.py<br/>menus & commands]
    H --> A[api.py<br/>Bale Bot API]
    A --> C[🎞️ assets/stickers]
    H -. future .-> S[services/stalker.py]
    S --> P2[Phase 02<br/>common groups]
    S --> P3[Phase 03<br/>messages]
    S --> R[📊 Stalk report]
```

```text
06-stalker-bot/
├── stalker_bot/
│   ├── __main__.py        ← python -m stalker_bot
│   ├── cli.py             ← check / list-assets / send / polling
│   ├── config.py          ← .env و تنظیمات
│   ├── api.py             ← Bale Bot API + fallback ارسال گیف
│   ├── assets.py          ← رجیستری پنج GIF
│   ├── keyboards.py       ← منوی دکمه‌ای
│   ├── handlers.py        ← رفتار /start، دکمه‌ها و متن‌ها
│   ├── runner.py          ← long polling
│   └── services/          ← اتصال آیندهٔ فاز ۰۲ و ۰۳
├── assets/
│   ├── images/            ← پروفایل و نمونهٔ منوها
│   └── stickers/          ← welcome/search/surprise/success/not-enough
├── tests/
├── _backup/               ← نسخهٔ اصلی فایل‌های تحویلی (خارج از گیت)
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

# دیدن پنج دارایی
python -m stalker_bot --list-assets

# ارسال یک گیف مشخص به یک چت (برای تست سریع)
python -m stalker_bot --send 123456789 success

# اجرای دائمی بات
python -m stalker_bot

# اجرای محدود برای تست (بعد از ۵ آپدیت متوقف می‌شود)
python -m stalker_bot --max-updates 5
```

سپس در بله به بات `/start` بده و دکمه‌ها را امتحان کن.

## ⚙️ تنظیمات

| متغیر | پیش‌فرض | توضیح |
|---|---:|---|
| `BOT_TOKEN` | — | توکن بات (اجباری) |
| `API_BASE` | `https://tapi.bale.ai/bot{token}` | آدرس Bot API |
| `POLL_TIMEOUT` | `30` | زمان long polling |
| `REQUEST_TIMEOUT` | `30` | تایم‌اوت درخواست‌ها |
| `ASSETS_DIR` | `assets` | مسیر دارایی‌ها |
| `LOG_LEVEL` | `INFO` | سطح لاگ |
| `LOG_FILE` | `logs/stalker-bot.log` | فایل لاگ چرخشی |

## 🎞️ ارسال گیف چگونه کار می‌کند؟

Bale API شبیه Telegram Bot API است، اما همهٔ methodها در همهٔ نسخه‌ها فعال نیستند. `api.py` به ترتیب تلاش می‌کند:

1. `sendAnimation` با فایل `.gif`
2. `sendVideo` با فایل `.webm`
3. `sendVideo` با همان `.gif`
4. `sendDocument` با `.gif`

اولین پاسخ موفق برنده است؛ اگر همه شکست بخورند، خطای بدون توکن ثبت و به کاربر پیام کوتاه داده می‌شود.

## 🧪 تست‌ها

```powershell
python -m unittest discover -s tests -v
python -m compileall -q stalker_bot tests
```

پوشش: رجیستری دارایی‌ها، منو و callbackها، رفتار `/start` و دکمه‌ها، ساخت URL/پیلود و fallback ارسال، خواندن خروجی فاز ۰۲/۰۳ و سرویس استاک. هیچ تستی به شبکه یا توکن واقعی نیاز ندارد.

## 🗺️ گام بعدی (استاک واقعی)

| گام | کار |
|---:|---|
| ۱ | اتصال `StalkService` به دکمهٔ «استاک شخص» و گرفتن آیدی از کاربر |
| ۲ | اجرای فاز ۰۲ برای آیدی (خواندن خروجی یا اجرای subprocess) |
| ۳ | اجرای فاز ۰۳ روی گروه‌های مشترک |
| ۴ | تولید کارت گزارش: تعداد گروه/پیام، نمونه‌ها، لینک‌ها و redaction |
| ۵ | سکه/سهمیه، صف درخواست و محدودیت نرخ در سطح بات |
| ۶ | ذخیره‌سازی اختیاری و سیاست نگهداری |

## 🔒 امنیت و حریم خصوصی

- `BOT_TOKEN` فقط در `.env` یا environment؛ در لاگ/پاسخ/README نمی‌آید.
- `sessions/`، `logs/` و `_backup/` در `.gitignore` هستند.
- در این مرحله هیچ داده‌ای از کاربر ذخیره نمی‌شود.
- ورودی آیدی در گام بعد اعتبارسنجی و نرمال‌سازی می‌شود؛ خروجی استاک فقط برای همان کاربر و با redaction نمایش داده می‌شود.
- بات برای بررسی مجاز است، نه رصد بدون رضایت.

## 🇬🇧 English Overview

**Persian Stalker** ([`@persianstalker_bot`](https://ble.ir/persianstalker_bot)) is the product
front-end for the OSINT pipeline: *"a smart tool for searching, collecting and analysing digital
footprints on Telegram — fast, precise and practical."* In its full flow, a user sends a username,
the bot runs **Phase 02 (common groups)** and **Phase 03 (message collection)** for that target, and
returns a readable report.

Version 1 ships the branded **welcome experience** and the **GIF/menu test harness**: `/start` sends
the *1-Wellcome* animation and a
two-column inline menu; every button sends its matching asset (*2-Search*, *3-Surprise*,
*4-Success*, *5-Not Enough*). Typing a label/key/number also triggers the GIF. `--check`,
`--list-assets`, `--send CHAT_ID ASSET` and `--max-updates N` make manual testing quick. The exact
welcome copy is preserved in the Persian section above.

The implementation is a small long-polling client (`api.py`) with a method fallback chain
(`sendAnimation` → `sendVideo` → `sendDocument`) because Bale deployments differ. Handlers never log
the bot token. The `services/` package already defines providers that read Phase 02 and Phase 03
outputs, ready to be wired into the real "Stalk person" flow next.

## 📦 Backup

فایل‌های اولیه با نام‌های قدیمی در [`_backup/provided-assets/`](_backup/) نگهداری می‌شوند (از گیت حذف/ignore شده‌اند). نام‌گذاری استاندارد جدید در `assets/` است.

<div align="center">

**فاز ۰۶ · Persian Stalker · Product v1 · Ethical by design**

</div>
