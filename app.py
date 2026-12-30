import base64
import datetime
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

import yt_dlp
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.responses import RedirectResponse
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("vlclip")

BASE_DIR = Path(__file__).resolve().parent
DOWNLOAD_DIR = BASE_DIR / "downloads"
STATIC_DIR = BASE_DIR / "static"
DATA_DIR = BASE_DIR / "data"
DOWNLOAD_DIR.mkdir(exist_ok=True)
DATA_DIR.mkdir(exist_ok=True)

TASK_TTL_SECONDS = 60 * 60          # keep finished/failed task files for 1 hour
MAX_CONCURRENT_TASKS = 3            # protect the server from too many parallel ffmpeg/yt-dlp jobs
MAX_URL_LENGTH = 2048
MAX_QUALITY = 4320
MEDIA_EXTS = (".mp4", ".webm", ".mkv", ".m4a", ".mp3", ".opus", ".mov")
YOUTUBE_HOSTS = {
    "youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
    "youtu.be", "www.youtu.be", "youtube-nocookie.com", "www.youtube-nocookie.com",
}
SUPPORTED_HOSTS = YOUTUBE_HOSTS | {
    # Instagram
    "instagram.com", "www.instagram.com", "m.instagram.com", "instagr.am", "www.instagr.am",
    # TikTok
    "tiktok.com", "www.tiktok.com", "m.tiktok.com", "vm.tiktok.com", "vt.tiktok.com",
    # Facebook
    "facebook.com", "www.facebook.com", "m.facebook.com", "web.facebook.com",
    "mbasic.facebook.com", "fb.watch", "fb.com", "www.fb.com",
    # X / Twitter
    "twitter.com", "www.twitter.com", "mobile.twitter.com", "x.com", "www.x.com", "mobile.x.com", "t.co",
    # Snapchat
    "snapchat.com", "www.snapchat.com", "story.snapchat.com",
    # Reddit
    "reddit.com", "www.reddit.com", "old.reddit.com", "m.reddit.com", "redd.it",
    # Pinterest
    "pinterest.com", "www.pinterest.com", "pin.it",
    # Vimeo / Dailymotion / Twitch
    "vimeo.com", "www.vimeo.com", "player.vimeo.com",
    "dailymotion.com", "www.dailymotion.com", "dai.ly",
    "twitch.tv", "www.twitch.tv", "clips.twitch.tv", "m.twitch.tv",
}
SUPPORTED_SITES_AR = "يوتيوب، إنستغرام، تيك توك، فيسبوك، X (تويتر)، سناب شات، ريديت، بينترست، فيميو، ديلي موشن، تويتش"

app = FastAPI(title="VL CLIP", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def index():
    return RedirectResponse("/static/index.html")


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return RedirectResponse("/static/img/favicon.svg")


@app.get("/api/health")
def api_health():
    return {"ok": True}


# Fast server-side background removal: tiny 4.4MB u2netp ONNX baked into the Docker image.
# Only onnxruntime + Pillow + numpy (no rembg/opencv/scipy) so it stays light on Render Free.
# Runs in FastAPI's threadpool so the event loop / healthcheck is never blocked.
_bg_lock = threading.Lock()
_bg_session = None


def _get_bg_session():
    global _bg_session
    with _bg_lock:
        if _bg_session is None:
            import onnxruntime as ort
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 1
            opts.inter_op_num_threads = 1
            model_path = BASE_DIR / "models" / "u2netp.onnx"
            if not model_path.is_file():
                raise RuntimeError("background-removal model missing")
            log.info("loading u2netp onnx model")
            _bg_session = ort.InferenceSession(
                str(model_path), sess_options=opts, providers=["CPUExecutionProvider"]
            )
        return _bg_session


def _remove_bg_sync(data: bytes) -> bytes:
    from io import BytesIO
    import numpy as np
    from PIL import Image

    with Image.open(BytesIO(data)) as im:
        im.load()
        if max(im.size) > 1600:
            im.thumbnail((1600, 1600))
        orig = im.convert("RGBA")
        rgb = orig.convert("RGB").resize((320, 320), Image.Resampling.LANCZOS)
        arr = np.asarray(rgb, dtype=np.float32) / 255.0
        mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
        std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
        inp = ((arr - mean) / std).transpose(2, 0, 1)[None]
        sess = _get_bg_session()
        pred = sess.run(None, {sess.get_inputs()[0].name: inp})[0][0, 0]
        pred = (pred - float(pred.min())) / (float(pred.max()) - float(pred.min()) + 1e-8)
        mask = Image.fromarray((np.clip(pred, 0, 1) * 255).astype("uint8"), mode="L")
        mask = mask.resize(orig.size, Image.Resampling.LANCZOS)
        orig.putalpha(mask)
        buf = BytesIO()
        orig.save(buf, format="PNG")
        return buf.getvalue()


@app.post("/api/remove-bg")
def api_remove_bg(file: UploadFile = File(...)):
    data = file.file.read(12 * 1024 * 1024 + 1)
    if not data:
        raise HTTPException(status_code=400, detail="الصورة فارغة")
    if len(data) > 12 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="الصورة كبيرة جداً (الحد 12MB)")
    try:
        out = _remove_bg_sync(data)
        return Response(content=out, media_type="image/png", headers={"Cache-Control": "no-store"})
    except HTTPException:
        raise
    except Exception as exc:
        log.error("remove-bg failed: %s", exc)
        raise HTTPException(status_code=500, detail="تعذرت إزالة الخلفية على الخادم")


