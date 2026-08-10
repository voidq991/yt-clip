import datetime
import base64
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from pathlib import Path

import yt_dlp
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.responses import RedirectResponse
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("ytsite")

BASE_DIR = Path(__file__).resolve().parent
DOWNLOAD_DIR = BASE_DIR / "downloads"
STATIC_DIR = BASE_DIR / "static"
DATA_DIR = BASE_DIR / "data"
DOWNLOAD_DIR.mkdir(exist_ok=True)
DATA_DIR.mkdir(exist_ok=True)

app = FastAPI(title="yt-clip")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def index():
    return RedirectResponse("/static/index.html")


class ContactReq(BaseModel):
    name: str
    email: str = ""
    message: str


@app.post("/api/contact")
def api_contact(req: ContactReq):
    name = req.name.strip()
    email = req.email.strip()
    message = req.message.strip()
    if not name or not message:
        raise HTTPException(status_code=400, detail="الاسم والرسالة مطلوبان")
    if len(message) > 5000:
        raise HTTPException(status_code=400, detail="الرسالة طويلة جداً")
    entry = {
        "name": name, "email": email, "message": message,
        "at": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    path = DATA_DIR / "messages.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    except json.JSONDecodeError:
        data = []
    data.append(entry)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("contact message from %s (%s)", name, email or "-")
    return {"ok": True}


def find_ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    wg = Path.home() / "AppData/Local/Microsoft/WinGet/Packages"
    for p in sorted(wg.glob("Gyan.FFmpeg*/**/ffmpeg.exe"), reverse=True):
        return str(p)
    raise RuntimeError("ffmpeg not found")


FFMPEG = find_ffmpeg()
os.environ["PATH"] = str(Path(FFMPEG).parent) + os.pathsep + os.environ.get("PATH", "")
log.info("ffmpeg: %s", FFMPEG)


def safe_name(title: str, max_len: int = 60) -> str:
    clean = re.sub(r"[^\w\s\u0600-\u06FF-]", "", title)
    clean = re.sub(r"\s+", "_", clean).strip("_")
    return (clean or "video")[:max_len]


class TaskStore:
    def __init__(self) -> None:
        self._tasks: dict[str, dict] = {}
        self._lock = threading.Lock()

    def create(self) -> str:
        tid = uuid.uuid4().hex[:12]
        with self._lock:
            self._tasks[tid] = {
                "id": tid, "status": "queued", "phase": "queued",
                "progress": 0, "error": None, "filename": None,
            }
        return tid

    def get(self, tid: str) -> dict | None:
        with self._lock:
            return self._tasks.get(tid)

    def update(self, tid: str, **kwargs) -> None:
        with self._lock:
            if tid in self._tasks:
                self._tasks[tid].update(kwargs)

    def pop(self, tid: str) -> dict | None:
        with self._lock:
            return self._tasks.pop(tid, None)


store = TaskStore()


class InfoReq(BaseModel):
    url: str


class ProcessReq(BaseModel):
    url: str
    format: str = "mp4"
    quality: int | None = None
    start: float | None = None
    end: float | None = None


COOKIES_FILE = BASE_DIR / "cookies.txt"
COOKIES_URL = "https://raw.githubusercontent.com/laminieyt54-afk/yt-clip/main/cookies.txt"
COOKIES_API = "https://api.github.com/repos/laminieyt54-afk/yt-clip/contents/cookies.txt?ref=main"
COOKIES_JSDELIVR = "https://cdn.jsdelivr.net/gh/laminieyt54-afk/yt-clip@f4ec28a329af22424d9051046f83d9c1b7b77edd/cookies.txt"
COOKIES_BLOB_SHA = "3cf1c75e5f2e53e879a29049f7ae803a79a19050"
COOKIES_BLOB_API = f"https://api.github.com/repos/laminieyt54-afk/yt-clip/git/blobs/{COOKIES_BLOB_SHA}"
_cookies_lock = threading.Lock()
_cookies_last_fetch = 0.0
_cookies_fetched_at = None
_cookies_source = None


def _has_account_cookies(data: bytes) -> bool:
    for line in data.split(b"\n"):
        parts = line.split(b"\t")
        if len(parts) >= 6 and parts[0] and not parts[0].startswith(b"#") and parts[5] in (b"SID", b"HSID"):
            return True
    return False


def _fetch_cookies_data() -> bytes | None:
    nonce = uuid.uuid4().hex[:12]
    sources = [
        ("jsdelivr", COOKIES_JSDELIVR, {"User-Agent": "yt-clip/1.0"}),
        ("blob", COOKIES_BLOB_API, {"Accept": "application/vnd.github+json", "User-Agent": "yt-clip/1.0"}),
        ("api", f"{COOKIES_API}&v={nonce}", {"Accept": "application/vnd.github.raw", "User-Agent": "yt-clip/1.0"}),
        ("raw", f"{COOKIES_URL}?v={nonce}", {"User-Agent": "yt-clip/1.0"}),
    ]
    for name, url, headers in sources:
        try:
            req = urllib.request.Request(url, headers=headers)
            data = urllib.request.urlopen(req, timeout=25).read()
            if name == "blob":
                payload = json.loads(data)
                data = base64.b64decode(payload["content"].replace("\n", ""))
            if data.startswith(b"# Netscape") and _has_account_cookies(data):
                return data
            log.warning("cookies source %s returned invalid set (%d bytes)", name, len(data))
        except Exception as exc:
            log.warning("cookies source %s failed: %s", name, exc)
    return None


def _refresh_cookies() -> None:
    global _cookies_last_fetch, _cookies_fetched_at, _cookies_source
    now = time.time()
    with _cookies_lock:
        if now - _cookies_last_fetch < 60:
            return
        try:
            data = _fetch_cookies_data()
            if data:
                COOKIES_FILE.write_bytes(data)
                _cookies_fetched_at = datetime.datetime.now().isoformat(timespec="seconds")
                _cookies_source = "github"
                log.info("cookies refreshed (%d bytes)", len(data))
            else:
                log.warning("no valid cookies source available")
        finally:
            _cookies_last_fetch = now


def _ydl_base() -> dict:
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "merge_output_format": "mp4",
        "outtmpl": str(DOWNLOAD_DIR / "%(id)s" / "%(id)s.%(ext)s"),
        "ffmpeg_location": str(Path(FFMPEG).parent),
        "remote_components": ["ejs:github"],
    }
    if COOKIES_FILE.is_file():
        opts["cookiefile"] = str(COOKIES_FILE)
    return opts


