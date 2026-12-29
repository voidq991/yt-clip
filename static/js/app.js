/* ==========================================================================
   VL CLIP — front-end logic
   ========================================================================== */
const $ = id => document.getElementById(id);
const $$ = s => document.querySelectorAll(s);

const VIEW_NAV = {
  home: 'home', 'tool-video': 'tool-video', images: 'images', contact: 'contact',
  'tool-bg': 'images', 'tool-upscale': 'images', 'tool-convert': 'images', 'tool-crop': 'images',
};

/* ---------------------------------------------------------------- toast --- */
let toastTimer = null;
function toast(msg) {
  const t = $('toast');
  if (!t) return;
  t.textContent = msg;
  t.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove('show'), 2600);
}

/* ---------------------------------------------------------------- theme --- */
function applyTheme(t) {
  document.documentElement.setAttribute('data-theme', t);
  try { localStorage.setItem('vlclip_theme', t); } catch (e) {}
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute('content', t === 'light' ? '#eef2fb' : '#06050c');
  const btn = $('theme-toggle');
  if (btn) {
    btn.querySelector('.ic-moon').classList.toggle('hidden', t === 'light');
    btn.querySelector('.ic-sun').classList.toggle('hidden', t !== 'light');
  }
}
$('theme-toggle').addEventListener('click', () => {
  applyTheme(document.documentElement.getAttribute('data-theme') === 'light' ? 'dark' : 'light');
});
applyTheme(document.documentElement.getAttribute('data-theme') === 'light' ? 'light' : 'dark');

/* ---------------------------------------------------------------- navigation --- */
function showView(name) {
  const target = $('view-' + name);
  if (!target) return;
  if (name !== 'tool-video') stopPreview();
  $$('section[id^=view-]').forEach(s => s.classList.add('hidden'));
  target.classList.remove('hidden');
  const nav = VIEW_NAV[name] || 'home';
  $$('.dock-item').forEach(el => el.classList.toggle('active', el.dataset.dock === nav));
  $$('.top-nav a').forEach(el => el.classList.toggle('active', el.dataset.nav === nav));
  window.scrollTo(0, 0);
}
$$('[data-nav]').forEach(el => {
  el.addEventListener('click', ev => { ev.preventDefault(); showView(el.dataset.nav); });
  if (el.getAttribute('role') === 'button') {
    el.addEventListener('keydown', ev => {
      if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); showView(el.dataset.nav); }
    });
  }
});

/* ---------------------------------------------------------------- dynamic island --- */
let islandMode = 'hidden';
let islandTimer = null;

function islandProgress(label, pct) {
  clearTimeout(islandTimer);
  const el = $('dynamic-island');
  if (!el) return;
  if (islandMode !== 'progress') {
    $('di-inner').innerHTML = '<span class="spinner di-spin"></span><span class="di-text"></span><span class="di-pct"></span>';
    islandMode = 'progress';
  }
  el.classList.add('show');
  el.classList.remove('ready');
  el.onclick = null;
  el.querySelector('.di-text').textContent = label;
  el.querySelector('.di-pct').textContent = Math.round(Math.max(0, Math.min(100, pct || 0))) + '%';
}

function islandReady() {
  clearTimeout(islandTimer);
  const el = $('dynamic-island');
  if (!el) return;
  el.classList.remove('progress');
  el.classList.add('show', 'ready');
  $('di-inner').innerHTML = '<span class="di-check">✓</span><span class="di-text">جاهز للتحميل</span><span class="di-arrow">↓</span>';
  islandMode = 'ready';
  el.onclick = () => { const d = $('download'); if (d && d.getAttribute('href')) d.click(); };
  islandTimer = setTimeout(islandHide, 9000);
}

function islandHide() {
  clearTimeout(islandTimer);
  const el = $('dynamic-island');
  if (!el) return;
  el.classList.remove('show', 'ready');
  el.onclick = null;
  islandMode = 'hidden';
  setTimeout(() => { if (islandMode === 'hidden') $('di-inner').innerHTML = ''; }, 550);
}

