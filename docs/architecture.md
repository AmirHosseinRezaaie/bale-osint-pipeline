# معماری پروژه

`Bale OSINT Pipeline` یک پروژهٔ مرحله‌ای است: هر فاز یک مسئولیت محدود دارد، خروجی مستند تولید می‌کند و بدون نیاز به بازنویسی فازهای قبلی قابل جایگزینی است.

## اصول طراحی

1. **مرز صریح:** هر ماژول فقط یک کار انجام می‌دهد.
2. **قرارداد قبل از کد:** ورودی، خروجی و خطاهای هر فاز قبل از پیاده‌سازی مستند می‌شود.
3. **تأیید مستقل:** موفقیت یک عملیات حساس با شاهد مستقل بررسی می‌شود، نه با فرض.
4. **حداقل دسترسی:** هر سشن فقط برای کار همان فاز استفاده می‌شود.
5. **جداسازی راز و داده:** توکن، session، دیتاست و خروجی از مخزن عمومی جدا هستند.
6. **قابل تست:** منطق حساس بدون شبکه و اکانت واقعی قابل آزمون است.
7. **شفافیت خطا:** خطای مبهم به‌عنوان `UNCERTAIN` گزارش می‌شود، نه موفقیت.

## نمای کلی

```mermaid
flowchart TB
    subgraph Input[ورودی]
        T[CLI or TXT / CSV / XLSX / JSON]
        C[Config / .env]
    end

    subgraph Core[هسته]
        P[Parser]
        R[Resolver]
        Q[Input validation and checkpoint]
        J[Per-target reviewed join service]
        V[Membership verifier]
        S[Session / token provider]
    end

    subgraph Output[خروجی]
        L[Redacted logs]
        J1[JSONL results]
        J2[Run summary and progress JSON]
    end

    T --> Q
    Q --> P
    C --> S
    P --> R
    R --> J
    S --> J
    J --> V
    V --> L
    V --> J1
    V --> J2
```

## لایه‌ها

| لایه | مسئولیت | نمونه |
|:---|:---|:---|
| Entry / CLI | parse ورودی و اجرای جوینر | `bale_joiner.py` |
| Config | `.env`، environment، مسیر فایل توکن | `load_env_file`, `pick_token` |
| File input | خواندن TXT/CSV/XLSX/JSON و گزارش خطای هر ردیف | `load_input_targets` |
| Checkpoint | fingerprint فایل، ذخیرهٔ اتمیک و resume | `load_checkpoint`, `save_checkpoint` |
| Target parsing | یوزرنیم، لینک پروفایل، لینک دعوت | `parse_target` |
| Resolver | تبدیل ورودی به مقصد تأییدشده | `Users.SearchContacts` + `GetFullGroup` |
| Transport | فراخوانی RPC با timeout و retry | `BaleClient.call` |
| Join | عضویت عمومی یا دعوتی | `JoinPublicGroup` / `JoinGroup` |
| Verification | بررسی مستقل عضویت | `GetFullGroup` / `GetGroupPreview` |
| Reporting | JSONL، خلاصه، لاگ redacted | `append_jsonl`, `write_json` |

## ساختار مخزن

```text
bale-osint-pipeline/
├── README.md
├── .gitignore
├── docs/
│   ├── architecture.md
│   ├── roadmap.md
│   └── security.md
└── phases/
    ├── README.md
    ├── 01-join/
    │   ├── README.md
    │   ├── bale_joiner.py
    │   ├── requirements.txt
    │   ├── .env.example
    │   ├── input/
    │   │   ├── README.md
    │   │   ├── targets.sample.txt
    │   │   ├── targets.sample.csv
    │   │   ├── targets.sample.xlsx
    │   │   └── targets.sample.json
    │   └── tests/
    │       └── test_joiner.py
    ├── 02-common-groups/
    ├── 03-collection/
    ├── 04-dispatcher/
    └── 05-join-manager/
```

وضعیت انتشار: فازهای ۱ تا ۵ پیاده‌سازی، تست و پس از بازبینی امنیتی منتشر شده‌اند و فاز ۶ (**Persian Stalker**) به‌عنوان محصول نهایی نسخهٔ اول در بله ارائه شده است. گام‌های پیشرفتهٔ فازهای ۳ تا ۵ در نقشهٔ راه آمده‌اند.

## قرارداد فاز ۱

```text
input:  CLI target or TXT/CSV/XLSX/JSON + session token + runtime options
output: per-target result + JSONL record + run summary + atomic progress checkpoint
status: JOINED | ALREADY_MEMBER | DRY_RUN | JOINED_UNVERIFIED | JOIN_NOT_CONFIRMED |
        UNCERTAIN | NOT_FOUND | INVALID_INPUT | DUPLICATE | RATE_LIMITED | AUTH_ERROR | ERROR
```