def _is_bot_block(msg: str) -> bool:
    m = (msg or "").lower()
    return "sign in to confirm" in m or "not a bot" in m or "bot check" in m


ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _clean(msg: str) -> str:
    return ANSI_RE.sub("", msg or "").strip()


def _extract(url: str, download: bool, opts: dict):
    _refresh_cookies()
    with yt_dlp.YoutubeDL({**_ydl_base(), **opts}) as ydl:
        return ydl.extract_info(url, download=download)


def _format_catalog(info: dict) -> dict:
    heights: dict[int, dict] = {}
    for f in info.get("formats") or []:
        v = f.get("vcodec")
        h = f.get("height")
        if not h or not v or v == "none" or f.get("ext") not in ("mp4", "webm", "mkv"):
            continue
        cur = heights.get(h)
        if cur is None or (f.get("ext") == "mp4" and cur["ext"] != "mp4"):
            heights[h] = {"height": h, "fps": f.get("fps"), "ext": f.get("ext")}
    audio = any(
        f.get("vcodec") in ("none", None) and f.get("acodec") not in ("none", None)
        for f in info.get("formats") or []
    )
    return {"video": sorted(heights.values(), key=lambda x: -x["height"]), "audio": audio}


def _extract_video_id(url: str) -> str | None:
    m = re.search(r"[?&]v=([\w-]{11})", url) or re.search(r"youtu\.be/([\w-]{11})", url)
    if not m:
        m = re.search(r"/(?:shorts|embed|live)/([\w-]{11})", url)
    return m.group(1) if m else None