/* ---------------------------------------------------------------- helpers --- */
function fmtDur(s) {
  s = Math.max(0, Math.round(s || 0));
  return Math.floor(s / 3600) + ':' + String(Math.floor(s % 3600 / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0');
}
function showErr(id, msg) { const el = $(id); if (!el) return; el.textContent = '⚠ ' + msg; el.classList.remove('hidden'); }
function hideErr(id) { const el = $(id); if (el) el.classList.add('hidden'); }
function errText(j, fallback) {
  return j && typeof j.detail === 'string' ? j.detail : (j && j.error ? String(j.error) : fallback);
}
function platformOf(u) {
  try {
    const h = new URL(u).hostname.toLowerCase().replace(/^www\./, '');
    if (/(^|\.)youtu\.?be$/.test(h) || h.endsWith('youtube.com') || h.endsWith('youtube-nocookie.com')) return 'YouTube';
    if (h.includes('instagram') || h.includes('instagr.am')) return 'Instagram';
    if (h.includes('tiktok')) return 'TikTok';
    if (h.includes('facebook') || h === 'fb.watch' || h === 'fb.com') return 'Facebook';
    if (h === 'x.com' || h.includes('twitter') || h === 't.co') return 'X (Twitter)';
    if (h.includes('snapchat')) return 'Snapchat';
    if (h.includes('reddit') || h === 'redd.it') return 'Reddit';
    if (h.includes('pinterest') || h === 'pin.it') return 'Pinterest';
    if (h.includes('vimeo')) return 'Vimeo';
    if (h.includes('dailymotion') || h === 'dai.ly') return 'Dailymotion';
    if (h.includes('twitch')) return 'Twitch';
  } catch (e) {}
  return '';
}
function isYoutubeUrl(u) {
  try {
    const h = new URL(u).hostname.toLowerCase().replace(/^www\./, '');
    return h === 'youtu.be' || h === 'youtube.com' || h.endsWith('.youtube.com') || h.endsWith('youtube-nocookie.com');
  } catch (e) { return false; }
}

/* ======================================================================
   Video tool
   ====================================================================== */
const vstate = { id: null, duration: 0, previewOpen: false, previewTimer: null, isYoutube: false };
const qstate = { qualities: { video: [], audio: false }, fmt: 'mp4', quality: null };
const RECENT_KEY = 'vlclip_recent_v1';

function updateActionLabels() {
  const mp3 = qstate.fmt === 'mp3';
  $('dl-full').textContent = mp3 ? 'تحميل الصوت MP3 كاملاً' : 'تحميل الفيديو كاملاً';
  $('dl-clip').textContent = mp3 ? 'تحميل الجزء المحدد (MP3)' : 'تحميل الجزء المحدد';
}

function loadRecent() {
  try {
    const a = JSON.parse(localStorage.getItem(RECENT_KEY) || '[]');
    return Array.isArray(a) ? a.filter(x => x && typeof x.url === 'string') : [];
  } catch (e) { return []; }
}
function saveRecent(url, title) {
  try {
    const list = loadRecent().filter(x => x.url !== url);
    list.unshift({ url, title: title || url });
    localStorage.setItem(RECENT_KEY, JSON.stringify(list.slice(0, 6)));
  } catch (e) {}
  renderRecent();
}
function renderRecent() {
  const box = $('recent');
  const list = loadRecent();
  if (!list.length) { box.classList.add('hidden'); box.innerHTML = ''; return; }
  box.classList.remove('hidden');
  box.innerHTML = '';
  list.forEach(item => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'recent-chip';
    b.title = item.url;
    b.textContent = item.title;
    b.addEventListener('click', () => { $('url').value = item.url; fetchInfo(item.url); });
    box.appendChild(b);
  });
}

async function fetchInfo(url) {
  url = (url || '').trim();
  if (!url) { showErr('err', 'الصق رابطاً أولاً'); return; }
  hideErr('err');
  $('go').disabled = true; $('go').innerHTML = '<span class="spinner"></span>';
  vstate.id = null; vstate.previewOpen = false; vstate.isYoutube = false;
  $('preview').classList.add('hidden'); $('preview').innerHTML = '';
  $('meta').classList.add('hidden'); $('q-chips').classList.add('hidden');
  $('v-done').classList.add('hidden'); $('v-select').classList.add('hidden');
  $('preview-toggle').classList.add('hidden');
  $('platform').classList.add('hidden');
  $('range-block').classList.add('hidden');
  $('toggle-trim').textContent = 'قص جزء معيّن';
  try {
    const r = await fetch('/api/info', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ url }),
    });
    let j;
    try { j = await r.json(); } catch (e) { j = {}; }
    if (!r.ok) throw new Error(errText(j, 'تعذر قراءة الفيديو'));
    vstate.id = j.id;
    vstate.duration = Number(j.duration) || 0;
    vstate.previewOpen = false;
    vstate.isYoutube = isYoutubeUrl(url);
    qstate.qualities = j.qualities || { video: [], audio: false };
    qstate.fmt = 'mp4';
    qstate.quality = qstate.qualities.video.length ? qstate.qualities.video[0].height : null;

    if (j.thumbnail) { $('thumb').src = j.thumbnail; $('thumb').style.display = ''; }
    else { $('thumb').removeAttribute('src'); $('thumb').style.display = 'none'; }
    $('title').textContent = j.title || '';
    $('dur').textContent = vstate.duration > 0 ? 'المدة: ' + fmtDur(vstate.duration) : 'المدة غير معروفة';
    const plat = platformOf(url);
    if (plat) { $('platform').textContent = plat; $('platform').classList.remove('hidden'); } else { $('platform').classList.add('hidden'); }

    $('meta').classList.remove('hidden');
    $('preview').classList.add('hidden'); $('preview').innerHTML = '';
    $('preview-toggle').textContent = 'عرض المعاينة';
    $('q-chips').classList.remove('hidden');
    $('v-done').classList.add('hidden');
    $('v-select').classList.remove('hidden');
    $('range-block').classList.add('hidden');
    $('progress-panel').classList.add('hidden');

    const canTrim = vstate.duration > 1;
    $('toggle-trim').disabled = !canTrim;
    $('toggle-trim').title = canTrim ? '' : 'القص غير متاح لهذا الرابط (المدة غير معروفة)';
    renderChips();
    updateActionLabels();
    setupTimeline();
    $('preview-toggle').classList.toggle('hidden', !vstate.isYoutube);
    saveRecent(url, j.title || url);
  } catch (e) {
    showErr('err', e.message || 'تعذر قراءة الفيديو');
  } finally {
    $('go').disabled = false; $('go').textContent = 'جلب الجودات';
  }
}