def _find_ffmpeg() -> str | None:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    wg = Path.home() / "AppData/Local/Microsoft/WinGet/Packages"
    for p in sorted(wg.glob("Gyan.FFmpeg*/**/ffmpeg.exe"), reverse=True):
        return str(p)
    return None


_ffmpeg_lock = threading.Lock()
_ffmpeg_path: str | None = None
_ffmpeg_checked = False


def get_ffmpeg() -> str:
    """Locate ffmpeg lazily so the site still works (info/images/contact) if it is missing."""
    global _ffmpeg_path, _ffmpeg_checked
    with _ffmpeg_lock:
        if not _ffmpeg_checked:
            _ffmpeg_path = _find_ffmpeg()
            _ffmpeg_checked = True
            if _ffmpeg_path:
                os.environ["PATH"] = str(Path(_ffmpeg_path).parent) + os.pathsep + os.environ.get("PATH", "")
                log.info("ffmpeg: %s", _ffmpeg_path)
            else:
                log.warning("ffmpeg not found in PATH or WinGet packages")
        if not _ffmpeg_path:
            raise RuntimeError("ffmpeg غير متوفر على الخادم")
        return _ffmpeg_path


# ---------------------------------------------------------------- cookies ---

def _looks_like_netscape(data: bytes) -> bool:
    if not data:
        return False
    if data.lstrip().startswith(b"# Netscape") or data.lstrip().startswith(b"# HTTP Cookie File"):
        return True
    for line in data.split(b"\n"):
        parts = line.split(b"\t")
        if len(parts) >= 7 and parts[0] and not parts[0].startswith(b"#") and b"youtube" in parts[0]:
            return True
    return False


def _resolve_cookies_file() -> str | None:
    """Cookies are optional. Prefer env-provided content, then secret file, then local cookies.txt."""
    env_content = os.environ.get("YT_COOKIES", "").strip()
    if env_content:
        raw = env_content.encode("utf-8")
        if not _looks_like_netscape(raw):
            try:
                decoded = base64.b64decode(env_content)
                if _looks_like_netscape(decoded):
                    raw = decoded
            except Exception:
                pass
        if _looks_like_netscape(raw):
            target = DATA_DIR / "cookies.env.txt"
            target.write_bytes(raw)
            try:
                lines = raw.decode("utf-8", errors="replace").splitlines()
                yt = [ln for ln in lines if "\tyoutube." in ln or ln.endswith("\t.youtube.com")]
                log.info("YT_COOKIES decoded: %s bytes, %s lines, %s youtube entries", len(raw), len(lines), len(yt))
            except Exception:
                pass
            return str(target)
        log.warning("YT_COOKIES does not contain a valid Netscape cookies file")

    candidates = [
        os.environ.get("YT_COOKIES_FILE"),
        "/etc/secrets/cookies.txt",
        str(BASE_DIR / "cookies.txt"),
    ]
    for candidate in candidates:
        if not candidate:
            continue
        path = Path(candidate)
        try:
            if path.is_file() and _looks_like_netscape(path.read_bytes()):
                return str(path)
        except OSError:
            continue
    return None


COOKIES_FILE = _resolve_cookies_file()
if COOKIES_FILE:
    log.info("cookies: %s", COOKIES_FILE)
else:
    log.info("cookies: none (running without account cookies)")

try:
    _deno_path = shutil.which("deno")
    _deno_ver = ""
    if _deno_path:
        _deno_ver = subprocess.run([_deno_path, "--version"], capture_output=True, text=True,
                                   timeout=10).stdout.splitlines()[0]
    log.info("yt-dlp %s; deno=%s (%s)", getattr(yt_dlp.version, "__version__", "?"),
             _deno_path or "NOT FOUND", _deno_ver or "n/a")
except Exception as _exc:  # diagnostics must never prevent startup
    log.warning("runtime diagnostics failed: %s", _exc)


# ------------------------------------------------------------- yt-dlp glue ---

POT_URL = os.environ.get("POT_URL", "http://127.0.0.1:4416").rstrip("/")
_pot_lock = threading.Lock()
_pot_state: dict = {"checked_at": 0.0, "available": False}