def _generate_po_token(video_id: str) -> str | None:
    try:
        body = json.dumps({"content_binding": video_id}).encode("utf-8")
        req = urllib.request.Request(
            "http://127.0.0.1:4416/get_pot", data=body,
            headers={"Content-Type": "application/json"}, method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        token = data.get("poToken")
        if token:
            log.info("POT generated for %s", video_id)
        return token
    except Exception as exc:
        log.warning("POT generation failed: %s", exc)
        return None


def _client_fallbacks(url: str) -> list[dict | None]:
    attempts: list[dict | None] = [None]
    video_id = _extract_video_id(url)
    token = _generate_po_token(video_id) if video_id else None
    if token:
        attempts.append({
            "youtube": {"player_client": ["web_safari"], "po_token": [f"web_safari.gvs+{token}"]},
        })
    attempts.extend([
        {"youtube": {"player_client": ["android"]}},
        {"youtube": {"player_client": ["tv", "web_embedded"]}},
        {"youtube": {"player_client": ["web_safari"]}},
        {"youtube": {"player_client": ["ios"]}},
        {"youtube": {"player_client": ["tv_embedded", "mweb"]}},
    ])
    return attempts


def _extract_with_fallback(url: str, download: bool, opts: dict):
    last = None
    for client_opts in _client_fallbacks(url):
        try:
            merged = {**opts}
            if client_opts:
                merged["extractor_args"] = client_opts
            return _extract(url, download, merged)
        except Exception as exc:
            last = exc
            if not _is_bot_block(_clean(str(exc))):
                raise
    raise last


class DebugReq(BaseModel):
    url: str
    client: str | None = None


class FetchReq(BaseModel):
    url: str


@app.post("/api/fetchcheck")
def api_fetchcheck(req: FetchReq):
    try:
        r = urllib.request.urlopen(
            urllib.request.Request(req.url, headers={"User-Agent": "yt-clip/1.0"}),
            timeout=25,
        )
        data = r.read()
        head = data[:120].decode("utf-8", errors="replace")
        return {
            "url": req.url,
            "bytes": len(data),
            "head": head,
            "has_sid": b"\tSID\t" in data,
            "has_hsid": b"\tHSID\t" in data,
        }
    except Exception as exc:
        return {"url": req.url, "error": str(exc)}


@app.get("/api/potcheck")
def api_potcheck(client: str | None = None, mode: str = "plain", use_cookies: int = 1, video: str = "ZublqaW3R8Y"):
    client = client or "web_safari"
    results: dict = {"client": client, "mode": mode, "use_cookies": bool(use_cookies)}
    token = None
    try:
        payload: dict = {"content_binding": video}
        if mode in ("noinnertube",):
            payload["disable_innertube"] = True
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            "http://127.0.0.1:4416/get_pot", data=body,
            headers={"Content-Type": "application/json"}, method="POST",
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        token = data.get("poToken")
        results["pot_direct"] = "ok" if token else "no token"
    except Exception as exc:
        results["pot_direct"] = f"error: {exc}"
    args = [f"youtube:player_client={client}"]
    if token:
        args.append(f"youtube:po_token={client}.gvs+{token}")
    if mode in ("noinnertube",):
        args.append("youtubepot-bgutilhttp:disable_innertube=1")
    cmd = [
        sys.executable, "-m", "yt_dlp", "-v", "--skip-download",
        "-o", "NUL" if os.name == "nt" else "/dev/null",
        "--extractor-args", ";".join(args),
        f"https://www.youtube.com/watch?v={video}",
    ]
    if use_cookies and COOKIES_FILE.is_file():
        cmd.insert(7, "--cookies")
        cmd.insert(8, str(COOKIES_FILE))
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=150)
    except Exception as exc:
        return {**results, "ok": False, "error": f"run failed: {exc}"}
    out = r.stdout + r.stderr
    lines = [
        line for line in out.splitlines()
        if any(p in line for p in (
            "PO Token Providers", "Generating a", "Retrieved a", "from config",
            "Sign in to confirm", "Missing required", "ERROR",
        ))
    ]
    results["returncode"] = r.returncode
    results["lines"] = lines[-30:]
    results["ok"] = "Sign in to confirm" not in out and "ERROR" not in out
    return results


