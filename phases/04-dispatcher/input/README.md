# ورودی فاز ۰۴

این فاز دو ورودی دارد: **گروه‌ها** و **مانیفست سشن‌ها**. هر دو محلی و حساس‌اند؛ فایل‌های واقعی در Git نادیده گرفته می‌شوند.

## ۱) فایل گروه‌ها

می‌توانی مستقیم خروجی فاز ۰۲ را بدهی (پیش‌فرض) یا یک فایل مستقل:

| فرمت | ساختار |
|---|---|
| `common_groups.json` فاز ۰۲ | همهٔ گروه‌های مشترک همهٔ کاربران، بدون تکرار |
| JSON | `{"groups": [...]}` یا آرایهٔ ساده از آبجکت‌ها |
| CSV/XLSX | ستون `group_id` یا `username`؛ ستون‌های اختیاری `title`, `access_hash`, `members_count` |
| TXT | هر خط یک `group_id` یا `@username` (یا `<group_id>,<title>`) |

نمونهٔ ساختگی: [`groups.sample.csv`](groups.sample.csv)

قواعد:

- کلید یکتا ابتدا `group_id` است؛ اگر نبود، `username` (بدون حساسیت به بزرگی حروف).
- ردیف‌های تکراری به‌صورت خودکار ادغام می‌شوند (شمارش گزارش می‌شود).
- ردیف بدون شناسه رد و شمارش می‌شود.
- `access_hash` در برنامه‌ریزی نقشی ندارد ولی برای فازهای اجرا نگه داشته می‌شود.

## ۲) مانیفست سشن‌ها

```json
{
  "sessions": [
    {"name": "session-01", "max_groups": 500, "enabled": true, "weight": 1,
     "token_file": "sessions/session-01.token"}
  ]
}
```

- `name` یکتا و اجباری است؛ در نام فایل صف استفاده می‌شود.
- `max_groups` اختیاری است؛ اگر نباشد `MAX_GROUPS_PER_SESSION` اعمال می‌شود.
- `enabled=false` سشن را از توزیع خارج می‌کند (ولی در گزارش می‌ماند).
- `weight` برای توزیع وزن‌دار در گام‌های بعدی رزرو شده است.
- `token_file` فقط اشاره است؛ **این فاز هیچ توکنی نمی‌خواند**. توکن‌ها در `sessions/` و خارج از Git نگه داشته می‌شوند.

نمونهٔ ساختگی: [`sessions.sample.json`](sessions.sample.json)

## اجرا

```powershell
python -m dispatcher --validate
python -m dispatcher
python -m dispatcher --groups input/groups.sample.csv --sessions input/sessions.sample.json --limit 4
python -m dispatcher --check
```