### قواعد حل مقصد

- یوزرنیم case-insensitive است.
- تطبیق یوزرنیم فقط با `nick` دقیق از `GetFullGroup` پذیرفته می‌شود.
- توکن دعوت case-sensitive است و هرگز حدس زده یا lowercase نمی‌شود.
- نتیجهٔ جست‌وجوی فازی به‌صورت خودکار join نمی‌شود.
- قبل از join، مقصد نمایش داده می‌شود.
- در ورودی فایل، پس از resolve مقصد درخواست عضویت به‌صورت خودکار ارسال می‌شود.
- فایل ورودی با SHA-256 و هویت fingerprintشدهٔ حساب به checkpoint متصل است؛ تغییر هرکدام نیازمند شروع state تازه است.
- در صورت دریافت rate limit، مقصد جاری pending می‌ماند؛ زمان اعلام‌شدهٔ سرور به‌علاوهٔ ۱۰ ثانیه حاشیه رعایت می‌شود و مکث‌های بدون زمان سرور به‌صورت افزایشی بیشتر می‌شوند.
- خطاهای موقت شبکه/RPC با backoff و اتصال مجدد بازیابی می‌شوند؛ خطاهای قطعی مقصد ثبت می‌شوند و صف ادامه پیدا می‌کند.
- خطای احراز هویت صف را تا ورود مجدد متوقف می‌کند.
- مقصدهای ناموفق در گزارش دلیل‌ها و فایل retry با فرمت ورودی اصلی ذخیره می‌شوند.

### قواعد تأیید

- پاسخ خالی `bale-sdk` به‌تنهایی موفقیت نیست.
- بعد از join، عضویت با یک RPC مستقل بررسی می‌شود.
- اگر تأیید ممکن نباشد، وضعیت `JOINED_UNVERIFIED` یا `UNCERTAIN` است.
- اگر پاسخ join بیاید اما `isMember=false` باشد، `JOIN_NOT_CONFIRMED` است.

## قرارداد فاز ۴ — Dispatcher (گام ۱: برنامه‌ریز)

```text
input:  groups file (Phase 02 JSON | JSON | CSV | XLSX | TXT)
        sessions manifest (name, optional max_groups, enabled, weight, token_file pointer)
        constraints (global limit, reserved slots, strategy, allow_overflow)
output: dispatch_plan.json + queues/<session>.jsonl + assignments.csv
status: ok | insufficient_capacity
strategy: balanced | round_robin
capacity: min(session.max_groups or limit, limit) - reserved_slots
```

- هر گروه دقیقاً یک سشن می‌گیرد؛ `plan_id` هش توزیع نهایی است و با ورودی یکسان تکرارپذیر می‌ماند.
- برنامه‌ریز هیچ توکنی نمی‌خواند و هیچ RPCای نمی‌فرستد؛ فقط صف قابل‌مصرف برای فازهای اجرا می‌سازد.
- کمبود ظرفیت بدون `--allow-overflow` به `unassigned` و exit code غیرصفر منتهی می‌شود.
- تشخیص کهنه‌شدن نقشه با اثر انگشت SHA-256 گروه‌ها/سشن‌ها و محدودیت‌ها (`--check`) انجام می‌شود.

## قرارداد فاز ۵ — Join Manager (گام ۱: اجرای موازی)

```text
input:  dispatch_plan.json (Phase 04 contract) + sessions manifest + sessions/<name>.token
output: join_checkpoint.json + progress.json + join_results.jsonl + failed_groups.csv
workers: one per session (parallel), sequential inside each session
status: JOINED | ALREADY_MEMBER | DRY_RUN | JOIN_NOT_CONFIRMED | INVITE_REQUIRED |
        NOT_FOUND | RATE_LIMITED | TRANSIENT | AUTH_ERROR | UNCERTAIN
```

- فاز ۵ کد فاز ۰۴ را import نمی‌کند؛ قرارداد JSON نقشه، مرز یکپارچگی است.
- هر گروه فقط یک نتیجهٔ نهایی دارد و checkpoint بعد از هر گروه اتمیک ذخیره می‌شود.
- join با تأیید مستقل عضویت (`GetFullGroup`) پذیرفته می‌شود؛ پاسخ خالی/مبهم موفقیت نیست.
- خطای احراز هویت فقط همان سشن را متوقف می‌کند؛ سایر سشن‌ها ادامه می‌دهند و کار ناتمام برای اجرای بعدی می‌ماند.
- توکن‌ها فقط در حافظه و فایل‌های محلی `sessions/` هستند و در هیچ خروجی/لاگی نوشته نمی‌شوند.

## قرارداد فاز ۶ — Persian Stalker (نسخهٔ اول)

