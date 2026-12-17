# ورودی فاز ۰۵

این فاز **کد فاز ۰۴ را import نمی‌کند**؛ خروجی آن را به‌عنوان قرارداد JSON می‌خواند.

## ۱) نقشهٔ توزیع (اجباری)

```text
../04-dispatcher/output/dispatch_plan.json
```

یا هر مسیری با `PLAN_FILE` / `--plan`.

انتظار می‌رود:

- `schema_version: 1` و `plan_id` معتبر؛
- `sessions[]` با `name`, `enabled`, `token_file` و `groups[]`؛
- هر گروه حداقل `group_id` یا `username` داشته باشد.

اگر `status` نقشه `insufficient_capacity` باشد، گروه‌های `unassigned` نادیده گرفته می‌شوند و هشدار ثبت می‌شود.

## ۲) مانیفست سشن‌ها

```json
{
  "sessions": [
    {"name": "session-01", "token_file": "sessions/session-01.token", "enabled": true}
  ]
}
```

- نام‌ها باید با نام‌های نقشهٔ فاز ۰۴ یکی باشند.
- `token_file` نسبی، نسبت به پوشهٔ همین فاز resolve می‌شود.
- اگر `token_file` نباشد، `TOKENS_DIR/<name>.token` استفاده می‌شود.
- سشن بدون توکن/غیرفعال، با دلیل (`missing_token`, `disabled`, `not_in_plan`, …) گزارش و از اجرا کنار گذاشته می‌شود.

نمونه: [`sessions.sample.json`](sessions.sample.json)

## ۳) توکن‌ها

```text
sessions/
├── session-01.token
├── session-02.token
└── session-03.token
```

- فقط متن توکن (بدون `Bearer` و بدون فاصله) در هر فایل.
- `sessions/`، `*.token`، `.env` و `output/` در Git نادیده گرفته می‌شوند.
- هیچ توکنی در لاگ، checkpoint، progress یا results نوشته نمی‌شود.

## اجرا

```powershell
python -m join_manager --validate
python -m join_manager --dry-run
python -m join_manager
python -m join_manager --watch --cycle-delay 30
python -m join_manager --status
```
