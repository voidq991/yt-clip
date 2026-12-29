# YT Clip

موقع عربي (RTL) لتحميل وقص المقاطع بصيغة MP4 أو MP3 من: يوتيوب، إنستغرام، تيك توك، فيسبوك، X (تويتر)، سناب شات، ريديت، بينترست، فيميو، ديلي موشن، وتويتش. مع أدوات صور تعمل بالكامل في المتصفح: إزالة الخلفية، تكبير الصور، تحويل الصيغ، وقص الأشكال.

## التشغيل محلياً

المتطلبات: Python 3.12+ و ffmpeg (بناء حديث يتضمن `libmp3lame` و `libx264`).

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\uvicorn app:app --host 127.0.0.1 --port 8000
```

ثم افتح `http://127.0.0.1:8000`.

## النشر (Render / Docker)

- المستودع يحتوي `Dockerfile` و `render.yaml` (خدمة Docker، خطة Free، منطقة Frankfurt).
- `start.sh` يشغّل خادم POT (`bgutil-pot` على المنفذ 4416) ثم Uvicorn.
- فحص الصحة: `/api/health`.
- **الكوكيز غير مضمّنة في المستودع.** إن احتجت كوكيز يوتيوب على الخادم فأضفها كـ Secret File في Render باسم `cookies.txt` (المسار `/etc/secrets/cookies.txt`) أو عبر متغير البيئة `YT_COOKIES` (محتوى Netscape أو base64).

## الإعدادات

- `static/index.html` → `SITE_CONFIG.instagram`: اسم مستخدم إنستغرام (بدون @). الزر مخفي إذا كان فارغاً.
- `static/img/profile.svg`: صورة التواصل، يمكن استبدالها بأي صورة.

## ملاحظات

- روابط الإدخال المقبولة هي روابط المواقع المدعومة أعلاه فقط.
- بعض المحتوى الخاص أو المقيّد على إنستغرام/تيك توك/فيسبوك قد يتطلب كوكيز حساب؛ مرّرها عبر `YT_COOKIES` أو `YT_COOKIES_FILE` أو Secret File باسم `cookies.txt`.
- المهام المؤقتة تُحذف تلقائياً بعد ساعة، وبحد أقصى 3 مهام متزامنة.
- التفاصيل الكاملة في `PROJECT_MAP.md`.
