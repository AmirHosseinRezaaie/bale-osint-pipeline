# 🕸️ فاز ۰۲ — پیدا کردن گروه‌های مشترک بله

> Project overview and full pipeline documentation: [`../../README.md`](../../README.md).

> **وضعیت:** ✅ پیاده‌سازی‌شده و منتشرشده.

<div align="center">

### Common Groups Finder · Batch Edition

**از یک شناسه تا یک فهرست کامل؛ پردازش دسته‌ای، checkpoint و ادامهٔ امن پس از توقف**

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Bale](https://img.shields.io/badge/Platform-Bale-16A5A5?style=for-the-badge)
![Formats](https://img.shields.io/badge/Input-TXT%20%7C%20CSV%20%7C%20XLSX-8B5CF6?style=for-the-badge)
![Resume](https://img.shields.io/badge/Checkpoint-Auto%20Resume-16A34A?style=for-the-badge)

</div>

---

> [!IMPORTANT]
> **مستقل از سایر فازها:** محیط مجازی، وابستگی‌ها، `.env`، توکن ورود، فایل ورودی، لاگ و checkpoint مخصوص همین ماژول هستند. هیچ اعتبارنامه‌ای از فاز ۰۱ خوانده نمی‌شود.

## ✨ این نسخه چه می‌کند؟

یک فایل شامل چندین شناسهٔ بله دریافت می‌کند، شناسه‌ها را اعتبارسنجی و تکراری‌ها را حذف می‌کند، سپس برای هر شناسه گروه‌هایی را که بله در بخش «گروه‌های مشترک» پروفایل نمایش می‌دهد دریافت می‌کند.

سه فرمت ورودی پشتیبانی می‌شود: **TXT، CSV و XLSX**. مسیر فایل و ستون/شیت مورد استفاده در `.env` مشخص می‌شود.

## 🧭 گردش کار

```text
فایل ورودی در input/
       │
       ▼
تشخیص فرمت + خواندن ردیف‌ها
       │
       ▼
اعتبارسنجی username و حذف تکراری‌ها
       │
       ▼
ساخت / بازیابی checkpoint
       │
       ▼
اتصال مستقل به بله
       │
       ▼
پردازش ترتیبی هر شناسه + retry کنترل‌شده
       │
       ├── موفق ─────► ذخیره نتیجه و checkpoint
       ├── ردشده ────► ذخیره reason_code
       └── خطا ──────► ذخیره وضعیت failed برای تلاش بعدی
                         │
                         ▼
                 گزارش نهایی + لاگ عملیاتی
```

**منبع داده:** RPC اختصاصی `Groups.GetMutualGroups` در بله. برنامه عضویت را حدس نمی‌زند و برای هر کاربر تطبیق دقیق شناسه انجام می‌دهد.

## 🧩 قابلیت‌ها

| قابلیت | شرح |
|---|---|
| 📄 ورودی چندفرمتی | TXT، CSV و XLSX با تشخیص خودکار پسوند |
| 🎯 اعتبارسنجی | پذیرش username، حذف فاصله و `@` ابتدایی، رد لینک و متن نامعتبر |
| ♻️ حذف تکراری | هر username فقط یک بار درخواست می‌شود |
| 💾 Checkpoint زنده | ذخیره اتمیک پس از هر کاربر، همراه با نتیجه و وضعیت |
| 🔁 Resume | ادامه از ردیف‌های pending/failed در اجرای بعدی |
| 🧾 Rejection reports | CSV report with status and reason codes plus a clean retry file in the original input format; failed rows are included so they can be re-entered |
| 🛡️ جلوگیری از اجرای هم‌زمان | فایل lock برای جلوگیری از خراب‌شدن checkpoint |
| 🌐 تحمل خطای موقت | retry محدود، backoff و تلاش برای اتصال مجدد |
| 🐢 کنترل سرعت | فاصلهٔ قابل تنظیم بین درخواست‌های کاربران |
| 📊 Rotating logs | Concise English operational logs saved to disk and shown in the console |

---

## 🚀 نصب و راه‌اندازی ویندوز

از PowerShell وارد پوشهٔ ماژول شو:

```powershell
cd "J:\TelegramShowUserMassage\Phase9_Bale_PipeLine\bale-osint-pipeline\phases\02-common-groups"
```

محیط مجازی مستقل را بساز و وابستگی‌ها را نصب کن:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

تنظیمات محلی را بساز:

```powershell
Copy-Item .env.example .env
```

سپس یک بار وارد حساب بله شو:

```powershell
python -m common_groups --login
```

توکن در `.bale_token` همین پوشه ذخیره می‌شود. از توکن فاز دیگری استفاده نمی‌شود.

---

## 📥 فرمت‌های ورودی

پوشهٔ `input/` شامل نمونه‌های قابل استفاده است:

| فایل نمونه | ساختار | کاربرد |
|---|---|---|
| `input/users.sample.txt` | هر خط یک username | ساده‌ترین قالب |
| `input/users.sample.csv` | ستون `username` با سربرگ | فایل جدولی و قابل ویرایش |
| `input/users.sample.xlsx` | ستون `username` در شیت `Users` | فایل Excel |

این نمونه‌ها فقط ساختار را نشان می‌دهند و username واقعی ندارند. برای اجرای واقعی، فایل خودت را در `input/` قرار بده؛ فایل‌های واقعی ورودی در Git نادیده گرفته می‌شوند.

برای ساخت فایل پیش‌فرضی که در `.env` تعریف شده و سپس جایگزین‌کردن شناسه‌های نمونه:

```powershell
Copy-Item input/users.sample.txt input/users.txt
notepad input/users.txt
```

### TXT

```text
# comments are ignored
@sample_user_01
sample_user_02
@sample_user_03
```

- هر خط یک username است.
- خطوط خالی و خطوطی که با `#` شروع شوند نادیده گرفته می‌شوند.
- فایل باید UTF-8 باشد.

### CSV

```csv
username,source,note
@sample_user_01,manual,first sample
sample_user_02,manual,second sample
```

- فایل UTF-8 باشد.
- جداکنندهٔ comma، semicolon یا tab به‌صورت خودکار تشخیص داده می‌شود.
- نام ستون پیش‌فرض `username` است و با `INPUT_COLUMN` تغییر می‌کند.
- اگر سربرگ وجود ندارد، `INPUT_HAS_HEADER=false` بگذار؛ در این حالت ستون اول خوانده می‌شود.

### XLSX

یک شیت با سربرگ `username` بساز. نام شیت فعال به‌صورت پیش‌فرض خوانده می‌شود؛ می‌توانی نام شیت را در `INPUT_SHEET` تعیین کنی. کتابخانهٔ `openpyxl` در وابستگی‌ها نصب می‌شود.

### قواعد ورودی

- فقط username بله یا شناسهٔ عددی (شمارهٔ تلفن) پذیرفته می‌شود؛ لینک پروفایل، نام نمایشی و متن آزاد معتبر نیست.
- `@` ابتدایی اختیاری است.
- شناسهٔ عددی هم با `@` و هم بدون آن پذیرفته می‌شود؛ برای نمونه `@09121234567` و `09121234567` یک شناسه‌اند.
- ارقام فارسی و عربی-هندی (`۰۹۱۲۱۲۳۴۵۶۷`، `٠٩١٢١٢٣٤٥٦٧`) فقط وقتی کل شناسه عددی باشد به ارقام لاتین نرمال می‌شوند؛ usernameهای ترکیبی هرگز بازنویسی نمی‌شوند.
- نام کاربری تکراری با مقایسهٔ بدون حساسیت به بزرگی حروف فقط یک بار پردازش می‌شود.
- هر ورودی نامعتبر یا تکراری در checkpoint قابل مشاهده است.

جزئیات بیشتر در [`input/README.md`](input/README.md) آمده است.

---

## ⚙️ تنظیم `.env`

بخش ورودی:

```dotenv
INPUT_FILE=input/users.txt
INPUT_FORMAT=auto
INPUT_COLUMN=username
INPUT_SHEET=
INPUT_HAS_HEADER=true
```

برای نمونه CSV:

```dotenv
INPUT_FILE=input/users.sample.csv
INPUT_FORMAT=auto
INPUT_COLUMN=username
INPUT_HAS_HEADER=true
```

برای نمونه Excel:

```dotenv
INPUT_FILE=input/users.sample.xlsx
INPUT_FORMAT=auto
INPUT_COLUMN=username
INPUT_SHEET=Users
INPUT_HAS_HEADER=true
```

`INPUT_FORMAT=auto` فرمت را از پسوند فایل تشخیص می‌دهد. مقادیر صریح `txt`، `csv` و `xlsx` هم قابل استفاده‌اند. مسیر نسبی نسبت به پوشهٔ `02-common-groups` محاسبه می‌شود.

### تنظیمات پردازش و بازیابی

```dotenv
CHECKPOINT_FILE=output/batch_checkpoint.json
RESUME=true
RPC_TIMEOUT=20
REQUEST_DELAY_SECONDS=1
MAX_RETRIES=2
RETRY_BACKOFF_SECONDS=2
```

| متغیر | پیش‌فرض | توضیح |
|---|---:|---|
| `CHECKPOINT_FILE` | `output/batch_checkpoint.json` | مسیر checkpoint |
| `RESUME` | `true` | ادامه از وضعیت قبلی |
| `RPC_TIMEOUT` | `20` | timeout هر RPC بر حسب ثانیه |
| `REQUEST_DELAY_SECONDS` | `1` | فاصلهٔ بین پردازش کاربران |
| `MAX_RETRIES` | `2` | تعداد تلاش مجدد برای خطاهای موقت |
| `RETRY_BACKOFF_SECONDS` | `2` | زمان پایهٔ backoff نمایی |

متغیرهای `INPUT_FILE`، `INPUT_FORMAT`، `INPUT_COLUMN`، `INPUT_SHEET` و `INPUT_HAS_HEADER` ساختار ورودی را کنترل می‌کنند؛ سه نمونهٔ آماده در `input/` قرار دارند.

برای تغییر فایل ورودی، checkpoint قبلی به‌طور خودکار استفاده نمی‌شود؛ اثر انگشت SHA-256 فایل بررسی می‌شود و در صورت تفاوت، برنامه متوقف می‌شود تا نتایج دو ورودی با هم مخلوط نشوند. برای شروع یک اجرای کاملاً جدید از `--reset-checkpoint` استفاده کن.

---

## ▶️ اجرای دسته‌ای

پس از تنظیم `INPUT_FILE` در `.env`:

```powershell
python -m common_groups
```

یا مسیر فایل را فقط برای همان اجرا تعیین کن:

```powershell
python -m common_groups --input input/users.sample.csv
```

شروع تازه و نادیده گرفتن checkpoint قبلی:

```powershell
python -m common_groups --reset-checkpoint
```

اجرای مجدد همان فرمان پس از توقف، با `RESUME=true`، کاربران موفق و ردشده را تکرار نمی‌کند و فقط pending/failedها را ادامه می‌دهد.

### اجرای تک‌کاربره همچنان فعال است

```powershell
python -m common_groups "@sample_user_01"
```

---

## 💾 Checkpoint و بازیابی پس از توقف

Default log path:

```text
output/batch_checkpoint.json
```

پس از هر کاربر، فایل با روش اتمیک نوشته می‌شود: ابتدا فایل موقت ساخته و sync می‌شود و سپس جایگزین checkpoint قبلی می‌شود. در نتیجه قطع ناگهانی نباید فایل نیمه‌نوشتهٔ اصلی بر جا بگذارد.

ساختار مفهومی هر رکورد:

```json
{
  "row_number": 2,
  "username": "sample_user_01",
  "status": "success",
  "reason_code": null,
  "attempts": 1,
  "result": {
    "target": "@sample_user_01",
    "identifier_type": "username",
    "match_method": "exact_nick",
    "count": 1,
    "groups": [
      {
        "group_id": 123456,
        "title": "Sample group",
        "username": "sample_group",
        "public_link": null,
        "is_member": true,
        "members_count": 123
      }
    ]
  }
}
```

وضعیت‌های رکورد:

| وضعیت | معنی |
|---|---|
| `pending` | هنوز پردازش نشده |
| `in_progress` | درخواست شروع شده؛ اگر برنامه قطع شود در اجرای بعدی دوباره پردازش می‌شود |
| `success` | نتیجه از بله دریافت و ذخیره شده |
| `rejected` | ورودی نامعتبر یا پروفایل پیدا نشده/مبهم |
| `duplicate` | قبلاً در فایل ورودی آمده و دوباره پردازش نشده |
| `failed` | خطای فنی یا نتیجهٔ غیرقطعی؛ در اجرای بعدی دوباره تلاش می‌شود |

کدهای متداول `reason_code` شامل `profile_url_not_supported`، `invalid_at_prefix`، `username_too_short`، `invalid_username_characters`، `duplicate_username`، `user_not_found`، `ambiguous_user`، `missing_access_hash`، `empty_user_lookup`، `empty_mutual_groups`، `auth_error`، `rpc_timeout`، `connection_error`، `rate_limited` و `rpc_error` هستند.

### شناسهٔ عددی (شمارهٔ تلفن)

بله یک شناسهٔ عددی را به پروفایلی resolve می‌کند که `nick` آن شمارهٔ تلفن نیست، بلکه username معمولی همان حساب است؛ بنابراین تطبیق دقیق `nick` برای این شناسه‌ها ممکن نیست. منطق resolve به‌ترتیب زیر عمل می‌کند:

1. تطبیق دقیق `nick`؛ اگر پیدا شد، `match_method` مقدار `exact_nick` می‌گیرد.
2. برای شناسهٔ عددی، پذیرش **فقط** وقتی که بله برای همان جست‌وجوی عددی دقیقاً یک پروفایل برگرداند؛ `match_method` مقدار `numeric_unique_profile` می‌گیرد.
3. اگر پاسخ خالی باشد یا بیش از یک پروفایل برگردد، نتیجه **حدس زده نمی‌شود**: کد `empty_user_lookup` یا `ambiguous_user` ثبت و در همان اجرا تا `MAX_RETRIES` بار با backoff دوباره تلاش می‌شود.
4. اگر بعد از تلاش‌ها هم نتیجه قطعی نشد، رکورد `failed` می‌ماند — نه `rejected` — و با `RESUME=true` در اجرای بعدی دوباره تلاش می‌شود. فقط username معمولیِ پیدانشده `rejected` دائمی می‌شود.

> [!NOTE]
> پاسخ خالی جست‌وجوی بله برای شناسه‌های عددی گاهی موقتی است؛ به همین دلیل این حالت به‌عنوان «وجود ندارد» ثبت نمی‌شود. `identifier_type` و `match_method` در checkpoint و `common_groups.json` نگه داشته می‌شوند تا کیفیت شاهد هر رکورد قابل بازبینی باشد.

> [!WARNING]
> Checkpoint حاوی username و نتیجهٔ گروه‌های مشترک است و دادهٔ حساس عملیاتی محسوب می‌شود. آن را به اشتراک نگذار و در Git منتشر نکن. این فایل صرفاً وضعیت همین اجرای دسته‌ای را نگه می‌دارد؛ فایل ورودی باید در اجرای resume همان فایل قبلی باشد.

---

## 📊 Logs and unresolved-target exports

مسیر پیش‌فرض:

```text
logs/common-groups.log
```

Important events are written to the rotating log file and the console. Messages are concise and English-only. Events include:

- Run start/end, input summary and checkpoint status
- Target progress and result counts
- Rejections with short reason codes
- Transient lookup retries for empty or ambiguous numeric results
- Retry, reconnect and error events
- Final success/rejected/duplicate/failed/pending summary

**Log privacy:** usernames, phone numbers, tokens and group details are never written to logs. Use the input row number and `reason_code` to identify a record. Raw invalid values are kept only in the local checkpoint and rejection exports.

Logs rotate at the configured size (2 MB by default) and keep five backups. Supported levels: `DEBUG`, `INFO`, `WARNING`, `ERROR` and `CRITICAL`.

Batch mode automatically creates these files in the checkpoint directory:

| File | Contents |
|---|---|
| `common_groups.json` | Successful users and enriched group metadata, including IDs, returned usernames, membership state and member counts. |
| `rejected_with_reasons.csv` | Rejected **and failed** rows with their `status`, `reason_code` and a short English explanation. |
| `rejected_retry.txt` / `.csv` / `.xlsx` | Rejected **and failed** users only, in the same format as the source input, so the file can be used as the next `INPUT_FILE`. CSV rows retain their original columns; XLSX rows retain the source sheet layout. |

The retry file can be selected as the next `INPUT_FILE`. A row that exhausted its retries (`failed`) is exported exactly like a rejected row, so no target is ever lost silently; `status` in the CSV tells the two apart. These exports contain account-related data and remain local/ignored by Git.

Each result records `target`, `identifier_type` (`username` or `numeric`) and `match_method` (`exact_nick` or `numeric_unique_profile`) alongside the groups. Group metadata includes the ID, title, returned public username, membership state, member count, group type, owner ID and other fields returned by Bale. The peer access hash is retained in the JSON output because it is returned for the authenticated account. No public URL is inferred from a username until Bale's URL convention is verified, and a private invite link is never inferred or fabricated.

---

## 🗂️ ساختار پوشه

```text
02-common-groups/
├── common_groups/
│   ├── __main__.py
│   ├── cli.py
│   ├── auth.py
│   ├── config.py
│   ├── service.py
│   ├── exports.py
│   ├── input_loader.py
│   ├── checkpoint.py
│   ├── batch.py
│   └── logging_setup.py
├── input/
│   ├── README.md
│   ├── users.sample.txt
│   ├── users.sample.csv
│   └── users.sample.xlsx
├── tests/
├── logs/                       # محلی و خصوصی
├── output/                     # checkpoint و نتایج محلی
├── .env.example
├── .env                        # محلی و خصوصی
├── .bale_token                 # محلی و خصوصی
└── requirements.txt
```

---

## 🧪 تست‌ها

```powershell
python -m unittest discover -s tests -v
python -m compileall -q common_groups tests
python -m pip check
```

تست‌ها باید بدون اتصال واقعی به بله، parserهای ورودی، اعتبارسنجی، duplicate، checkpoint، resume، lock و ثبت وضعیت‌ها را بررسی کنند.

---

## 🔒 حریم خصوصی و Git

| فایل | وضعیت Git |
|---|---|
| کد منبع، تست‌ها و README | قابل انتشار پس از بازبینی |
| `.env.example` | قابل انتشار |
| نمونه‌های ساختاری `users.sample.*` | قابل انتشار |
| فایل‌های واقعی ورودی در `input/` | ممنوع |
| `.env` و `.bale_token` | ممنوع |
| `.venv/` و cache | ممنوع |
| `logs/` و فایل‌های `.log` | ممنوع |
| `output/`، checkpoint و خروجی‌ها | ممنوع |

از `git add .` استفاده نکن. قبل از هر انتشار، فهرست staged و محتوای آن را جداگانه بررسی کن. فایل‌های واقعی ورودی، توکن، `.env`، لاگ، checkpoint و خروجی‌ها هرگز نباید commit یا push شوند.

> [!NOTE]
> `bale-sdk` غیررسمی است و ممکن است با تغییرات API بله نیازمند به‌روزرسانی باشد. پردازش به‌صورت ترتیبی و با تأخیر قابل تنظیم انجام می‌شود؛ محدودیت‌های سرویس را رعایت کن.

---

<div align="center">

**فاز ۰۲ — Batch Processing · Resumable · Privacy-conscious**

</div>
