# Bale Joiner

جوینر ساده و مستقل برای عضویت یک اکانت بله در گروه/کانال عمومی؛ اولین قطعه از پروژهٔ آموزشی OSINT.

جوینر فاز اول پروژهٔ آموزشی OSINT بله است: **یک مقصد مشخص را بگیر، resolve کن، نشان بده و عضویت را تأیید کن.**

> ⚠️ **استفادهٔ مسئولانه:** این ابزار فقط برای اکانت خودتان و گروه‌هایی است که اجازهٔ عضویت/بررسی در آن‌ها را دارید. عضویت انبوه، اسپم، دورزدن محدودیت‌ها و رصد افراد بدون رضایت، خارج از هدف این پروژه و ریسک حقوقی/اخلاقی است.

---

## چه چیزی یاد می‌گیریم؟

| مرحله | کار |
|---|---|
| ۱ | ساخت سشن/توکن و عضویت در گروه‌های هدف (همین پوشه) |
| ۲ | پیدا کردن گروه‌های مشترک اعضا |
| ۳ | جمع‌آوری پیام‌ها و پروفایل‌ها |
| ۴ | ارسال/هماهنگی کارها بین چند سشن |
| ۵ | مدیریت جوین و وضعیت سشن‌ها |
| ۶+ | تحلیل و ساخت استاکر بات |

---

## نصب

