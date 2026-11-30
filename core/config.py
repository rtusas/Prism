import os
import sys
import re
import json
import time
import shutil
import threading
import traceback

APP_VERSION = "v1.3"
DISCORD_CLIENT_ID = "1576674756369850509"   # <--- ВПИШИ СВОЙ DISCORD CLIENT ID
GITHUB_REPO = "rtusas/Prism"         # <--- Например "Rypeh/PrismPlayer" (для автообновлений)
GITHUB_URL = f"https://github.com/rtusas/Prism" if GITHUB_REPO else ""

if getattr(sys, "frozen", False):
    BASE_DATA = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "PrismPlayer", "data")
else:
    BASE_DATA = "data"

TRACKS_DIR = os.path.join(BASE_DATA, "tracks")
LYRICS_DIR = os.path.join(BASE_DATA, "lyrics")
COVERS_DIR = os.path.join(BASE_DATA, "covers")
WAVES_DIR = os.path.join(BASE_DATA, "waveforms")
for _d in (TRACKS_DIR, LYRICS_DIR, COVERS_DIR, WAVES_DIR):
    os.makedirs(_d, exist_ok=True)

SETTINGS_FILE = os.path.join(BASE_DATA, "settings.json")
OFFSETS_FILE = os.path.join(BASE_DATA, "offsets.json")
META_FILE = os.path.join(BASE_DATA, "meta.json")
FAVORITES_FILE = os.path.join(BASE_DATA, "favorites.json")
STATS_FILE = os.path.join(BASE_DATA, "stats.json")
CRASH_LOG_FILE = os.path.join(BASE_DATA, "crash.log")

NO_WIN = getattr(sys, "CREATE_NO_WINDOW", 0x08000000) if sys.platform == "win32" else 0
AUDIO_EXTS = (".mp3", ".wav", ".ogg", ".m4a", ".flac", ".opus")

ACCENT_PRESETS = {
    "Фиолетовый": ((155, 130, 255), "#a894ff", "#b9abff", "#6f56c9"),
    "Синий": ((85, 165, 255), "#5ea8ff", "#8cc2ff", "#3878c9"),
    "Изумрудный": ((65, 215, 155), "#42d89b", "#7be6ba", "#28996c"),
    "Розовый": ((255, 105, 180), "#ff6eb4", "#ff9ccc", "#b8427c"),
    "Золотой": ((255, 195, 75), "#ffc24b", "#ffd782", "#b88424"),
    "Алый": ((255, 85, 95), "#ff555f", "#ff8a91", "#b8323a"),
}

DEFAULT_SETTINGS = {
    "bg_mode": "rgb",
    "rgb_quality": "Эконом",
    "accent_preset": "Фиолетовый",
    "cover_style": "Карточка",
    "show_visualizer": True,
    "cover_blur": 42,
    "cover_brightness": 0.28,
    "default_offset": 1.5,
    "font_scale": "Средний",
    "auto_next": True,
    "repeat_mode": "off",
    "shuffle_mode": False,
    "volume": 0.8,
    "start_fullscreen": False,
    "fade_audio": True,
    "normalize_audio": True,
    "tray_on_close": True,
    "tray_on_minimize": False,
    "osd_on_minimize": False,
    "global_media_keys": True,
    "autostart": False,
    "discord_rpc": True,
    "check_updates": True,
}


class JsonStore:
    def __init__(self):
        self._lock = threading.Lock()

    def load(self, path, default):
        with self._lock:
            try:
                if os.path.exists(path):
                    with open(path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                        if isinstance(default, dict) and isinstance(data, dict):
                            return {**default, **data}
                        return data
            except Exception:
                pass
            return list(default) if isinstance(default, list) else dict(default)

    def save(self, path, data):
        with self._lock:
            try:
                tmp = path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
                os.replace(tmp, path)
            except Exception:
                pass


def log_error(context, exc=None):
    try:
        with open(CRASH_LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] {context}\n")
            if exc is not None:
                traceback.print_exception(type(exc), exc, exc.__traceback__, file=f)
            else:
                f.write(traceback.format_exc() + "\n")
    except Exception:
        pass


def safe_name(name):
    return re.sub(r'[\\/:*?"<>|]+', "_", name).strip() or "track"


def fmt_time(sec):
    m, s = divmod(max(0, int(sec)), 60)
    return f"{m:02d}:{s:02d}"


def split_artist_title(raw_title):
    if " - " in raw_title:
        artist, song = raw_title.split(" - ", 1)
        return song.strip(), artist.strip()
    return raw_title.strip(), "Неизвестный исполнитель"


def build_js_runtimes():
    runtimes = {}
    app_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    candidates = {
        "deno": [os.path.join(app_dir, "deno.exe"), shutil.which("deno") or "", os.path.expanduser(r"~\.deno\bin\deno.exe")],
        "node": [os.path.join(app_dir, "node.exe"), shutil.which("node") or "", r"C:\Program Files\nodejs\node.exe"],
        "bun": [os.path.join(app_dir, "bun.exe"), shutil.which("bun") or "", os.path.expanduser(r"~\.bun\bin\bun.exe")],
        "quickjs": [os.path.join(app_dir, "qjs.exe"), shutil.which("qjs") or ""],
    }
    for rt, paths in candidates.items():
        for p in paths:
            if p and os.path.exists(p):
                runtimes[rt] = {"path": p}
                break
    return runtimes or {"deno": {}}