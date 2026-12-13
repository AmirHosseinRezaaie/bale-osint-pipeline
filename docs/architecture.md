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
        T[Target list / CLI]
        C[Config / .env]
    end

    subgraph Core[هسته]
        P[Parser]
        R[Resolver]
        J[Join service]
        V[Membership verifier]
        S[Session / token provider]
    end

    subgraph Output[خروجی]
        L[Redacted logs]
        J1[JSONL results]
        J2[Run summary]
    end

    T --> P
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
| Entry / CLI | parse ورودی، help، انتخاب حالت | `bale_joiner_v6.py` |
| Config | `.env`، environment، مسیر فایل توکن | `load_env_file`, `pick_token` |
| Target parsing | یوزرنیم، لینک پروفایل، لینک دعوت | `parse_target` |
| Resolver | تبدیل ورودی به مقصد تأییدشده | `SearchPeer` + `GetFullGroup` |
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
    │   ├── bale_joiner_v6.py
    │   ├── requirements.txt
    │   ├── .env.example
    │   ├── targets.sample.txt
    │   └── tests/
    │       └── test_joiner.py
    ├── 02-common-groups/
    ├── 03-collection/
    ├── 04-dispatcher/
    └── 05-join-manager/
```

فازهای ۲ تا ۵ در این مرحله فقط قرارداد و مستندات دارند. کد آن‌ها بعد از طراحی و بازبینی امنیتی اضافه می‌شود.

## قرارداد فاز ۱

```text
input:  target string + session token + runtime options
output: per-target result + JSONL record + run summary
status: JOINED | ALREADY_MEMBER | DRY_RUN | JOINED_UNVERIFIED |
        JOIN_NOT_CONFIRMED | UNCERTAIN | NOT_FOUND | ERROR
```

### قواعد حل مقصد

- یوزرنیم case-insensitive است.
- تطبیق یوزرنیم فقط با `nick` دقیق از `GetFullGroup` پذیرفته می‌شود.
- توکن دعوت case-sensitive است و هرگز حدس زده یا lowercase نمی‌شود.
- نتیجهٔ جست‌وجوی فازی به‌صورت خودکار join نمی‌شود.
- قبل از join، مقصد نمایش داده می‌شود.

### قواعد تأیید

- پاسخ خالی `bale-sdk` به‌تنهایی موفقیت نیست.
- بعد از join، عضویت با یک RPC مستقل بررسی می‌شود.
- اگر تأیید ممکن نباشد، وضعیت `JOINED_UNVERIFIED` یا `UNCERTAIN` است.
- اگر پاسخ join بیاید اما `isMember=false` باشد، `JOIN_NOT_CONFIRMED` است.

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