```powershell
cd "phases\01-join"
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

`bale-sdk` یک کتابخانهٔ غیررسمی برای API وب بله است؛ بله API رسمی کاربر ندارد.

---

## ورود (یک‌بار)

```powershell
python .\bale_joiner.py --login
```

شماره را به شکل بین‌المللی وارد کنید (مثلاً `989120000000`). کد پیامکی را بزنید. توکن در فایل `.bale_token` ذخیره می‌شود و در `.gitignore` است.

اگر ترجیح می‌دهید توکن روی دیسک ذخیره نشود:

```powershell
python .\bale_joiner.py --login --no-save
```

روش‌های دیگر تأمین توکن (به ترتیب اولویت):

1. `--token`
2. متغیر محیطی `BALE_TOKEN`
3. فایل `.bale_token`
4. فایل `.env` (از `.env.example` کپی کنید)

هیچ‌کدام از این‌ها نباید commit شوند.

---

## استفاده

### عضویت با آیدی

```powershell
python .\bale_joiner.py "@example_group"
```

> [!IMPORTANT]
> در PowerShell، آرگومان‌هایی که با `@` شروع می‌شوند باید داخل کوتیشن باشند. PowerShell عبارت `@name` را به‌عنوان splatting تفسیر می‌کند و آن را قبل از رسیدن به پایتون حذف می‌کند؛ در این حالت برنامه پیام `no target given` می‌دهد. درست: `"@example_group"` — نادرست: `@example_group`.

### عضویت با لینک دعوت

```powershell
python .\bale_joiner.py "https://ble.ir/join/ExactCaseToken"
```

توکن دعوت **حساس به بزرگی/کوچکی حروف** است. برنامه آن را lowercase نمی‌کند و حدس هم نمی‌زند.

### فقط بررسی مقصد (بدون عضویت)

```powershell
python .\bale_joiner.py "@example_group" --dry-run
```

خروجی شامل شناسه، عنوان، نوع (گروه/کانال)، تعداد اعضا و روش resolve است. این حالت هیچ RPC عضویتی نمی‌فرستد.

### روش پیدا کردن گروه

برای یوزرنیم از RPC مستقل `bale.users.v1.Users.SearchContacts` استفاده می‌شود. سپس `GetFullGroup` عنوان و nick را بررسی می‌کند و فقط تطبیق دقیق اجازهٔ عضویت می‌دهد. `SearchPeer` برای این هدف پاسخ خالی می‌داد و از مسیر اجرایی حذف شده است.

### چند مقصد پشت سر هم

```powershell
python .\bale_joiner.py "@group_one" "@group_two" "https://ble.ir/join/Token" --delay 3
```

### ورودی فایل و ادامه پس از قطع اجرا

در `.env` مسیر فایل را تعیین کنید:

```dotenv
INPUT_FILE=input/targets.sample.txt
STATE_FILE=logs/progress.json
```

قالب‌های نمونه در `input/` قرار دارند: `targets.sample.txt`، `targets.sample.csv`، `targets.sample.xlsx` و `targets.sample.json`. برای CSV/XLSX ستون اول با یکی از نام‌های `url`، `link`، `target`، `username`، `invite` یا معادل فارسی آن انتخاب می‌شود؛ اگر چنین ستونی نباشد ستون اول استفاده می‌شود. TXT هر لینک را در یک خط می‌گیرد و JSON آرایه یا شیء دارای `targets` می‌پذیرد.

ابتدا فایل را بدون اتصال به بله اعتبارسنجی کنید:

```powershell
python .\bale_joiner.py --validate-input
```

سپس برای دیدن مقصدها بدون ارسال درخواست عضویت:

```powershell
python .\bale_joiner.py --dry-run
```

در اجرای عادی فایل، جوینر مقصد را resolve می‌کند و عنوان و نوع آن را نشان می‌دهد؛ سپس درخواست عضویت را به‌صورت خودکار ارسال می‌کند. اجرای فایل برای هر مقصد پرسش تأیید ندارد. برای مشاهده بدون عضویت از `--dry-run` استفاده کنید.

پیشرفت بعد از هر مقصد در `logs/progress.json` به‌صورت اتمیک ذخیره می‌شود. اجرای دوباره، مواردی را که عضویتشان تأیید شده رد می‌کند. اگر محتوای فایل ورودی تغییر کند، checkpoint قدیمی پذیرفته نمی‌شود؛ برای شروع اجرای تازه با همان مسیر:

```powershell
python .\bale_joiner.py --reset-state
```

برای تغییر ورودی، فقط مقدار `INPUT_FILE` را در `.env` عوض کنید. لاگ چرخشی، JSONL نتایج و checkpoint همگی زیر `logs/` و خارج از Git هستند. لینک دعوت در لاگ‌ها و گزارش دلیل‌ها با fingerprint نمایش داده می‌شود و token خام ثبت نمی‌شود.

بعد از هر اجرای فایل، دو خروجی عدم موفقیت به‌روز می‌شوند:

- `logs/failed_with_reasons.csv` — گزارش ردیفی شامل target امن/ماسک‌شده، وضعیت و دلیل عدم عضویت. ردیف‌های ورودی نامعتبر هم با شماره ردیف و دلیل parser در این گزارش می‌آیند.
- `logs/failed_targets.<ext>` — فقط مقصدهای معتبر و ناموفق، با همان پسوند فایل ورودی (`txt`، `csv`، `xlsx` یا `json`) تا بتوان آن را مستقیماً دوباره به‌عنوان ورودی استفاده کرد. لینک دعوت در این فایل خصوصی دقیقاً حفظ می‌شود.

موفقیت شامل `JOINED` و `ALREADY_MEMBER` است. وضعیت‌های ناموفق مثل `NOT_FOUND`، `UNCERTAIN`، `JOIN_NOT_CONFIRMED`، `JOINED_UNVERIFIED`، `RATE_LIMITED`، `AUTH_ERROR` و `ERROR` در خروجی retry می‌آیند. موارد تکراری، اجرای آزمایشی و مقصدهای موفق دوباره صادر نمی‌شوند. مقصدهای pending که به‌دلیل توقف صف هنوز پردازش نشده‌اند، در خروجی عدم موفقیت قرار نمی‌گیرند.

### فرم‌های ورودی پشتیبانی‌شده

| ورودی | تفسیر |
|---|---|
| `@name` | یوزرنیم |
| `name` | یوزرنیم |
| `https://ble.ir/name` | یوزرنیم |
| `ble.ir/name` | یوزرنیم |
| `https://ble.ir/join/TOKEN` | توکن دعوت |
| `ble.ir/join/TOKEN` | توکن دعوت |
| `join/TOKEN` | توکن دعوت |
| `invite:TOKEN` | اجبار به تفسیر به‌عنوان توکن دعوت |
| `username:name` | اجبار به تفسیر به‌عنوان یوزرنیم |