function makeChip(label, sub, onClick) {
  const d = document.createElement('div');
  d.className = 'opt';
  d.textContent = label;
  if (sub) { const s = document.createElement('small'); s.textContent = sub; d.appendChild(s); }
  d.addEventListener('click', onClick);
  return d;
}

function renderChips() {
  const box = $('q-chips'); box.innerHTML = '';
  const vids = qstate.qualities.video || [];
  if (!vids.length) {
    const d = makeChip('أفضل جودة', 'تلقائي', () => selectFormat('mp4', null));
    d.dataset.q = 'auto';
    if (qstate.fmt === 'mp4' && qstate.quality == null) d.classList.add('active');
    box.appendChild(d);
  }
  vids.forEach(q => {
    const active = qstate.fmt === 'mp4' && qstate.quality === q.height;
    const d = makeChip(
      q.height >= 2160 ? '4K' : q.height + 'p',
      q.ext + (q.fps > 30 ? ' ' + Math.round(q.fps) + 'fps' : ''),
      () => selectFormat('mp4', q.height)
    );
    d.dataset.q = q.height;
    if (active) d.classList.add('active');
    box.appendChild(d);
  });
  if (qstate.qualities.audio) {
    const d = makeChip('MP3', '320kbps', () => selectFormat('mp3', null));
    d.dataset.q = 'mp3';
    if (qstate.fmt === 'mp3') d.classList.add('active');
    box.appendChild(d);
  }
}

function selectFormat(fmt, height) {
  qstate.fmt = fmt; qstate.quality = height;
  const target = height == null ? 'auto' : String(height);
  $$('#q-chips .opt').forEach(o => {
    const active = fmt === 'mp3' ? o.dataset.q === 'mp3' : o.dataset.q === target;
    o.classList.toggle('active', active);
  });
  updateActionLabels();
}

function setupTimeline() {
  const d = Math.max(0, vstate.duration);
  $('s').max = d || 1; $('e').max = d || 1;
  $('s').value = 0; $('e').value = d || 1;
  updatePreviewLabels();
  if (vstate.previewOpen) schedulePreview();
}

function updatePreviewLabels() {
  const s = parseFloat($('s').value) || 0;
  const e = parseFloat($('e').value) || 0;
  $('s-label').textContent = fmtDur(s);
  $('e-label').textContent = fmtDur(e);
  $('trim-len').textContent = 'المدة المحددة: ' + fmtDur(Math.max(0, e - s));
}

function stopPreview() {
  clearTimeout(vstate.previewTimer);
  vstate.previewOpen = false;
  const p = $('preview');
  if (p) { p.innerHTML = ''; p.classList.add('hidden'); }
  const b = $('preview-toggle');
  if (b) b.textContent = 'عرض المعاينة';
}

function refreshPreview() {
  if (!vstate.id || !vstate.previewOpen || !vstate.isYoutube) return;
  const s = parseFloat($('s').value) || 0, e = parseFloat($('e').value) || 0;
  $('preview').innerHTML = '<iframe src="https://www.youtube.com/embed/' + encodeURIComponent(vstate.id) +
    '?start=' + Math.floor(s) + '&end=' + Math.ceil(e) + '&autoplay=0" allow="encrypted-media; picture-in-picture" allowfullscreen loading="lazy"></iframe>';
}
function schedulePreview() {
  clearTimeout(vstate.previewTimer);
  vstate.previewTimer = setTimeout(refreshPreview, 350);
}

function onSliderInput(isStart) {
  if (vstate.duration <= 1) return;
  let s = parseFloat($('s').value), e = parseFloat($('e').value);
  if (isStart && s > e - 1) { s = Math.max(0, e - 1); $('s').value = s; }
  if (!isStart && e < s + 1) { e = Math.min(vstate.duration, s + 1); $('e').value = e; }
  updatePreviewLabels();
  if (vstate.previewOpen) schedulePreview();
}

