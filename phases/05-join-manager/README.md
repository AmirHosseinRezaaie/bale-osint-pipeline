# 🩺 فاز ۰۵ — Join Manager (اجرای موازی جوین)

> Project overview and full pipeline documentation: [`../../README.md`](../../README.md).

> **وضعیت:** ✅ پیاده‌سازی‌شده (گام ۱: اجرای موازی، checkpoint و resume روی چند سشن).

<div align="center">

### Parallel Join Executor · Resumable · Token-isolated

**اجرای دائمی و موازی نقشهٔ فاز ۰۴ روی چند سشن، با checkpoint و گزارش زنده**

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Input](https://img.shields.io/badge/Input-Phase%2004%20plan-8B5CF6?style=for-the-badge)
![Parallel](https://img.shields.io/badge/Workers-one%20per%20session-16A34A?style=for-the-badge)
![Resume](https://img.shields.io/badge/Checkpoint-Per%20group-0EA5E9?style=for-the-badge)

</div>

---

> [!IMPORTANT]
> **ورودی این فاز، خروجی فاز ۰۴ است.** این ماژول کد فاز ۰۴ را import نمی‌کند؛ `dispatch_plan.json` را به‌عنوان قرارداد JSON می‌خواند. توکن هر سشن از مانیفست محلی و پوشهٔ `sessions/` خوانده می‌شود و **هیچ توکنی در لاگ/checkpoint/progress/results نوشته نمی‌شود**.

> [!WARNING]
> **استفادهٔ مسئولانه:** این فاز عضوگیری واقعی انجام می‌دهد. فقط روی اکانت‌ها و گروه‌هایی اجرا کن که اجازهٔ آن‌ها را داری. برای آزمون بی‌خطر از `--dry-run` استفاده کن (فقط resolve/verify، بدون ارسال join).

## 🎯 این فاز چه می‌کند؟

1. نقشهٔ توزیع فاز ۰۴ را می‌خواند (گروه‌ها به‌ازای هر سشن).
2. مانیفست سشن‌ها و توکن‌های محلی را تطبیق می‌دهد.
3. برای هر سشن یک **worker** می‌سازد؛ workerها **موازی** و صف هر سشن **ترتیبی** اجرا می‌شود (تا محدودیت هر اکانت رعایت شود).
4. هر گروه را با همان جریان تأییدشدهٔ فاز ۰۱ انجام می‌دهد: resolve با تطبیق دقیق شناسه → join → **تأیید مستقل عضویت**.
5. بعد از هر گروه checkpoint و progress را اتمیک ذخیره می‌کند، نتیجه را در JSONL می‌نویسد و در حالت `--watch` تا پایان صف ادامه می‌دهد.

## 🧭 معماری

```text
Phase 04 output: dispatch_plan.json
        │
        ▼
plan loader  +  sessions manifest  +  sessions/*.token
        │
        ▼
Checkpoint (per group, resumable)  ──►  progress.json
        │
        ▼
┌───────────────────────── Join Manager ─────────────────────────┐
│  worker(session-01) ─┐                                          │
│  worker(session-02) ─┼─► join_group(task) ─► JOINED/ALREADY/...  │
│  worker(session-03) ─┘        │                                 │
│        (parallel, capped by MAX_WORKERS)                        │
└─────────────────────────────────────────────────────────────────┘
        │
        ▼
join_results.jsonl · join_checkpoint.json · progress.json · failed_groups.csv
```

## 🧩 قابلیت‌ها

| قابلیت | شرح |
|---|---|
| 🚀 اجرای موازی | یک worker برای هر سشن؛ هم‌زمانی کل با `MAX_WORKERS` محدود می‌شود |
| 🧵 صف ترتیبی هر سشن | داخل هر اکانت، joinها یکی‌یکی و با `REQUEST_DELAY_SECONDS` انجام می‌شوند |
| ✅ تأیید مستقل | پس از join، عضویت با `GetFullGroup` بررسی می‌شود؛ پاسخ join به‌تنهایی کافی نیست |
| 🔁 retry هوشمند | خطاهای گذرا/rate-limit با backoff و reconnect؛ خطای احراز هویت فقط همان سشن را متوقف می‌کند |
| 💾 Checkpoint هر گروه | وضعیت `pending/in_progress/success/rejected/failed` و attempts برای resume دقیق |
| 📊 Progress زنده | `progress.json` با آمار کل و هر سشن بعد از هر گروه به‌روزرسانی می‌شود |
| 🧾 گزارش‌ها | `join_results.jsonl` (هر تلاش) و `failed_groups.csv` (ردیف‌های حل‌نشده) |
| ♻️ Resume | اجرای قطع‌شده از همان‌جا ادامه می‌دهد؛ `--reset-checkpoint` برای شروع تازه |
| 🕒 اجرای دائمی | `--watch` تا صفرشدن `pending` و `failed`، با `--cycles` برای سقف |
| 🧪 Dry-run | `--dry-run` هیچ join نمی‌فرستد و فقط resolve/verify می‌کند |
| 🔒 جداسازی توکن | هر سشن توکن خودش را دارد؛ توکن‌ها فقط در حافظه و فایل محلی می‌مانند |

## 📥 ورودی‌ها

### ۱) نقشهٔ فاز ۰۴

```dotenv
PLAN_FILE=../04-dispatcher/output/dispatch_plan.json
```

اگر `status` نقشه `insufficient_capacity` باشد، گروه‌های `unassigned` نادیده گرفته می‌شوند و هشدار ثبت می‌شود. تغییر نقشه بین اجراها با `--allow-plan-change` پذیرفته می‌شود (گروه‌های جدید pending اضافه می‌شوند).

### ۲) مانیفست سشن و توکن‌ها

```json
{"sessions": [{"name": "session-01", "token_file": "sessions/session-01.token", "enabled": true}]}
```

- نام‌ها باید با نام‌های نقشهٔ فاز ۰۴ یکی باشند.
- `token_file` نسبی، نسبت به پوشهٔ فاز ۰۵ resolve می‌شود؛ اگر خالی باشد `sessions/<name>.token`.
- سشن بدون توکن/غیرفعال با دلیل (`missing_token`, `invalid_token`, `disabled`, `not_in_plan`, `not_in_manifest`) گزارش و کنار گذاشته می‌شود.

جزئیات بیشتر: [`input/README.md`](input/README.md).

## ⚙️ تنظیم `.env`

```dotenv
PLAN_FILE=../04-dispatcher/output/dispatch_plan.json
SESSIONS_FILE=input/sessions.json
TOKENS_DIR=sessions

CHECKPOINT_FILE=output/join_checkpoint.json
PROGRESS_FILE=output/progress.json
RESULTS_FILE=output/join_results.jsonl
FAILED_CSV=output/failed_groups.csv
OUTPUT_DIR=output

MAX_WORKERS=8
REQUEST_DELAY_SECONDS=1
RPC_TIMEOUT=20
MAX_RETRIES=2
RETRY_BACKOFF_SECONDS=3

WATCH=false
CYCLE_DELAY_SECONDS=60
MAX_CYCLES=0
DRY_RUN=false

LOG_LEVEL=INFO
LOG_FILE=logs/join-manager.log
LOG_MAX_BYTES=2000000
LOG_BACKUP_COUNT=5
```

| متغیر | پیش‌فرض | توضیح |
|---|---:|---|
| `MAX_WORKERS` | `8` | سقف هم‌زمانی سشن‌ها |
| `REQUEST_DELAY_SECONDS` | `1` | فاصلهٔ joinها داخل یک سشن |
| `MAX_RETRIES` | `2` | تلاش مجدد برای خطای گذرا در همان گروه |
| `RETRY_BACKOFF_SECONDS` | `3` | پایهٔ backoff نمایی |
| `WATCH` | `false` | اجرای چرخه‌ای تا پایان صف |
| `CYCLE_DELAY_SECONDS` | `60` | فاصلهٔ چرخه‌ها |
| `MAX_CYCLES` | `0` | سقف چرخه؛ `0` بی‌نهایت |
| `DRY_RUN` | `false` | بدون ارسال join |

## ▶️ اجرا

```powershell
cd "J:\TelegramShowUserMassage\Phase9_Bale_PipeLine\bale-osint-pipeline\phases\05-join-manager"
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

```powershell
# بررسی ورودی‌ها و توکن‌ها، بدون join
python -m join_manager --validate

# آزمون بی‌خطر: فقط resolve/verify
python -m join_manager --dry-run

# اجرای واقعی (یک دور)
python -m join_manager

# اجرای دائمی تا پایان صف
python -m join_manager --watch --cycle-delay 30

# فقط یک یا چند سشن
python -m join_manager --session session-01 --session session-02

# شروع تازه
python -m join_manager --reset-checkpoint

# مشاهدهٔ وضعیت checkpoint
python -m join_manager --status
```

### exit codeها

| کد | معنی |
|---:|---|
| `0` | همهٔ گروه‌ها resolve شدند (join/already/dry-run) |
| `2` | گروه حل‌نشده داریم (`failed`/`pending`) یا سشن قابل استفاده نیست |
| `1` | خطای ورودی/پیکربندی |
| `130` | توقف دستی؛ checkpoint سالم می‌ماند |

## 📤 خروجی‌ها

### `output/join_checkpoint.json`

```json
{
  "schema_version": 1,
  "plan_id": "…",
  "plan_sha256": "…",
  "groups": [
    {
      "session": "session-01",
      "key": "id:123456",
      "group_id": 123456,
      "username": "sample_group",
      "title": "…",
      "status": "success",
      "result": "JOINED",
      "reason_code": null,
      "attempts": 1,
      "started_at": "…",
      "finished_at": "…"
    }
  ]
}
```

### `output/progress.json`

آمار زندهٔ کل و هر سشن: `assigned/joined/already_member/dry_run/failed/rejected/pending`، `plan_id`، `dry_run`، `finished` و زمان‌ها.

### `output/join_results.jsonl`

هر تلاش با `session`، `group_key`، `group_id`، `status`، `detail`، `attempts` و زمان؛ بدون توکن.

### `output/failed_groups.csv`

ردیف‌های `failed`/`rejected` برای بازبینی و ورود مجدد به فرایند.

### وضعیت‌ها

| نتیجه | معنی |
|---|---|
| `JOINED` | join ارسال و عضویت تأیید شد |
| `ALREADY_MEMBER` | از قبل عضو بود |
| `DRY_RUN` | join ارسال نشد (آزمون) |
| `JOIN_NOT_CONFIRMED` | پاسخ join آمد ولی عضویت تأیید نشد |
| `INVITE_REQUIRED` | گروه خصوصی بدون username/لینک دعوت |
| `NOT_FOUND` | تطبیق دقیق گروه پیدا نشد |
| `RATE_LIMITED` | محدودیت نرخ؛ retry با backoff |
| `TRANSIENT` | خطای شبکه/زمان؛ retry و reconnect |
| `AUTH_ERROR` | توکن سشن نامعتبر؛ آن سشن متوقف و در اجرای بعدی retry |
| `UNCERTAIN` | join ارسال شد ولی وضعیت تأیید نشد؛ retry |

## 🧪 تست‌ها

```powershell
python -m unittest discover -s tests -v
python -m compileall -q join_manager tests
```

تست‌های RPC با `bale-sdk` اجرا و در نبود آن skip می‌شوند؛ تست‌های ورودی/checkpoint/مدیر/CLI آفلاین‌اند. هیچ join واقعی در تست‌ها انجام نمی‌شود.

## 🔒 حریم خصوصی و Git

| فایل | وضعیت Git |
|---|---|
| کد، تست‌ها و README | قابل انتشار پس از بازبینی |
| `.env.example` و نمونهٔ مانیفست | قابل انتشار |
| `sessions/` و `*.token` | ممنوع |
| `output/` (checkpoint/progress/results) | ممنوع |
| `logs/`، `.env` | ممنوع |

---

## 🇬🇧 English Overview

### Purpose

Phase 05 is the **execution heart** of the join pipeline. It consumes Phase 04's
`dispatch_plan.json` (the group-to-session assignment), loads each session's private token, and
executes the plan continuously and in parallel. It does not import Phase 04 code; the JSON plan is the
contract.

### Execution model

| Aspect | Behaviour |
|---|---|
| Parallelism | One worker per session; workers run concurrently, capped by `MAX_WORKERS` |
| Per-session order | Inside a session, joins are strictly sequential with `REQUEST_DELAY_SECONDS` between them |
| Join flow | Resolve (exact nickname check for public usernames, `GetFullGroup` for ids) → skip if already member → `JoinPublicGroup` → independent `GetFullGroup` verification |
| Retries | `TRANSIENT`/`RATE_LIMITED`/`UNCERTAIN` retry with exponential backoff up to `MAX_RETRIES`; transport errors also reconnect the session |
| Auth failures | `AUTH_ERROR` stops only that session; other sessions keep running and the failed assignment stays retryable on the next run/cycle |
| Permanent results | `INVITE_REQUIRED`, `NOT_FOUND`, `JOIN_NOT_CONFIRMED` are recorded as `rejected` and are not retried |
| Resume | Checkpoint is written after every group; `pending/in_progress/failed` groups are retried, `success/rejected` are skipped |
| Watch mode | `--watch` repeats cycles until `pending == 0` and `failed == 0`, or `MAX_CYCLES` is reached |
| Dry run | `--dry-run` resolves and verifies but never sends a join; useful for validating tokens/plan |

### Why one worker per session?

Bale applies rate limits per account, not globally. Parallelising *within* one account would trigger
those limits and corrupt progress; parallelising *across* accounts increases throughput while keeping
each account's sequential and polite. `MAX_WORKERS` bounds total load and memory.

### Verification, not optimism

A join RPC returning a group object is not treated as success on its own. The manager re-reads the
group with `GetFullGroup` and checks `isMember`; otherwise the outcome is `JOIN_NOT_CONFIRMED` or
`UNCERTAIN`, both visible in the checkpoint and reports. This is the same verified-flow principle as
Phase 01, adapted so Phase 05 can run it concurrently per session.

### Outputs and state

- `join_checkpoint.json` — per session+group status, attempts, result and timestamps; bound to the
  plan id/hash (a changed plan requires `--reset-checkpoint` or `--allow-plan-change`).
- `progress.json` — live counters per session and totals; atomically rewritten as work completes.
- `join_results.jsonl` — append-only audit trail of every attempt; never contains tokens.
- `failed_groups.csv` — unresolved rows for review or re-entry.

### Known limitations (this stage)

- Tokens must be prepared manually in `sessions/`; there is no interactive multi-account login yet.
- Private groups without a username or invite token cannot be joined and are reported as
  `INVITE_REQUIRED`.
- Per-account limits are respected through delays/backoff, but no adaptive quota discovery is done.
- Plan membership is not reconciled against real membership before execution; `ALREADY_MEMBER`
  handles the common case, and a future stage can pre-filter.

## 🗺️ گام‌های بعدی پیشنهادی

| گام | موضوع | خروجی |
|---:|---|---|
| ۲ | **رجیستری سلامت سشن** | وضعیت `healthy/limited/dead`، انقضای توکن، محدودیت واقعی هر اکانت |
| ۳ | **اتصال به دیتابیس** | خواندن تارگت‌ها/عضویت‌ها از دیتابیس به‌جای فقط نقشهٔ JSON |
| ۴ | **محدودیت نرخ تطبیقی** | کشف سهمیه، cooldown پویا و توزیع بار بین سشن‌ها |
| ۵ | **هماهنگی با فاز ۰۴** | بازتوزیع گروه‌های `INVITE_REQUIRED`/`NOT_FOUND` و به‌روزرسانی نقشه |
| ۶ | **پایش/آلارم** | متریک نرخ موفقیت، هشدار توکن مرده و گزارش عملیاتی |

<div align="center">

**فاز ۰۵ · Parallel · Verified · Resumable**

</div>
