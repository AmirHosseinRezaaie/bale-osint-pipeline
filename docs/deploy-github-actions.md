# اجرای Persian Stalker روی GitHub Actions (بدون سرور)

این پروژه می‌تواند بدون VPS و فقط با GitHub Actions اجرا شود. Workflow آمادهٔ آن در مسیر زیر است:

[`.github/workflows/stalker-bot.yml`](../.github/workflows/stalker-bot.yml)

## این Workflow چه می‌کند؟

- هر ۶ ساعت یک‌بار با cron اجرا می‌شود و در هر نوبت حدود **۵ ساعت و ۴۵ دقیقه** بات را با long polling اجرا می‌کند.
- اجرای دستی هم از تب **Actions → Stalker Bot (Bale long polling) → Run workflow** فعال است.
- وضعیت بات (`data/` شامل SQLite و `state/` شامل جست‌وجوی آخر، گزارش‌ها و `file_id` استیکرها) با `actions/cache` بین اجراها نگه داشته می‌شود.
- `concurrency` مانع می‌شود دو نسخهٔ بات هم‌زمان اجرا شوند.
- توکن‌ها فقط از GitHub Secrets خوانده می‌شوند و در مخزن نوشته نمی‌شوند.

> GitHub-hosted runner حداکثر ۶ ساعت است؛ به همین دلیل Workflow هر ۵ ساعت و ۴۵ دقیقه عمداً متوقف می‌شود تا وضعیت ذخیره شود و نوبت بعدی شروع شود. این روش برای «بدون سرور» مناسب است، اما SLA واقعی ۲۴/۷ مثل VPS ندارد و GitHub ممکن است زمان اجرای cron را کمی جابه‌جا کند.

## ۱) فعال‌کردن Actions

در مخزن GitHub وارد **Settings → Actions → General** شوید و Actions را فعال کنید. اگر مخزن خصوصی است، اجرای این Workflow از سهمیهٔ GitHub Actions استفاده می‌کند.

## ۲) تعریف Secrets

در **Settings → Secrets and variables → Actions → New repository secret** این مقادیر را اضافه کنید:

| Secret | اجباری | توضیح |
|---|---|---|
| `BOT_TOKEN` | بله | توکن ربات از BotFather بله |
| `ADMIN_IDS` | توصیه‌شده | شناسهٔ عددی مدیر(ان)، جداشده با کاما |
| `SEARCH_TOKEN` | برای جست‌وجو/استاک | توکن یک سشن کاربری بله |
| `SEARCH_TOKENS` | برای چند سشن | چند توکن سشن کاربری، هر خط یک توکن |
| `SUPPORT_ID` | خیر | آیدی پشتیبانی برای نمایش در پیام‌ها |
| `CHANNEL_URL` | خیر | لینک کانال خبری |
| `STICKER_IDS_JSON` | خیر | محتوای کامل فایل `state/sticker_ids.json` برای seed اولیهٔ `file_id` استیکرها |

برای جست‌وجو و استاک زنده حداقل یکی از `SEARCH_TOKEN` یا `SEARCH_TOKENS` لازم است. اگر هیچ‌کدام نباشد، بات اجرا می‌شود اما جست‌وجو و استاک غیرفعال می‌مانند.

نمونهٔ ساخت Secret با GitHub CLI در PowerShell:

```powershell
gh secret set BOT_TOKEN
gh secret set ADMIN_IDS --body "123456789,987654321"
gh secret set SEARCH_TOKEN

# چند سشن: فایل tokens.txt شامل یک توکن در هر خط
Get-Content -Raw .\phases\06-stalker-bot\sessions\tokens.txt | gh secret set SEARCH_TOKENS

# اختیاری: seed اولیهٔ استیکرها
Get-Content -Raw .\phases\06-stalker-bot\state\sticker_ids.json | gh secret set STICKER_IDS_JSON
```

هر Secret را فقط از روی فایل‌های محلی خودت تنظیم کن و مقدارش را در چت، لاگ یا مستندات ننویس.