$('go').onclick = () => fetchInfo($('url').value);
$('url').addEventListener('keydown', ev => {
  if (ev.key === 'Enter') { ev.preventDefault(); fetchInfo($('url').value); }
});
$('url').addEventListener('paste', () => setTimeout(() => {
  const u = $('url').value.trim();
  if (u && $('meta').classList.contains('hidden')) fetchInfo(u);
}, 300));
$('s').oninput = () => onSliderInput(true);
$('e').oninput = () => onSliderInput(false);
$('preview-toggle').onclick = () => {
  if (!vstate.id || !vstate.isYoutube) return;
  vstate.previewOpen = !vstate.previewOpen;
  $('preview').classList.toggle('hidden', !vstate.previewOpen);
  $('preview-toggle').textContent = vstate.previewOpen ? 'إخفاء المعاينة' : 'عرض المعاينة';
  if (vstate.previewOpen) refreshPreview();
};
$('toggle-trim').onclick = () => {
  const block = $('range-block');
  const opening = block.classList.contains('hidden');
  block.classList.toggle('hidden', !opening);
  $('toggle-trim').textContent = opening ? 'إلغاء القص' : 'قص جزء معيّن';
  if (opening) {
    updatePreviewLabels();
    if (vstate.previewOpen) schedulePreview();
  }
};

async function startProcess(isClip) {
  if (!vstate.id) { showErr('err', 'اجلب رابط فيديو أولاً'); return; }
  hideErr('err');
  let start = null, end = null;
  if (isClip) {
    start = parseFloat($('s').value); end = parseFloat($('e').value);
    if (!(end > start + 0.5)) { showErr('err', 'حدد نطاقاً صالحاً (يجب أن تكون النهاية بعد البداية).'); return; }
  }
  const body = {
    url: $('url').value.trim(),
    format: qstate.fmt,
    quality: qstate.fmt === 'mp4' ? qstate.quality : null,
    start, end,
  };
  $('dl-full').disabled = true; $('dl-clip').disabled = true;
  $('progress-panel').classList.remove('hidden');
  $('status').classList.remove('hidden');
  $('status').textContent = 'جاري التجهيز...';
  $('bar-fill').style.width = '0%';
  $('v-done').classList.add('hidden');
  islandProgress('جاري التجهيز...', 0);
  try {
    const r = await fetch('/api/process', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    });
    let j;
    try { j = await r.json(); } catch (e) { j = {}; }
    if (!r.ok) throw new Error(errText(j, 'تعذر بدء التحميل'));
    await poll(j.task_id);
  } catch (e) {
    showErr('err', e.message || 'حدث خطأ غير متوقع');
    $('progress-panel').classList.add('hidden');
    islandHide();
  } finally {
    $('dl-full').disabled = false; $('dl-clip').disabled = false;
  }
}
$('dl-full').onclick = () => startProcess(false);
$('dl-clip').onclick = () => startProcess(true);

async function poll(tid) {
  const labels = {
    queued: 'في الانتظار...', downloading: 'جاري التحميل...', extracting: 'استخراج الصوت...',
    trimming: 'جاري القص والمعالجة...', done: 'اكتمل!',
  };
  let failures = 0;
  while (true) {
    let r, j;
    try {
      r = await fetch('/api/status/' + tid, { cache: 'no-store' });
      j = await r.json();
    } catch (e) {
      failures++;
      if (failures > 5) throw new Error('انقطع الاتصال بالخادم، حاول مرة أخرى');
      await new Promise(res => setTimeout(res, 1500));
      continue;
    }
    failures = 0;
    if (!r.ok) throw new Error(errText(j, 'المهمة غير موجودة'));
    if (j.status === 'error') throw new Error(j.error || 'فشلت المعالجة');
    const pct = Math.max(0, Math.min(100, Number(j.progress) || 0));
    const label = labels[j.phase] || 'جاري المعالجة...';
    $('bar-fill').style.width = Math.round(pct) + '%';
    $('status').textContent = label + ' ' + Math.round(pct) + '%';
    islandProgress(label, pct);
    if (j.status === 'ready') {
      $('bar-fill').style.width = '100%';
      $('v-select').classList.add('hidden');
      $('v-done').classList.remove('hidden');
      $('download').href = j.download_url;
      $('download').classList.remove('hidden');
      $('download').textContent = 'تحميل الملف';
      islandReady();
      setTimeout(() => { try { $('v-done').scrollIntoView({ behavior: 'smooth', block: 'center' }); } catch (e) {} }, 80);
      return;
    }
    await new Promise(res => setTimeout(res, 900));
  }
}

$('again').onclick = () => {
  $('v-done').classList.add('hidden');
  $('v-select').classList.remove('hidden');
  $('range-block').classList.add('hidden');
  $('toggle-trim').textContent = 'قص جزء معيّن';
  $('progress-panel').classList.add('hidden');
  $('status').classList.add('hidden');
  $('preview').classList.add('hidden'); $('preview').innerHTML = '';
  vstate.previewOpen = false;
  $('preview-toggle').textContent = 'عرض المعاينة';
  vstate.id = null; vstate.isYoutube = false;
  $('meta').classList.add('hidden');
  $('q-chips').classList.add('hidden');
  $('url').value = ''; $('url').focus();
  hideErr('err');
  islandHide();
};