```text
input:  Bale bot updates (long polling) + BOT_TOKEN + ADMIN_IDS/SUPPORT_ID/CHANNEL_URL
        + assets/stickers + local SQLite (messages/media/users/features/broadcasts)
        + user-session tokens (env/manifest/folders) for global search and live stalk
output: user start (Wellcome sticker + text + feature menu), user feature menus
        + admin panel (messages/media/broadcast/features/users)
        + global search results (deduped, typed, linked, 10 per page)
        + live stalk report (mutual groups + target messages via Bale RPC)
        + last-search archive and recent-activity reports (small local JSON, no backend)
        + sendSticker with stored file_id (no user-facing GIF in this version)
future: reactions, friends and channel membership
```

- توکن بات فقط از `.env`/environment خوانده می‌شود و در `repr`، لاگ و خطا چاپ نمی‌شود.
- هر پیام با کلید ثابت در `bot_messages` و نسخهٔ قبلی در `bot_message_versions` ذخیره می‌شود.
- رسانه‌ها در `bot_media` نگهداری می‌شوند؛ ارسال استیکر با `file_id` انجام می‌شود و آپلود خام استیکر پذیرفته نشد.
- مدیران با `ADMIN_IDS` (عددی) شناخته می‌شوند و مستقل از `SUPPORT_ID` هستند.
- منوی دائمی (reply keyboard) در باکس تایپ قرار می‌گیرد؛ پیام‌های منو باقی می‌مانند و فقط صفحه‌های متوالی (نتیجهٔ جست‌وجو/صفحه‌بندی استاک) با `deleteMessage` جایگزین می‌شوند.
- مدیریت رسانه هم استیکر و هم گیف را با `file_id` پوشش می‌دهد؛ ارسال گیف به کاربر در این نسخه غیرفعال است.
- جست‌وجوی سراسری از `SearchMessages`/`SearchMessageMore` روی همهٔ توکن‌های کاربری استفاده می‌کند؛ نتایج در حافظه می‌مانند، با `(peer, rid)` یکتا می‌شوند و ابتدا بر اساس لینک‌دار بودن (عمومی بودن) و سپس ارتباط/تازگی مرتب می‌شوند. داده‌ای در دیتابیس ذخیره نمی‌شود.
- گزارش استاک زنده و مستقل از فازهای دیگر است: `LiveStalkService` با سشن‌های کاربری خود بات پروفایل و گروه‌های مشترک را می‌گیرد و پیام‌های هدف را با `SearchMessages`/`LoadHistory` جمع می‌کند. چک رضایت و فهرست درخواست‌کننده برای استاک حذف شده و نمایش فقط در گفت‌وگوی خصوصی است.
- آرشیو برای هر کاربر فقط آخرین جست‌وجو را در `state/last_searches.json` نگه می‌دارد و گزارش‌ها سه عملکرد آخر را از `state/activity.json` نشان می‌دهند؛ هر دو JSON محلی و git-ignored هستند.
- گزارش‌ها به درخواست‌کنندهٔ سازنده متصل‌اند؛ خروجی‌های دانلود در `state/stalk_exports/` ساخته می‌شوند و فایل‌های `state/` در Git قرار نمی‌گیرند.
- واکنش‌ها، دوستان و تشخیص کانال هنوز در مسیر آینده‌اند؛ لینک مستقیم فقط برای پیام‌های کانال/گروه عمومی ساخته می‌شود و پیام‌های گروه خصوصی بدون لینک و در انتهای صفحه‌های نتیجه قرار می‌گیرند.
- دارایی‌ها عمومی‌اند؛ `state/`، `data/`، `_notes/`، `_backup/`، `logs/` و `.env` خارج از گیت می‌مانند.
- گیف‌ها در این نسخه ارسال نمی‌شوند؛ مدیریت آن‌ها برای نسخهٔ بعدی رزرو شده است.

## مرزهای آینده

برای فازهای بعدی، کد مشترک می‌تواند به یک پکیج داخلی منتقل شود:

```text
src/bale_osint/
├── config.py
├── transport/
├── models/
├── phases/
│   ├── join/
│   ├── common_groups/
│   ├── collection/
│   ├── dispatcher/
│   └── join_manager/
└── reporting/
```

این انتقال فقط زمانی انجام می‌شود که حداقل دو فاز به یک قابلیت مشترک نیاز واقعی داشته باشند. هدف، جلوگیری از abstraction زودهنگام است.

## غیرهدف‌ها

- scraper عمومی و بدون محدودیت
- عضویت انبوه
- دور زدن محدودیت نرخ یا ban
- ذخیره یا انتشار دادهٔ خصوصی
- تبدیل پروژه به سرویس رصد افراد