برای رشته‌های مبهم (مثلاً یک توکن بدون `join/`) عمداً حدس زده نمی‌شود؛ از `invite:` استفاده کنید.

### گزینه‌ها

| گزینه | پیش‌فرض | توضیح |
|---|---|---|
| `--login` | — | ورود با شماره و کد پیامکی |
| `--phone` | پرسش تعاملی | شماره برای `--login` |
| `--no-save` | — | ذخیره‌نکردن توکن پس از ورود |
| `--token` | `.env`/فایل | توکن دستی |
| `--input-file` | `INPUT_FILE` | مسیر TXT/CSV/XLSX/JSON |
| `--state-file` | `logs/progress.json` | checkpoint ادامهٔ اجرا |
| `--reset-state` | خاموش | شروع دوباره و پاک‌کردن checkpoint قبلی |
| `--validate-input` | خاموش | اعتبارسنجی فایل بدون اتصال به بله |
| `--dry-run` | خاموش | فقط resolve و نمایش مقصد |
| `--timeout` | ۱۵ | مهلت هر RPC (ثانیه) |
| `--attempts` | ۳ | تعداد تلاش هر RPC |
| `--delay` | ۲ | فاصلهٔ بین مقصدها (ثانیه) |
| `--json-out` | `logs/last_run.json` | مسیر خلاصهٔ JSON |
| `--verbose` | خاموش | لاگ DEBUG |

متغیرهای `.env`: `BALE_TOKEN`، `INPUT_FILE`، `STATE_FILE`، `RPC_TIMEOUT`، `RPC_ATTEMPTS`، `JOIN_DELAY`.

---

## جریان کار

```text
ورودی
  │
  └─ یوزرنیم ──► Users.SearchContacts ──► GetFullGroup و تطبیق دقیق nick
  │                                              │
  │                              nick دقیقاً برابر است؟ ── نه ──► NOT_FOUND
  │                                              │ بله
  └─ لینک دعوت ──► GetGroupPreview ──────────────┤
                                                 ▼
                                        نمایش مقصد (بدون عضویت)
                                                 │
                                     --dry-run? ─┴─► DRY_RUN
                                                 │
                                                 ▼
                              JoinPublicGroup / JoinGroup
                                                 │
                                                 ▼
                          بررسی مستقل عضویت (GetFullGroup / Preview)
                                                 │
                       ┌─────────────────────────┼─────────────────────────┐
                       ▼                         ▼                         ▼
                    JOINED              JOIN_NOT_CONFIRMED            UNCERTAIN
```

نکتهٔ مهم: `bale-sdk` بعضی خطاهای سرور (از جمله محدودیت نرخ) را به پاسخ خالی protobuf تبدیل می‌کند. به همین دلیل بعد از join، عضویت جداگانه بررسی می‌شود و پاسخ خالی به‌تنهایی «موفق» یا «نامعتبر» تلقی نمی‌شود.

---

## وضعیت‌های خروجی

| وضعیت | معنی | کد خروج |
|---|---|---|
| `JOINED` | عضویت با بررسی مستقل تأیید شد | ۰ |
| `ALREADY_MEMBER` | از قبل عضو بود | ۰ |
| `DRY_RUN` | فقط resolve شد | ۰ |
| `INVALID_INPUT` | قالب یک ردیف معتبر نیست | ۱ |
| `DUPLICATE` | این مقصد قبلاً در همین فایل آمده است | ۰ |
| `RATE_LIMITED` | بله محدودیت نرخ اعلام کرد و صف متوقف شد | ۱ |
| `AUTH_ERROR` | توکن رد شده و صف متوقف شده است | ۱ |
| `JOINED_UNVERIFIED` | join پاسخ داد اما بررسی مستقل ممکن نشد | ۱ |
| `JOIN_NOT_CONFIRMED` | پاسخ join آمد ولی `isMember=false` (احتمالاً نیاز به تأیید ادمین) | ۱ |
| `UNCERTAIN` | پاسخ خالی/مبهم؛ ممکن است خطای پنهان سرور باشد | ۱ |
| `NOT_FOUND` | مقصد با شاهد قابل اتکا پیدا/تأیید نشد | ۱ |
| `ERROR` | خطای شبکه/توکن/RPC | ۱ |