/* ======================================================================
   Image helpers
   ====================================================================== */
function makeDropzone(dzId, onChange) {
  const dz = $(dzId);
  const input = document.createElement('input');
  input.type = 'file'; input.accept = 'image/*'; input.style.display = 'none';
  dz.appendChild(input);
  dz.addEventListener('click', () => input.click());
  dz.addEventListener('dragover', e => { e.preventDefault(); dz.classList.add('drag'); });
  dz.addEventListener('dragleave', () => dz.classList.remove('drag'));
  dz.addEventListener('drop', e => {
    e.preventDefault(); dz.classList.remove('drag');
    if (e.dataTransfer.files && e.dataTransfer.files[0]) onChange(e.dataTransfer.files[0]);
  });
  input.addEventListener('change', () => { if (input.files[0]) onChange(input.files[0]); input.value = ''; });
}

function setBlobUrl(el, blob) {
  if (el.dataset.objurl) URL.revokeObjectURL(el.dataset.objurl);
  const url = URL.createObjectURL(blob);
  el.dataset.objurl = url;
  return url;
}

async function fileToImage(file) {
  if (!file) throw new Error('لم يتم اختيار ملف');
  const ext = (file.name.split('.').pop() || '').toLowerCase();
  const isHeic = ext === 'heic' || ext === 'heif';
  if (!isHeic && !(file.type || '').startsWith('image/')) throw new Error('الرجاء اختيار ملف صورة صالح');
  let blob = file;
  if (isHeic) {
    let out;
    try { out = await heic2any({ blob: file, toType: 'image/png', quality: 1 }); }
    catch (e) { throw new Error('تعذر قراءة صورة HEIC'); }
    blob = Array.isArray(out) ? out[0] : out;
  }
  const url = URL.createObjectURL(blob);
  try {
    const img = await new Promise((res, rej) => {
      const i = new Image();
      i.onload = () => res(i);
      i.onerror = () => rej(new Error('تعذر قراءة الصورة'));
      i.src = url;
    });
    if (!img.naturalWidth || !img.naturalHeight) throw new Error('الصورة فارغة أو تالفة');
    return { img, blob, width: img.naturalWidth, height: img.naturalHeight };
  } finally {
    URL.revokeObjectURL(url);
  }
}

function canvasToBlob(canvas, mime, quality) {
  return new Promise((res, rej) => {
    canvas.toBlob(b => b ? res(b) : rej(new Error('تعذر إنشاء الملف الناتج')), mime, quality);
  });
}

const supportsMime = (() => {
  const cache = {};
  return mime => {
    if (mime in cache) return cache[mime];
    try {
      const c = document.createElement('canvas'); c.width = 1; c.height = 1;
      cache[mime] = c.toDataURL(mime).startsWith('data:' + mime);
    } catch (e) { cache[mime] = false; }
    return cache[mime];
  };
})();

const canCopyImage = !!(navigator.clipboard && window.ClipboardItem);
if (!canCopyImage) ['bg-copy', 'up-copy', 'cr-copy'].forEach(id => $(id).classList.add('hidden'));
function showCopyBtn(id) { if (canCopyImage) $(id).classList.remove('hidden'); }
async function copyImage(blob) {
  if (!blob) return;
  try {
    await navigator.clipboard.write([new ClipboardItem({ 'image/png': blob })]);
    toast('تم نسخ الصورة إلى الحافظة');
  } catch (e) { toast('تعذر نسخ الصورة في هذا المتصفح'); }
}

/* ======================================================================
   Background removal
   ====================================================================== */
makeDropzone('dz-bg', onBgFile);
let bgBlob = null;
let bgOutBlob = null;

async function onBgFile(file) {
  hideErr('bg-err');
  $('bg-status').classList.add('hidden'); $('bg-bar').classList.add('hidden');
  $('bg-dl').classList.add('hidden'); $('bg-copy').classList.add('hidden');
  try {
    const { blob } = await fileToImage(file);
    bgBlob = blob; bgOutBlob = null;
    $('bg-orig').src = setBlobUrl($('bg-orig'), blob);
    $('bg-result').classList.add('hidden');
    $('pv-bg').classList.remove('hidden');
    $('bg-actions').classList.remove('hidden');
  } catch (e) { showErr('bg-err', e.message); }
}

