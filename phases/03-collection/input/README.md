# ورودی فاز ۰۳

ورودی این فاز دو بخش دارد:

1. خروجی فاز ۰۲: فایل `common_groups.json` که در پوشهٔ `output/` همان فاز ساخته می‌شود (منبع گروه‌های مشترک).
2. (اختیاری) فایل usernameها با فرمت TXT/CSV/XLSX برای اجرای دسته‌ای.

```text
phases/02-common-groups/output/common_groups.json
```

## چرا اینجا کپی نمی‌شود؟

این فایل شامل username، شناسه و متادیتای گروه‌های واقعی است و دادهٔ عملیاتی حساس محسوب می‌شود. به همین دلیل:

- مسیر پیش‌فرض `.env` مستقیم به خروجی فاز ۰۲ اشاره می‌کند (`../02-common-groups/output/common_groups.json`).
- هر فایل واقعی داخل `input/` در Git نادیده گرفته می‌شود.
- فقط `common_groups.sample.json` منتشر می‌شود که دادهٔ ساختگی دارد.

## فایل usernameها (اختیاری)

| فرمت | ساختار |
|---|---|
| `users.txt` | هر خط یک username؛ خطوط `#` و خالی نادیده گرفته می‌شوند |
| `users.csv` | ستون `username` (یا `USERS_COLUMN`)، جداکنندهٔ comma/semicolon/tab خودکار |
| `users.xlsx` | ستون `username` در شیت فعال یا `USERS_SHEET` |

```text
# sample only — replace with your own targets
@sample_user_01
sample_user_02
sample_user_03
```

- تعداد ردیف‌ها **محدود نیست**؛ هر کاربر در صف قرار می‌گیرد.
- ردیف نامعتبر/تکراری حذف و شمارش می‌شود.
- کاربری که در فایل باشد ولی در خروجی فاز ۰۲ نباشد، در checkpoint با وضعیت `skipped` و کد `not_in_phase2` ثبت می‌شود.

```powershell
python -m collection --users-file input/users.txt
python -m collection --all          # همهٔ کاربران خروجی فاز ۰۲
```

فایل نمونه: [`users.sample.txt`](users.sample.txt)

## استفاده از فایل دیگر

```powershell
python -m collection "@sample_user_01" --input "D:\path\to\common_groups.json"
```

## ساختار مورد انتظار

```json
{
  "results": [
    {
      "row_number": 2,
      "username": "sample_user_01",
      "result": {
        "identifier_type": "username",
        "match_method": "exact_nick",
        "groups": [
          { "group_id": 123456, "title": "Sample discussion group", "is_member": true, "access_hash": null }
        ]
      }
    }
  ]
}
```

- `username` باید همان شناسه‌ای باشد که به عنوان آرگومان هدف می‌دهی (با یا بدون `@`).
- `group_id` لازم است؛ `title` و `access_hash` اختیاری‌اند. اگر `access_hash` خالی باشد، فاز ۰۳ آن را مستقل از بله می‌گیرد.
- گروهی که `is_member` آن `false` باشد پردازش نمی‌شود و با کد `not_member` ثبت می‌شود.

فایل نمونه: [`common_groups.sample.json`](common_groups.sample.json)