---

## خروجی‌ها

- `logs/joiner.log` — لاگ چرخشی
- `logs/results.jsonl` — یک خط JSON برای هر مقصد
- `logs/last_run.json` — خلاصهٔ آخرین اجرا (بدون توکن)
- `logs/progress.json` — checkpoint اتمیک برای ادامهٔ اجرا
- `logs/failed_with_reasons.csv` — گزارش مقصدهای ناموفق همراه دلیل
- `logs/failed_targets.<ext>` — ورودی قابل استفادهٔ مجدد با فرمت اصلی

همهٔ این‌ها در `.gitignore` هستند.

---

## تست آفلاین

بدون شبکه و بدون اکانت واقعی:

```powershell
python -m unittest discover -s tests -v
```

تست‌ها parser، ورودی و خروجی retry در فرمت TXT/CSV/XLSX/JSON، جداسازی گزارش دلیل‌ها از ورودی قابل استفاده مجدد، حفظ case توکن دعوت، رد شدن یوزرنیم اشتباه، dry-run، عضویت عمومی/دعوتی، fingerprint محرمانه و checkpoint/resume را پوشش می‌دهند.

---

## عیب‌یابی

**`no Bale token found`** → `--login` را اجرا کنید یا `.env` را از `.env.example` بسازید.

**`rejected the session token`** → توکن منقضی شده؛ دوباره `--login`.

**`empty search responses` / وضعیت `UNCERTAIN`** → `Users.SearchContacts` پاسخ قابل استفاده نداده است. این وضعیت به معنی نامعتبر بودن قطعی یوزرنیم نیست.

**`no SearchContacts result passed the exact GetFullGroup nick check`** → نتیجهٔ جست‌وجو با nick دقیق یکی نیست. عمداً join نمی‌شود تا اشتباهی وارد گروه دیگری نشوید. لینک دعوت دقیق یا یوزرنیم صحیح را بررسی کنید.

**`JOIN_NOT_CONFIRMED`** → گروه ممکن است تأیید ادمین یا محدودیت عضویت داشته باشد؛ این خطا را با تکرار کورکورانه دور نزنید.

**`RATE_LIMITED`** → اجرای فعلی متوقف شده و موارد باقی‌مانده در checkpoint pending می‌مانند. بعد از رفع محدودیت در بله، اجرای برنامه را دوباره شروع کنید.

**`AUTH_ERROR`** → توکن بله رد شده است؛ دوباره وارد شوید. صف تا دریافت توکن معتبر ادامه پیدا نمی‌کند.

---

## ساختار

```text
bale-osint-pipeline/
└── phases/01-join/
    ├── bale_joiner.py
    ├── requirements.txt
    ├── .env.example
    ├── input/
    │   ├── README.md
    │   ├── targets.sample.txt
    │   ├── targets.sample.csv
    │   ├── targets.sample.xlsx
    │   └── targets.sample.json
    ├── README.md
    └── tests/
        └── test_joiner.py
```

`.gitignore` در ریشهٔ ریپو قرار دارد و `.env`، `.bale_token`، `logs/`، خروجی‌ها و فایل‌های موقت را بلاک می‌کند.

---

## محدودیت‌ها

- فقط گروه/کانال عمومی یا لینک دعوت؛ گروه خصوصی بدون لینک قابل عضویت نیست.
- یوزرنیم فقط با تأیید `nick` از `GetFullGroup` پذیرفته می‌شود؛ اگر بله nick را پنهان کند، مقصد تأیید نمی‌شود.
- هیچ دور زدن محدودیت نرخ، پروکسی، چرخش اکانت یا عضویت انبوه در این نسخه نیست؛ با دریافت rate limit صف متوقف می‌شود.
- API بله غیررسمی و قابل تغییر است.
