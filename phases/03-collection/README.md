# 📨 فاز ۰۳ — استخراج پیام‌های یک کاربر

> Project overview and full pipeline documentation: [`../../README.md`](../../README.md).

<div align="center">

### Single-Target Message Collector · Resumable

**از خروجی فاز ۰۲ تا فهرست پیام‌های یک نفر در گروه‌های مشترک**

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Input](https://img.shields.io/badge/Input-Phase%2002%20JSON-8B5CF6?style=for-the-badge)
![Resume](https://img.shields.io/badge/Checkpoint-Per%20Page-16A34A?style=for-the-badge)

</div>

---

> [!IMPORTANT]
> **مستقل از سایر فازها:** محیط مجازی، وابستگی‌ها، `.env`، توکن ورود، لاگ، checkpoint و خروجی مخصوص همین ماژول هستند. هیچ توکن یا تنظیمی از فاز ۰۱ یا ۰۲ خوانده نمی‌شود. تنها ارتباط با فاز ۰۲، **خواندن فایل `common_groups.json`** به‌عنوان ورودی است.

> [!WARNING]
> **استفادهٔ مسئولانه:** این ماژول فقط پیام‌هایی را می‌خواند که بله به حساب واردشده نشان می‌دهد، در گروه‌هایی که خودت عضو آن‌ها هستی و با هدف مشخص. رصد افراد بدون رضایت، ذخیره‌سازی نامحدود و انتشار دادهٔ خام خارج از محدودهٔ پروژه است. خروجی این فاز دادهٔ عملیاتی حساس است و نباید در Git یا فضای عمومی قرار بگیرد.

## ✨ این نسخه چه می‌کند؟

1. خروجی JSON فاز ۰۲ را می‌خواند و کاربر هدف را پیدا می‌کند.
2. فهرست گروه‌های مشترک همان کاربر را برمی‌دارد.
3. برای هر گروه، تاریخچهٔ پیام‌ها را صفحه‌به‌صفحه می‌خواند و **فقط پیام‌های همان فرستنده** را نگه می‌دارد.
4. پیام‌ها را صفحه‌به‌صفحه ذخیره می‌کند، checkpoint را بعد از هر صفحه به‌روزرسانی می‌کند و در پایان یک JSON واحد برای آن شخص می‌سازد.

> [!NOTE]
> **چرا پیمایش تاریخچه و نه «جست‌وجوی کاربر»؟** در API فعلی بله، شرایط `searchSender` و `searchPeerCondition` در `SearchMessages` نتیجهٔ قابل‌اتکا نمی‌دهند: جست‌وجو فقط با متن کار می‌کند و فیلتر فرستنده حتی برای فرستنده‌ای که پیامش قطعاً وجود دارد صفر برمی‌گرداند. بنابراین مسیر پیش‌فرض، پیمایش تاریخچه و فیلتر محلی بر اساس `senderUid` است. مسیر جست‌وجو به‌صورت آزمایشی باقی مانده و اگر روزی درست کار کند، خودکار استفاده می‌شود.

## 🧭 گردش کار

```text
phases/02-common-groups/output/common_groups.json
        │
        ▼
خواندن ورودی + انتخاب یک کاربر
        │
        ▼
resolve شناسهٔ کاربر (uid) در بله
        │
        ▼
برای هر گروه مشترک:
   گرفتن access_hash گروه در صورت نیاز
        │
        ▼
   پیمایش تاریخچهٔ گروه (صفحه‌به‌صفحه) و فیلتر فرستنده
        │
        ├── صفحه ──► JSONL خام + checkpoint  ──► صفحهٔ بعد
        │
        └── پایان ──► وضعیت success
        │
        ▼
output/messages/<target>.json  (پیام‌ها + گزارش گروه‌ها)
```

**منبع داده:** `bale.messaging.v2.Messaging/LoadHistory` با صفحه‌بندی بر اساس `date` و فیلتر `senderUid`. مسیر آزمایشی: `bale.search.v1.Search/SearchMessages` با `searchSender` و صفحه‌بندی `SearchMessageMore`/`loadMoreState`.

## 🧩 قابلیت‌ها

| قابلیت | شرح |
|---|---|
| 🎯 هدف واحد | یک شناسهٔ بله؛ username یا شناسهٔ عددی/تلفن |
| 🕸️ همهٔ گروه‌های مشترک | از خروجی فاز ۰۲ خوانده می‌شود و قابل محدودکردن با `--group` است |
| 🔍 فیلتر فرستنده | فقط پیام‌های همان `senderUid` نگه داشته می‌شود؛ نتیجهٔ نامرتبط کنار گذاشته می‌شود |
| 🗂️ پیمایش تاریخچه | صفحه‌بندی با `limit`، بازهٔ `--from-date`/`--since-date`، توقف خودکار با `--empty-page-limit` و سقف صفحه/پیام |
| 🧪 مسیر آزمایشی | `--method search` (جست‌وجوی متنی بله) با fallback خودکار به تاریخچه |
| 💾 Checkpoint هر صفحه | ذخیرهٔ اتمیک بعد از هر صفحه، همراه با cursor صفحهٔ بعد |
| 🔁 Resume | ادامهٔ همان گروه از همان cursor؛ پیام‌های تکراری با `rid` حذف می‌شوند |
| 🧾 خروجی دولایه | JSONL خام برای بازسازی/بازبینی + JSON نهایی برای مصرف |
| 🛡️ جلوگیری از اجرای هم‌زمان | فایل lock برای checkpoint |
| 🐢 کنترل سرعت | تأخیر قابل تنظیم بین صفحه‌ها و backoff نمایی |
| 📊 لاگ چرخشی | رخدادهای مهم روی دیسک و کنسول، بدون متن پیام و بدون شناسه |

---

## 🚀 نصب و راه‌اندازی ویندوز

```powershell
cd "J:\TelegramShowUserMassage\Phase9_Bale_PipeLine\bale-osint-pipeline\phases\03-collection"
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -m collection --login
```

توکن در `.bale_token` همین پوشه ذخیره می‌شود؛ از توکن فازهای دیگر استفاده نمی‌شود.

---

## 📥 ورودی

ورودی، خروجی JSON فاز ۰۲ است. مسیر پیش‌فرض در `.env`:

```dotenv
INPUT_FILE=../02-common-groups/output/common_groups.json
```

اگر مسیر دیگری داری:

```powershell
python -m collection "@sample_user_01" --input "D:\path\to\common_groups.json"
```

جزئیات ساختار و قواعد: [`input/README.md`](input/README.md). فایل نمونهٔ ساختگی: [`input/common_groups.sample.json`](input/common_groups.sample.json).

> [!NOTE]
> فایل واقعی ورودی شامل username، شناسه و متادیتای گروه‌هاست و در Git نادیده گرفته می‌شود. آن را داخل `input/` کپی نکن؛ همان مسیر خروجی فاز ۰۲ را استفاده کن.

---

## ⚙️ تنظیم `.env`

```dotenv
BALE_TOKEN=

INPUT_FILE=../02-common-groups/output/common_groups.json
CHECKPOINT_FILE=output/collection_checkpoint.json
OUTPUT_DIR=output
RAW_DIR=output/raw

COLLECTION_METHOD=history
RESUME=true

PAGE_SIZE=100
MAX_PAGES=2000
MAX_MESSAGES=0
FROM_DATE=
SINCE_DATE=
EMPTY_PAGE_LIMIT=0

RPC_TIMEOUT=20
REQUEST_DELAY_SECONDS=1
MAX_RETRIES=2
RETRY_BACKOFF_SECONDS=2

LOG_LEVEL=INFO
LOG_FILE=logs/collection.log
LOG_MAX_BYTES=2000000
LOG_BACKUP_COUNT=5
```

| متغیر | پیش‌فرض | توضیح |
|---|---:|---|
| `INPUT_FILE` | `../02-common-groups/output/common_groups.json` | خروجی فاز ۰۲ |
| `CHECKPOINT_FILE` | `output/collection_checkpoint.json` | مسیر checkpoint |
| `OUTPUT_DIR` | `output` | محل JSON نهایی |
| `RAW_DIR` | `output/raw` | محل JSONL خام |
| `COLLECTION_METHOD` | `history` | `history` (پیش‌فرض) یا `search` (آزمایشی) |
| `RESUME` | `true` | ادامه از وضعیت قبلی |
| `PAGE_SIZE` | `100` | اندازهٔ هر صفحه (۱ تا ۵۰۰) |
| `MAX_PAGES` | `2000` | سقف ایمنی صفحه در هر گروه |
| `MAX_MESSAGES` | `0` | سقف پیام در هر گروه؛ `0` یعنی بی‌نهایت |
| `FROM_DATE` | خالی | شروع پیمایش از این تاریخ UTC (`YYYY-MM-DD`)؛ پیام‌های جدیدتر خوانده نمی‌شوند |
| `SINCE_DATE` | خالی | توقف پیمایش در این تاریخ UTC (`YYYY-MM-DD`)؛ پیام‌های قدیمی‌تر نادیده گرفته می‌شوند |
| `EMPTY_PAGE_LIMIT` | `0` | اگر این تعداد صفحهٔ پشت‌سرهم پیام جدیدی نداشت، پیمایش گروه متوقف می‌شود؛ `0` یعنی هرگز |
| `RPC_TIMEOUT` | `20` | timeout هر RPC بر حسب ثانیه |
| `REQUEST_DELAY_SECONDS` | `1` | فاصلهٔ بین صفحه‌ها |
| `MAX_RETRIES` | `2` | تلاش مجدد برای خطاهای گذرا |
| `RETRY_BACKOFF_SECONDS` | `2` | زمان پایهٔ backoff نمایی |

---

## ▶️ اجرا

دیدن گروه‌های مشترک هدف، بدون هیچ درخواست شبکه‌ای:

```powershell
python -m collection "@sample_user_01" --list-groups
```

اجرای واقعی:

```powershell
python -m collection "@sample_user_01"
```

فقط یک گروه خاص (تکرارپذیر):

```powershell
python -m collection "@sample_user_01" --group 123456 --group 654321
```

بازهٔ زمانی و سقف‌ها (برای گروه‌های بزرگ مهم است):

```powershell
python -m collection "@sample_user_01" --since-date 2023-01-01
python -m collection "@sample_user_01" --from-date 2024-06-01 --since-date 2024-01-01
python -m collection "@sample_user_01" --empty-page-limit 40
python -m collection "@sample_user_01" --page-size 100 --max-pages 400
python -m collection "@sample_user_01" --max-messages 500
```

- `--from-date` کرسر شروع را روی همان تاریخ می‌گذارد؛ پیام‌های جدیدتر از آن خوانده نمی‌شوند.
- `--since-date` مرز پایان است؛ وقتی پیمایش به آن رسید متوقف می‌شود.
- `--empty-page-limit N` اگر N صفحهٔ پشت‌سرهم پیام جدیدی نداشت، پیمایش همان گروه را متوقف می‌کند (عمداً پیش‌فرض `0` = خاموش، چون ممکن است پیام‌ها پراکنده باشند).

مسیر آزمایشی جست‌وجو (اگر بله روزی فیلتر فرستنده را درست کند):

```powershell
python -m collection "@sample_user_01" --method search
```

> [!NOTE]
> در `--method search` اگر اولین صفحهٔ جست‌وجو خالی برگردد، برنامه خودکار به پیمایش تاریخچه سوییچ می‌کند و همان گروه را کامل می‌کند؛ در خروجی، `method_used` نشان می‌دهد واقعاً از کدام مسیر استفاده شده است.

> [!NOTE]
> سرور بله در هر درخواست `LoadHistory` حداکثر **۴۰ پیام** برمی‌گرداند؛ بزرگ‌ترکردن `PAGE_SIZE` از این مقدار اثری ندارد و فقط تعداد درخواست‌ها را تعیین می‌کند.

شروع تازه و نادیده‌گرفتن checkpoint:

```powershell
python -m collection "@sample_user_01" --reset-checkpoint
```

ذخیره در مسیر دلخواه:

```powershell
python -m collection "@sample_user_01" --json-out "D:\osint\sample_user_01.json"
```

> [!NOTE]
> برای شناسهٔ عددی/تلفن، همان مقدار را بده (`@09121234567` یا `09121234567`). ارقام فارسی و عربی-هندی هم نرمال می‌شوند.

### exit codeها

| کد | معنی |
|---:|---|
| `0` | همهٔ گروه‌ها کامل شدند |
| `2` | جمع‌آوری ناقص است (`failed`، `pending` یا `truncated`)؛ همان فرمان را دوباره اجرا کن یا بازهٔ تاریخ را بازتر کن |
| `1` | خطای اجرا (ورودی، توکن، مسیر یا خطای غیرمنتظره) |
| `130` | توقف با Ctrl+C؛ checkpoint سالم می‌ماند |

خلاصهٔ پایانی اجرا شامل `groups`، `successful`، `failed`، `pending`، `truncated` و `messages` است. اگر `truncated` بزرگ‌تر از صفر باشد یعنی گروه به سقف `MAX_PAGES`/`MAX_MESSAGES`/`EMPTY_PAGE_LIMIT` خورده و خروجی کامل نیست.

---

## 📤 خروجی

### JSON نهایی

```text
output/messages/<target>.json
```

```json
{
  "target": {
    "username": "sample_user_01",
    "uid": 123456789,
    "identifier_type": "username",
    "match_method": "exact_nick"
  },
  "source": "Bale Messaging.LoadHistory",
  "collected_at": "2026-01-01T00:00:00+00:00",
  "totals": { "groups": 1, "messages": 310, "reported_total": 0 },
  "groups": [
    {
      "group_id": 123456,
      "title": "Sample discussion group",
      "status": "success",
      "reason_code": null,
      "truncated": false,
      "collected": 310,
      "scanned": 4250,
      "method_used": "history",
      "reported_total": 0,
      "messages": [
        {
          "rid": 111,
          "date": 1700000000000,
          "sender_id": 123456789,
          "kind": "text",
          "text": "…",
          "media": null,
          "reply_to_rid": null,
          "edited_at": null,
          "raw_variant": "textMessage",
          "source": "search",
          "group_id": 123456
        }
      ]
    }
  ]
}
```

- پیام‌ها بر اساس `(date, rid)` صعودی مرتب می‌شوند.
- `kind` یکی از `text`، `media`، `sticker`، `service`، `empty`، `unknown` است.
- برای رسانه، `media` شامل `kind` (`photo`/`video`/`voice`/`audio`/`gif`/`document`)، `mime`، `name`، `size`، ابعاد و `caption` است.
- `scanned` تعداد پیام‌هایی است که برای رسیدن به پیام‌های این فرد خوانده شده (هزینهٔ پیمایش را نشان می‌دهد).
- `collected` تعداد واقعی ذخیره‌شده است. `reported_total` فقط در مسیر جست‌وجو معنا دارد؛ در پیمایش تاریخچه `0` است.

### JSONL خام

```text
output/raw/<target>/<group_id>.jsonl
```

هر خط یک پیام است. این فایل منبع بازسازی JSON نهایی و مبنای حذف تکراری‌هاست؛ در اجرای resume از همان استفاده می‌شود.

---

## 💾 Checkpoint و بازیابی

```text
output/collection_checkpoint.json
```

```json
{
  "schema_version": 1,
  "input_file": "common_groups.json",
  "input_sha256": "…",
  "targets": [
    {
      "username": "sample_user_01",
      "uid": 123456789,
      "identifier_type": "username",
      "match_method": "exact_nick",
      "groups": [
        {
          "group_id": 123456,
          "title": "Sample discussion group",
          "access_hash": 1,
          "status": "in_progress",
          "collected": 150,
          "reported_total": 0,
          "pages": 3,
          "scanned": 2100,
          "method_used": "history",
          "load_more_state": null,
          "before_date": null,
          "attempts": 1,
          "reason_code": null,
          "truncated": false
        }
      ]
    }
  ]
}
```

وضعیت‌های گروه:

| وضعیت | معنی |
|---|---|
| `pending` | هنوز شروع نشده |
| `in_progress` | در حال جمع‌آوری؛ اگر برنامه قطع شود از همان cursor ادامه می‌دهد |
| `success` | کامل شد (یا به سقف تنظیم‌شده رسید و `truncated` شد) |
| `failed` | خطای فنی یا نتیجهٔ غیرقطعی؛ در اجرای بعد دوباره تلاش می‌شود |

- بعد از هر صفحه، checkpoint اتمیک نوشته می‌شود.
- اثر انگشت SHA-256 ورودی بررسی می‌شود؛ اگر فایل فاز ۰۲ عوض شده باشد برنامه متوقف می‌شود تا نتایج دو ورودی قاطی نشوند.
- اگر فیلتر `--group` را تغییر می‌دهی، از `--reset-checkpoint` استفاده کن.
- فایل lock از اجرای هم‌زمان دو فرآیند روی یک checkpoint جلوگیری می‌کند.

---

## 📊 لاگ‌ها

```text
logs/collection.log
```

- رخدادها: شروع/پایان اجرا، resolve هدف، شروع و پایان هر گروه، هر صفحه (`new/total/reported/skipped`)، retry، reconnect، کد دلیل شکست و خلاصهٔ پایانی.
- **حریم خصوصی:** متن پیام، username، شماره و `uid` در لاگ نوشته نمی‌شوند؛ فقط `group_id`، شمارهٔ صفحه و شمارش‌ها ثبت می‌شوند.
- چرخش لاگ در حجم تنظیم‌شده (پیش‌فرض ۲ مگابایت) با پنج نسخهٔ پشتیبان.

---

## 🌐 دو استراتژی، چرا؟

در زمان توسعهٔ این فاز با اکانت واقعی آزمایش شد:

| آزمایش | نتیجه |
|---|---|
| `SearchMessages` با متن `سلام` | ۲۰ نتیجه از ۸ گفت‌وگوی مختلف |
| همان جست‌وجو + `searchPeerCondition` (گروه) | همان ۲۰ نتیجهٔ سراسری؛ شرط گروه اعمال نشد |
| همان جست‌وجو + `searchSender.userId` | ۰ نتیجه، حتی برای فرستنده‌ای که پیامش در همان جست‌وجو آمده بود |
| `LoadHistory` روی همان گروه | صفحه‌های واقعی پیام‌ها برگشت |

نتیجه:

| استراتژی | روش | وضعیت |
|---|---|---|
| `history` (پیش‌فرض) | `LoadHistory` صفحه‌به‌صفحه + فیلتر `senderUid` | قابل‌اتکا؛ نیازمند پیمایش تا عمق موردنظر |
| `search` (آزمایشی) | `SearchMessages` + `SearchMessageMore` | فعلاً نمی‌تواند پیام‌های یک فرستنده را فهرست کند؛ خودکار به `history` برمی‌گردد |

هزینهٔ `history` به اندازهٔ تاریخچهٔ گروه است؛ برای گروه‌های بزرگ بازه را با `--from-date`/`--since-date` محدود کن و اگر پیام‌ها در یک دورهٔ مشخص بوده‌اند `--empty-page-limit` را امتحان کن. سرور در هر درخواست ۴۰ پیام می‌دهد، پس با `REQUEST_DELAY_SECONDS=1` هر ۴۰ پیام حدود یک ثانیه زمان می‌برد. هر رکورد پیام فیلد `source` و هر گروه فیلد `method_used` دارد تا مسیر واقعی ثبت شود.

---

## ⚠️ محدودیت‌ها و نکات

- **پیام‌های حذف‌شده** در دسترس نیستند؛ ماژول فقط چیزی را می‌بیند که بله به این حساب نشان می‌دهد.
- پیمایش تاریخچه از جدید به قدیم است؛ برای رسیدن به پیام‌های قدیمی باید کل بازهٔ بعد از آن‌ها خوانده شود. `--from-date`، `--since-date`، `--empty-page-limit`، `MAX_PAGES` و `MAX_MESSAGES` هزینه را کنترل می‌کنند.
- پیام‌هایی که فرستندهٔ آن‌ها با `uid` هدف یکی نیست (نتیجهٔ نامرتبط جست‌وجو) نادیده گرفته و در لاگ به‌صورت `skipped` شمرده می‌شوند.
- گروهی که `is_member=false` باشد یا بله عضویت را تأیید نکند با کد `not_member` ثبت و رد می‌شود.
- اگر `access_hash` گروه در فاز ۰۲ خالی باشد، این فاز آن را با `GetFullGroup` می‌گیرد.
- `PAGE_SIZE` بزرگ‌تر از سقف سرویس را خود بله محدود می‌کند؛ مقدار پیش‌فرض محافظه‌کارانه است.
- تغییر `COLLECTION_METHOD` در میانهٔ کار مجاز است (تارگت به‌روزرسانی می‌شود) و `source` هر پیام مسیر واقعی را نشان می‌دهد.
- این فاز عمداً «بدون redaction» ذخیره نمی‌کند؟ نه: داده را کامل و محلی ذخیره می‌کند؛ انتشار، بازهٔ نگهداری و حذف دادهٔ حساس مسئولیت اپراتور است. هیچ خروجی‌ای در Git نمی‌رود.

---

## 🧪 تست‌ها

```powershell
python -m unittest discover -s tests -v
python -m compileall -q collection tests
```

- تست‌ها آفلاین‌اند و به شبکه یا حساب واقعی نیاز ندارند.
- تست‌های لایهٔ RPC اگر `bale-sdk` نصب نباشد skip می‌شوند؛ بقیهٔ منطق (ورودی، checkpoint، collector، storage) همیشه اجرا می‌شود.

---

## 🗂️ ساختار پوشه

```text
03-collection/
├── collection/
│   ├── __main__.py
│   ├── cli.py
│   ├── auth.py
│   ├── config.py
│   ├── service.py         ← RPCهای جست‌وجو/تاریخچه و resolve
│   ├── collector.py       ← گردش کار صفحه‌به‌صفحه، retry و checkpoint
│   ├── checkpoint.py
│   ├── input_loader.py    ← خواندن خروجی فاز ۰۲
│   ├── storage.py         ← JSONL خام و JSON نهایی
│   └── logging_setup.py
├── tests/
├── input/
│   ├── README.md
│   └── common_groups.sample.json
├── logs/                  # محلی و خصوصی
├── output/                # checkpoint، JSONL و JSON نهایی
├── .env.example
├── .env                   # محلی و خصوصی
├── .bale_token            # محلی و خصوصی
└── requirements.txt
```

---

## 🔒 حریم خصوصی و Git

| فایل | وضعیت Git |
|---|---|
| کد منبع، تست‌ها و README | قابل انتشار پس از بازبینی |
| `.env.example` و نمونهٔ ساختگی ورودی | قابل انتشار |
| فایل واقعی `common_groups.json` | ممنوع |
| `.env`، `.bale_token` | ممنوع |
| `logs/`، `output/`، JSONL و JSON پیام‌ها | ممنوع |

از `git add .` استفاده نکن. خروجی این فاز حاوی متن پیام افراد است و باید فقط محلی بماند.

---

## 🗺️ وضعیت و گام بعد

**وضعیت:** گام اول (استخراج تک‌کاربره) پیاده‌سازی شده است: ورودی فاز ۰۲، resolve لایه‌ای کاربر، پیمایش تاریخچهٔ همهٔ گروه‌های مشترک با فیلتر فرستنده، checkpoint هر صفحه و خروجی JSON/JSONL.

**گام بعد:** اجرای دسته‌ای روی همهٔ کاربران خروجی فاز ۰۲ با صف، کنترل نرخ مشترک و گزارش تجمیعی.

<div align="center">

**فاز ۰۳ · Single target · Resumable · Privacy-conscious**

</div>