$('bg-run').onclick = async () => {
  if (!bgBlob) return;
  $('bg-run').disabled = true; $('bg-dl').classList.add('hidden'); $('bg-copy').classList.add('hidden');
  $('bg-bar').classList.remove('hidden'); $('bg-status').classList.remove('hidden');
  $('bg-bar-fill').style.width = '3%'; $('bg-status').textContent = 'تحميل نموذج الذكاء الاصطناعي (قد يستغرق لحظات)...';
  hideErr('bg-err');
  try {
    const { removeBackground } = await import('/static/vendor/bgremoval/index.mjs');
    const blob = await removeBackground(bgBlob, {
      model: 'isnet_quint8',
      output: { format: 'image/png' },
      progress: (key, cur, total) => {
        const pct = total ? Math.max(3, Math.round(6 + 88 * cur / total)) : 6;
        $('bg-bar-fill').style.width = pct + '%';
        $('bg-status').textContent = 'جاري معالجة الصورة... ' + pct + '%';
      },
    });
    $('bg-bar-fill').style.width = '100%';
    $('bg-status').textContent = 'اكتملت الإزالة!';
    bgOutBlob = blob;
    $('bg-result').src = setBlobUrl($('bg-result'), blob);
    $('bg-result').classList.remove('hidden');
    $('bg-dl').href = setBlobUrl($('bg-dl'), blob);
    $('bg-dl').classList.remove('hidden');
    showCopyBtn('bg-copy');
  } catch (e) {
    $('bg-status').textContent = '';
    showErr('bg-err', 'تعذرت عملية إزالة الخلفية: ' + (e.message || e));
  } finally {
    $('bg-run').disabled = false;
    $('bg-bar').classList.add('hidden');
  }
};
$('bg-copy').onclick = () => copyImage(bgOutBlob);

/* ======================================================================
   Upscale
   ====================================================================== */
makeDropzone('dz-upscale', onUpFile);
let upImg = null; let upScale = 4; let upOutBlob = null;

async function onUpFile(file) {
  hideErr('up-err');
  $('up-status').classList.add('hidden'); $('up-bar').classList.add('hidden');
  $('up-dl').classList.add('hidden'); $('up-copy').classList.add('hidden');
  try {
    const { img, blob } = await fileToImage(file);
    upImg = img; upOutBlob = null;
    $('up-orig').src = setBlobUrl($('up-orig'), blob);
    $('up-result').classList.add('hidden');
    $('scale-opts').classList.remove('hidden');
    $('pv-upscale').classList.remove('hidden');
    $('up-actions').classList.remove('hidden');
  } catch (e) { showErr('up-err', e.message); }
}

$('scale-opts').onclick = ev => {
  const el = ev.target.closest('.opt'); if (!el) return;
  $$('#scale-opts .opt').forEach(o => o.classList.remove('active'));
  el.classList.add('active'); upScale = parseInt(el.dataset.scale, 10);
};

$('up-run').onclick = async () => {
  if (!upImg) return;
  const maxSide = Math.max(upImg.naturalWidth, upImg.naturalHeight) * upScale;
  if (maxSide > 8192) {
    showErr('up-err', 'الصورة كبيرة جداً لهذه النسبة (' + upScale + 'x). جرّب نسبة 2x أو صورة أصغر.');
    return;
  }
  $('up-run').disabled = true; $('up-dl').classList.add('hidden'); $('up-copy').classList.add('hidden');
  $('up-bar').classList.remove('hidden'); $('up-status').classList.remove('hidden');
  $('up-bar-fill').style.width = '5%'; $('up-status').textContent = 'تحميل النموذج...';
  hideErr('up-err');
  try {
    const modelPath = upScale === 4 ? '/static/vendor/upscaler/models/x4/model.json' : '/static/vendor/upscaler/models/x2/model.json';
    let out = null; let lastErr = null;
    const backends = typeof tf !== 'undefined' ? ['webgl', 'cpu'] : [];
    for (const backend of backends) {
      let upscaler = null;
      try {
        await tf.setBackend(backend); await tf.ready();
        upscaler = new Upscaler({ model: { path: modelPath, scale: upScale } });
        $('up-status').textContent = 'جاري التكبير بالذكاء الاصطناعي... (قد يستغرق بعض الوقت)';
        $('up-bar-fill').style.width = '45%';
        out = await upscaler.upscale(upImg);
        await upscaler.dispose();
        break;
      } catch (e) {
        lastErr = e;
        if (upscaler) { try { await upscaler.dispose(); } catch (_) {} }
        $('up-status').textContent = backend === 'webgl' ? 'مشكلة في تسريع الرسم، إعادة المحاولة على المعالج المركزي...' : '';
      }
    }
    if (!out) throw lastErr || new Error('تعذر التكبير');
    $('up-bar-fill').style.width = '100%';
    $('up-status').textContent = 'اكتمل التكبير!';
    let blob;
    if (typeof out === 'string') blob = await (await fetch(out)).blob();
    else if (out instanceof HTMLCanvasElement) blob = await canvasToBlob(out, 'image/png');
    else if (out && out.toBlob) blob = await new Promise(res => out.toBlob(res, 'image/png'));
    else throw new Error('شكل النتيجة غير مدعوم');
    if (!blob) throw new Error('تعذر إنشاء الصورة الناتجة');
    upOutBlob = blob;
    $('up-result').src = setBlobUrl($('up-result'), blob);
    $('up-result').classList.remove('hidden');
    $('up-dl').href = setBlobUrl($('up-dl'), blob);
    $('up-dl').classList.remove('hidden');
    showCopyBtn('up-copy');
  } catch (e) {
    $('up-status').textContent = '';
    showErr('up-err', 'تعذرت عملية التكبير: ' + (e.message || e) + (typeof tf === 'undefined' ? ' (مكتبة TensorFlow.js لم تُحمّل)' : ''));
  } finally {
    $('up-run').disabled = false;
    $('up-bar').classList.add('hidden');
  }
};
$('up-copy').onclick = () => copyImage(upOutBlob);

