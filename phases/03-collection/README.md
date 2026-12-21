# 📨 فاز ۰۳ — جمع‌آوری پیام‌های کاربران (Batch Edition)

> Project overview and full pipeline documentation: [`../../README.md`](../../README.md).

> **وضعیت:** ✅ پیاده‌سازی‌شده (گام ۲: استخراج دسته‌ای پیام‌ها، fallback و اجرای پایدار).

<div align="center">

### Batch Message Collector · Resumable · Resilient

**از خروجی فاز ۰۲ یا یک فایل username تا استخراج پیام‌های همهٔ کاربران، بدون سقف تعداد**

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Input](https://img.shields.io/badge/Input-TXT%20%7C%20CSV%20%7C%20XLSX%20%7C%20Phase%2002-8B5CF6?style=for-the-badge)
![Resume](https://img.shields.io/badge/Checkpoint-Per%20Page-16A34A?style=for-the-badge)
![Watch](https://img.shields.io/badge/Watch-Endless%20Retry-DC2626?style=for-the-badge)

</div>

---

> [!IMPORTANT]
> **مستقل از سایر فازها:** محیط مجازی، وابستگی‌ها، `.env`، توکن ورود، لاگ، checkpoint و خروجی مخصوص همین ماژول هستند. هیچ توکن یا تنظیمی از فاز ۰۱ یا ۰۲ خوانده نمی‌شود. تنها ارتباط با فاز ۰۲، **خواندن فایل `common_groups.json`** است.

> [!NOTE]
> برای توزیع چند هزار گروه بین چند سشن، خروجی این فاز و گروه‌های فاز ۰۲ را می‌توان به [فاز ۰۴ — Dispatcher](../04-dispatcher/) داد.

> [!WARNING]
> **استفادهٔ مسئولانه:** فقط پیام‌هایی خوانده می‌شود که بله به حساب واردشده نشان می‌دهد، در گروه‌هایی که خودت عضو آن‌ها هستی. رصد افراد بدون رضایت، ذخیره‌سازی نامحدود و انتشار دادهٔ خام خارج از محدودهٔ پروژه است. خروجی این فاز دادهٔ عملیاتی حساس است و نباید در Git یا فضای عمومی قرار بگیرد.

## ✨ این نسخه چه می‌کند؟

1. خروجی JSON فاز ۰۲ و/یا یک **فایل username** (TXT/CSV/XLSX) را می‌خواند.
2. همهٔ کاربران صف را — **بدون محدودیت تعداد** — یکی‌یکی پردازش می‌کند.
3. برای هر گروه مشترک، پیام‌های همان فرستنده را با **جست‌وجوی بله** (پیش‌فرض، سریع) جمع می‌کند و اگر نتیجه نداد، **خودکار** به **پیمایش تاریخچه** سوییچ می‌کند تا فرد از دست نرود.
4. بعد از هر صفحه checkpoint می‌نویسد، خروجی‌ها را به‌روز می‌کند و در حالت `--watch` تا تمام‌شدن همهٔ کارها با backoff دوباره تلاش می‌کند.
5. سه لایه خروجی می‌سازد: JSON نهاییِ **ترکیبی**، JSONL نهایی، و JSON **هر روش به‌صورت جداگانه**.

## 🧭 گردش کار

```text
common_groups.json  +  users.txt/csv/xlsx  (اختیاری)  +  --all
        │
        ▼
صف کامل کاربران (بدون سقف تعداد)
        │
        ▼
برای هر کاربر: resolve لایه‌ای uid + access_hash
        │
        ▼
برای هر گروه مشترک:
   روش اصلی (search)
        ├── پیام پیدا شد ──────────────► ذخیره
        └── خطا/صفر پیام ──► روش جایگزین (history) ──► ذخیره
        │
        ▼
checkpoint بعد از هر صفحه + خروجی ترکیبی/روش‌محور
        │
        ▼
اگر کار ناتمام ماند: چرخهٔ بعدی (--watch) با backoff
```

## 🧩 قابلیت‌ها

| قابلیت | شرح |
|---|---|
| 👥 پردازش دسته‌ای | هر تعداد کاربر از `--users-file` یا `--all` (همهٔ کاربران فاز ۰۲) |
| 📄 ورودی چندانفرمتی | TXT (هر خط یک username)، CSV (ستون قابل تنظیم)، XLSX (شیت/ستون) |
| ⚡ جست‌وجوی سریع | `SearchMessages` با `orQuery` (فرستنده + گفت‌وگو) و صفحه‌بندی `SearchMessageMore` |
| 🔁 fallback خودکار | اگر روش اصلی برای یک گروه پیامی پیدا نکرد یا خطا داد، روش دیگر همان گروه اجرا می‌شود |
| 🛡️ پایداری خطا | خطاها به هدف/گروه محدود می‌شوند؛ `--watch` تا پایان دوباره تلاش می‌کند و متوقف نمی‌شود |
| 💾 Checkpoint چندکاربره | ذخیرهٔ اتمیک بعد از هر صفحه، resume دقیق، قفل فایل |
| 🔄 به‌روزرسانی تدریجی | `--refresh` فقط پیام‌های جدید را اضافه می‌کند و دادهٔ قبلی را نگه می‌دارد |
| 🗂️ خروجی سه‌لایه | JSON ترکیبی، JSONL جریانی و JSON جدا برای هر روش |
| 🔑 access_hash | هش گفت‌وگو (`access_hash`) و هش فرستنده (`sender_access_hash`) برای هر پیام |
| 🔗 لینک پیام | برای هر پیام `link` ساخته می‌شود: `https://ble.ir/<username>/<rid>/<date>` و برای گروه بدون یوزرنیم `https://ble.ir/c/<peer_id>/<rid>/<date>` |
| 🧪 عیب‌یابی | `--search-diagnostics` و `--content-diagnostics` (فقط شمارش، بدون ذخیرهٔ متن) |
| 🧹 نگهداری داده | `--purge --older-than N` و `--redact phone,mention,url` |
| 🐢 کنترل سرعت | تأخیر قابل تنظیم، backoff نمایی، سقف صفحه/پیام اختیاری |
| 📊 لاگ چرخشی | رخدادها روی دیسک و کنسول، بدون متن پیام و بدون شناسه |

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

## 📥 ورودی‌ها

### ۱) خروجی فاز ۰۲ (منبع گروه‌های مشترک)

```dotenv
INPUT_FILE=../02-common-groups/output/common_groups.json
```

اگر مسیر دیگری داری: `--input "D:\path\to\common_groups.json"`. جزئیات ساختار در [`input/README.md`](input/README.md).

### ۲) فایل username (اختیاری، بدون محدودیت تعداد)

```powershell
python -m collection --users-file input/users.txt
```

| فرمت | ساختار |
|---|---|
| TXT | هر خط یک username؛ خطوط `#` و خالی نادیده گرفته می‌شوند |
| CSV | ستون `username` (یا `USERS_COLUMN`)، جداکنندهٔ comma/semicolon/tab خودکار |
| XLSX | ستون `username` و شیت فعال یا `USERS_SHEET` |

- `@` ابتدایی اختیاری است؛ ارقام فارسی/عربی-هندی نرمال می‌شوند.
- ردیف‌های تکراری یا نامعتبر حذف و **شمارش** می‌شوند (بدون توقف کل اجرا).
- کاربری که در فایل باشد ولی در خروجی فاز ۰۲ نباشد، با وضعیت `skipped` و کد `not_in_phase2` ثبت می‌شود تا از دست نرود.
- نمونهٔ ساختگی: [`input/users.sample.txt`](input/users.sample.txt)

### ۳) همهٔ کاربران فاز ۰۲

```powershell
python -m collection --all
```

می‌توان `--users-file` و `--all` را هم‌زمان داد؛ صف نهایی، اجتماع بدون تکرار آن‌هاست.

---

## ⚙️ تنظیم `.env`

```dotenv
BALE_TOKEN=

INPUT_FILE=../02-common-groups/output/common_groups.json
USERS_FILE=

CHECKPOINT_FILE=output/collection_checkpoint.json
OUTPUT_DIR=output
RAW_DIR=output/raw

COLLECTION_METHOD=search
FALLBACK_HISTORY=true
RESUME=true
WATCH=false
CYCLE_DELAY_SECONDS=60
MAX_CYCLES=0
REFRESH=false
ALLOW_INPUT_CHANGE=false

PAGE_SIZE=40
MAX_PAGES=0
MAX_MESSAGES=0
FROM_DATE=
SINCE_DATE=
EMPTY_PAGE_LIMIT=0

RPC_TIMEOUT=20
REQUEST_DELAY_SECONDS=0
MAX_RETRIES=2
RETRY_BACKOFF_SECONDS=2

LOG_LEVEL=INFO
LOG_FILE=logs/collection.log
LOG_MAX_BYTES=2000000
LOG_BACKUP_COUNT=5

RETENTION_DAYS=0
REDACT=
```

| متغیر | پیش‌فرض | توضیح |
|---|---:|---|
| `INPUT_FILE` | `../02-common-groups/output/common_groups.json` | خروجی فاز ۰۲ |
| `USERS_FILE` | خالی | فایل TXT/CSV/XLSX با usernameها |
| `CHECKPOINT_FILE` | `output/collection_checkpoint.json` | مسیر checkpoint |
| `OUTPUT_DIR` | `output` | محل JSON/JSONL نهایی |
| `RAW_DIR` | `output/raw` | محل JSONL خام |
| `COLLECTION_METHOD` | `search` | روش اصلی: `search` یا `history` |
| `FALLBACK_HISTORY` | `true` | در صورت شکست/صفر بودن روش اصلی، روش دیگر امتحان شود |
| `RESUME` | `true` | ادامه از وضعیت قبلی |
| `WATCH` | `false` | اجرای چرخه‌ای تا تمام‌شدن کار |
| `CYCLE_DELAY_SECONDS` | `60` | فاصلهٔ بین چرخه‌ها |
| `MAX_CYCLES` | `0` | سقف چرخه؛ `0` یعنی بی‌نهایت |
| `REFRESH` | `false` | فقط پیام‌های جدید را اضافه کن |
| `ALLOW_INPUT_CHANGE` | `false` | تغییر فایل فاز ۰۲ بدون ریست checkpoint پذیرفته شود |
| `PAGE_SIZE` | `40` | اندازهٔ صفحهٔ تاریخچه (سقف سرور ۴۰؛ جست‌وجو ۲۰تایی است) |
| `MAX_PAGES` | `0` | سقف صفحه در هر گروه؛ `0` یعنی بدون سقف |
| `MAX_MESSAGES` | `0` | سقف پیام در هر گروه؛ `0` یعنی بی‌نهایت |
| `FROM_DATE` / `SINCE_DATE` | خالی | پنجرهٔ زمانی UTC (`YYYY-MM-DD`)؛ در هر دو روش اعمال می‌شود |
| `EMPTY_PAGE_LIMIT` | `0` | توقف بعد از N صفحهٔ پیاپی بدون پیام جدید |
| `REQUEST_DELAY_SECONDS` | `0` | تأخیر بین صفحه‌ها؛ در صورت rate-limit بالا ببر |
| `RETENTION_DAYS` | `0` | پنجرهٔ نگهداری برای `--purge` |
| `REDACT` | خالی | لیست `phone,mention,url` برای ماسک‌کردن خروجی‌ها |
| `MESSAGE_LINK_TEMPLATE` | `https://ble.ir/{nick}/{rid}/{date}` | قالب لینک پیام گروه‌های عمومی |
| `PRIVATE_MESSAGE_LINK_TEMPLATE` | `https://ble.ir/c/{peer_id}/{rid}/{date}` | قالب لینک پیام گروه‌های بدون یوزرنیم |

---

## ▶️ اجرا

یک نفر (مثل قبل):

```powershell
python -m collection "@sample_user_01"
```

یک فایل username (هر تعداد):

```powershell
python -m collection --users-file input/users.txt
```

همهٔ کاربران فاز ۰۲:

```powershell
python -m collection --all
```

اجرای دائمی/پایدار تا تمام‌شدن همهٔ کاربران:

```powershell
python -m collection --all --watch
python -m collection --users-file input/users.txt --watch --cycle-delay 30
```

- در `--watch` هر چرخه فقط کارهای ناتمام (`pending`/`failed`) را دوباره انجام می‌دهد، خطاها را لاگ می‌کند و بین چرخه‌ها صبر می‌کند؛ تا وقتی صف تمام نشود متوقف نمی‌شود (`MAX_CYCLES` قابل تنظیم است).
- `Ctrl+C` امن است؛ checkpoint سالم می‌ماند.

به‌روزرسانی تدریجی (بدون ریست):

```powershell
python -m collection --all --refresh
```

در حالت جست‌وجو دوباره همه را می‌آورد و فقط پیام‌های جدید را append می‌کند؛ در پیمایش تاریخچه از جدید شروع می‌کند و وقتی به قدیمی‌ترین پیام قبلی رسید متوقف می‌شود.

فقط یک گروه:

```powershell
python -m collection "@sample_user_01" --group 123456
```

روش جایگزین و کنترل هزینه:

```powershell
python -m collection --users-file input/users.txt --method history
python -m collection --all --method history --since-date 2023-01-01
python -m collection --all --method history --from-date 2024-06-01 --since-date 2024-01-01
python -m collection --all --max-pages 400 --max-messages 500
```

بدون fallback (فقط روش اصلی):

```powershell
python -m collection --all --no-fallback-history
```

پاک‌سازی خروجی‌های قدیمی و ماسک‌کردن دادهٔ حساس:

```powershell
python -m collection --purge --older-than 30
python -m collection --all --redact phone,mention,url
```

عیب‌یابی (فقط شمارش؛ هیچ متنی ذخیره نمی‌شود):

```powershell
python -m collection "@sample_user_01" --group 123456 --search-diagnostics
python -m collection "@sample_user_01" --group 123456 --content-diagnostics --sample-pages 5
```

### exit codeها

| کد | معنی |
|---:|---|
| `0` | همهٔ کارها کامل شد (یا `--purge` موفق بود) |
| `2` | کار ناتمام (`failed`/`pending`)؛ همان فرمان را دوباره اجرا کن یا `--watch` بزن |
| `1` | خطای اجرا (ورودی، توکن، مسیر یا خطای غیرمنتظره) |
| `130` | توقف با Ctrl+C؛ checkpoint سالم می‌ماند |

---

## 📤 خروجی‌ها

### ۱) JSON ترکیبی (نهایی)

```text
output/messages/<target>.json
```

بدون اشاره به روش؛ همهٔ پیام‌های جمع‌آوری‌شده از همهٔ روش‌ها:

```json
{
  "schema_version": 2,
  "generated_by": "bale-osint-pipeline/phase3",
  "generated_at": "2026-01-01T00:00:00+00:00",
  "run_id": "a1b2c3d4e5",
  "target": {
    "username": "sample_user_01",
    "uid": 123456789,
    "access_hash": 987654321,
    "identifier_type": "username",
    "match_method": "exact_nick"
  },
  "totals": { "groups": 1, "messages": 312, "reported_total": 313 },
  "methods": ["history", "search"],
  "groups": [
    {
      "group_id": 123456,
      "title": "Sample discussion group",
      "username": "sample_group",
      "status": "success",
      "reason_code": null,
      "truncated": false,
      "collected": 312,
      "scanned": 313,
      "reported_total": 313,
      "messages": [
        {
          "rid": -4829004474267256971,
          "date": 1700000000000,
          "sender_id": 123456789,
          "kind": "text",
          "text": "…",
          "media": null,
          "reply_to_rid": null,
          "edited_at": null,
          "raw_variant": "textMessage",
          "link": "https://ble.ir/sample_group/-4829004474267256971/1700000000000",
          "group_id": 123456,
          "access_hash": 55,
          "sender_access_hash": 987654321
        }
      ]
    }
  ]
}
```

### ۲) JSONL نهایی (جریانی)

```text
output/messages/<target>.jsonl
```

یک پیام در هر خط؛ مناسب دیتاست‌های بزرگ (بدون ساخت کل ساختار در حافظه).

### ۳) خروجی هر روش

```text
output/methods/search/<target>.json
output/methods/history/<target>.json
```

هر فایل فقط پیام‌های همان روش را دارد و فیلدهای `method` و `source` را نگه می‌دارد.

### ۴) JSONL خام

```text
output/raw/<target>/<group_id>.jsonl
```

منبع حقیقتِ append-only؛ مبنای حذف تکراری‌ها و خروجی‌های بالاست و در resume/refresh استفاده می‌شود.

### دربارهٔ `access_hash`

Bale در سطح پیام هش دسترسی برنمی‌گرداند (برخلاف Telethon که `message.chat.access_hash` دارد). بنابراین:

- `access_hash` = هش دسترسی **گفت‌وگو/گروه** که برای همان پیام استفاده شده.
- `sender_access_hash` = هش دسترسی **فرستنده** (هدف).
- هش فایل‌ها و رسانه‌ها همان `media.access_hash` است.
- `rid` عدد علامت‌دار int64 است و **نیمی از مقادیر منفی‌اند**؛ فیلتر `rid > 0` نیمی از پیام‌ها را حذف می‌کند.

---

## 💾 Checkpoint و بازیابی

```text
output/collection_checkpoint.json
```

```json
{
  "schema_version": 2,
  "run_id": "a1b2c3d4e5",
  "input_file": "common_groups.json",
  "input_sha256": "…",
  "users_file": "users.txt",
  "targets": [
    {
      "username": "sample_user_01",
      "uid": 123456789,
      "access_hash": 987654321,
      "status": "success",
      "reason_code": null,
      "groups": [
        {
          "group_id": 123456,
          "title": "Sample discussion group",
          "access_hash": 55,
          "status": "success",
          "collected": 312,
          "reported_total": 313,
          "scanned": 313,
          "pages": 17,
          "methods_tried": ["search"],
          "primary_method": "search",
          "method_used": "search",
          "newest_date": 1797400227265,
          "oldest_date": 1758000000000,
          "load_more_state": null,
          "before_date": null,
          "attempts": 1,
          "truncated": false
        }
      ]
    }
  ]
}
```

وضعیت‌های هدف: `pending`، `in_progress`، `success`، `failed`، `skipped` (مثل `not_in_phase2` یا `no_groups`).
وضعیت‌های گروه: `pending`، `in_progress`، `success`، `failed`.

- بعد از هر صفحه، checkpoint اتمیک نوشته می‌شود.
- SHA-256 فایل فاز ۰۲ بررسی می‌شود؛ برای پذیرش تغییر، `--allow-input-change` (گروه‌های جدید اضافه می‌شوند) یا `--reset-checkpoint`.
- checkpoint نسخهٔ ۱ به‌صورت خودکار به نسخهٔ ۲ مهاجرت می‌کند.
- قفل فایل از اجرای هم‌زمان دو فرآیند جلوگیری می‌کند.
- `--group` را در ادامهٔ یک checkpoint با گروه‌های بیشتر به‌کار نبر مگر با `--allow-input-change`.

---

## 📊 لاگ‌ها

```text
logs/collection.log
```

- رخدادها: شروع/پایان اجرا و چرخه، resolve هدف، شروع/پایان گروه، هر صفحه (`new/total/scanned/oldest`)، fallback، retry، reconnect، شکست‌ها و خلاصهٔ پایانی.
- **حریم خصوصی:** متن پیام، username، شماره و `uid` در لاگ نوشته نمی‌شوند؛ فقط `group_id`، روش، شمارهٔ صفحه و شمارش‌ها.
- چرخش لاگ در حجم تنظیم‌شده (پیش‌فرض ۲ مگابایت) با پنج نسخهٔ پشتیبان.

---

## 🌐 استراتژی‌ها

در زمان توسعه با اکانت واقعی آزمایش شد:

| آزمایش | نتیجه |
|---|---|
| `searchSender` تخت | ۰ نتیجه |
| `searchPeerCondition` تخت | ۰ نتیجه |
| `searchOrCondition` با فرستنده + گروه | همهٔ پیام‌های آن فرد در آن گروه؛ ۳۱۳ پیام در ۱۷ درخواست |
| `LoadHistory` + فیلتر `senderUid` | کار می‌کند؛ ۴۰ پیام در هر درخواست و کندتر |

| استراتژی | روش | وضعیت |
|---|---|---|
| `search` (پیش‌فرض) | `SearchMessages` + `SearchMessageMore` با `orQuery` | سریع و هدفمند |
| `history` (جایگزین) | `LoadHistory` + فیلتر `senderUid` | مستقل از ایندکس جست‌وجو؛ مناسب fallback |

با `FALLBACK_HISTORY=true` (پیش‌فرض)، اگر روش اصلی برای یک گروه خطا بدهد یا صفر پیام پیدا کند، روش دیگر همان گروه خودکار اجرا می‌شود و `methods_tried`/`method_used` ثبت می‌شود.

---

## ⚠️ محدودیت‌ها و نکات

- **پیام‌های حذف‌شده** در دسترس نیستند؛ فقط چیزی دیده می‌شود که بله به این حساب نشان می‌دهد.
- سرور در هر `LoadHistory` حداکثر **۴۰** و در هر صفحهٔ جست‌وجو **۲۰** پیام می‌دهد؛ `MAX_MESSAGES` بعد از هر صفحه اعمال می‌شود، پس ممکن است یک صفحه بیشتر از سقف ذخیره شود.
- `reported_total` ممکن است چند واحد بیشتر از `collected` باشد؛ نتایجی که فرستنده/گروهشان تطبیق ندارد با `skipped` کنار گذاشته می‌شوند.
- fallback برای خطاهای احراز هویت انجام نمی‌شود؛ چرخه با `auth_error` متوقف و در اجرای بعدی/چرخهٔ بعد دوباره تلاش می‌شود.
- نوع پیام‌های پشتیبانی‌نشده با `kind` و `raw_variant` ثبت می‌شوند؛ برای دیدن توزیع واقعی از `--content-diagnostics` استفاده کن.
- خروجی‌ها plaintext و محلی‌اند؛ برای اشتراک‌گذاری از `--redact` و برای نگهداری محدود از `--purge` استفاده کن. هیچ خروجی‌ای در Git نمی‌رود.

---

## 🧪 تست‌ها

```powershell
python -m unittest discover -s tests -v
python -m compileall -q collection tests
```

- تست‌ها آفلاین‌اند و به شبکه یا حساب واقعی نیاز ندارند.
- تست‌های لایهٔ RPC اگر `bale-sdk` نصب نباشد skip می‌شوند؛ بقیهٔ منطق (ورودی، checkpoint، صف، fallback، storage، پاک‌سازی) همیشه اجرا می‌شود.

---

## 🗂️ ساختار پوشه

```text
03-collection/
├── collection/
│   ├── __main__.py
│   ├── cli.py
│   ├── auth.py
│   ├── config.py
│   ├── service.py          ← RPCها، resolve، جست‌وجو/تاریخچه، عیب‌یابی
│   ├── collector.py        ← صف چندکاربره، fallback، retry، watch
│   ├── checkpoint.py       ← checkpoint نسخهٔ ۲ و قفل
│   ├── input_loader.py     ← خواندن خروجی فاز ۰۲
│   ├── users_loader.py     ← خواندن فایل usernameها
│   ├── storage.py          ← JSON/JSONL، redaction، purge
│   └── logging_setup.py
├── tests/
├── input/
│   ├── README.md
│   ├── common_groups.sample.json
│   └── users.sample.txt
├── logs/                   # محلی و خصوصی
├── output/                 # checkpoint، JSONL، JSON، methods
├── .env.example
├── .env                    # محلی و خصوصی
├── .bale_token             # محلی و خصوصی
└── requirements.txt
```

---

## 🔒 حریم خصوصی و Git

| فایل | وضعیت Git |
|---|---|
| کد منبع، تست‌ها و README | قابل انتشار پس از بازبینی |
| `.env.example` و نمونه‌های ساختگی ورودی | قابل انتشار |
| فایل واقعی `common_groups.json` و `users.txt` واقعی | ممنوع |
| `.env`، `.bale_token` | ممنوع |
| `logs/`، `output/`، JSONL و JSON پیام‌ها | ممنوع |

از `git add .` استفاده نکن. خروجی این فاز حاوی متن پیام افراد است و باید فقط محلی بماند.

---

## 🇬🇧 English Overview

### What this phase does

Phase 3 turns the Phase 02 mutual-groups export into a **batch message collector**. It queues any
number of targets, resolves each profile, collects that person's messages from every mutual group,
and writes three layers of exports while checkpointing after every page. A failed group never aborts
the batch; unresolved work is retried on the next run or on the next `--watch` cycle.

### Inputs

| Source | Flag | Notes |
|---|---|---|
| Phase 02 export (`common_groups.json`) | `INPUT_FILE` / `--input` | Required: it defines the mutual groups per user |
| Username file (TXT/CSV/XLSX) | `--users-file` | One username per row, no row limit; invalid/duplicate rows are counted and skipped |
| Every Phase 02 user | `--all` | Uses every successful username from the Phase 02 export |

`--users-file` and `--all` can be combined; the queue is their deduplicated union. A username that is
absent from the Phase 02 export is still queued and recorded as `skipped / not_in_phase2`, so it is
never silently lost.

### Collection methods

**`search` (default, fast).** Bale's flat `searchSender` filter returns nothing, so the collector
sends `SearchMessages` with a `searchOrCondition` holding two branches: the sender and the
conversation. Bale resolves that shape as "this person's messages in this chat". Pages are fetched
with `SearchMessageMore` + the opaque `loadMoreState` cursor. A page contains up to 20 hits; every
hit is validated against the expected sender and group. This path is targeted and normally needs a
handful of requests (a 313-message target took 17 requests).

**`history` (fallback, independent).** Pages through `LoadHistory` from newest to oldest with a date
cursor (40 messages per request) and keeps only messages whose `senderUid` matches the target.
`--from-date` sets the first cursor, `--since-date` stops the scan, and `--empty-page-limit` stops
after N consecutive pages without new messages. This path does not depend on the search index, so it
works when search is unavailable, but it can require hundreds of requests for a large group.

**Automatic fallback.** With `FALLBACK_HISTORY=true` (default) the collector tries the primary
method first. If that method raises an error or yields zero messages for a group, the other method
runs on the same group and the results are merged. `methods_tried` and `method_used` in the
checkpoint record what actually happened. Fallback is skipped for authentication failures,
`not_member`, `group_unavailable` and unresolved targets; `--no-fallback-history` disables it
entirely.

### Execution modes

| Mode | Command shape | Behaviour |
|---|---|---|
| Single target | `python -m collection "@user"` | One user, one cycle |
| Username file | `python -m collection --users-file input/users.txt` | Unlimited batch, one cycle |
| Whole Phase 02 export | `python -m collection --all` | Unlimited batch, one cycle |
| Resilient watch | `... --watch [--cycle-delay 30] [--cycles N]` | Repeats cycles until no pending/failed target remains; reconnects, backs off and only retries unresolved work |
| Incremental | `... --refresh` | Keeps existing data, re-runs successful groups and appends only new messages (history stops at the previously known newest date) |
| Restricted | `--group <id>` | Limits the queue's groups; existing checkpoints with a larger group set require `--allow-input-change` |
| Diagnostics | `--search-diagnostics` / `--content-diagnostics` | Read-only probes that print counts only and never save message text |

Important run-time behaviour:

- **Errors** are isolated per target and per group. Transient errors (`rpc_timeout`,
  `connection_error`, `rate_limited`, empty responses) are retried with exponential backoff
  (`MAX_RETRIES`, `RETRY_BACKOFF_SECONDS`); a dropped transport is reconnected automatically.
- **Authentication failures** end the current cycle (`auth_error`), are never masked by fallback,
  and are retried on the next `--watch` cycle or the next manual run once the token is valid.
- **Caps**: `MAX_PAGES=0` and `MAX_MESSAGES=0` mean no cap. Caps are checked after each page, so a
  page can overshoot `MAX_MESSAGES` by up to one page; a capped group is marked `truncated` and the
  process exits with code `2`.
- **Incremental refresh** in `search` mode re-fetches the search results (cheap) and deduplicates by
  `rid`; in `history` mode it starts at the newest message and stops as soon as it reaches the
  previously known newest date.
- **`--redact phone,mention,url`** masks exports only; raw JSONL stays untouched and private.
- **`--purge --older-than N`** deletes export/raw files older than the retention window and exits
  without contacting Bale.

### Outputs

| Path | Content |
|---|---|
| `output/messages/<target>.json` | Final merged JSON (schema v2). No method fields; all messages from every method |
| `output/messages/<target>.jsonl` | Same messages streamed one per line (safe for large datasets) |
| `output/methods/search/<target>.json` | Only messages collected through search, with `method`/`source` |
| `output/methods/history/<target>.json` | Only messages collected through history |
| `output/raw/<target>/<group_id>.jsonl` | Append-only private source of truth used for resume/dedupe |

The merged document carries `schema_version`, `generated_by`, `generated_at`, `run_id`, target
identity, `totals`, `methods` and per-group statistics (`status`, `collected`, `scanned`,
`reported_total`, `truncated`).

**`access_hash`:** Bale exposes no per-message access hash. Each message therefore stores
`access_hash` for the conversation/group it came from (`message.chat.access_hash` analogue) and
`sender_access_hash` for the target profile; media files keep their own `media.access_hash`. Message
`rid` values are signed int64 and about half of them are negative; they are valid and preserved.

### Checkpoint and resume

`output/collection_checkpoint.json` (schema v2) is multi-target and stores, per group: status,
counters, pagination cursor (`loadMoreState` or `before_date`), `methods_tried`, `method_used`,
`newest_date`, `oldest_date`, attempts and reason codes. It is written atomically after every page,
guarded by a PID lock, and bound to the Phase 02 file SHA-256: a changed export is rejected unless
`--allow-input-change` (merge new groups) or `--reset-checkpoint` is used. Version 1 checkpoints are
migrated automatically.

### Exit codes

`0` everything resolved; `2` unresolved work (`failed`/`pending`/`truncated`); `1` input/token/path
or unexpected error; `130` graceful Ctrl+C with a valid checkpoint.

### Known limitations

- Only messages visible to the authenticated account are collectable; deleted or hidden history is
  not available.
- The `orQuery` search shape is unofficial behaviour of Bale's API and may change; the fallback to
  history is the safety net.
- A page is at most 20 hits (search) or 40 messages (history), so message/page caps are approximate.
- `--watch` retries indefinitely unless `--cycles` is set; stop it with Ctrl+C when the token cannot
  be refreshed.

---

<div align="center">

**فاز ۰۳ · Batch · Resilient · Privacy-conscious**

</div>