def _pot_available() -> bool:
    now = time.time()
    with _pot_lock:
        if now - _pot_state["checked_at"] < 30:
            return bool(_pot_state["available"])
    available = False
    try:
        with urllib.request.urlopen(f"{POT_URL}/ping", timeout=2) as resp:
            available = resp.status == 200
    except Exception:
        available = False
    with _pot_lock:
        _pot_state["checked_at"] = now
        _pot_state["available"] = available
    return available


def _generate_po_token(video_id: str) -> str | None:
    if not _pot_available():
        return None
    try:
        body = json.dumps({"content_binding": video_id}).encode("utf-8")
        req = urllib.request.Request(
            f"{POT_URL}/get_pot", data=body,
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


_attempt_state = threading.local()


class _YdlLogger:
    """Routes yt-dlp warnings/debug details into the app log to diagnose failures."""

    DEBUG_KEYS = ("jsc", "ejs", "challenge", "pot", "po token", "runtime", "player", "format", "error")

    def debug(self, msg: str) -> None:
        text = str(msg)
        if text.startswith("[debug] "):
            text = text[8:]
            if any(k in text.lower() for k in self.DEBUG_KEYS):
                log.info("yt-dlp debug: %s", text[:300])

    def warning(self, msg: str) -> None:
        text = str(msg)
        low = text.lower()
        if "too many requests" in low or "429" in low or "403: forbidden" in low:
            _attempt_state.ip_blocked = True
        log.warning("yt-dlp: %s", text[:300])

    def error(self, msg: str) -> None:
        # Errors are already logged by the callers with full context.
        pass


def _ydl_base() -> dict:
    opts: dict = {
        "quiet": True,
        "no_warnings": False,
        "noplaylist": True,
        "merge_output_format": "mp4",
        "outtmpl": str(DOWNLOAD_DIR / "%(id)s" / "%(id)s.%(ext)s"),
        "remote_components": ["ejs:github"],
        "logger": _YdlLogger(),
    }
    ffmpeg = _find_ffmpeg()
    if ffmpeg:
        opts["ffmpeg_location"] = str(Path(ffmpeg).parent)
    if COOKIES_FILE:
        opts["cookiefile"] = COOKIES_FILE
    proxy = (os.environ.get("YT_PROXY") or "").strip()
    if proxy:
        opts["proxy"] = proxy
    return opts


ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _clean(msg: str) -> str:
    return ANSI_RE.sub("", msg or "").strip()


def _is_bot_block(msg: str) -> bool:
    m = (msg or "").lower()
    return "sign in to confirm" in m or "not a bot" in m or "bot check" in m


def _is_retryable(msg: str) -> bool:
    """Errors that may be specific to one YouTube player client; try the next client."""
    m = (msg or "").lower()
    return (
        _is_bot_block(m)
        or "failed to extract any player response" in m
        or "no video formats found" in m
        or "unable to extract" in m
        or "requested format is not available" in m
        or "too many requests" in m
        or "429" in m
        or "403" in m
        or "forbidden" in m
    )


def _friendly_error(exc: Exception) -> str:
    msg = _clean(str(exc))
    msg = re.sub(r"^ERROR:\s*", "", msg)
    if _is_bot_block(msg):
        return "يوتيوب رفض الطلب (تحقق بشري). حاول مرة أخرى بعد قليل أو جرّب فيديو آخر."
    lower = msg.lower()
    if "private video" in lower:
        return "الفيديو خاص ولا يمكن تحميله."
    if "no video found" in lower or "no media found" in lower:
        return "لم يتم العثور على فيديو في هذا الرابط (قد يكون خاصاً أو محذوفاً أو يتطلب تسجيل الدخول)."
    if "failed to extract any player response" in lower:
        return "تعذر جلب الفيديو من يوتيوب حالياً. قد يكون الفيديو محذوفاً أو خاصاً، أو أن يوتيوب رفض الطلب من السيرفر. جرّب رابطاً آخر أو أعد المحاولة بعد قليل."
    if "unavailable" in lower or "removed" in lower or "does not exist" in lower or "not found" in lower or "404" in lower:
        return "الفيديو غير متاح (ربما محذوف أو خاص)."
    if "login required" in lower or "sign in" in lower or "logged-in" in lower or "cookies" in lower or "login" in lower:
        return "هذا المحتوى يتطلب تسجيل الدخول. جرّب رابطاً عاماً أو أضف كوكيز الحساب على الخادم."
    if "unsupported url" in lower:
        return "الموقع غير مدعوم أو الرابط غير صحيح."
    if "403" in lower or "forbidden" in lower:
        return "الموقع رفض الطلب (403). حاول مرة أخرى بعد قليل أو جرّب رابطاً آخر."
    if "age" in lower and "confirm" in lower:
        return "الفيديو مقيّد بالعمر ويتطلب تسجيل الدخول."
    return msg[:500]


def _extract_video_id(url: str) -> str | None:
    m = re.search(r"[?&]v=([\w-]{11})", url) or re.search(r"youtu\.be/([\w-]{11})", url)
    if not m:
        m = re.search(r"/(?:shorts|embed|live)/([\w-]{11})", url)
    return m.group(1) if m else None


def _is_youtube_url(url: str) -> bool:
    try:
        return (urllib.parse.urlparse(url).hostname or "").lower() in YOUTUBE_HOSTS
    except ValueError:
        return False


WARP_ENABLED = (os.environ.get("DISABLE_WARP") or "").strip().lower() not in ("1", "true", "yes")
WARP_PROXY = (os.environ.get("WARP_PROXY") or "socks5h://127.0.0.1:1086").strip()
_warp_state: dict = {"checked_at": 0.0, "available": False, "logged": None}


def _explicit_proxy() -> str:
    return (os.environ.get("YT_PROXY") or "").strip()


def _warp_proxy() -> str | None:
    """Local Cloudflare WARP SOCKS5 proxy (started by start.sh), if reachable."""
    if not WARP_ENABLED or _explicit_proxy():
        return None
    now = time.time()
    if now - _warp_state["checked_at"] > 20:
        host, port = "127.0.0.1", 1086
        try:
            parsed = urllib.parse.urlparse(WARP_PROXY)
            host = parsed.hostname or host
            port = parsed.port or port
        except ValueError:
            pass
        ok = False
        try:
            with socket.create_connection((host, port), timeout=0.6):
                ok = True
        except OSError:
            ok = False
        _warp_state["checked_at"] = now
        _warp_state["available"] = ok
        if ok != _warp_state["logged"]:
            _warp_state["logged"] = ok
            log.info("WARP proxy %s: %s", WARP_PROXY, "available" if ok else "unavailable")
    return WARP_PROXY if _warp_state["available"] else None


def _rotate_tor_exit() -> bool:
    """Ask the local Tor control port for a fresh exit circuit (SIGNAL NEWNYM)."""
    try:
        with socket.create_connection(("127.0.0.1", 9051), timeout=2) as sock:
            sock.sendall(b"AUTHENTICATE\r\nSIGNAL NEWNYM\r\nQUIT\r\n")
            response = sock.recv(4096).decode("ascii", errors="replace")
        if "250" in response:
            log.info("Tor: switched to a fresh exit circuit")
            return True
        log.warning("Tor control answered: %s", response[:120])
    except OSError as exc:
        log.warning("Tor control rotation failed: %s", exc)
    return False


def _attempt_plan(url: str) -> list[tuple[dict | None, bool, str | None, bool]]:
    """Ordered (extractor_args, use_cookies, proxy, rotate_exit) attempts.

    Render's datacenter IP is blocked by YouTube (HTTP 429/403), so YouTube traffic
    goes through the local Tor SOCKS5 tunnel when available. YouTube often bot-checks
    anonymous Tor exits, so we rotate the Tor exit circuit and also try the logged-in
    cookies with a PO Token over Tor (HTTPS keeps the cookies hidden from the exit).
    Without Tor the direct connection is used: cookie clients first, then anonymous.
    """
    if not _is_youtube_url(url):
        return [(None, True, None, False)]
    video_id = _extract_video_id(url)
    local_proxy = _warp_proxy()
    token = _generate_po_token(video_id) if video_id else None
    pot_arg = [f"web_safari.gvs+{token}"] if token else None
    if local_proxy:
        attempts: list[tuple[dict | None, bool, str | None, bool]] = []
        clients = ("web_safari", "visionos", "android_vr", "tv")
        for idx, client in enumerate(clients):
            rotate = idx > 0
            if COOKIES_FILE:
                yt_args: dict = {"player_client": ["web_safari"]}
                if pot_arg:
                    yt_args["po_token"] = pot_arg
                attempts.append(({"youtube": yt_args}, True, local_proxy, rotate))
            attempts.append(({"youtube": {"player_client": [client]}}, False, local_proxy, rotate))
        return attempts
    attempts = [(None, bool(COOKIES_FILE), None, False)]
    if token and COOKIES_FILE:
        attempts.append((
            {"youtube": {"player_client": ["web_safari"], "po_token": pot_arg}},
            True,
            None,
            False,
        ))
    if COOKIES_FILE:
        log.info("all cookie-based YouTube attempts failed for %s, retrying anonymously", video_id)
    for client in ("visionos", "android_vr", "tv", "web_safari", "ios", "mweb"):
        attempts.append(({"youtube": {"player_client": [client]}}, False, None, False))
    return attempts


def _extract(url: str, download: bool, opts: dict):
    with yt_dlp.YoutubeDL({**_ydl_base(), **opts}) as ydl:
        return ydl.extract_info(url, download=download)


def _extract_with_fallback(url: str, download: bool, opts: dict):
    last: Exception | None = None
    for client_opts, use_cookies, proxy, rotate in _attempt_plan(url):
        if rotate and proxy:
            _rotate_tor_exit()
        try:
            merged = {**opts}
            if client_opts:
                merged["extractor_args"] = client_opts
            youtube = _is_youtube_url(url)
            if youtube:
                merged.setdefault("extractor_retries", 0)
            if not use_cookies:
                merged["cookiefile"] = None
            if proxy:
                merged["proxy"] = proxy
            _attempt_state.ip_blocked = False
            return _extract(url, download, merged)
        except Exception as exc:
            last = exc
            short = _clean(str(exc)).splitlines()[0][:160] if _clean(str(exc)) else type(exc).__name__
            log.warning("extract attempt failed (%s, cookies=%s, proxy=%s): %s", client_opts, use_cookies, bool(proxy), short)
            if not _is_retryable(_clean(str(exc))):
                raise
            if youtube and not proxy and getattr(_attempt_state, "ip_blocked", False):
                log.warning("YouTube is blocking this IP (HTTP 429/403); stopping further attempts")
                break
    raise last if last else RuntimeError("تعذر جلب الفيديو")


def _ydl_download(base: dict, dl_opts: dict, url: str) -> None:
    last: Exception | None = None
    for client_opts, use_cookies, proxy, rotate in _attempt_plan(url):
        if rotate and proxy:
            _rotate_tor_exit()
        try:
            merged = {**dl_opts}
            if client_opts:
                merged["extractor_args"] = client_opts
            youtube = _is_youtube_url(url)
            if youtube:
                merged.setdefault("extractor_retries", 0)
            if not use_cookies:
                merged["cookiefile"] = None
            if proxy:
                merged["proxy"] = proxy
            _attempt_state.ip_blocked = False
            with yt_dlp.YoutubeDL({**base, **merged}) as ydl:
                ydl.download([url])
            return
        except Exception as exc:
            last = exc
            log.warning("download attempt failed (%s, cookies=%s, proxy=%s): %s", client_opts, use_cookies, bool(proxy), _clean(str(exc))[:160])
            if not _is_retryable(_clean(str(exc))):
                raise
            if youtube and not proxy and getattr(_attempt_state, "ip_blocked", False):
                log.warning("YouTube is blocking this IP (HTTP 429/403); stopping further attempts")
                break
    raise last if last else RuntimeError("تعذر تحميل الفيديو")


# -------------------------------------------------------------- validation ---

def validate_url(url: str) -> str:
    """Validate that the URL belongs to a supported social-media site (blocks SSRF to arbitrary hosts)."""
    url = (url or "").strip()
    if not url or len(url) > MAX_URL_LENGTH:
        raise HTTPException(status_code=400, detail="الرابط غير صالح")
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        raise HTTPException(status_code=400, detail="الرابط غير صالح")
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or host not in SUPPORTED_HOSTS:
        raise HTTPException(status_code=400, detail=f"الرابط غير مدعوم. المواقع المدعومة: {SUPPORTED_SITES_AR}")
    return url


def _format_catalog(info: dict) -> dict:
    formats = info.get("formats") or []
    heights: dict[int, dict] = {}
    for f in formats:
        v = f.get("vcodec")
        h = f.get("height")
        if not h or not v or v == "none":
            continue
        if f.get("ext") not in ("mp4", "webm", "mkv", "mov"):
            continue
        cur = heights.get(h)
        if cur is None or (f.get("ext") == "mp4" and cur["ext"] != "mp4") or (
            f.get("ext") == cur["ext"] and (f.get("fps") or 0) > (cur.get("fps") or 0)
        ):
            heights[h] = {"height": h, "fps": f.get("fps"), "ext": f.get("ext")}
    # Show MP3 only when at least one format actually has an audio stream.
    # (e.g. anonymous Instagram often returns silent video-only formats; adding cookies may expose audio)
    audio = any(f.get("acodec") != "none" for f in formats) if formats else False
    return {"video": sorted(heights.values(), key=lambda x: -x["height"]), "audio": audio}


def safe_name(title: str, max_len: int = 80) -> str:
    clean = re.sub(r"[^\w\s\u0600-\u06FF-]", "", title or "")
    clean = re.sub(r"\s+", "_", clean).strip("_. ")
    if not clean:
        clean = "video"
    if clean.upper() in {"CON", "PRN", "AUX", "NUL"} or re.fullmatch(r"(COM|LPT)\d", clean.upper()):
        clean = f"video_{clean}"
    return clean[:max_len]


# ------------------------------------------------------------------- tasks ---

TASKS_FILE = DATA_DIR / "tasks.json"


class TaskStore:
    def __init__(self) -> None:
        self._tasks: dict[str, dict] = {}
        self._lock = threading.Lock()

    def _save(self) -> None:
        try:
            tmp = TASKS_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._tasks, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, TASKS_FILE)
        except Exception as exc:
            log.warning("could not persist tasks: %s", exc)

    def load(self) -> None:
        if not TASKS_FILE.exists():
            return
        try:
            raw = json.loads(TASKS_FILE.read_text(encoding="utf-8"))
        except Exception as exc:
            log.warning("could not load tasks: %s", exc)
            return
        now = time.time()
        with self._lock:
            for tid, task in raw.items():
                if not isinstance(task, dict) or not re.fullmatch(r"[0-9a-f]{12}", tid):
                    continue
                if now - task.get("_updated", 0) > TASK_TTL_SECONDS:
                    continue
                # Only completed tasks with an intact file survive a restart.
                if task.get("status") == "ready" and task.get("filename"):
                    if (DOWNLOAD_DIR / tid / task["filename"]).is_file():
                        self._tasks[tid] = task
            self._save()
        log.info("restored %d ready task(s) from disk", len(self._tasks))

    def create(self) -> str:
        tid = uuid.uuid4().hex[:12]
        now = time.time()
        with self._lock:
            self._tasks[tid] = {
                "id": tid, "status": "queued", "phase": "queued",
                "progress": 0.0, "error": None, "filename": None,
                "_created": now, "_updated": now,
            }
            self._save()
        return tid

    def get(self, tid: str) -> dict | None:
        with self._lock:
            task = self._tasks.get(tid)
            return dict(task) if task is not None else None

    def update(self, tid: str, **kwargs) -> None:
        with self._lock:
            if tid in self._tasks:
                self._tasks[tid].update(kwargs)
                self._tasks[tid]["_updated"] = time.time()
                self._save()

    def cleanup(self, ttl: float = TASK_TTL_SECONDS) -> None:
        now = time.time()
        expired: list[str] = []
        with self._lock:
            for tid, task in self._tasks.items():
                if now - task["_updated"] > ttl:
                    expired.append(tid)
            for tid in expired:
                self._tasks.pop(tid, None)
            self._save()
        for tid in expired:
            shutil.rmtree(DOWNLOAD_DIR / tid, ignore_errors=True)
            log.info("task %s expired and removed", tid)

    def public(self, tid: str) -> dict | None:
        task = self.get(tid)
        if task is None:
            return None
        return {k: v for k, v in task.items() if not k.startswith("_")}