/* ======================================================================
   Convert
   ====================================================================== */
makeDropzone('dz-convert', onCvFile);
let cvImg = null; let cvFmt = 'png';
const FMT_MIME = { jpg: 'image/jpeg', png: 'image/png', webp: 'image/webp', gif: 'image/gif' };

$$('#fmt-opts .opt').forEach(o => {
  const mime = FMT_MIME[o.dataset.fmt];
  if (mime && !supportsMime(mime)) {
    o.dataset.unsupported = '1';
    o.classList.add('disabled');
    o.innerHTML = o.dataset.fmt.toUpperCase() + '<small>غير مدعوم في هذا المتصفح</small>';
  }
});

async function onCvFile(file) {
  hideErr('cv-err');
  $('cv-status').classList.add('hidden'); $('cv-status').textContent = '';
  $('cv-dl').classList.add('hidden');
  try {
    const { img, blob } = await fileToImage(file);
    cvImg = img;
    $('cv-orig').src = setBlobUrl($('cv-orig'), blob);
    $('cv-result').classList.add('hidden');
    $('fmt-opts').classList.remove('hidden');
    $('pv-convert').classList.remove('hidden');
    $('cv-actions').classList.remove('hidden');
  } catch (e) { showErr('cv-err', e.message); }
}

$('fmt-opts').onclick = ev => {
  const el = ev.target.closest('.opt'); if (!el) return;
  if (el.dataset.unsupported) {
    showErr('cv-err', 'هذا المتصفح لا يدعم إخراج GIF. اختر PNG أو JPG أو WEBP.');
    return;
  }
  hideErr('cv-err');
  $$('#fmt-opts .opt').forEach(o => o.classList.remove('active'));
  el.classList.add('active'); cvFmt = el.dataset.fmt;
};

$('cv-run').onclick = async () => {
  if (!cvImg) return;
  hideErr('cv-err'); $('cv-status').classList.add('hidden');
  try {
    const mime = FMT_MIME[cvFmt];
    if (!mime || !supportsMime(mime)) throw new Error('هذه الصيغة غير مدعومة في متصفحك');
    const canvas = document.createElement('canvas');
    canvas.width = cvImg.naturalWidth; canvas.height = cvImg.naturalHeight;
    const ctx = canvas.getContext('2d');
    if (cvFmt === 'jpg') { ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, canvas.width, canvas.height); }
    ctx.drawImage(cvImg, 0, 0);
    const blob = await canvasToBlob(canvas, mime, 0.92);
    $('cv-result').src = setBlobUrl($('cv-result'), blob);
    $('cv-result').classList.remove('hidden');
    $('cv-dl').href = setBlobUrl($('cv-dl'), blob);
    $('cv-dl').download = 'converted.' + cvFmt;
    $('cv-dl').classList.remove('hidden');
    $('cv-status').textContent = 'تم التحويل!';
    $('cv-status').classList.remove('hidden');
  } catch (e) { showErr('cv-err', e.message || 'تعذر التحويل'); }
};

/* ======================================================================
   Crop shapes
   ====================================================================== */
makeDropzone('dz-crop', onCrFile);
let crImg = null; let crShape = 'circle'; let crOutBlob = null;

async function onCrFile(file) {
  hideErr('cr-err');
  $('cr-status').classList.add('hidden'); $('cr-status').textContent = '';
  $('cr-dl').classList.add('hidden'); $('cr-copy').classList.add('hidden');
  try {
    const { img, blob } = await fileToImage(file);
    crImg = img; crOutBlob = null;
    $('cr-orig').src = setBlobUrl($('cr-orig'), blob);
    $('cr-result').classList.add('hidden');
    $('shape-opts').classList.remove('hidden');
    $('pv-crop').classList.remove('hidden');
    $('cr-actions').classList.remove('hidden');
  } catch (e) { showErr('cr-err', e.message); }
}

$('shape-opts').onclick = ev => {
  const el = ev.target.closest('.opt'); if (!el) return;
  $$('#shape-opts .opt').forEach(o => o.classList.remove('active'));
  el.classList.add('active'); crShape = el.dataset.shape;
};

