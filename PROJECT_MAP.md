# PROJECT_MAP — VL CLIP

موقع لتحميل/قص المقاطع من يوتيوب وإنستغرام وتيك توك وفيسبوك وX/تويتر وسناب شات وريديت وبينترست وفيميو وديلي موشن وتويتش (MP4/MP3) + معالجة الصور بالكامل في متصفح المستخدم.

> التصميم مستوحى من موقع **v0id** (طابع iPhone / iOS): زجاج ضبابي (Glassmorphism) بخلفية كحلية-بنفسجية، لون مميز `#8ea7ff`، خطوط SF Pro / Inter Tight / IBM Plex Sans Arabic، زوايا squircle، شريط سفلي عائم (Dock)، جزيرة ديناميكية (Dynamic Island) لحالة التحميل، وضع ليلي/نهاري، وتأثيرات حركية ناعمة.

> المحتوى العام يعمل عادةً بدون تسجيل دخول. بعض المحتوى الخاص/المقيّد (وكذلك صوت إنستغرام أحياناً بدون تسجيل دخول) يتطلب كوكيز الحساب — راجع قسم [SECURITY / COOKIES].

## [TECH_STACK]

| طبقة | التقنية | الإصدار/الملاحظة |
|---|---|---|
| Backend | Python + FastAPI + Uvicorn | Python 3.12+ · FastAPI (stable) |
| تنزيل الفيديو | yt-dlp | آخر إصدار من `requirements.txt` (مُختبر مع 2026.12.12) |
| معالجة الوسائط | ffmpeg | أي بناء حديث فيه `libmp3lame` و `libx264` |
| قص سريع | `download_ranges` في yt-dlp | يحمّل أجزاء النطاق فقط + دمج/قص بـ stream copy |
| POT (نشر سحابي) | bgutil-ytdlp-pot-provider-rs + Deno | `Dockerfile` + `start.sh` (منفذ 4416) |
| إزالة الخلفية (Client) | `@imgly/background-removal` 1.7.0 (WASM) | `static/vendor/bgremoval/index.mjs` · النماذج من CDN staticimgly |
| تكبير الصور (Client) | `upscaler` v2 + TensorFlow.js + `esrgan-slim` | `static/vendor/upscaler/` (tf.min.js, default-model, upscaler, models x2/x4) |
| تحويل الصيغ (Client) | Canvas API + `heic2any` | HEIC كإدخال فقط · إخراج GIF حسب دعم المتصفح (يُعطَّل الخيار تلقائياً إن لم يكن مدعوماً) |
| قص الأشكال (Client) | Canvas clip paths | دائرة/مثلث/قلب/نجمة/سداسي |
| Frontend | HTML/CSS/JS خالص (RTL SPA) | `static/index.html` + `static/css/style.css` + `static/js/app.js` + `static/vendor/` |
| تواصل | `POST /api/contact` → `data/messages.json` | بدون بريد/SMTP |
| Logging | وحدة `logging` القياسية (INFO/ERROR) | |

## [API]

| Method | Path | الوصف |
|---|---|---|
| GET | `/` | تحويل إلى `/static/index.html` |
| GET | `/favicon.ico` | تحويل إلى `/static/img/favicon.svg` |
| GET | `/api/health` | فحص صحة الخادم (`{"ok": true}`) |
| POST | `/api/info` | معلومات الفيديو + الجودات المتاحة (`url` من مواقع التواصل المدعومة) |
| POST | `/api/process` | بدء مهمة تحميل/قص (`url`, `format`: mp4/mp3, `quality`, `start`, `end`) |
| GET | `/api/status/{id}` | حالة المهمة والتقدّم |
| GET | `/api/download/{id}` | تحميل الملف الجاهز |
| POST | `/api/contact` | حفظ رسالة تواصل |

- كل روابط الإدخال تُتحقق عبر قائمة نطاقات مسموحة (يوتيوب، إنستغرام، تيك توك، فيسبوك، X/تويتر، سناب شات، ريديت، بينترست، فيميو، ديلي موشن، تويتش) لمنع SSRF.
- المعاينة المدمجة (iframe) متاحة ليوتيوب فقط؛ المواقع الأخرى تُعرض فيها المعلومات والجودات بدون معاينة.
- القص متاح عندما تكون مدة الفيديو معروفة (يوتيوب، تيك توك، فيسبوك...)؛ إنستغرام أحياناً لا يعيد المدة فيُعطَّل زر القص تلقائياً.
- المهام تُحذف تلقائياً بعد ساعة، والملفات المؤقتة تُنظّف عند إعادة التشغيل، وبحد أقصى 3 مهام متزامنة.
- أُزيلت نقاط النهاية التشخيصية القديمة (`/api/diag`, `/api/potcheck`, `/api/debug`, `/api/fetchcheck`).

## [FRONTEND FEATURES]