@app.get("/api/diag")
def api_diag():
    info = {}
    info["build"] = "v13-pot"
    info["cookies_exists"] = COOKIES_FILE.is_file()
    info["cookies_bytes"] = COOKIES_FILE.stat().st_size if COOKIES_FILE.is_file() else None
    info["cookies_sha"] = (
        hashlib.sha256(COOKIES_FILE.read_bytes()).hexdigest()[:16]
        if COOKIES_FILE.is_file() else None
    )
    if COOKIES_FILE.is_file():
        names = []
        for line in COOKIES_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
            parts = line.split("\t")
            if len(parts) >= 6 and parts[0].strip() and not parts[0].startswith("#"):
                names.append(parts[5])
        info["cookies_count"] = len(names)
        info["cookies_names"] = names
    info["cookies_fetched_at"] = _cookies_fetched_at
    info["cookies_source"] = _cookies_source
    info["cookies_blob_sha"] = COOKIES_BLOB_SHA
    info["has_account_cookies"] = COOKIES_FILE.is_file() and (
        b"\tSID\t" in COOKIES_FILE.read_bytes() or b"\tHSID\t" in COOKIES_FILE.read_bytes()
    )
    try:
        r = subprocess.run(["deno", "--version"], capture_output=True, text=True, timeout=15)
        info["deno"] = r.stdout.splitlines()[0] if r.returncode == 0 else r.stderr[:120]
    except Exception as exc:
        info["deno"] = f"err: {exc}"
    try:
        from yt_dlp.version import __version__
        info["ytdlp"] = __version__
    except Exception:
        info["ytdlp"] = "?"
    info["pot_bin"] = shutil.which("bgutil-pot")
    try:
        r = urllib.request.urlopen("http://127.0.0.1:4416/ping", timeout=5)
        info["pot_ping"] = r.read().decode("utf-8", errors="replace")
    except Exception as exc:
        info["pot_ping"] = f"err: {exc}"
    info["pot_plugin"] = Path(
        "/usr/local/lib/python3.12/site-packages/yt_dlp_plugins/extractor/getpot_bgutil_http.py"
    ).is_file()
    return info


@app.post("/api/debug")
def api_debug(req: DebugReq):
    opts = {"format": "best"}
    if req.client:
        opts["extractor_args"] = {"youtube": {"player_client": [req.client]}}
    try:
        info = _extract(req.url, False, opts)
        q = _format_catalog(info)
        return {
            "ok": True,
            "title": info.get("title"),
            "heights": [x["height"] for x in q["video"]],
            "audio": q["audio"],
        }
    except Exception as exc:
        return {"ok": False, "error": _clean(str(exc))}


@app.post("/api/info")
def api_info(req: InfoReq):
    try:
        info = _extract_with_fallback(req.url, download=False, opts={"format": "best"})
    except Exception as exc:
        log.error("info failed: %s", exc)
        raise HTTPException(status_code=400, detail=f"تعذر قراءة الفيديو: {_clean(str(exc))}")
    return {
        "id": info.get("id"),
        "title": info.get("title"),
        "duration": info.get("duration") or 0,
        "thumbnail": info.get("thumbnail"),
        "webpage_url": info.get("webpage_url"),
        "qualities": _format_catalog(info),
    }


def _run_ffmpeg(args: list[str], tid: str) -> None:
    log.info("ffmpeg %s", " ".join(args))
    proc = subprocess.run(
        [FFMPEG, "-y", *args], capture_output=True, text=True,
    )
    if proc.returncode != 0:
        log.error("ffmpeg stderr: %s", proc.stderr[-2000:])
        raise RuntimeError(f"فشل معالجة الفيديو (ffmpeg)")


def _progress_hook(tid: str, phase: str):
    def hook(d: dict) -> None:
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            if total:
                pct = min(90.0, 100.0 * d.get("downloaded_bytes", 0) / total)
                store.update(tid, progress=pct)
        elif d.get("status") == "finished":
            store.update(tid, progress=90.0, phase=phase)
    return hook


def _ydl_download(base: dict, dl_opts: dict, url: str) -> None:
    _refresh_cookies()
    last = None
    for client_opts in _client_fallbacks(url):
        try:
            merged = {**dl_opts}
            if client_opts:
                merged["extractor_args"] = client_opts
            with yt_dlp.YoutubeDL({**base, **merged}) as ydl:
                ydl.download([url])
            return
        except Exception as exc:
            last = exc
            if not _is_bot_block(_clean(str(exc))):
                raise
    raise last