## ۳) اجرای اولیه

1. تغییرات Workflow را روی شاخهٔ `main` بفرستی (همین حالا آماده است).
2. در تب **Actions**، Workflow با نام **Stalker Bot (Bale long polling)** را باز کن.
3. دکمهٔ **Run workflow** را بزن.
4. در لاگ ببین:
   - `Bot is reachable` یا شروع بات
   - هشدار یا خطای مربوط به Secretها
5. در بله به `@persianstalker_bot` دستور `--check`/`/start` بده و عملکردها را تست کن.

پس از آن، cron هر ۶ ساعت نوبت جدید را شروع می‌کند.

## ۴) نگهداری وضعیت

- وضعیت بین اجراها با کش GitHub با پیشوند `stalker-state-` نگه داشته می‌شود.
- اگر کش حذف یا منقضی شود، بات با دیتابیس/وضعیت خالی شروع می‌کند؛ در این حالت باید Secret `STICKER_IDS_JSON` را تنظیم کرده باشید و کاربران/جست‌وجوها را از نو داشته باشید.
- این Workflow چیزی را در Git commit نمی‌کند.
- کش و آرتیفکت‌های GitHub جای دیتابیس پایدار یا پشتیبان‌گیری امن نیستند؛ برای دادهٔ واقعی، مخزن را **خصوصی** نگه دار.

## ۵) محدودیت‌های مهم GitHub-only

- **قطع‌شدن دوره‌ای:** Workflow عمداً بعد از ۵h45m خارج می‌شود؛ بین نوبت‌ها وقفهٔ کوتاه وجود دارد.
- **زمان‌بندی cron:** GitHub وعدهٔ اجرای دقیق در همان دقیقه را نمی‌دهد؛ ممکن است نوبت با تأخیر شروع شود.
- **سهمیهٔ Actions:** اجرای ۲۴ساعته در مخزن خصوصی حدود ۴۱٬۰۰۰ دقیقه در ماه مصرف می‌کند و به‌سرعت از سهمیهٔ رایگان بیشتر می‌شود. در مخزن عمومی، runner استاندارد رایگان است. برای مخزن خصوصی باید سهمیه/پلن مناسب داشته باشی.
- **۶ ساعت سقف job:** GitHub-hosted runner بیش از ۶ ساعت اجرا نمی‌شود؛ به همین دلیل Workflow تکه‌تکه است.
- **کش موقت:** کش‌ها در نهایت منقضی/حذف می‌شوند و جای backup دائمی نیستند.
- **غیرفعال‌شدن زمان‌بندی:** اگر مخزن مدت طولانی (حدود ۶۰ روز) فعالیت نداشته باشد، GitHub ممکن است workflow زمان‌بندی‌شده را غیرفعال کند؛ با یک commit یا Run دستی می‌توان آن را دوباره فعال کرد.

## ۶) عیب‌یابی سریع

| مشکل | علت معمول | راه‌حل |
|---|---|---|
| `BOT_TOKEN is missing` | Secret تعریف نشده | `BOT_TOKEN` را در Repository secrets بگذار |
| پیام «موتور جست‌وجو...» یا خالی‌بودن جست‌وجو | `SEARCH_TOKEN`/`SEARCH_TOKENS` تنظیم نشده | یکی از Secretها را تعریف و Workflow را دوباره اجرا کن |
| پنل مدیر باز نمی‌شود | `ADMIN_IDS` خالی است | شناسهٔ عددی حسابت را در `ADMIN_IDS` بگذار |
| اجرای قبلی هنوز تمام نشده | `concurrency` فعال است | صبر کن تا نوبت بعدی شروع شود |
| استیکرها ارسال نمی‌شوند | `file_id`ها در حالت جدید موجود نیست | `STICKER_IDS_JSON` را از فایل محلی `state/sticker_ids.json` تنظیم کن یا از پنل مدیر استیکرها را دوباره ثبت کن |
