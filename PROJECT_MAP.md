# PROJECT_MAP — YT Clip

موقع لتحميل/قص مقاطع يوتيوب (MP4/MP3) + معالجة الصور بالكامل في متصفح المستخدم.

## [TECH_STACK]

| طبقة | التقنية | الإصدار/الملاحظة |
|---|---|---|
| Backend | Python + FastAPI + Uvicorn | Python 3.14.5 · FastAPI (stable) |
| تنزيل الفيديو | yt-dlp | 2026.07.04 |
| معالجة الوسائط | ffmpeg | 9.0-full_build (Gyan via winget) |
| قص سريع | `download-sections` في yt-dlp | يحمّل أجزاء النطاق فقط + دمج/قص بـ stream copy |
| إزالة الخلفية (Client) | `@imgly/background-removal` 1.7.0 (WASM) | `static/vendor/bgremoval/index.mjs` · النماذج من CDN staticimgly |
| تكبير الصور (Client) | `upscaler` v2 + TensorFlow.js + `esrgan-slim` | `static/vendor/upscaler/` (tf.min.js, default-model, upscaler, models x2/x4) |
| تحويل الصيغ (Client) | Canvas API + `heic2any` | HEIC كإدخال فقط (لا ترميز HEIC بالمتصفح) |
| قص الأشكال (Client) | Canvas clip paths | دائرة/مثلث/قلب/نجمة/سداسي |
| Frontend | HTML/CSS/JS خالص (RTL SPA) | `static/index.html` + `static/vendor/` |
| تواصل | `POST /api/contact` → `data/messages.json` | بدون بريد/SMTP |
| Logging | وحدة `logging` القياسية (INFO/ERROR) | |

## [SYSTEM_FLOW]

رحلة المستخدم (GUI) — أهداف قابلة للتحقق:

**فيديو يوتيوب:**
1. **جلب فوري**: لصق الرابط (Enter/Paste) → `POST /api/info` → جودات متاحة (حتى 4K) + MP3 خلال ~3 ثوانٍ. ✔
2. **تحميل كامل مباشر**: زر "تحميل مباشر" → `POST /api/process` بدون قص. ✔
3. **قص جزء**: زر "قص جزء" يفتح الـTimeline (اختياري) → تحميل الأجزاء فقط عبر `download-ranges`. ✔
4. **التحميل**: `GET /api/download/{id}`. ✔

**صور (كلها Client-side):** رفع/سحب → معالجة في المتصفح → تحميل PNG/الصيغة المطلوبة.

## [ARCHITECTURE]

```
N:\sitweb\
├── app.py                → FastAPI: /api/info (جودات) + /api/process + /api/status + /api/download + /api/contact
├── static/index.html     → SPA: رئيسية + قص الفيديو + 4 أدوات صور + تواصل
├── static/vendor/        → bgremoval/ · upscaler/ (tfjs + model x2/x4) · heic2any.min.js
├── static/img/profile.svg→ صورة التواصل (قابلة للاستبدال)
├── downloads/<task_id>/  → مؤقت، يُحذف عند الفشل
├── data/messages.json    → رسائل التواصل
└── PROJECT_MAP.md
```

- **سرعة القص**: `download_ranges` يحمّل نطاق الـ(fragments) فقط ثم يدمج/يقص بـ`-c copy` (لا إعادة ترميز). عند فشله (بعض الصيغ غير مجزّأة) → تنزيل كامل + قص `-c copy`. ⚠️ الدقة في حدود الـkeyframe/fragment (~1-2 ثانية) مقابل السرعة القصوى.
- **الجودة**: `bv*[height<=Q]+ba/b` — دمج داخل MP4 (ffmpeg 9 يدعم vp9/av1/opus في mp4).
- **ffmpeg في PATH** عند الإقلاع (إصدار yt-dlp لا يحترم `ffmpeg_location` في فحص التحميل الجزئي).

## [ORPHANS & PENDING]

- [ ] استبدال صورة التواصل `static/img/profile.svg` بصورة شخصية فعلية.
- [ ] ضبط رابط إنستغرام في `index.html` (`your_username` → الحساب الحقيقي).
- [ ] HEIC كإخراج غير مدعوم (لا يوجد encoder client-side) — مدخل فقط.
- [ ] ملاحظة: قيود YouTube قد تتطلب كوكيز لبعض المقاطع المحمية؛ المهام في الذاكرة (تتلاشى عند إعادة تشغيل الخادم).
- [ ] سرعة القص الفوري (download-sections) تتطلب اتصالاً سريعاً؛ على الروابط البطيئة يقع الـfallback تلقائياً.

