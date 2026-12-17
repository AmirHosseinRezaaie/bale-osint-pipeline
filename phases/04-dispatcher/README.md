# 🛰️ فاز ۰۴ — Dispatcher (برنامه‌ریز توزیع گروه‌ها)

> Project overview and full pipeline documentation: [`../../README.md`](../../README.md).

> **وضعیت:** ✅ پیاده‌سازی‌شده (گام ۱: برنامه‌ریز آفلاین و قطعی توزیع گروه‌ها).

<div align="center">

### Group Distribution Planner · Deterministic · Capacity-aware

**تقسیم چند هزار گروه بین چند سشن، با رعایت سقف هر اکانت**

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Input](https://img.shields.io/badge/Input-JSON%20%7C%20CSV%20%7C%20XLSX%20%7C%20TXT-8B5CF6?style=for-the-badge)
![Planner](https://img.shields.io/badge/Planner-balanced%20%7C%20round__robin-16A34A?style=for-the-badge)
![Offline](https://img.shields.io/badge/Network-not%20required-64748B?style=for-the-badge)

</div>

---

> [!IMPORTANT]
> **این گام فقط برنامه‌ریزی است.** هیچ توکنی خوانده نمی‌شود، هیچ درخواستی به بله فرستاده نمی‌شود و هیچ گروهی join نمی‌شود. خروجی، یک «نقشهٔ توزیع» قطعی است که [فاز ۰۵ — Join Manager](../05-join-manager/) آن را به‌صورت موازی اجرا می‌کند.

> [!WARNING]
> خروجی این فاز شامل شناسه و عنوان گروه‌های واقعی است و دادهٔ عملیاتی حساس محسوب می‌شود. `output/`، `input/` واقعی، `sessions/` و `.env` در Git نادیده گرفته می‌شوند.

## 🎯 مسئله

بله (مثل تلگرام) برای هر اکانت سقف عضویت دارد؛ فرض کاری این فاز **۵۰۰ گروه برای هر سشن** است. وقتی چند سشن و چند هزار گروه داریم باید:

1. هر گروه **دقیقاً یک بار** به یک سشن تعلق بگیرد؛
2. سقف هر سشن و سقف کلی رعایت شود؛
3. توزیع **قابل پیش‌بینی، قابل تکرار و قابل بازبینی** باشد؛
4. اگر ظرفیت کافی نبود، صریح هشدار بدهد و گروه‌های بی‌صاحب را نشان بدهد.

## 🧭 معماری

```text
Phase 02 JSON / groups.csv|xlsx|txt      sessions.json (manifest)
              │                                   │
              ▼                                   ▼
       load + normalize + dedupe          capacities: min(per-session, global)
              │                                   │
              └──────────────┬────────────────────┘
                             ▼
                 Planner (balanced | round_robin)
                             │
        ┌────────────────────┼─────────────────────┐
        ▼                    ▼                     ▼
dispatch_plan.json     queues/<session>.jsonl   assignments.csv
```

## 🧩 قابلیت‌ها

| قابلیت | شرح |
|---|---|
| 🧮 توزیع ظرفیت‌محور | `balanced` بر اساس نسبت `load/capacity` تا سشن‌های کوچک و بزرگ منصفانه پر شوند |
| 🔄 round-robin | چرخش به ترتیب مانیفست با پریدن از سشن‌های پر |
| 🎯 سقف دولایه | سقف سراسری `MAX_GROUPS_PER_SESSION` + سقف اختصاصی هر سشن (`min` آن‌ها اعمال می‌شود) |
| 🪑 رزرو جا | `RESERVED_SLOTS` برای کارهای دیگر همان اکانت (join/پیام و…) |
| ⚠️ کنترل کمبود | بدون `--allow-overflow` گروه‌های بدون جا در `unassigned` می‌آیند و exit code می‌شود `2` |
| 🔁 خروجی قطعی | ترتیب گروه‌ها و `plan_id` با ورودی یکسان همیشه یکی است (idempotent) |
| 🧾 سه خروجی | نقشهٔ کامل JSON، صف JSONL هر سشن، و CSV تخت برای بازبینی |
| 🧪 `--check` | تشخیص کهنه‌شدن نقشه بعد از تغییر گروه‌ها/سشن‌ها/محدودیت‌ها |
| 🔒 قفل | جلوگیری از نوشتن هم‌زمان دو برنامه‌ریز روی یک فایل |

## 📥 ورودی‌ها

### گروه‌ها (`GROUPS_FILE` / `--groups`)

| فرمت | توضیح |
|---|---|
| `common_groups.json` فاز ۰۲ | پیش‌فرض؛ اجتماع همهٔ گروه‌های مشترک همهٔ کاربران، بدون تکرار |
| JSON | `{"groups": [...]}` یا آرایهٔ آبجکت‌ها |
| CSV / XLSX | ستون `group_id` یا `username` + ستون‌های اختیاری `title`, `access_hash`, `members_count` |
| TXT | هر خط `group_id`، `@username` یا `<group_id>,<title>` |

کلید یکتا ابتدا `group_id` است و اگر نبود `username`. تکراری‌ها ادغام و ردیف‌های بی‌شناسه رد و شمارش می‌شوند. نمونه: [`input/groups.sample.csv`](input/groups.sample.csv).

### سشن‌ها (`SESSIONS_FILE` / `--sessions`)

```json
{
  "sessions": [
    {"name": "session-01", "max_groups": 500, "enabled": true, "weight": 1,
     "token_file": "sessions/session-01.token"}
  ]
}
```

- `name` یکتا و اجباری.
- `max_groups` اختیاری؛ سقف مؤثر = `min(max_groups, MAX_GROUPS_PER_SESSION)`.
- `enabled=false` سشن را از توزیع خارج می‌کند ولی در گزارش می‌ماند.
- `weight` برای توزیع وزن‌دار در گام‌های بعدی رزرو شده.
- `token_file` فقط یک اشاره است؛ **این فاز توکن نمی‌خواند**. توکن‌ها بیرون از Git در `sessions/` می‌مانند.

نمونه: [`input/sessions.sample.json`](input/sessions.sample.json).

## 🚀 نصب و اجرا

```powershell
cd "J:\TelegramShowUserMassage\Phase9_Bale_PipeLine\bale-osint-pipeline\phases\04-dispatcher"
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

```powershell
python -m dispatcher --validate
python -m dispatcher
```

نمونه‌های رایج:

```powershell
# با فایل گروه و مانیفست نمونه و سقف ۴ برای هر سشن
python -m dispatcher --groups input/groups.sample.csv --sessions input/sessions.sample.json --limit 4

# رزرو ۵۰ جا در هر سشن و استراتژی round-robin
python -m dispatcher --reserved 50 --strategy round_robin

# اجازهٔ سرریز در صورت کمبود ظرفیت (با هشدار)
python -m dispatcher --allow-overflow

# بررسی کهنه‌بودن نقشهٔ قبلی
python -m dispatcher --check
```

### exit codeها

| کد | معنی |
|---:|---|
| `0` | نقشه با موفقیت ساخته شد (یا plan فعلی معتبر است) |
| `2` | ظرفیت کافی نیست و گروه بی‌صاحب داریم، یا plan کهنه/ناموجود است |
| `1` | خطای ورودی/پیکربندی |
| `130` | توقف دستی |

## 📤 خروجی‌ها

### ۱) نقشهٔ توزیع

`output/dispatch_plan.json`

```json
{
  "schema_version": 1,
  "generated_by": "bale-osint-pipeline/phase4",
  "plan_id": "…",
  "status": "ok",
  "strategy": "balanced",
  "constraints": {"max_groups_per_session": 500, "reserved_slots": 0, "allow_overflow": false},
  "inputs": {"groups_file": "common_groups.json", "groups_sha256": "…",
             "sessions_file": "sessions.json", "sessions_sha256": "…"},
  "totals": {"groups": 12000, "assigned": 12000, "unassigned": 0, "sessions": 24},
  "sessions": [
    {"name": "session-01", "capacity": 500, "assigned": 500, "utilization": 1.0,
     "groups": [{"group_id": 123456, "title": "…", "access_hash": 0}]}
  ],
  "unassigned": []
}
```

`plan_id` هش SHA-256 توزیع نهایی است (نه زمان ساخت)، بنابراین برای idempotency و تشخیص تغییر واقعی قابل استفاده است.

### ۲) صف هر سشن

`output/queues/<session>.jsonl` — هر خط یک گروه، آمادهٔ مصرف توسط فازهای اجرا. صف‌های سشن‌هایی که دیگر گروهی ندارند در هر اجرا پاک می‌شوند.

> این صف‌ها و `dispatch_plan.json` ورودی [فاز ۰۵ — Join Manager](../05-join-manager/) هستند که آن‌ها را به‌صورت موازی روی سشن‌ها اجرا می‌کند.

### ۳) گزارش تخت

`output/assignments.csv` با ستون‌های `session, group_key, group_id, username, title, origin` و ردیف‌های `<unassigned>`.

## ⚙️ تنظیم `.env`

| متغیر | پیش‌فرض | توضیح |
|---|---:|---|
| `GROUPS_FILE` | خروجی فاز ۰۲ | منبع گروه‌ها |
| `SESSIONS_FILE` | `input/sessions.json` | مانیفست سشن‌ها |
| `PLAN_FILE` | `output/dispatch_plan.json` | مسیر نقشه |
| `OUTPUT_DIR` | `output` | محل خروجی‌ها |
| `MAX_GROUPS_PER_SESSION` | `500` | سقف سراسری هر سشن |
| `RESERVED_SLOTS` | `0` | جای رزرو هر سشن |
| `DISPATCH_STRATEGY` | `balanced` | `balanced` یا `round_robin` |
| `ALLOW_OVERFLOW` | `false` | توزیع حتی با کمبود ظرفیت |
| `LOG_*` | — | تنظیمات لاگ چرخشی |

## 🧪 تست‌ها

```powershell
python -m unittest discover -s tests -v
python -m compileall -q dispatcher tests
```

پوشش: الگوریتم‌ها و محدودیت‌ها، ورودی‌های چهارفرمتی، مانیفست سشن، خروجی‌ها/صف‌ها/CSV، اعتبارسنجی plan، قفل، CLI و تست ایستای نام‌های تعریف‌نشده.

## 🗂️ ساختار پوشه

```text
04-dispatcher/
├── dispatcher/
│   ├── __main__.py
│   ├── cli.py
│   ├── config.py
│   ├── models.py          ← GroupTarget / SessionSpec / DispatchPlan
│   ├── input_loader.py    ← گروه‌ها + مانیفست سشن
│   ├── planner.py         ← balanced / round_robin
│   ├── exports.py         ← نقشه، صف‌ها، CSV، verify، قفل
│   └── logging_setup.py
├── tests/
├── input/
│   ├── README.md
│   ├── groups.sample.csv
│   └── sessions.sample.json
├── logs/                  # محلی
├── output/                # نقشه و صف‌ها (محلی)
├── .env.example
└── requirements.txt
```

## 🔒 حریم خصوصی و Git

| فایل | وضعیت Git |
|---|---|
| کد، تست‌ها و README | قابل انتشار پس از بازبینی |
| `.env.example` و نمونه‌های ساختگی | قابل انتشار |
| `input/` واقعی، `sessions/`، توکن‌ها | ممنوع |
| `output/` (نقشه، صف‌ها، CSV) | ممنوع |
| `logs/` و `.env` | ممنوع |

از `git add .` استفاده نکن. نقشهٔ توزیع، فهرست گروه‌های واقعی است و باید محلی بماند.

---

## 🇬🇧 English Overview

### Purpose

Phase 4 is an **offline, deterministic planner**. Given a list of groups and a manifest of Bale
sessions, it decides which session should own which group, respecting a per-account membership cap
(500 by default) and an optional per-session override. It does not read tokens, connect to Bale or
join anything; it only writes a plan that later phases execute.

### Planning methods

| Strategy | How it assigns |
|---|---|
| `balanced` (default) | Sorts groups by key, then repeatedly gives the next group to the enabled session with the lowest `assigned / capacity` ratio (ties: lower load, then manifest order). Unequal capacities stay fair, and a stricter session is filled before a larger one. |
| `round_robin` | Cycles through enabled sessions in manifest order and skips sessions that reached their capacity. Predictable and easy to reason about. |

Effective capacity per session is `min(session.max_groups or limit, limit) - reserved_slots`. Disabled
sessions are excluded from assignment but still appear in the report. If total capacity is smaller
than the number of groups, the planner either leaves the overflow in `unassigned` (exit `2`) or
assigns them anyway with `--allow-overflow` (flagged in `constraints.allow_overflow` and
`stats.overflow`).

Determinism: the same inputs and constraints always produce the same assignment and the same
`plan_id` (a SHA-256 over the normalized distribution), so re-running the planner is idempotent.

### Execution modes

| Mode | Command | Behaviour |
|---|---|---|
| Validate | `--validate` | Parses both inputs, prints counts/rejections, writes nothing |
| Plan | default | Builds the plan, writes `dispatch_plan.json`, per-session queues and `assignments.csv` |
| Check | `--check` | Compares the existing plan with the current input fingerprints/constraints; exit `2` when stale |
| Options | `--limit`, `--reserved`, `--strategy`, `--allow-overflow`, `--out`, `--plan`, `--json` | Override the environment for one run |

### Inputs and outputs

Groups can come from the Phase 02 export (`common_groups.json`), a generic JSON list,
CSV/XLSX (`group_id` or `username` column) or a TXT file. Duplicates are merged; rows without a
usable identifier are counted and skipped. Sessions come from a JSON manifest with `name`,
optional `max_groups`, `enabled`, `weight` and a `token_file` pointer (never read here).

Outputs: `dispatch_plan.json` (schema v1, input fingerprints, constraints, per-session capacities and
assignments, unassigned list, stats), `queues/<session>.jsonl` (one group per line for downstream
execution) and `assignments.csv` (flat review file).

### Known limitations (this stage)

- Capacity is a planning assumption; Bale's real per-account limit is not verified at runtime.
- Actual membership is not reconciled yet: a group may already be joined by another session.
- `weight` is reserved for weighted allocation; it is currently not applied.
- No rate limiting, cooldown or session health logic lives here; those belong to the execution and
  Join Manager stages.

## 🗺️ گام‌های بعدی پیشنهادی

| گام | موضوع | خروجی |
|---:|---|---|
| ۲ | **رجیستری سشن و توکن**: خواندن امن `sessions/`، وضعیت enabled/health، اعتبارسنجی توکن بدون join | health report + manifest پویا |
| ۳ | **برنامه‌ریزِ سازگار با وضعیت واقعی**: دریافت عضویت فعلی هر سشن و کم‌کردن آن از ظرفیت، تشخیص گروه‌های از قبل عضو | plan دقیق‌تر + reconcile |
| ۴ | **اجرای توزیع**: تحویل صف هر سشن به Join Manager، idempotency، ثبت نتیجهٔ join | صف اجراشده + گزارش |
| ۵ | **بازتوزیع پویا**: با شکست سشن یا تغییر ظرفیت، گروه‌های باقی‌مانده بین سشن‌های سالم جابه‌جا شوند | rebalance plan |
| ۶ | **محدودیت نرخ و هماهنگی**: cooldown، سهمیهٔ روزانه، هم‌زمانی کنترل‌شده بین سشن‌ها | scheduler |
| ۷ | **پایش و عملیات**: متریک‌ها، گزارش ظرفیت، هشدار کمبود، چرخش اعتبارنامه | dashboard/ops |

<div align="center">

**فاز ۰۴ · Planner-first · Deterministic · Capacity-aware**

</div>