def run_task(tid: str, url: str, fmt: str, quality: int | None, start: float | None, end: float | None) -> None:
    store.update(tid, status="running", phase="downloading")
    workdir = DOWNLOAD_DIR / tid
    try:
        workdir.mkdir(exist_ok=True)
        is_clip = start is not None and end is not None and end > start

        base = _ydl_base()
        base["outtmpl"] = str(workdir / "%(id)s.%(ext)s")

        if fmt == "mp3":
            dl_opts = {
                "format": "bestaudio/best",
                "extractaudio": True,
                "audioformat": "mp3",
                "audioquality": 320,
                "postprocessor_args": ["-b:a", "320k", "-ar", "48000"],
                "progress_hooks": [_progress_hook(tid, "extracting")],
            }
        else:
            sel = f"bv*[height<={quality}]+ba/b[height<={quality}]/b" if quality else "bv*+ba/b"
            dl_opts = {
                "format": sel,
                "progress_hooks": [_progress_hook(tid, "downloading")],
            }

        use_sections = is_clip and fmt == "mp4"
        sections_ok = False
        if use_sections:
            dl_opts["download_ranges"] = lambda info_dict, ydl: [{"start_time": start, "end_time": end}]
            try:
                _ydl_download(base, dl_opts, url)
                sections_ok = True
            except Exception:
                log.warning("task %s: download_ranges failed, falling back to full download", tid)
                dl_opts.pop("download_ranges", None)
                _ydl_download(base, dl_opts, url)
        else:
            _ydl_download(base, dl_opts, url)

        produced = None
        for f in workdir.iterdir():
            if f.is_file() and f.suffix.lower() in (".mp4", ".webm", ".mkv", ".m4a", ".mp3", ".opus"):
                produced = f
                break
        if produced is None:
            raise RuntimeError("لم يتم إنتاج ملف")

        info = _extract_with_fallback(url, download=False, opts={"format": "best"})
        base_name = safe_name(info.get("title") or tid)

        if fmt == "mp3":
            if is_clip:
                out = workdir / f"{base_name} - clip.mp3"
                _run_ffmpeg([
                    "-ss", f"{start:.2f}", "-i", str(produced), "-to", f"{end - start:.2f}",
                    "-codec:a", "libmp3lame", "-b:a", "320k", str(out),
                ], tid)
                produced = out
            else:
                target = workdir / f"{base_name}.mp3"
                if produced.suffix.lower() != ".mp3":
                    _run_ffmpeg(["-i", str(produced), "-codec:a", "libmp3lame", "-b:a", "320k", str(target)], tid)
                    produced = target
                else:
                    produced.rename(target)
                    produced = target
        else:
            if is_clip and not sections_ok:
                out = workdir / f"{base_name} - clip.mp4"
                _run_ffmpeg([
                    "-ss", f"{start:.2f}", "-i", str(produced), "-to", f"{end - start:.2f}",
                    "-c", "copy", "-avoid_negative_ts", "make_zero", str(out),
                ], tid)
                produced = out
            if produced.suffix.lower() != ".mp4":
                out = workdir / f"{base_name}.mp4"
                _run_ffmpeg(["-i", str(produced), "-c", "copy", str(out)], tid)
                produced = out

        for f in workdir.iterdir():
            if f.is_file() and f != produced:
                f.unlink(missing_ok=True)

        store.update(tid, status="ready", phase="done", progress=100.0, filename=produced.name)
        log.info("task %s ready: %s", tid, produced.name)
    except Exception as exc:
        log.error("task %s failed: %s", tid, exc)
        store.update(tid, status="error", phase="error", error=_clean(str(exc)))
        shutil.rmtree(workdir, ignore_errors=True)


@app.post("/api/process")
def api_process(req: ProcessReq):
    if req.format not in ("mp4", "mp3"):
        raise HTTPException(status_code=400, detail="صيغة غير مدعومة")
    tid = store.create()
    threading.Thread(target=run_task, args=(tid, req.url, req.format, req.quality, req.start, req.end), daemon=True).start()
    return {"task_id": tid}


@app.get("/api/status/{tid}")
def api_status(tid: str):
    task = store.get(tid)
    if task is None:
        raise HTTPException(status_code=404, detail="المهمة غير موجودة")
    resp = dict(task)
    if task.get("status") == "ready":
        resp["download_url"] = f"/api/download/{tid}"
    return resp


@app.get("/api/download/{tid}")
def api_download(tid: str):
    task = store.get(tid)
    if task is None or task.get("status") != "ready":
        raise HTTPException(status_code=404, detail="الملف غير جاهز")
    path = DOWNLOAD_DIR / tid / task["filename"]
    if not path.is_file():
        raise HTTPException(status_code=404, detail="الملف غير موجود")
    media_type = "audio/mpeg" if task["filename"].lower().endswith(".mp3") else "video/mp4"
    return FileResponse(path, media_type=media_type, filename=task["filename"])