function traceShape(ctx, cx, cy, r, shape) {
  ctx.beginPath();
  if (shape === 'circle') { ctx.arc(cx, cy, r, 0, Math.PI * 2); }
  else if (shape === 'triangle') { ctx.moveTo(cx, cy - r); ctx.lineTo(cx + r * 0.87, cy + r * 0.62); ctx.lineTo(cx - r * 0.87, cy + r * 0.62); ctx.closePath(); }
  else if (shape === 'heart') {
    ctx.moveTo(cx, cy + r * 0.85);
    ctx.bezierCurveTo(cx - r * 1.3, cy - r * 0.1, cx - r * 0.55, cy - r * 0.85, cx, cy - r * 0.15);
    ctx.bezierCurveTo(cx + r * 0.55, cy - r * 0.85, cx + r * 1.3, cy - r * 0.1, cx, cy + r * 0.85);
    ctx.closePath();
  }
  else if (shape === 'star') {
    for (let i = 0; i < 10; i++) {
      const rad = i % 2 === 0 ? r : r * 0.45;
      const a = -Math.PI / 2 + i * Math.PI / 5;
      const x = cx + rad * Math.cos(a), y = cy + rad * Math.sin(a);
      i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
    }
    ctx.closePath();
  }
  else if (shape === 'hexagon') {
    for (let i = 0; i < 6; i++) {
      const a = Math.PI / 6 + i * Math.PI / 3;
      const x = cx + r * Math.cos(a), y = cy + r * Math.sin(a);
      i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
    }
    ctx.closePath();
  }
}

$('cr-run').onclick = async () => {
  if (!crImg) return;
  hideErr('cr-err'); $('cr-status').classList.add('hidden');
  try {
    const S = Math.min(crImg.naturalWidth, crImg.naturalHeight);
    const canvas = document.createElement('canvas');
    canvas.width = S; canvas.height = S;
    const ctx = canvas.getContext('2d');
    const sx = (crImg.naturalWidth - S) / 2, sy = (crImg.naturalHeight - S) / 2;
    traceShape(ctx, S / 2, S / 2, S * 0.48, crShape);
    ctx.clip();
    ctx.drawImage(crImg, sx, sy, S, S, 0, 0, S, S);
    const blob = await canvasToBlob(canvas, 'image/png');
    crOutBlob = blob;
    $('cr-result').src = setBlobUrl($('cr-result'), blob);
    $('cr-result').classList.remove('hidden');
    $('cr-dl').href = setBlobUrl($('cr-dl'), blob);
    $('cr-dl').classList.remove('hidden');
    $('cr-status').textContent = 'تم القص!';
    $('cr-status').classList.remove('hidden');
    showCopyBtn('cr-copy');
  } catch (e) { showErr('cr-err', e.message || 'تعذر القص'); }
};
$('cr-copy').onclick = () => copyImage(crOutBlob);

/* ======================================================================
   Contact form
   ====================================================================== */
$('contact-form').addEventListener('submit', async ev => {
  ev.preventDefault();
  hideErr('c-err'); $('c-status').classList.add('hidden');
  const name = $('c-name').value.trim(), email = $('c-email').value.trim(), message = $('c-msg').value.trim();
  if (!name || !message) { showErr('c-err', 'الاسم والرسالة مطلوبان'); return; }
  const btn = $('contact-form').querySelector('button[type=submit]');
  btn.disabled = true;
  $('c-spin').classList.remove('hidden');
  try {
    const r = await fetch('/api/contact', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name, email, message }),
    });
    let j;
    try { j = await r.json(); } catch (e) { j = {}; }
    if (!r.ok) throw new Error(errText(j, 'تعذر إرسال الرسالة'));
    $('contact-form').reset();
    $('c-status').textContent = 'تم إرسال رسالتك بنجاح، شكراً لك!';
    $('c-status').classList.remove('hidden');
    toast('تم إرسال الرسالة');
  } catch (e) {
    showErr('c-err', e.message || 'تعذر إرسال الرسالة');
  } finally {
    btn.disabled = false;
    $('c-spin').classList.add('hidden');
  }
});

/* ======================================================================
   Paste image (Ctrl+V) directly into the active image tool
   ====================================================================== */
document.addEventListener('paste', ev => {
  const active = document.querySelector('section[id^=view-]:not(.hidden)');
  if (!active) return;
  const map = {
    'view-tool-bg': onBgFile, 'view-tool-upscale': onUpFile,
    'view-tool-convert': onCvFile, 'view-tool-crop': onCrFile,
  };
  const handler = map[active.id];
  if (!handler) return;
  const items = (ev.clipboardData && ev.clipboardData.items) || [];
  for (const it of items) {
    if (it.type && it.type.startsWith('image/')) {
      const f = it.getAsFile();
      if (f) { ev.preventDefault(); handler(f); toast('تم لصق الصورة'); return; }
    }
  }
});

/* ======================================================================
   Boot
   ====================================================================== */
renderRecent();
showView('home');