- **الصفحة الرئيسية**: Hero بعنوان VL CLIP + بطاقات أدوات بطابع أيقونات iOS + مزايا + قائمة المواقع المدعومة.
- **مركز أدوات الصور**: صفحة مستقلة تجمع الأدوات الأربع.
- **أداة الفيديو**: جلب الجودات، شرائح جودة/صيغة (Segmented pills)، معاينة يوتيوب، قص بنطاق زمني مع عرض المدة المحددة، شريط تقدّم، و**Dynamic Island** أعلى الشاشة يعرض التقدّم ثم يصبح زر تحميل سريع.
- **سجل الروابط الأخيرة** محفوظ محلياً (localStorage) لاختيار رابط سابق بضغطة.
- **أدوات الصور**: سحب وإفلات + لصق صورة مباشرة (Ctrl+V)، معاينة أصل/نتيجة، تحميل، ونسخ النتيجة إلى الحافظة (PNG).
- **الوضع الليلي/النهاري** مع حفظ الاختيار ومنع وميض الألوان عند التحميل.
- **التواصل**: بطاقة v0id بالصورة الشخصية والنبذة + روابط التواصل الخمسة من موقع v0id (Instagram ×2، TikTok، Discord، GitHub) + نموذج رسالة.
- **Dock سفلي** بطابع iOS للتنقل + شريط علوي زجاجي + PWA manifest + أيقونة SVG + دعم `prefers-reduced-motion` + تجاوب كامل مع الهاتف.

## [ARCHITECTURE]

```
yt-clip/
├── app.py                    → FastAPI: /api/info + /api/process + /api/status + /api/download + /api/contact + /api/health
├── static/index.html         → هيكل SPA: الرئيسية + الفيديو + مركز الصور + 4 أدوات + تواصل + Dock + Dynamic Island
├── static/css/style.css      → نظام التصميم الزجاجي/الأيوسي (متغيرات، وضع ليلي/نهاري، تجاوب)
├── static/js/app.js          → منطق الواجهة (تنقّل، ثيم، فيديو، صور، نسخ، لصق، Toast، Dynamic Island)
├── static/img/avatar.webp    → صورة v0id الشخصية (من موقع v0id)
├── static/img/favicon.svg    → أيقونة VL CLIP
├── static/site.webmanifest   → PWA manifest
├── static/vendor/            → bgremoval/ · upscaler/ (tfjs + model x2/x4) · heic2any.min.js · onnxruntime-web/
├── downloads/<task_id>/      → مؤقت (TTL ساعة)، يُحذف عند الفشل أو انتهاء المدة
├── data/messages.json        → رسائل التواصل (غير مُتتبَّع في git)
├── Dockerfile / start.sh     → نشر Docker (ffmpeg + Deno + POT provider)
├── render.yaml               → إعداد Render (Docker · Free · Frankfurt · service: vl-clip)
└── PROJECT_MAP.md / README.md
```

- **سرعة القص**: `download_ranges` يحمّل نطاق الـ(fragments) فقط ثم يدمج/يقص بـ`-c copy` (لا إعادة ترميز). عند فشله → تنظيف المجلد ثم تنزيل كامل + قص `-c copy` (ومع فشل النسخ المباشر يعيد الترميز بـ libx264/aac).
- **الجودة**: `bv*[height<=Q]+ba/b[height<=Q]/b` — دمج داخل MP4 (ffmpeg الحديث يدعم vp9/av1/opus في mp4).
- **المعلومات**: `format: bv*+ba/b` (وليس `best`، لأن كثيراً من الفيديوهات لم تعد تقدّم ملفاً واحداً فيه صوت وصورة).
- **MP3**: يجرّب `bestaudio/best` أولاً؛ إن فشل (مثل CDN تيك توك) يعيد المحاولة بـ `bv*+ba/b` ثم يستخرج الصوت بـ ffmpeg.
- **ffmpeg**: يُبحث عنه عند الحاجة (PATH ثم WinGet)؛ الموقع يعمل بدونه للأدوات الأخرى مع رسالة واضحة عند محاولة تحميل فيديو.

## [SECURITY / COOKIES]

- **لا تُخزَّن كوكيز YouTube في المستودع العام.** الكوكيز القديمة التي كانت مرفوعة في `cookies.txt` يجب اعتبارها مسرّبة: سجّل الخروج من الحساب/غيّر كلمة المرور لإبطالها.
- تمرير الكوكيز (اختياري) عبر:
  - متغير البيئة `YT_COOKIES` (محتوى ملف Netscape أو base64 له)، أو
  - متغير البيئة `YT_COOKIES_FILE` (مسار ملف)، أو
  - ملف Render السري `/etc/secrets/cookies.txt`، أو
  - ملف محلي `cookies.txt` (مستثنى من git و Docker).
- شغّل الموقع بدون كوكيز أولاً؛ POT provider في Docker يتكفّل بتجاوز فحوصات مراكز البيانات في الغالب.

## [RUN LOCALLY]

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
# تأكد أن ffmpeg (مع libmp3lame/libx264) موجود في PATH
.venv\Scripts\uvicorn app:app --host 127.0.0.1 --port 8000
# افتح http://127.0.0.1:8000
```

## [ORPHANS & PENDING]

- [ ] HEIC كإخراج غير مدعوم (لا يوجد encoder client-side) — مدخل فقط.
- [ ] إخراج GIF متحرك غير مدعوم؛ الخيار يُعطَّل تلقائياً في المتصفحات التي لا تدعم ترميز GIF.
- [ ] صوت إنستغرام قد لا يتوفر بدون كوكيز حساب (yt-dlp يعيد صيغ فيديو صامتة للزوار المجهولين).
- [ ] رسائل التواصل تُحفظ في `data/messages.json` على قرص مؤقت (Render Free) وتضيع عند إعادة النشر — استخدم بريداً/قاعدة بيانات إن أردت دوامها.
- [ ] المهام في الذاكرة (تتلاشى عند إعادة تشغيل الخادم، والملفات تُحذف معها).
- [ ] خطوط Google (Inter / IBM Plex Sans Arabic) تُحمّل من CDN مع بدائل نظامية عند انقطاع الإنترنت.