store = TaskStore()
store.load()


def _cleanup_stale_downloads() -> None:
    # Keep files belonging to restored ready tasks; delete all other leftovers.
    keep = set(store._tasks)
    for child in DOWNLOAD_DIR.iterdir():
        if child.is_dir():
            if child.name not in keep:
                shutil.rmtree(child, ignore_errors=True)
        else:
            child.unlink(missing_ok=True)


_cleanup_stale_downloads()
_job_slots = threading.BoundedSemaphore(MAX_CONCURRENT_TASKS)


# --------------------------------------------------------------- API models ---

class ContactReq(BaseModel):
    name: str
    email: str = ""
    message: str


class InfoReq(BaseModel):
    url: str


class ProcessReq(BaseModel):
    url: str
    format: str = "mp4"
    quality: int | None = None
    start: float | None = None
    end: float | None = None


_contact_lock = threading.Lock()


@app.post("/api/contact")
def api_contact(req: ContactReq):
    name = req.name.strip()
    email = req.email.strip()
    message = req.message.strip()
    if not name or not message:
        raise HTTPException(status_code=400, detail="الاسم والرسالة مطلوبان")
    if len(name) > 100 or len(email) > 200 or len(message) > 5000:
        raise HTTPException(status_code=400, detail="بعض الحقول طويلة جداً")
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise HTTPException(status_code=400, detail="البريد الإلكتروني غير صالح")
    entry = {
        "name": name, "email": email, "message": message,
        "at": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    path = DATA_DIR / "messages.json"
    with _contact_lock:
        try:
            data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
            if not isinstance(data, list):
                data = []
        except (json.JSONDecodeError, OSError):
            data = []
        data.append(entry)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    log.info("contact message from %s (%s)", name, email or "-")
    return {"ok": True}


_info_cache: dict[str, tuple[float, dict]] = {}
_info_cache_lock = threading.Lock()


@app.post("/api/info")
def api_info(req: InfoReq):
    url = validate_url(req.url)
    now = time.time()
    with _info_cache_lock:
        hit = _info_cache.get(url)
        if hit and now - hit[0] < 600:
            return hit[1]
    try:
        info = _extract_with_fallback(url, download=False, opts={"format": "bv*+ba/b"})
    except Exception as exc:
        log.error("info failed: %s", exc)
        raise HTTPException(status_code=400, detail=f"تعذر قراءة الفيديو: {_friendly_error(exc)}")
    if info.get("_type") == "playlist":
        # Instagram carousels / multi-video posts can come back as a playlist: use the first item.
        first = next((e for e in (info.get("entries") or []) if e), None)
        if first is None:
            raise HTTPException(status_code=400, detail="لم يتم العثور على فيديو في هذا الرابط")
        info = first
    result = {
        "id": info.get("id"),
        "title": info.get("title"),
        "duration": info.get("duration") or 0,
        "thumbnail": info.get("thumbnail"),
        "webpage_url": info.get("webpage_url"),
        "qualities": _format_catalog(info),
    }
    with _info_cache_lock:
        if len(_info_cache) > 60:
            for k in [k for k, (ts, _) in _info_cache.items() if now - ts > 600][:30]:
                _info_cache.pop(k, None)
        _info_cache[url] = (now, result)
    return result


# --------------------------------------------------------------- processing ---

def _run_ffmpeg(args: list[str]) -> None:
    ffmpeg = get_ffmpeg()
    log.info("ffmpeg %s", " ".join(args))
    proc = subprocess.run([ffmpeg, "-y", "-hide_banner", "-loglevel", "error", *args],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        log.error("ffmpeg stderr: %s", (proc.stderr or "")[-2000:])
        raise RuntimeError("فشل معالجة الفيديو (ffmpeg)")


def _progress_hook(tid: str, phase: str):
    def hook(d: dict) -> None:
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            if total:
                pct = min(90.0, 100.0 * d.get("downloaded_bytes", 0) / total)
                store.update(tid, progress=pct, phase=phase)
        elif d.get("status") == "finished":
            store.update(tid, progress=90.0, phase=phase)
    return hook


def _clear_dir(path: Path) -> None:
    for child in path.iterdir():
        if child.is_dir():
            shutil.rmtree(child, ignore_errors=True)
        else:
            child.unlink(missing_ok=True)


def _find_produced(workdir: Path) -> Path | None:
    files = [
        f for f in workdir.iterdir()
        if f.is_file() and f.suffix.lower() in MEDIA_EXTS and f.stat().st_size > 0
    ]
    if not files:
        return None
    return max(files, key=lambda f: f.stat().st_size)


def run_task(tid: str, url: str, fmt: str, quality: int | None, start: float | None, end: float | None) -> None:
    with _job_slots:
        store.update(tid, status="running", phase="queued")
        workdir = DOWNLOAD_DIR / tid
        try:
            get_ffmpeg()  # fail early with a clear message if ffmpeg is missing
            workdir.mkdir(exist_ok=True)
            is_clip = start is not None and end is not None and end > start

            base = _ydl_base()
            base["outtmpl"] = str(workdir / "%(id)s.%(ext)s")
            title_box: dict = {}

            def _title_hook(d: dict) -> None:
                t = (d.get("info_dict") or {}).get("title")
                if t and not title_box.get("title"):
                    title_box["title"] = t

            if fmt == "mp3":
                dl_opts = {
                    "format": "bestaudio/best",
                    "extractaudio": True,
                    "audioformat": "mp3",
                    "audioquality": 320,
                    "postprocessor_args": ["-b:a", "320k", "-ar", "48000"],
                    "progress_hooks": [_progress_hook(tid, "extracting"), _title_hook],
                }
                # Some sites (e.g. TikTok) serve the audio-only URL from a problematic CDN.
                # Fall back to the best video+audio file and extract MP3 from it.
                try:
                    _ydl_download(base, dl_opts, url)
                except Exception as exc:
                    log.warning("task %s: audio-only download failed (%s), retrying with video+audio", tid, exc)
                    _clear_dir(workdir)
                    dl_opts["format"] = "bv*+ba/b"
                    _ydl_download(base, dl_opts, url)
            else:
                sel = f"bv*[height<={quality}]+ba/b[height<={quality}]/b" if quality else "bv*+ba/b"
                dl_opts = {
                    "format": sel,
                    "progress_hooks": [_progress_hook(tid, "downloading"), _title_hook],
                }

            use_sections = is_clip and fmt == "mp4"
            sections_ok = False
            if use_sections:
                dl_opts["download_ranges"] = lambda info_dict, ydl: [
                    {"start_time": start, "end_time": end}
                ]
                try:
                    _ydl_download(base, dl_opts, url)
                    sections_ok = _find_produced(workdir) is not None
                    if not sections_ok:
                        raise RuntimeError("download_ranges produced no file")
                except Exception as exc:
                    log.warning("task %s: download_ranges failed (%s), falling back to full download", tid, exc)
                    _clear_dir(workdir)
                    dl_opts.pop("download_ranges", None)
                    _ydl_download(base, dl_opts, url)
            else:
                _ydl_download(base, dl_opts, url)

            produced = _find_produced(workdir)
            if produced is None:
                raise RuntimeError("لم يتم إنتاج ملف")

            # Title comes from the download's own info_dict (no extra network round-trip,
            # which on the YouTube Tor tunnel used to add 20-40 seconds to every download).
            title = title_box.get("title") or produced.stem
            base_name = safe_name(title)

            store.update(tid, phase="trimming", progress=max(92.0, float(store.get(tid)["progress"])))

            if fmt == "mp3":
                target = workdir / (f"{base_name} - clip.mp3" if is_clip else f"{base_name}.mp3")
                if is_clip:
                    _run_ffmpeg([
                        "-ss", f"{start:.2f}", "-i", str(produced), "-t", f"{end - start:.2f}",
                        "-map", "0:a:0", "-codec:a", "libmp3lame", "-b:a", "320k", "-ar", "48000",
                        str(target),
                    ])
                elif produced.suffix.lower() != ".mp3":
                    _run_ffmpeg(["-i", str(produced), "-map", "0:a:0", "-codec:a", "libmp3lame",
                                 "-b:a", "320k", "-ar", "48000", str(target)])
                else:
                    produced.replace(target)
                produced = target
            else:
                if is_clip and not sections_ok:
                    out = workdir / f"{base_name} - clip.mp4"
                    try:
                        _run_ffmpeg([
                            "-ss", f"{start:.2f}", "-i", str(produced), "-t", f"{end - start:.2f}",
                            "-c", "copy", "-avoid_negative_ts", "make_zero", str(out),
                        ])
                    except RuntimeError:
                        log.warning("task %s: stream-copy cut failed, re-encoding", tid)
                        _run_ffmpeg([
                            "-ss", f"{start:.2f}", "-i", str(produced), "-t", f"{end - start:.2f}",
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                            "-c:a", "aac", "-b:a", "192k", str(out),
                        ])
                    produced = out
                if produced.suffix.lower() != ".mp4":
                    out = workdir / f"{base_name}.mp4"
                    try:
                        _run_ffmpeg(["-i", str(produced), "-c", "copy", str(out)])
                    except RuntimeError:
                        log.warning("task %s: remux to mp4 failed, re-encoding", tid)
                        _run_ffmpeg([
                            "-i", str(produced), "-c:v", "libx264", "-preset", "veryfast",
                            "-crf", "23", "-c:a", "aac", "-b:a", "192k", str(out),
                        ])
                    produced = out
                if is_clip:
                    target = workdir / f"{base_name} - clip.mp4"
                else:
                    target = workdir / f"{base_name}.mp4"
                if produced != target:
                    produced.replace(target)
                produced = target

            for f in workdir.iterdir():
                if f.is_file() and f != produced:
                    f.unlink(missing_ok=True)

            store.update(tid, status="ready", phase="done", progress=100.0, filename=produced.name)
            log.info("task %s ready: %s", tid, produced.name)
        except Exception as exc:
            log.error("task %s failed: %s", tid, exc)
            store.update(tid, status="error", phase="error", error=_friendly_error(exc) if isinstance(exc, Exception) else str(exc))
            shutil.rmtree(workdir, ignore_errors=True)


@app.post("/api/process")
def api_process(req: ProcessReq):
    url = validate_url(req.url)
    if req.format not in ("mp4", "mp3"):
        raise HTTPException(status_code=400, detail="صيغة غير مدعومة")
    if req.quality is not None and not (144 <= req.quality <= MAX_QUALITY):
        raise HTTPException(status_code=400, detail="جودة غير مدعومة")
    start, end = req.start, req.end
    if (start is None) != (end is None):
        raise HTTPException(status_code=400, detail="حدد بداية ونهاية المقطع معاً")
    if start is not None and end is not None:
        if start < 0 or end <= start:
            raise HTTPException(status_code=400, detail="نطاق القص غير صالح")
        if end - start < 0.5:
            raise HTTPException(status_code=400, detail="المقطع قصير جداً")
    store.cleanup()
    tid = store.create()
    threading.Thread(
        target=run_task, args=(tid, url, req.format, req.quality, start, end), daemon=True,
    ).start()
    return {"task_id": tid}


@app.get("/api/status/{tid}")
def api_status(tid: str):
    task = store.public(tid)
    if task is None:
        raise HTTPException(status_code=404, detail="المهمة غير موجودة")
    if task.get("status") == "ready":
        task["download_url"] = f"/api/download/{tid}"
    return task


@app.get("/api/download/{tid}")
def api_download(tid: str):
    task = store.public(tid)
    if task is None or task.get("status") != "ready":
        raise HTTPException(status_code=404, detail="الملف غير جاهز")
    path = DOWNLOAD_DIR / tid / task["filename"]
    if not path.is_file():
        raise HTTPException(status_code=404, detail="الملف غير موجود")
    media_type = "audio/mpeg" if task["filename"].lower().endswith(".mp3") else "video/mp4"
    return FileResponse(path, media_type=media_type, filename=task["filename"])
