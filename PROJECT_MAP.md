# PROJECT_MAP — YT Clip

موقع لتحميل/قص المقاطع من يوتيوب وإنستغرام وتيك توك وفيسبوك وX/تويتر وسناب شات وريديت وبينترست وفيميو وديلي موشن وتويتش (MP4/MP3) + معالجة الصور بالكامل في متصفح المستخدم.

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
| تحويل الصيغ (Client) | Canvas API + `heic2any` | HEIC كإدخال فقط (لا ترميز HEIC بالمتصفح) · إخراج GIF حسب دعم المتصفح |
| قص الأشكال (Client) | Canvas clip paths | دائرة/مثلث/قلب/نجمة/سداسي |
| Frontend | HTML/CSS/JS خالص (RTL SPA) | `static/index.html` + `static/vendor/` |
| تواصل | `POST /api/contact` → `data/messages.json` | بدون بريد/SMTP |
| Logging | وحدة `logging` القياسية (INFO/ERROR) | |

## [API]

| Method | Path | الوصف |
|---|---|---|
| GET | `/` | تحويل إلى `/static/index.html` |
| GET | `/api/health` | فحص صحة الخادم (`{"ok": true}`) |
| POST | `/api/info` | معلومات الفيديو + الجودات المتاحة (`url` يجب أن يكون رابطاً من مواقع التواصل المدعومة) |
| POST | `/api/process` | بدء مهمة تحميل/قص (`url`, `format`: mp4/mp3, `quality`, `start`, `end`) |
| GET | `/api/status/{id}` | حالة المهمة والتقدّم |
| GET | `/api/download/{id}` | تحميل الملف الجاهز |
| POST | `/api/contact` | حفظ رسالة تواصل |

- كل روابط الإدخال تُتحقق عبر قائمة نطاقات مسموحة (يوتيوب، إنستغرام، تيك توك، فيسبوك، X/تويتر، سناب شات، ريديت، بينترست، فيميو، ديلي موشن، تويتش) لمنع SSRF.
- المعاينة المدمجة (iframe) متاحة ليوتيوب فقط؛ المواقع الأخرى تُعرض فيها المعلومات والجودات بدون معاينة.
- القص متاح عندما تكون مدة الفيديو معروفة (يوتيوب، تيك توك، فيسبوك...)؛ إنستغرام أحياناً لا يعيد المدة فيُعطَّل زر القص تلقائياً.
- المهام تُحذف تلقائياً بعد ساعة، والملفات المؤقتة تُنظّف عند إعادة التشغيل، وبحد أقصى 3 مهام متزامنة.
- أُزيلت نقاط النهاية التشخيصية القديمة (`/api/diag`, `/api/potcheck`, `/api/debug`, `/api/fetchcheck`).

## [ARCHITECTURE]

```
yt-clip/
├── app.py                → FastAPI: /api/info + /api/process + /api/status + /api/download + /api/contact + /api/health
├── static/index.html     → SPA: رئيسية + قص الفيديو + 4 أدوات صور + تواصل
├── static/vendor/        → bgremoval/ · upscaler/ (tfjs + model x2/x4) · heic2any.min.js · onnxruntime-web/
├── static/img/profile.svg→ صورة رمز الموقع (قابلة للاستبدال بصورة شخصية)
├── downloads/<task_id>/  → مؤقت (TTL ساعة)، يُحذف عند الفشل أو انتهاء المدة
├── data/messages.json    → رسائل التواصل (غير مُتتبَّع في git)
├── Dockerfile / start.sh → نشر Docker (ffmpeg + Deno + POT provider)
├── render.yaml           → إعداد Render (Docker · Free · Frankfurt)
└── PROJECT_MAP.md / README.md
```

- **سرعة القص**: `download_ranges` يحمّل نطاق الـ(fragments) فقط ثم يدمج/يقص بـ`-c copy` (لا إعادة ترميز). عند فشله → تنظيف المجلد ثم تنزيل كامل + قص `-c copy` (ومع فشل النسخ المباشر يعيد الترميز بـ libx264/aac).
- **الجودة**: `bv*[height<=Q]+ba/b[height<=Q]/b` — دمج داخل MP4 (ffmpeg الحديث يدعم vp9/av1/opus في mp4).
- **المعلومات**: `format: bv*+ba/b` (وليس `best`، لأن كثيراً من فيديوهات يوتيوب لم تعد تقدّم ملفاً واحداً فيه صوت وصورة).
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

- [ ] استبدال صورة التواصل `static/img/profile.svg` بصورة شخصية فعلية (اختياري).
- [ ] إضافة اسم مستخدم إنستغرام الحقيقي في `SITE_CONFIG.instagram` داخل `static/index.html` (الزر مخفي حالياً حتى يُضبط).
- [ ] HEIC كإخراج غير مدعوم (لا يوجد encoder client-side) — مدخل فقط.
- [ ] إخراج GIF متحرك غير مدعوم؛ الخيار يُعطَّل تلقائياً في المتصفحات التي لا تدعم ترميز GIF.
- [ ] رسائل التواصل تُحفظ في `data/messages.json` على قرص مؤقت (Render Free) وتضيع عند إعادة النشر — استخدم بريداً/قاعدة بيانات إن أردت دوامها.
- [ ] المهام في الذاكرة (تتلاشى عند إعادة تشغيل الخادم، والملفات تُحذف معها).
