import os
import sys
import re
import json
import time
import math
import array
import queue
import random
import shutil
import ctypes
import traceback
from ctypes import wintypes
import colorsys
import subprocess
import threading
import urllib.request
import tkinter as tk
import pygame
import yt_dlp
import imageio_ffmpeg
import syncedlyrics
import customtkinter as ctk
from tkinter import filedialog
from PIL import Image, ImageDraw, ImageTk, ImageSequence, ImageFilter, ImageEnhance, ImageChops

try:
    import winreg
except ImportError:
    winreg = None

try:
    import pystray
except ImportError:
    pystray = None

try:
    from pypresence import Presence
except ImportError:
    Presence = None

# ==============================================================================
# КОНФИГУРАЦИЯ (ВШИТО В КОД — ВПИШИ СВОИ ДАННЫЕ СЮДА)
# ==============================================================================
APP_VERSION = "v1.2"
DISCORD_CLIENT_ID = "1576674756369850509"   # <--- ВПИШИ СВОЙ DISCORD APPLICATION CLIENT ID В КАВЫЧКИ
GITHUB_URL = ""          # <--- Опционально: ссылка на GitHub (например "https://github.com/user/PrismPlayer")
# ==============================================================================

ctk.set_appearance_mode("dark")
try:
    pygame.mixer.init()
except Exception:
    pass

if getattr(sys, "frozen", False):
    BASE_DATA = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "PrismPlayer", "data")
else:
    BASE_DATA = "data"

TRACKS_DIR = os.path.join(BASE_DATA, "tracks")
LYRICS_DIR = os.path.join(BASE_DATA, "lyrics")
COVERS_DIR = os.path.join(BASE_DATA, "covers")
WAVES_DIR = os.path.join(BASE_DATA, "waveforms")
for d in (TRACKS_DIR, LYRICS_DIR, COVERS_DIR, WAVES_DIR):
    os.makedirs(d, exist_ok=True)

SETTINGS_FILE = os.path.join(BASE_DATA, "settings.json")
OFFSETS_FILE = os.path.join(BASE_DATA, "offsets.json")
META_FILE = os.path.join(BASE_DATA, "meta.json")
FAVORITES_FILE = os.path.join(BASE_DATA, "favorites.json")
STATS_FILE = os.path.join(BASE_DATA, "stats.json")
CRASH_LOG_FILE = os.path.join(BASE_DATA, "crash.log")

NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
BILINEAR = getattr(Image, "Resampling", Image).BILINEAR
LANCZOS = getattr(Image, "Resampling", Image).LANCZOS
AUDIO_EXTS = (".mp3", ".wav", ".ogg", ".m4a", ".flac", ".opus")

ACCENT_PRESETS = {
    "Фиолетовый": ((155, 130, 255), "#a894ff", "#b9abff", "#6f56c9"),
    "Синий": ((85, 165, 255), "#5ea8ff", "#8cc2ff", "#3878c9"),
    "Изумрудный": ((65, 215, 155), "#42d89b", "#7be6ba", "#28996c"),
    "Розовый": ((255, 105, 180), "#ff6eb4", "#ff9ccc", "#b8427c"),
    "Золотой": ((255, 195, 75), "#ffc24b", "#ffd782", "#b88424"),
}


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


def extract_accent_from_image(pil_img):
    try:
        small = pil_img.convert("RGB").resize((12, 12), BILINEAR)
        pixels = small.get_flattened_data() if hasattr(small, "get_flattened_data") else small.getdata()
        best_score, best_hsv = -1.0, (0.72, 0.55, 0.95)
        for px in pixels:
            r, g, b = px[0], px[1], px[2]
            h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
            score = s * 1.4 + (0.4 if 0.25 < v < 0.9 else 0.0)
            if score > best_score:
                best_score, best_hsv = score, (h, max(0.45, min(0.85, s)), 0.95)
        r, g, b = colorsys.hsv_to_rgb(*best_hsv)
        rgb = (int(r * 255), int(g * 255), int(b * 255))
        hex_main = f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"
        hex_light = f"#{min(255, rgb[0]+45):02x}{min(255, rgb[1]+45):02x}{min(255, rgb[2]+45):02x}"
        hex_dark = f"#{max(40, int(rgb[0]*0.68)):02x}{max(40, int(rgb[1]*0.68)):02x}{max(40, int(rgb[2]*0.68)):02x}"
        return rgb, hex_main, hex_light, hex_dark
    except Exception:
        return ACCENT_PRESETS["Фиолетовый"]


def build_js_runtimes():
    runtimes = {}
    app_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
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


def round_image(pil_img, size, radius=20):
    img = pil_img.convert("RGBA").resize(size, LANCZOS)
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size[0], size[1]), radius=radius, fill=255)
    img.putalpha(mask)
    return img


def make_vinyl_base(pil_img, diameter, accent_rgb=(155, 130, 255)):
    disc = Image.new("RGBA", (diameter, diameter), (0, 0, 0, 0))
    d_disc = ImageDraw.Draw(disc)
    cx = diameter // 2

    d_disc.ellipse((1, 1, diameter - 2, diameter - 2), fill=(16, 16, 22, 255), outline=(255, 255, 255, 55), width=2)
    for frac in (0.94, 0.88, 0.82):
        r = int((diameter / 2) * frac)
        d_disc.ellipse((cx - r, cx - r, cx + r, cx + r), outline=(255, 255, 255, 24), width=1)

    inner_d = max(40, int(diameter * 0.72))
    offset = (diameter - inner_d) // 2
    if pil_img is not None:
        src = pil_img.convert("RGBA")
        side = min(src.width, src.height)
        crop = src.crop(((src.width - side) // 2, (src.height - side) // 2, (src.width + side) // 2, (src.height + side) // 2))
        art = crop.resize((inner_d, inner_d), LANCZOS)
        art_mask = Image.new("L", (inner_d, inner_d), 0)
        ImageDraw.Draw(art_mask).ellipse((0, 0, inner_d - 1, inner_d - 1), fill=255)
        disc.paste(art, (offset, offset), art_mask)
    else:
        lbl_r = int(diameter * 0.24)
        d_disc.ellipse((cx - lbl_r, cx - lbl_r, cx + lbl_r, cx + lbl_r), fill=(accent_rgb[0], accent_rgb[1], accent_rgb[2], 235))

    hole = max(10, diameter // 11)
    d_disc.ellipse((cx - hole - 4, cx - hole - 4, cx + hole + 4, cx + hole + 4), outline=(255, 255, 255, 110), width=2)
    mask = Image.new("L", (diameter, diameter), 255)
    ImageDraw.Draw(mask).ellipse((cx - hole, cx - hole, cx + hole, cx + hole), fill=0)
    alpha = disc.split()[3]
    disc.putalpha(ImageChops.darker(alpha, mask))
    return disc


def make_ambient_glow(w, h, rgb):
    pad = 40
    img = Image.new("RGBA", (w + pad * 2, h + pad * 2), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((pad, pad, pad + w, pad + h), radius=34, fill=(rgb[0], rgb[1], rgb[2], 78))
    return ImageTk.PhotoImage(img.filter(ImageFilter.GaussianBlur(radius=22)))


def make_glass_rect(w, h, radius=12, fill=(255, 255, 255, 26), border=(255, 255, 255, 72), inner_border=None):
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((0, 0, w - 1, h - 1), radius=radius, fill=fill, outline=border, width=1)
    if inner_border:
        draw.rounded_rectangle((1, 1, w - 2, h - 2), radius=max(1, radius - 1), outline=inner_border, width=1)
    return ImageTk.PhotoImage(img)


def set_windows_autostart(enabled):
    if sys.platform != "win32" or winreg is None:
        return
    key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                if getattr(sys, "frozen", False):
                    cmd = f'"{sys.executable}" --minimized'
                else:
                    pyw = sys.executable.replace("python.exe", "pythonw.exe")
                    exe = pyw if os.path.exists(pyw) else sys.executable
                    cmd = f'"{exe}" "{os.path.abspath(__file__)}" --minimized'
                winreg.SetValueEx(key, "PrismPlayer", 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, "PrismPlayer")
                except FileNotFoundError:
                    pass
    except Exception:
        pass


class GlobalMediaKeys:
    WH_KEYBOARD_LL = 13
    WM_KEYDOWN = 0x0100
    WM_SYSKEYDOWN = 0x0104
    WM_QUIT = 0x0012
    VK_MEDIA_NEXT_TRACK = 0xB0
    VK_MEDIA_PREV_TRACK = 0xB1
    VK_MEDIA_STOP = 0xB2
    VK_MEDIA_PLAY_PAUSE = 0xB3

    class KBDLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [
            ("vkCode", wintypes.DWORD),
            ("scanCode", wintypes.DWORD),
            ("flags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    def __init__(self, on_play_pause, on_next, on_prev, on_stop=None):
        self.on_play_pause, self.on_next, self.on_prev, self.on_stop = on_play_pause, on_next, on_prev, on_stop
        self.enabled = True
        self._thread = self._thread_id = self._hook = self._proc = None

    def start(self):
        if sys.platform != "win32" or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        if sys.platform == "win32" and self._thread_id:
            try:
                ctypes.windll.user32.PostThreadMessageW(self._thread_id, self.WM_QUIT, 0, 0)
            except Exception:
                pass
        self._thread = None

    def _run(self):
        try:
            user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
            LRESULT = ctypes.c_ssize_t
            HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
            kernel32.GetCurrentThreadId.restype = wintypes.DWORD
            user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
            user32.SetWindowsHookExW.restype = wintypes.HHOOK
            user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
            user32.CallNextHookEx.restype = LRESULT
            user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
            user32.UnhookWindowsHookEx.restype = wintypes.BOOL

            self._thread_id = kernel32.GetCurrentThreadId()

            def handler(nCode, wParam, lParam):
                try:
                    if nCode >= 0 and self.enabled and wParam in (self.WM_KEYDOWN, self.WM_SYSKEYDOWN):
                        vk = ctypes.cast(lParam, ctypes.POINTER(self.KBDLLHOOKSTRUCT)).contents.vkCode
                        if vk == self.VK_MEDIA_PLAY_PAUSE:
                            self.on_play_pause()
                        elif vk == self.VK_MEDIA_NEXT_TRACK:
                            self.on_next()
                        elif vk == self.VK_MEDIA_PREV_TRACK:
                            self.on_prev()
                        elif vk == self.VK_MEDIA_STOP and self.on_stop:
                            self.on_stop()
                except Exception:
                    pass
                return user32.CallNextHookEx(self._hook, nCode, wParam, lParam)

            self._proc = HOOKPROC(handler)
            self._hook = user32.SetWindowsHookExW(self.WH_KEYBOARD_LL, self._proc, None, 0)
            if not self._hook:
                return
            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
            user32.UnhookWindowsHookEx(self._hook)
            self._hook = None
        except Exception as e:
            log_error("GlobalMediaKeys", e)


class GlassButton:
    def __init__(self, canvas, w, h, text, command, radius=12, font=("Segoe UI", 12, "bold"), tint=(255, 255, 255), active_tint=(155, 130, 255)):
        self.canvas, self.w, self.h, self.text, self.command = canvas, w, h, text, command
        self.radius, self.tint, self.active_tint = radius, tint, active_tint
        self.x = self.y = 0
        self.is_active = self.is_disabled = self.is_hover = False
        self._build_images()
        self.bg_id = canvas.create_image(0, 0, anchor="nw", image=self.img_norm, tags=("hud",))
        self.txt_id = canvas.create_text(0, 0, text=text, fill="#f3f3fc", font=font, tags=("hud",))
        for item in (self.bg_id, self.txt_id):
            canvas.tag_bind(item, "<Enter>", self._on_enter)
            canvas.tag_bind(item, "<Leave>", self._on_leave)
            canvas.tag_bind(item, "<Button-1>", self._on_click)

    def _build_images(self):
        r, g, b = self.tint
        ar, ag, ab = self.active_tint
        self.img_norm = make_glass_rect(self.w, self.h, self.radius, (r, g, b, 24), (r, g, b, 68))
        self.img_hover = make_glass_rect(self.w, self.h, self.radius, (r, g, b, 52), (r, g, b, 120))
        self.img_active = make_glass_rect(self.w, self.h, self.radius, (ar, ag, ab, 82), (ar, ag, ab, 180))

    def _refresh_img(self):
        img = self.img_active if self.is_active else (self.img_hover if (self.is_hover and not self.is_disabled) else self.img_norm)
        self.canvas.itemconfig(self.bg_id, image=img)

    def set_accent(self, active_tint):
        self.active_tint = active_tint
        self._build_images()
        self._refresh_img()

    def _on_enter(self, _e):
        if not self.is_disabled:
            self.is_hover = True
            self.canvas.configure(cursor="hand2")
            self._refresh_img()

    def _on_leave(self, _e):
        self.is_hover = False
        self.canvas.configure(cursor="")
        self._refresh_img()

    def _on_click(self, _e):
        if not self.is_disabled and self.command:
            self.command()

    def set_text(self, text):
        if text != self.text:
            self.text = text
            self.canvas.itemconfig(self.txt_id, text=text)

    def set_active(self, active):
        if bool(active) != self.is_active:
            self.is_active = bool(active)
            self._refresh_img()

    def set_disabled(self, disabled):
        self.is_disabled = bool(disabled)
        self.canvas.itemconfig(self.txt_id, fill="#8a8a9e" if disabled else "#f3f3fc")
        self._refresh_img()

    def place(self, x, y, w=None):
        self.x, self.y = x, y
        if w is not None and w != self.w and w > 20:
            self.w = int(w)
            self._build_images()
            self._refresh_img()
        self.canvas.coords(self.bg_id, x, y)
        self.canvas.coords(self.txt_id, x + self.w // 2, y + self.h // 2)


class GlassSlider:
    def __init__(self, canvas, from_=0.0, to=1.0, on_start=None, on_change=None, on_end=None):
        self.canvas, self.from_, self.to, self.val = canvas, float(from_), float(to), float(from_)
        self.on_start, self.on_change, self.on_end = on_start, on_change, on_end
        self.x = self.y = 0
        self.w, self.h = 180, 22
        self._dragging = False
        self._last_ratio = -1.0

        self.track_img = self._make_track(self.w)
        self.hit_img = self._make_hit(self.w, self.h)
        self.bg_id = canvas.create_image(0, 0, anchor="nw", image=self.track_img, tags=("hud",))
        self.fill_id = canvas.create_line(0, 0, 0, 0, width=6, capstyle="round", fill="#a894ff", state="hidden", tags=("hud",))
        self.thumb_id = canvas.create_oval(0, 0, 12, 12, fill="#ffffff", outline="#b9abff", width=2, tags=("hud",))
        self.hit_id = canvas.create_image(0, 0, anchor="nw", image=self.hit_img, tags=("hud",))

        canvas.tag_bind(self.hit_id, "<ButtonPress-1>", self._press)
        canvas.tag_bind(self.hit_id, "<B1-Motion>", self._motion)
        canvas.tag_bind(self.hit_id, "<ButtonRelease-1>", self._release)
        canvas.tag_bind(self.hit_id, "<Enter>", lambda e: canvas.configure(cursor="hand2"))
        canvas.tag_bind(self.hit_id, "<Leave>", lambda e: canvas.configure(cursor=""))

    def set_accent(self, hex_main, hex_light):
        self.canvas.itemconfig(self.fill_id, fill=hex_main)
        self.canvas.itemconfig(self.thumb_id, outline=hex_light)

    def _make_track(self, w):
        img = Image.new("RGBA", (w, 6), (0, 0, 0, 0))
        ImageDraw.Draw(img).rounded_rectangle((0, 0, w - 1, 5), radius=3, fill=(255, 255, 255, 48))
        return ImageTk.PhotoImage(img)

    def _make_hit(self, w, h):
        return ImageTk.PhotoImage(Image.new("RGBA", (w, h), (0, 0, 0, 1)))

    def _val_from_x(self, ex):
        pad = 7
        ratio = max(0.0, min(1.0, (ex - (self.x + pad)) / max(1, self.w - 2 * pad)))
        return self.from_ + ratio * (self.to - self.from_)

    def _redraw(self, force=False):
        span = (self.to - self.from_) or 1.0
        ratio = max(0.0, min(1.0, (self.val - self.from_) / span))
        if not force and abs(ratio - self._last_ratio) < 0.002:
            return
        self._last_ratio = ratio
        cy = self.y + self.h // 2
        pad = 7
        cx = self.x + pad + ratio * max(1, self.w - 2 * pad)
        if ratio > 0.01:
            self.canvas.itemconfig(self.fill_id, state="normal")
            self.canvas.coords(self.fill_id, self.x + pad, cy, cx, cy)
        else:
            self.canvas.itemconfig(self.fill_id, state="hidden")
        self.canvas.coords(self.thumb_id, cx - 6, cy - 6, cx + 6, cy + 6)

    def _press(self, e):
        self._dragging = True
        self.val = self._val_from_x(e.x)
        self._redraw(force=True)
        if self.on_start:
            self.on_start(self.val)
        if self.on_change:
            self.on_change(self.val)

    def _motion(self, e):
        if self._dragging:
            self.val = self._val_from_x(e.x)
            self._redraw(force=True)
            if self.on_change:
                self.on_change(self.val)

    def _release(self, _e):
        if self._dragging:
            self._dragging = False
            if self.on_end:
                self.on_end(self.val)

    def set_range(self, from_, to):
        self.from_, self.to = float(from_), float(to)
        self.val = max(self.from_, min(self.to, self.val))
        self._redraw(force=True)

    def set(self, val):
        self.val = max(self.from_, min(self.to, float(val)))
        self._redraw()

    def get(self):
        return self.val

    def place(self, x, y, w):
        self.x, self.y = x, y
        if w != self.w and w > 30:
            self.w = int(w)
            self.track_img = self._make_track(self.w)
            self.hit_img = self._make_hit(self.w, self.h)
            self.canvas.itemconfig(self.bg_id, image=self.track_img)
            self.canvas.itemconfig(self.hit_id, image=self.hit_img)
        self.canvas.coords(self.bg_id, x, y + (self.h - 6) // 2)
        self.canvas.coords(self.hit_id, x, y)
        self._redraw(force=True)


class LyricsOverlayWindow(ctk.CTkToplevel):
    """Плавающие субтитры поверх игр и рабочего стола (OSD / Overlay)."""
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.attributes("-alpha", 0.88)
        self.configure(fg_color="#0e0e16")
        w, h = 680, 76
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{w}x{h}+{(sw - w) // 2}+{sh - h - 72}")
        self._dx = self._dy = 0

        self.box = ctk.CTkFrame(self, fg_color="#13131f", corner_radius=18, border_width=1, border_color="#49496b")
        self.box.pack(fill="both", expand=True, padx=2, pady=2)

        self.lbl_line = ctk.CTkLabel(
            self.box, text="🎵 ...", font=("Segoe UI", 16, "bold"),
            text_color="#ffffff", wraplength=610, justify="center",
        )
        self.lbl_line.pack(side="left", fill="both", expand=True, padx=(16, 4), pady=8)

        self.btn_close = ctk.CTkButton(
            self.box, text="✕", width=26, height=26, corner_radius=8,
            fg_color="#232336", hover_color="#44304a", command=self.app.toggle_osd_lyrics,
        )
        self.btn_close.pack(side="right", padx=(0, 10))

        for wd in (self.box, self.lbl_line):
            wd.bind("<ButtonPress-1>", self._start_drag)
            wd.bind("<B1-Motion>", self._on_drag)

    def _start_drag(self, e):
        self._dx, self._dy = e.x_root - self.winfo_x(), e.y_root - self.winfo_y()

    def _on_drag(self, e):
        self.geometry(f"+{e.x_root - self._dx}+{e.y_root - self._dy}")

    def set_text(self, text, accent_hex="#49496b"):
        self.lbl_line.configure(text=text or "🎵 ...")
        self.box.configure(border_color=accent_hex)


class MiniPlayerWindow(ctk.CTkToplevel):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(fg_color="#12121b")
        w, h = 410, 114
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{w}x{h}+{sw - w - 24}+{sh - h - 64}")
        self._drag_x = self._drag_y = 0
        self.cover_tk = None
        self._last_cover_id = None
        self._last_state = None

        box = ctk.CTkFrame(self, fg_color="#161622", corner_radius=18, border_width=1, border_color="#484868")
        box.pack(fill="both", expand=True, padx=2, pady=2)

        self.lbl_cover = ctk.CTkLabel(box, text="🎵", width=76, height=76, fg_color="#202030", corner_radius=12, font=("Segoe UI", 24))
        self.lbl_cover.place(x=14, y=17)
        self.lbl_title = ctk.CTkLabel(box, text="Трек не выбран", anchor="w", font=("Segoe UI", 13, "bold"), width=220)
        self.lbl_title.place(x=102, y=14)
        self.lbl_artist = ctk.CTkLabel(box, text="Prism Player", anchor="w", text_color="#a2a2be", font=("Segoe UI", 11), width=220)
        self.lbl_artist.place(x=102, y=38)

        self.btn_incog = ctk.CTkButton(box, text="👁", width=28, height=24, fg_color="#262638", hover_color="#383852", command=self.app.toggle_discord_incognito)
        self.btn_incog.place(x=334, y=10)
        self.btn_expand = ctk.CTkButton(box, text="⤢", width=28, height=24, fg_color="#262638", hover_color="#383852", command=self.app.exit_mini_mode)
        self.btn_expand.place(x=368, y=10)

        self.lbl_time = ctk.CTkLabel(box, text="00:00", font=("Segoe UI", 10, "bold"), text_color="#b0b0cc")
        self.lbl_time.place(x=102, y=72)
        self.btn_prev = ctk.CTkButton(box, text="⏮", width=40, height=30, fg_color="#232334", hover_color="#353550", command=self.app.prev_track)
        self.btn_prev.place(x=216, y=68)
        self.btn_play = ctk.CTkButton(box, text="▶", width=56, height=30, fg_color="#5a4796", hover_color="#7058b8", font=("Segoe UI", 13, "bold"), command=self.app.toggle_play)
        self.btn_play.place(x=262, y=68)
        self.btn_next = ctk.CTkButton(box, text="⏭", width=40, height=30, fg_color="#232334", hover_color="#353550", command=self.app.next_track)
        self.btn_next.place(x=324, y=68)

        for wd in (box, self.lbl_cover, self.lbl_title, self.lbl_artist, self.lbl_time):
            wd.bind("<ButtonPress-1>", self._start_drag)
            wd.bind("<B1-Motion>", self._on_drag)

    def _start_drag(self, e):
        self._drag_x, self._drag_y = e.x_root - self.winfo_x(), e.y_root - self.winfo_y()

    def _on_drag(self, e):
        self.geometry(f"+{e.x_root - self._drag_x}+{e.y_root - self._drag_y}")

    def sync(self, title, artist, time_str, is_playing, is_paused, pil_cover=None, accent_hex="#5a4796", incognito=False):
        state_key = (title, artist, time_str, is_playing, is_paused, accent_hex, incognito)
        if state_key != self._last_state:
            self._last_state = state_key
            self.lbl_title.configure(text=title if len(title) <= 26 else title[:24] + "…")
            self.lbl_artist.configure(text=artist if len(artist) <= 30 else artist[:28] + "…")
            self.lbl_time.configure(text=time_str)
            self.btn_play.configure(text="⏸" if (is_playing and not is_paused) else "▶", fg_color=accent_hex)
            self.btn_incog.configure(text="🙈" if incognito else "👁", fg_color=accent_hex if incognito else "#262638")

        cover_id = id(pil_cover) if pil_cover is not None else None
        if cover_id != self._last_cover_id:
            self._last_cover_id = cover_id
            if pil_cover is not None:
                rounded = round_image(pil_cover, (76, 76), radius=12)
                self.cover_tk = ctk.CTkImage(light_image=rounded, dark_image=rounded, size=(76, 76))
                self.lbl_cover.configure(image=self.cover_tk, text="")
            else:
                self.cover_tk = None
                self.lbl_cover.configure(image=None, text="🎵")


class PlayerApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title(f"Prism Player {APP_VERSION} • by Rypeh")
        self.geometry("1280x720")
        self.configure(fg_color="#09090d")

        self._json_lock = threading.Lock()
        self.rpc_lock = threading.Lock()
        self._ui_queue = queue.SimpleQueue()
        self._pl_gen = 0

        self.settings = self.load_json(SETTINGS_FILE, {
            "bg_mode": "rgb", "rgb_quality": "Эконом", "accent_preset": "Фиолетовый",
            "cover_style": "Карточка", "show_visualizer": True,
            "cover_blur": 42, "cover_brightness": 0.28, "default_offset": 1.5,
            "font_scale": "Средний", "auto_next": True, "repeat_mode": "off",
            "shuffle_mode": False, "volume": 0.8, "manual_visual_path": "",
            "start_fullscreen": False, "fade_audio": True, "normalize_audio": True,
            "tray_on_close": True, "tray_on_minimize": False,
            "osd_on_minimize": False, "global_media_keys": True, "autostart": False,
            "discord_rpc": True,
        })
        if isinstance(self.settings.get("repeat_mode"), bool):
            self.settings["repeat_mode"] = "one" if self.settings["repeat_mode"] else "off"

        self.track_offsets = self.load_json(OFFSETS_FILE, {})
        self.track_meta = self.load_json(META_FILE, {})
        self.favorites = set(self.load_json(FAVORITES_FILE, []))
        self.stats = self.load_json(STATS_FILE, {"total_seconds": 0, "tracks": {}})

        self.is_fullscreen = bool(self.settings.get("start_fullscreen", False))
        self.icon_path = self._find_icon_path()
        if self.icon_path:
            try:
                self.iconbitmap(self.icon_path)
            except Exception:
                pass

        self.is_focused = True
        self.is_paused = self.is_playing = self.is_seeking = False
        self.seek_offset = self.track_duration = self.track_started_at = self.manual_scroll_until = 0.0
        self.current_title = self.current_path = self._last_time_str = self._last_dl_text = ""
        self.current_song_display = "Трек не выбран"
        self.current_artist_display = "Выбери файл, поиск или вставь ссылку"

        self.vis_pil_frames, self.gif_photos, self.vinyl_photos = [], [], []
        self.gif_index, self.gif_delay, self.gif_job = 0, 45, None
        self.vinyl_angle_idx = 0
        self.current_bg_pil = self.bg_photo = self.vis_glass_photo = self.glow_photo = self.lrc_pill_photo = self._rgb_job = None
        self._bg_photo_size = (0, 0)
        self._rgb_busy = False
        self.rgb_phase = 0.0

        self.audio_env = []
        self.spec_bars = []
        self.spec_vals = [0.0] * 24

        self.lyrics, self.lyrics_synced = [], False
        self.canvas_items, self.line_y, self.line_h, self.line_w, self.line_fs, self.line_col = [], [], [], [], [], []
        self.current_line = -1
        self.lyric_offset = float(self.settings.get("default_offset", 1.5))
        self.cam_y = self.target_cam_y = 0.0
        self._last_size = self._glass_size = self._vis_render_size = (0, 0)
        self._anim_job = self._fade_job = self._toast_job = None
        self._anim_idle = False

        self.playlist, self.play_queue, self.current_track_idx = [], [], -1
        self.pl_row_widgets = {}
        self.pl_mode = "all"
        self.playlist_visible = self.settings_visible = self.search_visible = self.only_favs_filter = False
        self.sleep_deadline = 0.0
        self.mini_window = self.tray_icon = self.rpc_client = self.osd_window = None
        self.osd_enabled = False
        self.discord_incognito = False
        self._last_rpc_connect_try = 0.0
        self._is_quitting = False
        self._stat_accum = 0.0
        self._last_accent_tuple = ACCENT_PRESETS["Фиолетовый"]

        self.protocol("WM_DELETE_WINDOW", self.on_window_close)
        self.bind("<Unmap>", self.on_window_unmap)
        self.bind("<FocusIn>", lambda e: self._on_focus(e, True))
        self.bind("<FocusOut>", lambda e: self._on_focus(e, False))
        self.bind("<F11>", lambda e: self.toggle_fullscreen())
        self.bind("<Escape>", lambda e: self.exit_fullscreen())
        self.bind("<Control-q>", lambda e: self.quit_app())
        self.bind("<space>", self._on_space_key)
        self.bind("<Left>", lambda e: self.seek_relative(-5.0))
        self.bind("<Right>", lambda e: self.seek_relative(5.0))
        self.bind("<Up>", lambda e: self.nudge_volume(0.05))
        self.bind("<Down>", lambda e: self.nudge_volume(-0.05))

        self.stage = tk.Canvas(self, bg="#09090d", highlightthickness=0, bd=0)
        self.stage.place(x=0, y=0, relwidth=1, relheight=1)
        self.stage.bind("<Configure>", self.on_stage_resize)
        self.stage.bind("<MouseWheel>", self.on_mouse_wheel)
        self.stage.bind("<Button-4>", lambda e: self.on_mouse_wheel(e, delta=120))
        self.stage.bind("<Button-5>", lambda e: self.on_mouse_wheel(e, delta=-120))

        self.bg_item = self.stage.create_image(0, 0, anchor="nw")
        self.glow_item = self.stage.create_image(0, 0, anchor="nw", tags=("hud",))
        self.vis_glass_item = self.stage.create_image(0, 0, anchor="nw", tags=("hud",))
        self.vis_placeholder = self.stage.create_text(0, 0, text="Выбери GIF или обложку 🖼", fill="#9898b0", font=("Segoe UI", 13, "bold"), tags=("hud",))
        self.vis_item = self.stage.create_image(0, 0, anchor="nw", tags=("hud",))

        for _ in range(24):
            bar = self.stage.create_line(0, 0, 0, 0, width=4, capstyle="round", fill="#a894ff", tags=("hud",))
            self.spec_bars.append(bar)

        self.title_item = self.stage.create_text(0, 0, text=self.current_song_display, anchor="nw", fill="#ffffff", font=("Segoe UI", 18, "bold"), tags=("hud",))
        self.btn_like_main = GlassButton(self.stage, 34, 30, "🤍", self.toggle_current_favorite, radius=10, font=("Segoe UI", 13))
        self.artist_item = self.stage.create_text(0, 0, text=self.current_artist_display, anchor="nw", fill="#a8a8c4", font=("Segoe UI", 13), tags=("hud",))
        self.status_item = self.stage.create_text(0, 0, text="", anchor="nw", fill="#b6b6ca", font=("Segoe UI", 12, "bold"), tags=("hud",))
        self.lrc_pill_item = self.stage.create_image(0, 0, anchor="nw", tags=("hud",))

        self.btn_vis = GlassButton(self.stage, 86, 30, "🖼 Обл.", self.load_visual, radius=11, font=("Segoe UI", 11, "bold"))
        self.btn_mini = GlassButton(self.stage, 58, 30, "📌 Мини", self.enter_mini_mode, radius=11, font=("Segoe UI", 11, "bold"))
        self.btn_osd = GlassButton(self.stage, 32, 30, "💬", self.toggle_osd_lyrics, radius=11, font=("Segoe UI", 12))
        self.btn_incognito = GlassButton(self.stage, 32, 30, "👁", self.toggle_discord_incognito, radius=11, font=("Segoe UI", 12))
        self.btn_cfg = GlassButton(self.stage, 32, 30, "⚙", self.toggle_settings_drawer, radius=11, font=("Segoe UI", 13))
        self.btn_fs = GlassButton(self.stage, 52, 30, "⛶ F11", self.toggle_fullscreen, radius=11, font=("Segoe UI", 11))

        self.time_cur_item = self.stage.create_text(0, 0, text="00:00", anchor="nw", fill="#b0b0c8", font=("Segoe UI", 11, "bold"), tags=("hud",))
        self.time_tot_item = self.stage.create_text(0, 0, text="00:00", anchor="ne", fill="#b0b0c8", font=("Segoe UI", 11, "bold"), tags=("hud",))
        self.progress_slider = GlassSlider(self.stage, 0, 1, on_start=self.on_seek_start, on_change=self.on_seek_preview, on_end=self.on_seek_end)

        self.btn_shuf = GlassButton(self.stage, 42, 38, "🔀", self.toggle_shuffle, radius=12, font=("Segoe UI", 13))
        self.btn_prev = GlassButton(self.stage, 46, 38, "⏮", self.prev_track, radius=12, font=("Segoe UI", 13))
        self.btn_play = GlassButton(self.stage, 140, 38, "▶", self.toggle_play, radius=12, font=("Segoe UI", 15, "bold"), tint=(225, 220, 255))
        self.btn_next = GlassButton(self.stage, 46, 38, "⏭", self.next_track, radius=12, font=("Segoe UI", 13))
        self.btn_rep = GlassButton(self.stage, 42, 38, "🔁", self.toggle_repeat, radius=12, font=("Segoe UI", 13))

        self.btn_pl = GlassButton(self.stage, 92, 34, "📂 Треки", self.toggle_playlist_drawer, radius=11, font=("Segoe UI", 11, "bold"))
        self.btn_file = GlassButton(self.stage, 70, 34, "🎵 Файл", self.load_track, radius=11, font=("Segoe UI", 11, "bold"))
        self.btn_yt = GlassButton(self.stage, 78, 34, "🔎 Поиск", self.toggle_search_drawer, radius=11, font=("Segoe UI", 11, "bold"))
        self.btn_link = GlassButton(self.stage, 98, 34, "🔗 Ссылка", self.paste_and_download, radius=11, font=("Segoe UI", 11, "bold"), tint=(180, 155, 255))

        self.vol_icon_item = self.stage.create_text(0, 0, text="🔊", anchor="nw", fill="#e2e2f2", font=("Segoe UI", 13), tags=("hud",))
        self.vol_slider = GlassSlider(self.stage, 0, 1, on_change=self.set_volume)
        vol = float(self.settings.get("volume", 0.8))
        self.vol_slider.set(vol)
        try:
            pygame.mixer.music.set_volume(vol)
        except Exception:
            pass

        self.btn_lrc_search = GlassButton(self.stage, 32, 26, "🔍", self.prompt_lyrics_search, radius=9, font=("Segoe UI", 11))
        self.off_btns = [
            GlassButton(self.stage, 42, 26, txt, lambda d=delta: self.shift_offset(d), radius=9, font=("Segoe UI", 10, "bold"))
            for txt, delta in [("-1.5с", -1.5), ("-0.5с", -0.5), ("+0.5с", 0.5), ("+1.5с", 1.5)]
        ]

        self.toast_bg = self.stage.create_image(0, 0, anchor="n", state="hidden", tags=("toast",))
        self.toast_txt = self.stage.create_text(0, 0, text="", anchor="center", fill="#ffffff", font=("Segoe UI", 11, "bold"), state="hidden", tags=("toast",))

        self.drawer = ctk.CTkFrame(self, fg_color="#12121b", corner_radius=22, border_width=1, border_color="#3e3e58")
        self._build_playlist_ui()

        self.search_drawer = ctk.CTkFrame(self, fg_color="#12121b", corner_radius=22, border_width=1, border_color="#3e3e58")
        self._build_search_ui()

        self.settings_drawer = ctk.CTkFrame(self, fg_color="#111119", corner_radius=24, border_width=1, border_color="#3e3e58")
        self.build_settings_ui()

        self.apply_accent_theme()
        self.update_status_label()
        self.update_mode_buttons()
        self.refresh_playlist()
        self.draw_canvas_lyrics(["Выбери трек, найди в поиске или вставь ссылку..."])

        manual_vis = self.settings.get("manual_visual_path", "")
        if manual_vis and os.path.exists(manual_vis):
            self.load_visual_from_path(manual_vis, save_setting=False)
        else:
            self.clear_visual()

        self.media_keys = GlobalMediaKeys(
            on_play_pause=lambda: self.ui_call(self.toggle_play),
            on_next=lambda: self.ui_call(self.next_track),
            on_prev=lambda: self.ui_call(self.prev_track),
            on_stop=lambda: self.ui_call(self.stop_playback),
        )
        self.media_keys.enabled = bool(self.settings.get("global_media_keys", True))
        self.media_keys.start()
        self.setup_tray_icon()

        if self.settings.get("discord_rpc"):
            self._init_discord_rpc()

        if "--minimized" in sys.argv and pystray is not None:
            self.after(250, self.hide_to_tray)
        elif self.is_fullscreen:
            self.after(280, self._apply_initial_fullscreen)

        self._drain_ui_queue()
        self.update_lyrics_loop()
        self.smooth_animation_loop()
        self.rgb_background_loop()

    def report_callback_exception(self, exc, val, tb):
        log_error("Tkinter callback error", val)

    def ui_call(self, fn):
        self._ui_queue.put(fn)

    def _drain_ui_queue(self):
        if self._is_quitting:
            return
        for _ in range(20):
            try:
                fn = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception as e:
                log_error("UI queue task", e)
        self.after(35, self._drain_ui_queue)

    def _apply_initial_fullscreen(self):
        if not self._is_quitting and self.is_fullscreen and self.state() != "withdrawn":
            try:
                self.attributes("-fullscreen", True)
            except Exception:
                pass

    def _find_icon_path(self):
        for base in (getattr(sys, "_MEIPASS", ""), os.path.dirname(os.path.abspath(__file__)), "."):
            p = os.path.join(base, "icon.ico")
            if p and os.path.exists(p):
                return p
        return ""

    def _run_safe_dialog(self, fn):
        was_fs = self.is_fullscreen
        if was_fs:
            self.attributes("-fullscreen", False)
            self.update()
        try:
            return fn()
        finally:
            if was_fs and not self._is_quitting:
                self.attributes("-fullscreen", True)
                self.focus_force()

    def _on_space_key(self, event):
        if isinstance(event.widget, (tk.Entry, tk.Text)):
            return
        self.toggle_play()

    def _on_focus(self, event, focused):
        if event.widget is self:
            self.is_focused = focused

    def show_toast(self, message, ms=2200):
        if self._toast_job:
            self.after_cancel(self._toast_job)
        W = max(800, self.stage.winfo_width())
        tw = min(460, max(180, len(message) * 9 + 46))
        rgb = self._last_accent_tuple[0]
        self.toast_img = make_glass_rect(tw, 36, radius=18, fill=(22, 22, 34, 225), border=(rgb[0], rgb[1], rgb[2], 180))
        self.stage.itemconfig(self.toast_bg, image=self.toast_img, state="normal")
        self.stage.itemconfig(self.toast_txt, text=message, state="normal")
        self.stage.coords(self.toast_bg, W // 2, 18)
        self.stage.coords(self.toast_txt, W // 2, 36)
        self.stage.tag_raise("toast")
        self._toast_job = self.after(ms, self._hide_toast)

    def _hide_toast(self):
        self.stage.itemconfig(self.toast_bg, state="hidden")
        self.stage.itemconfig(self.toast_txt, state="hidden")
        self._toast_job = None

    def _close_all_drawers(self):
        for attr, flag in (("drawer", "playlist_visible"), ("settings_drawer", "settings_visible"), ("search_drawer", "search_visible")):
            getattr(self, attr).place_forget()
            setattr(self, flag, False)

    # ================= СИСТЕМНЫЙ ТРЕЙ, МИНИ-ПЛЕЕР, OSD И DISCORD =================

    def _build_tray_pil_icon(self):
        if self.icon_path:
            try:
                return Image.open(self.icon_path).convert("RGBA").resize((64, 64), LANCZOS)
            except Exception:
                pass
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((4, 4, 60, 60), radius=16, fill=(135, 105, 255, 255))
        d.polygon([(24, 18), (24, 46), (48, 32)], fill=(255, 255, 255, 255))
        return img

    def setup_tray_icon(self):
        if pystray is None or self.tray_icon is not None:
            return
        menu = pystray.Menu(
            pystray.MenuItem("Открыть Prism Player", lambda _i, _m: self.ui_call(self.show_from_tray), default=True),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("▶ / ⏸ Пауза / Играть", lambda _i, _m: self.ui_call(self.toggle_play)),
            pystray.MenuItem("⏭ Следующий трек", lambda _i, _m: self.ui_call(self.next_track)),
            pystray.MenuItem("⏮ Предыдущий трек", lambda _i, _m: self.ui_call(self.prev_track)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("💬 Субтитры поверх экрана", lambda _i, _m: self.ui_call(self.toggle_osd_lyrics)),
            pystray.MenuItem("👁 Режим Инкогнито", lambda _i, _m: self.ui_call(self.toggle_discord_incognito)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("✕ Выход", lambda _i, _m: self.ui_call(self.quit_app)),
        )
        self.tray_icon = pystray.Icon("PrismPlayer", self._build_tray_pil_icon(), f"Prism Player {APP_VERSION}", menu)
        threading.Thread(target=self.tray_icon.run, daemon=True).start()

    def hide_to_tray(self):
        if pystray is None:
            self.iconify()
            return
        if self.mini_window is not None:
            self.exit_mini_mode(restore_main=False)
        self.withdraw()
        if self.settings.get("osd_on_minimize") and not self.osd_enabled:
            self.toggle_osd_lyrics(silent=True)

    def show_from_tray(self):
        self.deiconify()
        if self.is_fullscreen:
            self.attributes("-fullscreen", True)
        self.lift()
        self.focus_force()
        self.wake_animation()

    def on_window_unmap(self, event):
        if event.widget is self and not self._is_quitting and self.state() == "iconic":
            if self.settings.get("osd_on_minimize") and not self.osd_enabled:
                self.after(20, lambda: self.toggle_osd_lyrics(silent=True))
            if self.settings.get("tray_on_minimize", False) and pystray is not None:
                self.after(20, self.hide_to_tray)

    def on_window_close(self):
        if self.settings.get("tray_on_close", True) and pystray is not None:
            self.hide_to_tray()
        else:
            self.quit_app()

    def quit_app(self):
        self._is_quitting = True
        self.save_json(STATS_FILE, self.stats)
        try:
            pygame.mixer.music.stop()
        except Exception:
            pass
        if getattr(self, "media_keys", None):
            self.media_keys.stop()
        if self.osd_window is not None:
            try:
                self.osd_window.destroy()
            except Exception:
                pass
        if self.mini_window is not None:
            try:
                self.mini_window.destroy()
            except Exception:
                pass
        if self.tray_icon is not None:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
        with self.rpc_lock:
            if self.rpc_client is not None:
                try:
                    self.rpc_client.close()
                except Exception:
                    pass
                self.rpc_client = None
        self.destroy()

    def toggle_osd_lyrics(self, silent=False):
        self.osd_enabled = not self.osd_enabled
        self.btn_osd.set_active(self.osd_enabled)
        if self.osd_enabled:
            if self.osd_window is None:
                self.osd_window = LyricsOverlayWindow(self)
            cur = self.lyrics[self.current_line][1] if (self.lyrics and 0 <= self.current_line < len(self.lyrics)) else f"🎵 {self.current_song_display}"
            self.osd_window.set_text(cur, self._last_accent_tuple[3])
            if not silent:
                self.show_toast("💬 Субтитры поверх экрана включены")
        else:
            if self.osd_window is not None:
                try:
                    self.osd_window.destroy()
                except Exception:
                    pass
                self.osd_window = None
            if not silent:
                self.show_toast("💬 Субтитры поверх экрана выключены")

    def enter_mini_mode(self):
        if self.mini_window is not None:
            return
        self.withdraw()
        self.mini_window = MiniPlayerWindow(self)
        self.sync_mini_player()

    def exit_mini_mode(self, restore_main=True):
        if self.mini_window is not None:
            try:
                self.mini_window.destroy()
            except Exception:
                pass
            self.mini_window = None
        if restore_main:
            self.show_from_tray()

    def sync_mini_player(self):
        if self.mini_window is None:
            return
        cover = self.vis_pil_frames[0] if self.vis_pil_frames else None
        t_str = f"{fmt_time(self.get_current_pos())} / {fmt_time(self.track_duration) if self.track_duration > 0 else '--:--'}"
        self.mini_window.sync(
            self.current_song_display, self.current_artist_display, t_str,
            self.is_playing, self.is_paused, cover, self._last_accent_tuple[3],
            self.discord_incognito,
        )

    def toggle_discord_incognito(self):
        self.discord_incognito = not self.discord_incognito
        self.btn_incognito.set_active(self.discord_incognito)
        self.btn_incognito.set_text("🙈" if self.discord_incognito else "👁")
        if self.discord_incognito:
            def _clear():
                with self.rpc_lock:
                    if self.rpc_client is not None:
                        try:
                            self.rpc_client.clear()
                        except Exception:
                            pass
            threading.Thread(target=_clear, daemon=True).start()
            self.show_toast("🙈 Инкогнито: статус Discord скрыт")
        else:
            self.update_discord_rpc()
            self.show_toast("👁 Статус Discord снова виден")
        self.sync_mini_player()

    def _init_discord_rpc(self):
        if Presence is None:
            return
        cid = DISCORD_CLIENT_ID.strip()
        if not cid.isdigit():
            return
        now = time.time()
        if now - self._last_rpc_connect_try < 8.0:
            return
        self._last_rpc_connect_try = now

        def worker():
            connected = False
            with self.rpc_lock:
                if self.rpc_client is not None:
                    return
                try:
                    rpc = Presence(cid)
                    rpc.connect()
                    self.rpc_client = rpc
                    connected = True
                except Exception:
                    self.rpc_client = None
            if connected:
                self.update_discord_rpc()

        threading.Thread(target=worker, daemon=True).start()

    def update_discord_rpc(self, lyric_line=None):
        if not self.settings.get("discord_rpc") or self.discord_incognito:
            return
        if self.rpc_client is None:
            self._init_discord_rpc()
            return

        is_playing = self.is_playing
        is_paused = self.is_paused
        song = self.current_song_display
        artist = self.current_artist_display
        dur = self.track_duration
        pos = self.get_current_pos()
        preset = self.settings.get("accent_preset", "Фиолетовый")
        idx_info = f"Трек {self.current_track_idx + 1}/{len(self.playlist)}" if (self.current_track_idx >= 0 and self.playlist) else "Prism Player"
        meta = self.track_meta.get(self.current_title, {}) if self.current_title else {}
        thumb_url = meta.get("thumb_url", "")
        source_url = meta.get("source_url", "")

        def worker():
            with self.rpc_lock:
                if self.rpc_client is None:
                    return
                try:
                    kw = {"large_text": f"{idx_info} • Тема: {preset}"}
                    if thumb_url.startswith("http"):
                        kw["large_image"] = thumb_url

                    btns = []
                    if source_url.startswith("https://"):
                        btns.append({"label": "Слушать трек", "url": source_url})
                    if GITHUB_URL.startswith("https://"):
                        btns.append({"label": "Prism Player", "url": GITHUB_URL})
                    if btns:
                        kw["buttons"] = btns[:2]

                    if not is_playing:
                        kw["details"] = f"Prism Player {APP_VERSION}"
                        kw["state"] = f"Ожидание • {len(self.playlist)} треков"
                    elif is_paused:
                        kw["details"] = song[:120]
                        kw["state"] = f"⏸ На паузе • {artist[:90]}"
                    else:
                        kw["state"] = f"🎤 {lyric_line[:115]}" if lyric_line else artist[:120]
                        kw["details"] = song[:120]
                        if dur > 0:
                            now_t = int(time.time())
                            kw["start"] = now_t - int(pos)
                            kw["end"] = now_t + max(1, int(dur - pos))

                    try:
                        self.rpc_client.update(**kw)
                    except Exception:
                        kw.pop("buttons", None)
                        kw.pop("large_image", None)
                        self.rpc_client.update(**kw)
                except Exception:
                    self.rpc_client = None

        threading.Thread(target=worker, daemon=True).start()

    # ================= JSON И ПОИСК YOUTUBE =================

    def load_json(self, path, default):
        with self._json_lock:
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

    def save_json(self, path, data):
        with self._json_lock:
            try:
                tmp = path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
                os.replace(tmp, path)
            except Exception:
                pass

    def _build_search_ui(self):
        top = ctk.CTkFrame(self.search_drawer, fg_color="transparent")
        top.pack(fill="x", padx=18, pady=(14, 8))
        ctk.CTkLabel(top, text="🔎 Поиск музыки в YouTube", font=("Segoe UI", 16, "bold")).pack(side="left")
        ctk.CTkButton(top, text="✕", width=30, height=26, fg_color="#262636", command=self.toggle_search_drawer).pack(side="right")

        bar = ctk.CTkFrame(self.search_drawer, fg_color="transparent")
        bar.pack(fill="x", padx=16, pady=(0, 10))
        self.yt_search_entry = ctk.CTkEntry(bar, placeholder_text="Введи исполнителя и название трека...", height=36, fg_color="#0b0b12", border_color="#35354c")
        self.yt_search_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.yt_search_entry.bind("<Return>", lambda _e: self.run_yt_search())
        self.btn_yt_go = ctk.CTkButton(bar, text="Найти", width=90, height=36, fg_color="#53428c", command=self.run_yt_search)
        self.btn_yt_go.pack(side="right")

        self.yt_results_scroll = ctk.CTkScrollableFrame(self.search_drawer, fg_color="#0b0b12", corner_radius=14)
        self.yt_results_scroll.pack(fill="both", expand=True, padx=16, pady=(0, 16))
        ctk.CTkLabel(self.yt_results_scroll, text="Напиши название и нажми «Найти»", text_color="#7c7c96").pack(pady=30)

    def toggle_search_drawer(self):
        was = self.search_visible
        self._close_all_drawers()
        if not was:
            self.search_drawer.place(relx=0.18, rely=0.14, relwidth=0.64, relheight=0.72)
            self.search_drawer.lift()
            self.search_visible = True
            self.yt_search_entry.focus_set()

    def run_yt_search(self):
        q = self.yt_search_entry.get().strip()
        if not q:
            return
        for w in self.yt_results_scroll.winfo_children():
            w.destroy()
        ctk.CTkLabel(self.yt_results_scroll, text="⏳ Ищу на YouTube...", font=("Segoe UI", 13)).pack(pady=24)
        self.btn_yt_go.configure(state="disabled")

        def worker():
            results = []
            try:
                opts = {"quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True, "js_runtimes": build_js_runtimes()}
                with yt_dlp.YoutubeDL(opts) as ydl:
                    info = ydl.extract_info(f"ytsearch6:{q}", download=False)
                    for e in (info.get("entries") or []):
                        if e and e.get("url"):
                            results.append({
                                "title": e.get("title", "Без названия"),
                                "channel": e.get("channel") or e.get("uploader") or "YouTube",
                                "duration": e.get("duration") or 0,
                                "url": e.get("url") if str(e.get("url")).startswith("http") else f"https://www.youtube.com/watch?v={e.get('id')}",
                            })
            except Exception:
                pass
            self.ui_call(lambda: self._render_yt_results(results))

        threading.Thread(target=worker, daemon=True).start()

    def _render_yt_results(self, results):
        self.btn_yt_go.configure(state="normal")
        for w in self.yt_results_scroll.winfo_children():
            w.destroy()
        if not results:
            ctk.CTkLabel(self.yt_results_scroll, text="Ничего не найдено :(", text_color="#9898b0").pack(pady=24)
            return
        accent_dark = self._last_accent_tuple[3]
        for item in results:
            card = ctk.CTkFrame(self.yt_results_scroll, fg_color="#161622", corner_radius=12)
            card.pack(fill="x", pady=4, padx=4)
            info_f = ctk.CTkFrame(card, fg_color="transparent")
            info_f.pack(side="left", fill="x", expand=True, padx=12, pady=8)
            ctk.CTkLabel(info_f, text=item["title"], anchor="w", font=("Segoe UI", 12, "bold")).pack(fill="x")
            dur = fmt_time(item["duration"]) if item["duration"] else "--:--"
            ctk.CTkLabel(info_f, text=f"{item['channel']}  •  {dur}", anchor="w", font=("Segoe UI", 11), text_color="#9898b4").pack(fill="x")
            ctk.CTkButton(
                card, text="⬇ Скачать", width=96, height=32, fg_color=accent_dark,
                command=lambda u=item["url"]: self._download_from_search(u),
            ).pack(side="right", padx=12)

    def _download_from_search(self, url):
        self._close_all_drawers()
        self._last_dl_text = ""
        self.btn_link.set_disabled(True)
        self.btn_link.set_text("⏳ Старт...")
        self.show_toast("⏳ Начинаю скачивание трека...")
        threading.Thread(target=self.download_worker, args=(url,), daemon=True).start()

    # ================= ПЛЕЙЛИСТ, УМНАЯ ОЧЕРЕДЬ, РЕДАКТОР И ЭФФЕКТЫ =================

    def _build_playlist_ui(self):
        d_top = ctk.CTkFrame(self.drawer, fg_color="transparent")
        d_top.pack(fill="x", padx=18, pady=(14, 6))
        self.lbl_pl_title = ctk.CTkLabel(d_top, text="📂 Мои треки (0)", font=("Segoe UI", 15, "bold"))
        self.lbl_pl_title.pack(side="left")
        ctk.CTkButton(d_top, text="✕", width=30, height=26, fg_color="#262636", command=self.toggle_playlist_drawer).pack(side="right")

        tab_row = ctk.CTkFrame(self.drawer, fg_color="#0b0b12", corner_radius=12)
        tab_row.pack(fill="x", padx=14, pady=(0, 8))
        self.btn_tab_tracks = ctk.CTkButton(
            tab_row, text="🎵 Все треки", height=32, corner_radius=10,
            fg_color="#53428c", font=("Segoe UI", 12, "bold"),
            command=lambda: self.switch_pl_mode("all"),
        )
        self.btn_tab_tracks.pack(side="left", fill="x", expand=True, padx=4, pady=4)
        self.btn_tab_queue = ctk.CTkButton(
            tab_row, text="📋 Очередь (0)", height=32, corner_radius=10,
            fg_color="transparent", hover_color="#232334", font=("Segoe UI", 12, "bold"),
            command=lambda: self.switch_pl_mode("queue"),
        )
        self.btn_tab_queue.pack(side="right", fill="x", expand=True, padx=4, pady=4)

        self.pl_filter_row = ctk.CTkFrame(self.drawer, fg_color="transparent")
        self.pl_filter_row.pack(fill="x", padx=14, pady=(0, 8))
        self.pl_search_var = tk.StringVar()
        self.pl_search_var.trace_add("write", lambda *_: self.refresh_playlist() if (self.playlist_visible and self.pl_mode == "all") else None)
        ctk.CTkEntry(self.pl_filter_row, placeholder_text="🔍 Поиск по трекам...", textvariable=self.pl_search_var, height=32, fg_color="#0b0b12", border_color="#35354c").pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.btn_fav_filter = ctk.CTkButton(self.pl_filter_row, text="❤️", width=38, height=32, fg_color="#222232", hover_color="#3a2944", command=self.toggle_fav_filter)
        self.btn_fav_filter.pack(side="right")

        self.pl_scroll = ctk.CTkScrollableFrame(self.drawer, fg_color="#0b0b12", corner_radius=14)
        self.pl_scroll.pack(fill="both", expand=True, padx=14, pady=(0, 14))

    def switch_pl_mode(self, mode):
        self.pl_mode = mode
        accent_dark = self._last_accent_tuple[3]
        self.btn_tab_tracks.configure(fg_color=accent_dark if mode == "all" else "transparent")
        self.btn_tab_queue.configure(fg_color=accent_dark if mode == "queue" else "transparent")
        self.refresh_playlist()

    def _update_queue_tab_label(self):
        if hasattr(self, "btn_tab_queue"):
            self.btn_tab_queue.configure(text=f"📋 Очередь ({len(self.play_queue)})")

    def queue_track(self, path):
        self.play_queue.append(path)
        self._update_queue_tab_label()
        if self.playlist_visible and self.pl_mode == "queue":
            self.refresh_playlist()
        name = os.path.splitext(os.path.basename(path))[0]
        self.show_toast(f"📋 В конец очереди ({len(self.play_queue)}): {name[:24]}")

    def queue_track_next(self, path):
        self.play_queue.insert(0, path)
        self._update_queue_tab_label()
        if self.playlist_visible and self.pl_mode == "queue":
            self.refresh_playlist()
        name = os.path.splitext(os.path.basename(path))[0]
        self.show_toast(f"⏭ Играет следующим: {name[:24]}")

    def move_queue_item(self, idx, delta):
        nxt = idx + delta
        if 0 <= idx < len(self.play_queue) and 0 <= nxt < len(self.play_queue):
            self.play_queue[idx], self.play_queue[nxt] = self.play_queue[nxt], self.play_queue[idx]
            self.refresh_playlist()

    def remove_queue_item(self, idx):
        if 0 <= idx < len(self.play_queue):
            self.play_queue.pop(idx)
            self._update_queue_tab_label()
            self.refresh_playlist()

    def play_queue_item(self, idx):
        if 0 <= idx < len(self.play_queue):
            path = self.play_queue.pop(idx)
            self._update_queue_tab_label()
            if os.path.exists(path):
                self.start_playback(path, os.path.splitext(os.path.basename(path))[0])
            self.refresh_playlist()

    def clear_queue(self):
        self.play_queue.clear()
        self._update_queue_tab_label()
        self.refresh_playlist()
        self.show_toast("Очередь очищена")

    def edit_track_modal(self, full_path):
        stem = os.path.splitext(os.path.basename(full_path))[0]
        meta = self.track_meta.get(stem, {})
        def_song, def_art = (meta.get("title", stem), meta.get("artist", "")) if meta else split_artist_title(stem)

        win = ctk.CTkToplevel(self)
        win.title("Редактирование трека")
        win.geometry("430x270")
        win.configure(fg_color="#14141e")
        win.transient(self)
        win.attributes("-topmost", True)

        ctk.CTkLabel(win, text="Название трека:", font=("Segoe UI", 12, "bold")).pack(anchor="w", padx=18, pady=(14, 2))
        e_song = ctk.CTkEntry(win, fg_color="#0c0c14")
        e_song.insert(0, def_song)
        e_song.pack(fill="x", padx=18, pady=(0, 8))

        ctk.CTkLabel(win, text="Исполнитель:", font=("Segoe UI", 12, "bold")).pack(anchor="w", padx=18, pady=(4, 2))
        e_art = ctk.CTkEntry(win, fg_color="#0c0c14")
        e_art.insert(0, def_art)
        e_art.pack(fill="x", padx=18, pady=(0, 14))

        def save_edit():
            s, a = e_song.get().strip(), e_art.get().strip()
            if s:
                entry = dict(self.track_meta.get(stem, {}))
                entry["title"] = s
                entry["artist"] = a or "Неизвестный исполнитель"
                self.track_meta[stem] = entry
                self.save_json(META_FILE, self.track_meta)
                if full_path == self.current_path:
                    self.current_song_display, self.current_artist_display = s, entry["artist"]
                    self.stage.itemconfig(self.title_item, text=s)
                    self.stage.itemconfig(self.artist_item, text=self.current_artist_display)
                    self.reposition_left_controls()
                    self.sync_mini_player()
                    self.update_discord_rpc()
                self.show_toast("✅ Метаданные обновлены")
            win.destroy()

        row = ctk.CTkFrame(win, fg_color="transparent")
        row.pack(fill="x", padx=18)
        ctk.CTkButton(row, text="💾 Сохранить", fg_color=self._last_accent_tuple[3], command=save_edit).pack(side="left", fill="x", expand=True, padx=(0, 6))
        ctk.CTkButton(row, text="🌀 Slowed", width=88, fg_color="#2a2442", hover_color="#3e3561", command=lambda: (win.destroy(), self.make_audio_fx(full_path, "slowed"))).pack(side="left", padx=(0, 6))
        ctk.CTkButton(row, text="⚡ Nightcore", width=96, fg_color="#3b2442", hover_color="#593563", command=lambda: (win.destroy(), self.make_audio_fx(full_path, "nightcore"))).pack(side="right")

    def make_audio_fx(self, full_path, fx_type="slowed"):
        stem = os.path.splitext(os.path.basename(full_path))[0]
        suffix = " (Slowed + Reverb)" if fx_type == "slowed" else " (Nightcore)"
        af_filter = "asetrate=44100*0.84,aresample=44100,aecho=0.8:0.88:60:0.4" if fx_type == "slowed" else "asetrate=44100*1.22,aresample=44100"
        out_path = os.path.join(TRACKS_DIR, f"{stem}{suffix}.mp3")
        if os.path.exists(out_path):
            self.show_toast(f"Версия {suffix.strip()} уже есть!")
            return
        self.show_toast(f"⏳ Создаю {suffix.strip()}...")

        def worker():
            ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
            try:
                subprocess.run(
                    [ffmpeg_exe, "-y", "-i", full_path, "-vn", "-af", af_filter, "-ab", "192k", out_path],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WIN, timeout=90,
                )
                cov_src = os.path.join(COVERS_DIR, f"{safe_name(stem)}.jpg")
                cov_dst = os.path.join(COVERS_DIR, f"{safe_name(stem + suffix)}.jpg")
                if os.path.exists(cov_src) and not os.path.exists(cov_dst):
                    shutil.copyfile(cov_src, cov_dst)
                self.ui_call(lambda: (self.refresh_playlist(), self.show_toast(f"✅ {suffix.strip()} готов!")))
            except Exception:
                self.ui_call(lambda: self.show_toast("❌ Ошибка обработки аудио"))

        threading.Thread(target=worker, daemon=True).start()

    # ================= СОВРЕМЕННОЕ МЕНЮ НАСТРОЕК (SIDE-NAV) =================

    def _setting_card(self, parent, title, subtitle=""):
        card = ctk.CTkFrame(parent, fg_color="#181824", corner_radius=14, border_width=1, border_color="#27273a")
        card.pack(fill="x", padx=4, pady=5)
        left = ctk.CTkFrame(card, fg_color="transparent")
        left.pack(side="left", fill="both", expand=True, padx=14, pady=10)
        lbl_t = ctk.CTkLabel(left, text=title, anchor="w", font=("Segoe UI", 13, "bold"))
        lbl_t.pack(fill="x")
        if subtitle:
            ctk.CTkLabel(left, text=subtitle, anchor="w", font=("Segoe UI", 11), text_color="#8e8ea8").pack(fill="x")
        right = ctk.CTkFrame(card, fg_color="transparent")
        right.pack(side="right", padx=14, pady=10)
        return card, lbl_t, right

    def build_settings_ui(self):
        s_top = ctk.CTkFrame(self.settings_drawer, fg_color="transparent")
        s_top.pack(fill="x", padx=20, pady=(16, 10))
        ctk.CTkLabel(s_top, text=f"⚙ Настройки Prism Player {APP_VERSION}", font=("Segoe UI", 18, "bold")).pack(side="left")
        ctk.CTkButton(s_top, text="✕", width=32, height=28, fg_color="#242436", corner_radius=10, command=self.toggle_settings_drawer).pack(side="right")

        body = ctk.CTkFrame(self.settings_drawer, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=16, pady=(0, 16))

        nav = ctk.CTkFrame(body, fg_color="#0d0d14", width=185, corner_radius=16)
        nav.pack(side="left", fill="y", padx=(0, 12))
        nav.pack_propagate(False)

        self.settings_content = ctk.CTkFrame(body, fg_color="#0d0d14", corner_radius=16)
        self.settings_content.pack(side="right", fill="both", expand=True)

        self.set_pages = {}
        self.nav_buttons = {}
        categories = [
            ("view", "🎨 Оформление"),
            ("player", "🎵 Плеер и звук"),
            ("lyrics", "💬 Текст песен"),
            ("stats", "📊 Статистика"),
            ("system", "⚙ Система"),
        ]
        for key, label in categories:
            btn = ctk.CTkButton(
                nav, text=label, anchor="w", height=38, corner_radius=12,
                fg_color="transparent", hover_color="#1d1d2c", font=("Segoe UI", 12, "bold"),
                command=lambda k=key: self.show_settings_page(k),
            )
            btn.pack(fill="x", padx=10, pady=(8 if key == "view" else 3, 0))
            self.nav_buttons[key] = btn
            self.set_pages[key] = ctk.CTkScrollableFrame(self.settings_content, fg_color="transparent")

        self.themeable_switches, self.themeable_sliders, self.themeable_segs, self.themeable_btns = [], [], [], []

        p_view = self.set_pages["view"]
        _, _, r = self._setting_card(p_view, "Задний фон", "Живые градиенты, обложка трека или чистый тёмный фон")
        mode_map = {"rgb": "Плавающий RGB", "cover": "Обложка", "minimal": "Тёмный"}
        self.seg_bg = ctk.CTkSegmentedButton(r, values=["Плавающий RGB", "Обложка", "Тёмный"], command=self.on_bg_mode_change)
        self.seg_bg.set(mode_map.get(self.settings.get("bg_mode", "rgb"), "Плавающий RGB"))
        self.seg_bg.pack()
        self.themeable_segs.append(self.seg_bg)

        _, _, r = self._setting_card(p_view, "Плавность RGB", "Влияет на нагрузку процессора")
        self.seg_rgb_q = ctk.CTkSegmentedButton(r, values=["Статика", "Эконом", "Плавный"], command=self.on_rgb_quality_change)
        self.seg_rgb_q.set(self.settings.get("rgb_quality", "Эконом"))
        self.seg_rgb_q.pack()
        self.themeable_segs.append(self.seg_rgb_q)

        _, _, r = self._setting_card(p_view, "Стиль обложки", "Стеклянная карточка или крутящаяся пластинка")
        self.seg_cov_style = ctk.CTkSegmentedButton(r, values=["Карточка", "Винил"], command=self.on_cover_style_change)
        self.seg_cov_style.set(self.settings.get("cover_style", "Карточка"))
        self.seg_cov_style.pack()
        self.themeable_segs.append(self.seg_cov_style)

        _, _, r = self._setting_card(p_view, "Акцентный цвет", "Единый цвет кнопок, ползунков и подсветки")
        self.opt_accent = ctk.CTkOptionMenu(r, values=list(ACCENT_PRESETS.keys()) + ["Под обложку"], command=self.on_accent_change)
        self.opt_accent.set(self.settings.get("accent_preset", "Фиолетовый"))
        self.opt_accent.pack()

        _, _, r = self._setting_card(p_view, "Аудио-визуализатор", "Живые полоски эквалайзера под обложкой")
        self.sw_vis = ctk.CTkSwitch(r, text="", width=46, command=self.on_visualizer_toggle)
        if self.settings.get("show_visualizer", True):
            self.sw_vis.select()
        self.sw_vis.pack()
        self.themeable_switches.append(self.sw_vis)

        _, self.lbl_blur, r = self._setting_card(p_view, f"Размытие обложки: {int(self.settings.get('cover_blur', 42))}", "Для режима фона «Обложка»")
        self.sl_blur = ctk.CTkSlider(r, width=160, from_=10, to=80, number_of_steps=14, command=self.on_cover_blur_change)
        self.sl_blur.set(float(self.settings.get("cover_blur", 42)))
        self.sl_blur.pack()
        self.themeable_sliders.append(self.sl_blur)

        _, self.lbl_bright, r = self._setting_card(p_view, f"Яркость фона: {int(self.settings.get('cover_brightness', 0.28) * 100)}%", "Затемнение фоновой обложки")
        self.sl_bright = ctk.CTkSlider(r, width=160, from_=0.10, to=0.65, number_of_steps=11, command=self.on_cover_bright_change)
        self.sl_bright.set(float(self.settings.get("cover_brightness", 0.28)))
        self.sl_bright.pack()
        self.themeable_sliders.append(self.sl_bright)

        _, _, r = self._setting_card(p_view, "Своя GIF / картинка", "Вернуть автоматические обложки треков")
        ctk.CTkButton(r, text="🔄 Сбросить", width=110, fg_color="#252536", command=self.reset_manual_visual).pack()

        p_play = self.set_pages["player"]
        for key, title, sub in [
            ("auto_next", "Авто-следующий трек", "Автоматически включать следующий трек в списке"),
            ("fade_audio", "Плавное затухание звука", "Мягкий fade-in / fade-out при паузе"),
            ("normalize_audio", "Авто-нормализация YouTube", "Выравнивать громкость скачиваемых треков (-14 LUFS)"),
            ("start_fullscreen", "Открывать во весь экран", "Полноэкранный режим при запуске плеера"),
        ]:
            _, _, r = self._setting_card(p_play, title, sub)
            sw = ctk.CTkSwitch(r, text="", width=46)
            sw.configure(command=lambda k=key, s=sw: self._toggle_bool(k, s))
            if self.settings.get(key, False):
                sw.select()
            sw.pack()
            self.themeable_switches.append(sw)

        _, self.lbl_sleep, r = self._setting_card(p_play, "Таймер сна: Выкл", "Поставит музыку на паузу по истечении времени")
        self.seg_sleep = ctk.CTkSegmentedButton(r, values=["Выкл", "15м", "30м", "60м"], command=self.on_sleep_timer_change)
        self.seg_sleep.set("Выкл")
        self.seg_sleep.pack()
        self.themeable_segs.append(self.seg_sleep)

        p_txt = self.set_pages["lyrics"]
        _, _, r = self._setting_card(p_txt, "Размер шрифта текста", "Масштаб караоке-строк справа")
        self.seg_font = ctk.CTkSegmentedButton(r, values=["Мелкий", "Средний", "Крупный"], command=self.on_font_scale_change)
        self.seg_font.set(self.settings.get("font_scale", "Средний"))
        self.seg_font.pack()
        self.themeable_segs.append(self.seg_font)

        _, self.lbl_def_off, r = self._setting_card(p_txt, f"Стартовый сдвиг: {self.settings.get('default_offset', 1.5):+.1f}с", "Смещение текста по умолчанию для новых треков")
        self.sl_def_off = ctk.CTkSlider(r, width=160, from_=-3.0, to=3.0, number_of_steps=12, command=self.on_default_offset_change)
        self.sl_def_off.set(float(self.settings.get("default_offset", 1.5)))
        self.sl_def_off.pack()
        self.themeable_sliders.append(self.sl_def_off)

        _, _, r = self._setting_card(p_txt, "Субтитры при сворачивании (OSD)", "Автоматически включать плавающие субтитры поверх игр")
        sw_osd = ctk.CTkSwitch(r, text="", width=46)
        sw_osd.configure(command=lambda s=sw_osd: self._toggle_bool("osd_on_minimize", s))
        if self.settings.get("osd_on_minimize", False):
            sw_osd.select()
        sw_osd.pack()
        self.themeable_switches.append(sw_osd)

        _, _, r = self._setting_card(p_txt, "Ручной поиск текста", "Если слова не нашлись из-за названия видео")
        b_lrc = ctk.CTkButton(r, text="🔍 Найти текст", width=130, command=self.prompt_lyrics_search)
        b_lrc.pack()
        self.themeable_btns.append(b_lrc)

        self.p_stats = self.set_pages["stats"]

        p_sys = self.set_pages["system"]
        for key, title, sub, cb in [
            ("tray_on_close", "Сворачивать в трей при закрытии (✕)", "Плеер продолжит играть у часов", None),
            ("tray_on_minimize", "Прятать в трей при сворачивании", "Скрывать иконку с панели задач", None),
            ("global_media_keys", "Глобальные медиа-клавиши (Fn)", "Play/Pause, Next, Prev работают поверх игр и браузера", self.on_media_keys_toggle),
            ("autostart", "Запускать вместе с Windows", "Автоматически стартует в системном трее", self.on_autostart_toggle),
        ]:
            _, _, r = self._setting_card(p_sys, title, sub)
            sw = ctk.CTkSwitch(r, text="", width=46)
            if cb:
                sw.configure(command=lambda f=cb, s=sw: f(s))
            else:
                sw.configure(command=lambda k=key, s=sw: self._toggle_bool(k, s))
            if self.settings.get(key, False):
                sw.select()
            sw.pack()
            self.themeable_switches.append(sw)

        _, _, r = self._setting_card(p_sys, "Discord Rich Presence", "Показывать трек, обложку и караоке-строки в Discord")
        self.sw_rpc = ctk.CTkSwitch(r, text="", width=46, command=self.on_discord_toggle)
        if self.settings.get("discord_rpc", True):
            self.sw_rpc.select()
        self.sw_rpc.pack()
        self.themeable_switches.append(self.sw_rpc)

        _, self.lbl_cache_info, r = self._setting_card(p_sys, "Файлы и кэш", "Подсчёт занятого места")
        b_box = ctk.CTkFrame(r, fg_color="transparent")
        b_box.pack()
        ctk.CTkButton(b_box, text="📂 Папка", width=86, fg_color="#252536", command=self.open_data_folder).pack(side="left", padx=(0, 6))
        ctk.CTkButton(b_box, text="🧹 Кэш", width=80, fg_color="#38222e", command=self.clear_cache_files).pack(side="left")

        _, _, r = self._setting_card(p_sys, "Полный выход", "Закрыть Prism Player и убрать иконку из трея")
        ctk.CTkButton(r, text="⏻ Выйти", width=110, fg_color="#4a222b", hover_color="#6b2e3b", command=self.quit_app).pack()

        self.active_settings_page = "view"
        self.show_settings_page("view")

    def show_settings_page(self, key):
        self.active_settings_page = key
        for k, frame in self.set_pages.items():
            frame.pack_forget()
            self.nav_buttons[k].configure(fg_color=self._last_accent_tuple[3] if k == key else "transparent")
        if key == "stats":
            self._rebuild_stats_page()
        self.set_pages[key].pack(fill="both", expand=True, padx=10, pady=10)

    def _rebuild_stats_page(self):
        for w in self.p_stats.winfo_children():
            w.destroy()
        tot_sec = int(self.stats.get("total_seconds", 0))
        hrs, rem = divmod(tot_sec, 3600)
        mins = rem // 60
        _, _, r = self._setting_card(self.p_stats, f"Общее время прослушивания: {hrs} ч {mins} мин", f"Всего треков в библиотеке: {len(self.playlist)}")
        ctk.CTkButton(r, text="🗑 Сбросить", width=96, fg_color="#38222e", command=self._reset_stats).pack()

        tracks_map = self.stats.get("tracks", {})
        top = sorted(tracks_map.items(), key=lambda x: x[1], reverse=True)[:5]
        card = ctk.CTkFrame(self.p_stats, fg_color="#181824", corner_radius=14, border_width=1, border_color="#27273a")
        card.pack(fill="x", padx=4, pady=6)
        ctk.CTkLabel(card, text="🏆 Топ-5 любимых треков", anchor="w", font=("Segoe UI", 14, "bold")).pack(fill="x", padx=14, pady=(12, 6))
        if not top:
            ctk.CTkLabel(card, text="Послушай музыку немного, и здесь появится твой топ!", anchor="w", text_color="#8e8ea8").pack(fill="x", padx=14, pady=(0, 12))
        else:
            for idx, (name, sec) in enumerate(top, 1):
                m = max(1, int(sec) // 60)
                ctk.CTkLabel(card, text=f"{idx}. {name}  —  {m} мин", anchor="w", font=("Segoe UI", 12)).pack(fill="x", padx=14, pady=3)
            ctk.CTkFrame(card, height=8, fg_color="transparent").pack()

    def _reset_stats(self):
        self.stats = {"total_seconds": 0, "tracks": {}}
        self.save_json(STATS_FILE, self.stats)
        self._rebuild_stats_page()
        self.show_toast("Статистика сброшена")

    def _toggle_bool(self, key, sw):
        self.settings[key] = bool(sw.get())
        self.save_json(SETTINGS_FILE, self.settings)

    def on_autostart_toggle(self, sw):
        val = bool(sw.get())
        self.settings["autostart"] = val
        self.save_json(SETTINGS_FILE, self.settings)
        set_windows_autostart(val)
        self.show_toast("✅ Автозапуск включён" if val else "Автозапуск отключён")

    def on_visualizer_toggle(self):
        val = bool(self.sw_vis.get())
        self.settings["show_visualizer"] = val
        self.save_json(SETTINGS_FILE, self.settings)
        for b in self.spec_bars:
            self.stage.itemconfig(b, state="normal" if val else "hidden")

    def on_cover_style_change(self, val):
        self.settings["cover_style"] = val
        self.save_json(SETTINGS_FILE, self.settings)
        self._refresh_visual_display()

    def _refresh_visual_display(self):
        _, H, _, lw, _ = self.get_layout_metrics()
        glass_h = min(256, max(200, int(H * 0.34)))
        w, h = lw - 24, glass_h - 24
        if self.vis_pil_frames or self.settings.get("cover_style") == "Винил":
            self.stage.itemconfig(self.vis_placeholder, state="hidden")
            self._rebuild_vis_photos(w, h)
        else:
            self.vinyl_photos = []
            self.gif_photos = []
            self.stage.itemconfig(self.vis_item, image="")
            self.stage.itemconfig(self.vis_placeholder, state="normal")

    def on_media_keys_toggle(self, sw):
        val = bool(sw.get())
        self.settings["global_media_keys"] = val
        self.media_keys.enabled = val
        self.save_json(SETTINGS_FILE, self.settings)

    def on_discord_toggle(self):
        val = bool(self.sw_rpc.get())
        self.settings["discord_rpc"] = val
        self.save_json(SETTINGS_FILE, self.settings)
        if val:
            self._init_discord_rpc()
        else:
            def _clr():
                with self.rpc_lock:
                    if self.rpc_client is not None:
                        try:
                            self.rpc_client.clear()
                        except Exception:
                            pass
            threading.Thread(target=_clr, daemon=True).start()

    def on_sleep_timer_change(self, val):
        mins = {"15м": 15, "30м": 30, "60м": 60}.get(val, 0)
        self.sleep_deadline = (time.time() + mins * 60) if mins > 0 else 0.0
        self.lbl_sleep.configure(text=f"Таймер сна: {val}" if mins > 0 else "Таймер сна: Выкл")
        if mins > 0:
            self.show_toast(f"⏲ Таймер сна: {mins} мин")

    def _update_cache_label(self):
        total = sum(
            os.path.getsize(os.path.join(f, fn))
            for f in (TRACKS_DIR, COVERS_DIR, LYRICS_DIR, WAVES_DIR) if os.path.exists(f)
            for fn in os.listdir(f) if os.path.isfile(os.path.join(f, fn))
        )
        self.lbl_cache_info.configure(text=f"Занято на диске (треки + кэш): {total / (1024 * 1024):.1f} МБ")

    def open_data_folder(self):
        try:
            os.startfile(os.path.abspath(BASE_DATA))
        except Exception:
            pass

    def clear_cache_files(self):
        for folder in (COVERS_DIR, LYRICS_DIR, WAVES_DIR):
            if os.path.exists(folder):
                for f in os.listdir(folder):
                    try:
                        os.remove(os.path.join(folder, f))
                    except Exception:
                        pass
        self._update_cache_label()
        self.show_toast("🧹 Кэш очищен")

    def apply_accent_theme(self):
        preset = self.settings.get("accent_preset", "Фиолетовый")
        if preset == "Под обложку" and self.current_bg_pil is not None:
            tup = extract_accent_from_image(self.current_bg_pil)
        else:
            tup = ACCENT_PRESETS.get(preset, ACCENT_PRESETS["Фиолетовый"])
        self._last_accent_tuple = tup
        rgb, hex_main, hex_light, hex_dark = tup

        self.progress_slider.set_accent(hex_main, hex_light)
        self.vol_slider.set_accent(hex_main, hex_light)
        for b in self.spec_bars:
            self.stage.itemconfig(b, fill=hex_main)
        for btn in (
            self.btn_shuf, self.btn_rep, self.btn_vis, self.btn_cfg, self.btn_fs,
            self.btn_mini, self.btn_osd, self.btn_incognito, self.btn_pl, self.btn_file,
            self.btn_yt, self.btn_link, self.btn_lrc_search, self.btn_like_main, *self.off_btns,
        ):
            btn.set_accent(rgb)

        for sw in getattr(self, "themeable_switches", []):
            sw.configure(progress_color=hex_main)
        for sl in getattr(self, "themeable_sliders", []):
            sl.configure(progress_color=hex_main, button_color=hex_light)
        for sg in getattr(self, "themeable_segs", []):
            sg.configure(selected_color=hex_dark, selected_hover_color=hex_main)
        for b in getattr(self, "themeable_btns", []):
            b.configure(fg_color=hex_dark, hover_color=hex_main)
        if hasattr(self, "btn_yt_go"):
            self.btn_yt_go.configure(fg_color=hex_dark, hover_color=hex_main)
        if hasattr(self, "opt_accent"):
            self.opt_accent.configure(fg_color="#232334", button_color=hex_dark, button_hover_color=hex_main)
        if hasattr(self, "nav_buttons"):
            self.nav_buttons[self.active_settings_page].configure(fg_color=hex_dark)
        if hasattr(self, "btn_tab_tracks"):
            self.btn_tab_tracks.configure(fg_color=hex_dark if self.pl_mode == "all" else "transparent")
            self.btn_tab_queue.configure(fg_color=hex_dark if self.pl_mode == "queue" else "transparent")

        self._rebuild_ambient_glow()
        if self.settings.get("cover_style") == "Винил" and not self.vis_pil_frames:
            self._refresh_visual_display()

    def _rebuild_ambient_glow(self):
        if self._glass_size[0] > 0:
            _, H, lx, lw, _ = self.get_layout_metrics()
            top_y = max(20, int(H * 0.04))
            vis_y = top_y + 42
            glass_h = self._glass_size[1]
            self.glow_photo = make_ambient_glow(lw, glass_h, self._last_accent_tuple[0])
            self.stage.itemconfig(self.glow_item, image=self.glow_photo)
            self.stage.coords(self.glow_item, lx - 40, vis_y - 40)

    def on_accent_change(self, val):
        self.settings["accent_preset"] = val
        self.save_json(SETTINGS_FILE, self.settings)
        self.apply_accent_theme()
        self.update_discord_rpc()

    def on_cover_blur_change(self, val):
        self.settings["cover_blur"] = int(val)
        self.lbl_blur.configure(text=f"Размытие обложки: {int(val)}")
        self.save_json(SETTINGS_FILE, self.settings)
        if self.settings.get("bg_mode") == "cover":
            self.apply_background_mode()

    def on_cover_bright_change(self, val):
        self.settings["cover_brightness"] = round(float(val), 2)
        self.lbl_bright.configure(text=f"Яркость фона: {int(float(val) * 100)}%")
        self.save_json(SETTINGS_FILE, self.settings)
        if self.settings.get("bg_mode") == "cover":
            self.apply_background_mode()

    def toggle_settings_drawer(self):
        was = self.settings_visible
        self._close_all_drawers()
        if not was:
            self._update_cache_label()
            if self.active_settings_page == "stats":
                self._rebuild_stats_page()
            self.settings_drawer.place(relx=0.14, rely=0.09, relwidth=0.72, relheight=0.82)
            self.settings_drawer.lift()
            self.settings_visible = True

    def on_bg_mode_change(self, val):
        self.settings["bg_mode"] = {"Плавающий RGB": "rgb", "Обложка": "cover", "Тёмный": "minimal"}.get(val, "rgb")
        self.save_json(SETTINGS_FILE, self.settings)
        self.apply_background_mode()
        if self.settings["bg_mode"] == "rgb":
            self.trigger_rgb_frame()

    def on_rgb_quality_change(self, val):
        self.settings["rgb_quality"] = val
        self.save_json(SETTINGS_FILE, self.settings)
        if self.settings.get("bg_mode") == "rgb":
            self.trigger_rgb_frame()
            if self._rgb_job:
                self.after_cancel(self._rgb_job)
                self._rgb_job = None
            self.rgb_background_loop()

    def on_font_scale_change(self, val):
        self.settings["font_scale"] = val
        self.save_json(SETTINGS_FILE, self.settings)
        base_fs = self.get_base_font_size()
        for i, item_id in enumerate(self.canvas_items):
            f_size = int(base_fs + 10 * self.line_w[i])
            self.line_fs[i] = f_size
            self.stage.itemconfig(item_id, font=("Segoe UI", f_size, "bold"))
            bbox = self.stage.bbox(item_id)
            self.line_h[i] = (bbox[3] - bbox[1]) if bbox else 45
        self.relayout_lyrics()
        self.wake_animation()

    def on_default_offset_change(self, val):
        r = round(float(val) * 2) / 2
        self.settings["default_offset"] = r
        self.lbl_def_off.configure(text=f"Стартовый сдвиг: {r:+.1f}с")
        self.save_json(SETTINGS_FILE, self.settings)

    def reset_manual_visual(self):
        self.settings["manual_visual_path"] = ""
        self.save_json(SETTINGS_FILE, self.settings)
        self.clear_visual()
        if self.current_title:
            self.try_load_track_cover(self.current_title)
        self.apply_background_mode()
        self.show_toast("🔄 Возвращены обложки треков")

    # ================= АДАПТИВНАЯ ВЁРСТКА И СТЕКЛО =================

    def get_layout_metrics(self, W=None, H=None):
        W = W or max(800, self.stage.winfo_width())
        H = H or max(600, self.stage.winfo_height())
        lx = int(W * 0.05)
        lw = min(430, max(320, int(W * 0.32)))
        rx = lx + lw + int(W * 0.055)
        return W, H, lx, lw, rx

    def reposition_left_controls(self, W=None, H=None):
        W, H, lx, lw, _ = self.get_layout_metrics(W, H)
        top_y = max(20, int(H * 0.04))
        vis_y = top_y + 42
        glass_h = min(256, max(200, int(H * 0.34)))

        spec_y = vis_y + glass_h + 24
        step = lw / len(self.spec_bars)
        for i, bar in enumerate(self.spec_bars):
            bx = lx + int(i * step + step * 0.5)
            h_bar = 2 + self.spec_vals[i] * 18
            self.stage.coords(bar, bx, spec_y - h_bar * 0.5, bx, spec_y + h_bar * 0.5)
            self.stage.itemconfig(bar, state="normal" if self.settings.get("show_visualizer", True) else "hidden")

        ctrl_y = spec_y + 18
        self.stage.coords(self.title_item, lx, ctrl_y)
        self.stage.itemconfig(self.title_item, width=lw - 42)
        self.btn_like_main.place(lx + lw - 34, ctrl_y)
        t_box = self.stage.bbox(self.title_item)
        t_h = max(28, (t_box[3] - t_box[1]) if t_box else 28)

        artist_y = ctrl_y + t_h + 4
        self.stage.coords(self.artist_item, lx, artist_y)
        self.stage.itemconfig(self.artist_item, width=lw)
        a_box = self.stage.bbox(self.artist_item)
        a_h = (a_box[3] - a_box[1]) if a_box else 20

        prog_y = artist_y + a_h + 14
        self.stage.coords(self.time_cur_item, lx, prog_y + 2)
        self.stage.coords(self.time_tot_item, lx + lw, prog_y + 2)
        self.progress_slider.place(lx + 48, prog_y, lw - 96)

        btns_y = prog_y + 30
        self.btn_shuf.place(lx, btns_y)
        self.btn_prev.place(lx + 48, btns_y)
        play_w = lw - 192
        self.btn_play.place(lx + 100, btns_y, w=play_w)
        self.btn_next.place(lx + 106 + play_w, btns_y)
        self.btn_rep.place(lx + lw - 42, btns_y)

        acts_y = btns_y + 44
        gap = 6
        w_pl = int(lw * 0.27)
        w_file = int(lw * 0.21)
        w_yt = int(lw * 0.24)
        w_link = lw - w_pl - w_file - w_yt - 3 * gap
        self.btn_pl.place(lx, acts_y, w=w_pl)
        self.btn_file.place(lx + w_pl + gap, acts_y, w=w_file)
        self.btn_yt.place(lx + w_pl + w_file + 2 * gap, acts_y, w=w_yt)
        self.btn_link.place(lx + w_pl + w_file + w_yt + 3 * gap, acts_y, w=w_link)

        vol_y = acts_y + 40
        self.stage.coords(self.vol_icon_item, lx, vol_y)
        self.vol_slider.place(lx + 32, vol_y, lw - 32)

    def on_stage_resize(self, event):
        W, H = event.width, event.height
        if W < 200 or H < 200 or (W, H) == self._last_size:
            return
        self._last_size = (W, H)
        _, _, lx, lw, rx = self.get_layout_metrics(W, H)

        top_y = max(20, int(H * 0.04))
        self.btn_vis.place(lx, top_y)
        self.btn_mini.place(lx + 90, top_y)
        self.btn_osd.place(lx + 152, top_y)
        self.btn_fs.place(lx + lw - 52, top_y)
        self.btn_cfg.place(lx + lw - 88, top_y)
        self.btn_incognito.place(lx + lw - 124, top_y)

        self.stage.coords(self.status_item, rx, top_y + 5)

        pill_w = 226
        pill_x = W - int(W * 0.04) - pill_w
        self.lrc_pill_photo = make_glass_rect(pill_w, 32, radius=13, fill=(255, 255, 255, 16), border=(255, 255, 255, 48))
        self.stage.itemconfig(self.lrc_pill_item, image=self.lrc_pill_photo)
        self.stage.coords(self.lrc_pill_item, pill_x, top_y - 3)

        bx = W - int(W * 0.04) - 4
        for btn in reversed(self.off_btns):
            bx -= 42
            btn.place(bx, top_y)
            bx -= 3
        bx -= 33
        self.btn_lrc_search.place(bx, top_y)

        vis_y = top_y + 42
        glass_h = min(256, max(200, int(H * 0.34)))
        if self._glass_size != (lw, glass_h):
            self._glass_size = (lw, glass_h)
            self.vis_glass_photo = make_glass_rect(lw, glass_h, radius=26, fill=(255, 255, 255, 22), border=(255, 255, 255, 85), inner_border=(255, 255, 255, 26))
            self.stage.itemconfig(self.vis_glass_item, image=self.vis_glass_photo)
            self._rebuild_ambient_glow()

        vis_w, vis_h = lw - 24, glass_h - 24
        self.stage.coords(self.vis_glass_item, lx, vis_y)
        self._place_vis_item(lx, vis_y, lw, glass_h)
        self.stage.coords(self.vis_placeholder, lx + lw // 2, vis_y + glass_h // 2)
        if self._vis_render_size != (vis_w, vis_h) and (self.vis_pil_frames or self.settings.get("cover_style") == "Винил"):
            self._rebuild_vis_photos(vis_w, vis_h)

        self.reposition_left_controls(W, H)

        wrap_w = max(220, W - rx - 60)
        for i, item_id in enumerate(self.canvas_items):
            self.stage.itemconfig(item_id, width=wrap_w)
            bbox = self.stage.bbox(item_id)
            self.line_h[i] = (bbox[3] - bbox[1]) if bbox else 45
        self.relayout_lyrics()
        self.wake_animation()

        if self.settings.get("bg_mode") == "cover":
            self.apply_background_mode()
        elif self.settings.get("bg_mode") == "rgb":
            self.trigger_rgb_frame()

    def _place_vis_item(self, lx, vis_y, lw, glass_h):
        if self.settings.get("cover_style") == "Винил":
            diam = min(lw - 24, glass_h - 24)
            self.stage.coords(self.vis_item, lx + (lw - diam) // 2, vis_y + (glass_h - diam) // 2)
        else:
            self.stage.coords(self.vis_item, lx + 12, vis_y + 12)

    def toggle_fullscreen(self):
        self.is_fullscreen = not self.is_fullscreen
        self.attributes("-fullscreen", self.is_fullscreen)

    def exit_fullscreen(self):
        self.is_fullscreen = False
        self.attributes("-fullscreen", False)

    def toggle_playlist_drawer(self):
        was = self.playlist_visible
        self._close_all_drawers()
        if not was:
            self.playlist_visible = True
            self.drawer.place(relx=0.05, rely=0.10, relwidth=0.48, relheight=0.80)
            self.drawer.lift()
            self.refresh_playlist()

    def apply_background_mode(self):
        self._bg_photo_size = (0, 0)
        mode = self.settings.get("bg_mode", "rgb")
        if mode == "minimal":
            self.bg_photo = None
            self.stage.itemconfig(self.bg_item, image="")
        elif mode == "cover":
            if self.current_bg_pil is not None:
                W = max(800, self.stage.winfo_width())
                H = max(600, self.stage.winfo_height())
                blur = int(self.settings.get("cover_blur", 42))
                bright = float(self.settings.get("cover_brightness", 0.28))
                src = self.current_bg_pil.convert("RGB")

                def worker():
                    try:
                        bg = src.resize((W, H), BILINEAR)
                        bg = ImageEnhance.Brightness(bg.filter(ImageFilter.GaussianBlur(radius=blur))).enhance(bright)
                        self.ui_call(lambda im=bg, sz=(W, H): self._apply_bg_pil(im, sz))
                    except Exception:
                        pass

                threading.Thread(target=worker, daemon=True).start()
            else:
                self.bg_photo = None
                self.stage.itemconfig(self.bg_item, image="")

    def _apply_bg_pil(self, pil_img, sz):
        self._rgb_busy = False
        if self._is_quitting:
            return
        cur_w = max(800, self.stage.winfo_width())
        cur_h = max(600, self.stage.winfo_height())
        if sz != (cur_w, cur_h):
            return
        self.bg_photo = ImageTk.PhotoImage(pil_img)
        self._bg_photo_size = sz
        self.stage.itemconfig(self.bg_item, image=self.bg_photo)

    def trigger_rgb_frame(self):
        if self._rgb_busy or self._is_quitting:
            return
        self._rgb_busy = True
        W = max(800, self.stage.winfo_width())
        H = max(600, self.stage.winfo_height())
        phase = self.rgb_phase

        def worker():
            try:
                w, h = 40, 22
                img = Image.new("RGB", (w, h), (9, 9, 13))
                draw = ImageDraw.Draw(img)
                blobs = [
                    (0.30, 0.32, 0.42, 0.00, 1.0, 0.8),
                    (0.74, 0.28, 0.38, 0.28, -0.8, 1.1),
                    (0.38, 0.76, 0.44, 0.55, 0.9, -0.7),
                    (0.76, 0.72, 0.40, 0.82, -1.1, -0.9),
                ]
                for cx, cy, rad, off, sx, sy in blobs:
                    bx = (cx + 0.18 * math.sin(phase * sx + off * 6.0)) * w
                    by = (cy + 0.18 * math.cos(phase * sy + off * 6.0)) * h
                    rx, ry = rad * w, rad * h
                    r, g, b = colorsys.hsv_to_rgb((phase * 0.08 + off) % 1.0, 0.80, 0.30)
                    draw.ellipse((bx - rx, by - ry, bx + rx, by + ry), fill=(int(r * 255), int(g * 255), int(b * 255)))
                out = img.filter(ImageFilter.GaussianBlur(radius=5)).resize((W, H), BILINEAR)
                self.ui_call(lambda im=out, sz=(W, H): self._apply_bg_pil(im, sz))
            except Exception:
                self._rgb_busy = False

        threading.Thread(target=worker, daemon=True).start()

    def rgb_background_loop(self):
        if self._is_quitting:
            return
        q = self.settings.get("rgb_quality", "Эконом")
        can_draw = (
            self.settings.get("bg_mode", "rgb") == "rgb"
            and self.state() not in ("iconic", "withdrawn")
            and not self.is_seeking
            and not self.playlist_visible
            and not self.settings_visible
            and not self.search_visible
        )
        if can_draw:
            if q == "Статика":
                if self.bg_photo is None:
                    self.trigger_rgb_frame()
                self._rgb_job = self.after(900, self.rgb_background_loop)
                return
            self.rgb_phase += 0.05 if q == "Плавный" else 0.08
            self.trigger_rgb_frame()

        delay = 280 if q == "Плавный" else (950 if not self.is_focused else 550)
        self._rgb_job = self.after(delay, self.rgb_background_loop)

    # ================= ПЛЕЙЛИСТ, ИЗБРАННОЕ И КНОПКИ =================

    def nudge_volume(self, delta):
        v = max(0.0, min(1.0, self.vol_slider.get() + delta))
        self.vol_slider.set(v)
        self.set_volume(v)

    def set_volume(self, val):
        v = float(val)
        if not self.is_paused:
            try:
                pygame.mixer.music.set_volume(v)
            except Exception:
                pass
        self.settings["volume"] = round(v, 2)
        self.save_json(SETTINGS_FILE, self.settings)

    def update_mode_buttons(self):
        self.btn_shuf.set_active(self.settings.get("shuffle_mode", False))
        rep = self.settings.get("repeat_mode", "off")
        self.btn_rep.set_text("🔂" if rep == "one" else "🔁")
        self.btn_rep.set_active(rep != "off")

    def toggle_shuffle(self):
        self.settings["shuffle_mode"] = not self.settings.get("shuffle_mode", False)
        self.save_json(SETTINGS_FILE, self.settings)
        self.update_mode_buttons()
        self.show_toast("🔀 Перемешивание вкл" if self.settings["shuffle_mode"] else "Перемешивание выкл")

    def toggle_repeat(self):
        order = ["off", "all", "one"]
        cur = self.settings.get("repeat_mode", "off")
        nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else "off"
        self.settings["repeat_mode"] = nxt
        self.save_json(SETTINGS_FILE, self.settings)
        self.update_mode_buttons()
        labels = {"off": "Повтор выключен", "all": "🔁 Повтор плейлиста", "one": "🔂 Повтор одного трека"}
        self.show_toast(labels[nxt])

    def toggle_fav_filter(self):
        self.only_favs_filter = not self.only_favs_filter
        self.btn_fav_filter.configure(fg_color="#6a2e4c" if self.only_favs_filter else "#222232")
        self.refresh_playlist()

    def _update_main_like_btn(self):
        if not self.current_path:
            self.btn_like_main.set_text("🤍")
            self.btn_like_main.set_active(False)
            return
        fname = os.path.basename(self.current_path)
        fav = fname in self.favorites
        self.btn_like_main.set_text("❤️" if fav else "🤍")
        self.btn_like_main.set_active(fav)

    def toggle_current_favorite(self):
        if not self.current_path:
            return
        fname = os.path.basename(self.current_path)
        self.toggle_favorite(fname, refresh_full=False)
        self.show_toast("❤️ Добавлено в избранное" if fname in self.favorites else "Убрано из избранного")

    def toggle_favorite(self, fname, refresh_full=True):
        if fname in self.favorites:
            self.favorites.remove(fname)
        else:
            self.favorites.add(fname)
        self.save_json(FAVORITES_FILE, sorted(self.favorites))
        self._update_main_like_btn()
        if self.pl_mode == "all" and fname in self.pl_row_widgets and not (self.only_favs_filter and fname not in self.favorites):
            fav = fname in self.favorites
            btn_fav = self.pl_row_widgets[fname]["fav"]
            btn_fav.configure(text="❤️" if fav else "🤍", fg_color="#381f2d" if fav else "#1d1d2a")
        elif refresh_full and self.playlist_visible:
            self.refresh_playlist()

    def _update_playlist_active_highlight(self):
        accent_dark = self._last_accent_tuple[3]
        for fname, wid in self.pl_row_widgets.items():
            is_cur = (wid["path"] == self.current_path)
            wid["main"].configure(
                text=f"{'▶ ' if is_cur else '🎵 '}{wid['title']}",
                fg_color=accent_dark if is_cur else "#191924",
            )

    def refresh_playlist(self):
        self._pl_gen += 1
        gen = self._pl_gen
        self.playlist = []
        if os.path.exists(TRACKS_DIR):
            all_files = [f for f in sorted(os.listdir(TRACKS_DIR)) if f.lower().endswith(AUDIO_EXTS)]
            all_files.sort(key=lambda f: (f not in self.favorites, f.lower()))
            for fname in all_files:
                self.playlist.append(os.path.join(TRACKS_DIR, fname))

        if self.current_path in self.playlist:
            self.current_track_idx = self.playlist.index(self.current_path)
        self._update_queue_tab_label()

        if not self.playlist_visible:
            return

        for w in self.pl_scroll.winfo_children():
            w.destroy()
        self.pl_row_widgets.clear()

        if self.pl_mode == "queue":
            self.lbl_pl_title.configure(text=f"📋 Очередь ({len(self.play_queue)})")
            if not self.play_queue:
                ctk.CTkLabel(self.pl_scroll, text="Очередь пуста — нажми «⏭+» или «+» рядом с треком", text_color="#8e8ea8").pack(pady=30)
                return
            ctk.CTkButton(self.pl_scroll, text="🗑 Очистить очередь", height=30, fg_color="#3b202c", hover_color="#5c283d", command=self.clear_queue).pack(fill="x", padx=4, pady=(4, 8))
            for idx, qpath in enumerate(self.play_queue):
                qtitle = os.path.splitext(os.path.basename(qpath))[0]
                row = ctk.CTkFrame(self.pl_scroll, fg_color="transparent")
                row.pack(fill="x", pady=3)
                ctk.CTkButton(row, text=f"{idx + 1}. {qtitle}", anchor="w", fg_color="#191924", hover_color="#35354f", corner_radius=10, command=lambda i=idx: self.play_queue_item(i)).pack(side="left", fill="x", expand=True, padx=(0, 4))
                ctk.CTkButton(row, text="↑", width=28, fg_color="#1d1d2a", hover_color="#33334a", corner_radius=10, command=lambda i=idx: self.move_queue_item(i, -1)).pack(side="left", padx=(0, 3))
                ctk.CTkButton(row, text="↓", width=28, fg_color="#1d1d2a", hover_color="#33334a", corner_radius=10, command=lambda i=idx: self.move_queue_item(i, 1)).pack(side="left", padx=(0, 3))
                ctk.CTkButton(row, text="✕", width=28, fg_color="#241922", hover_color="#5c2434", corner_radius=10, command=lambda i=idx: self.remove_queue_item(i)).pack(side="right")
            return

        query = (self.pl_search_var.get() if hasattr(self, "pl_search_var") else "").strip().lower()
        items = []
        for idx, full_path in enumerate(self.playlist):
            fname = os.path.basename(full_path)
            is_fav = fname in self.favorites
            if self.only_favs_filter and not is_fav:
                continue
            title, _ = os.path.splitext(fname)
            if query and query not in title.lower():
                continue
            items.append((idx, full_path, fname, title, is_fav))

        self.lbl_pl_title.configure(text=f"📂 Мои треки ({len(items)}/{len(self.playlist)})")
        if items:
            self._render_playlist_batch(items, 0, gen)

    def _render_playlist_batch(self, items, start, gen):
        if gen != self._pl_gen or not self.playlist_visible or self.pl_mode != "all" or self._is_quitting:
            return
        accent_dark = self._last_accent_tuple[3]
        end = min(len(items), start + 12)
        for idx, full_path, fname, title, is_fav in items[start:end]:
            is_cur = (full_path == self.current_path)
            row = ctk.CTkFrame(self.pl_scroll, fg_color="transparent")
            row.pack(fill="x", pady=3)
            b_main = ctk.CTkButton(
                row, text=f"{'▶ ' if is_cur else '🎵 '}{title}", anchor="w",
                fg_color=accent_dark if is_cur else "#191924",
                hover_color="#35354f", corner_radius=10,
                command=lambda i=idx: self.play_from_playlist(i),
            )
            b_main.pack(side="left", fill="x", expand=True, padx=(0, 4))
            ctk.CTkButton(row, text="⏭+", width=34, fg_color="#1d1d2a", hover_color="#33334a", corner_radius=10, command=lambda p=full_path: self.queue_track_next(p)).pack(side="left", padx=(0, 3))
            ctk.CTkButton(row, text="+", width=26, fg_color="#1d1d2a", hover_color="#33334a", corner_radius=10, command=lambda p=full_path: self.queue_track(p)).pack(side="left", padx=(0, 3))
            ctk.CTkButton(row, text="✏️", width=28, fg_color="#1d1d2a", hover_color="#33334a", corner_radius=10, command=lambda p=full_path: self.edit_track_modal(p)).pack(side="left", padx=(0, 3))
            b_fav = ctk.CTkButton(row, text="❤️" if is_fav else "🤍", width=28, fg_color="#381f2d" if is_fav else "#1d1d2a", hover_color="#522a40", corner_radius=10, command=lambda fn=fname: self.toggle_favorite(fn))
            b_fav.pack(side="left", padx=(0, 3))
            ctk.CTkButton(row, text="🗑", width=28, fg_color="#241922", hover_color="#5c2434", corner_radius=10, command=lambda p=full_path: self.delete_track(p)).pack(side="right")
            self.pl_row_widgets[fname] = {"main": b_main, "fav": b_fav, "path": full_path, "title": title}

        if end < len(items):
            self.after(12, lambda: self._render_playlist_batch(items, end, gen))

    def delete_track(self, path):
        if path == self.current_path:
            self.stop_playback()
            self.current_path = ""
        if path in self.play_queue:
            self.play_queue = [p for p in self.play_queue if p != path]
        try:
            if os.path.exists(path):
                os.remove(path)
        except Exception:
            pass
        self.refresh_playlist()

    def play_from_playlist(self, idx):
        if 0 <= idx < len(self.playlist):
            self.current_track_idx = idx
            path = self.playlist[idx]
            self.start_playback(path, os.path.splitext(os.path.basename(path))[0])

    def next_track(self):
        if self.play_queue:
            nxt_path = self.play_queue.pop(0)
            self._update_queue_tab_label()
            if self.playlist_visible and self.pl_mode == "queue":
                self.refresh_playlist()
            if os.path.exists(nxt_path):
                self.start_playback(nxt_path, os.path.splitext(os.path.basename(nxt_path))[0])
                return
        if not self.playlist:
            return
        if self.settings.get("shuffle_mode") and len(self.playlist) > 1:
            nxt = random.choice([i for i in range(len(self.playlist)) if i != self.current_track_idx])
        else:
            nxt = (self.current_track_idx + 1) % len(self.playlist)
        self.play_from_playlist(nxt)

    def prev_track(self):
        if not self.playlist:
            return
        if self.get_current_pos() > 3.0 and self.current_track_idx >= 0:
            self.seek_to(0.0)
            return
        self.play_from_playlist((self.current_track_idx - 1) % len(self.playlist))

    def stop_playback(self):
        try:
            pygame.mixer.music.stop()
        except Exception:
            pass
        self.is_playing = self.is_paused = False
        self.btn_play.set_text("▶")
        self.sync_mini_player()
        self.update_discord_rpc()

    # ================= ВИЗУАЛ, ВИНИЛ И СКАЧИВАНИЕ =================

    def clear_visual(self):
        if self.gif_job:
            self.after_cancel(self.gif_job)
            self.gif_job = None
        self.vis_pil_frames, self.gif_photos, self.vinyl_photos = [], [], []
        self.current_bg_pil = None
        self.apply_background_mode()
        self.apply_accent_theme()
        self._refresh_visual_display()
        self.sync_mini_player()

    def _rebuild_vis_photos(self, w, h):
        self._vis_render_size = (w, h)
        _, H, lx, lw, _ = self.get_layout_metrics()
        top_y = max(20, int(H * 0.04))
        glass_h = min(256, max(200, int(H * 0.34)))
        self._place_vis_item(lx, top_y + 42, lw, glass_h)

        if self.settings.get("cover_style") == "Винил":
            diam = min(w, h)
            src_img = self.vis_pil_frames[0] if self.vis_pil_frames else None
            base_disc = make_vinyl_base(src_img, diam, self._last_accent_tuple[0])
            self.vinyl_photos = [ImageTk.PhotoImage(base_disc.rotate(-a, resample=BILINEAR)) for a in range(0, 360, 10)]
            self.gif_photos = []
            self.vinyl_angle_idx = 0
            self.stage.itemconfig(self.vis_item, image=self.vinyl_photos[0])
        elif self.vis_pil_frames:
            self.vinyl_photos = []
            self.gif_photos = [ImageTk.PhotoImage(round_image(f, (w, h), radius=18)) for f in self.vis_pil_frames]
            if self.gif_photos:
                self.gif_index = self.gif_index % len(self.gif_photos)
                self.stage.itemconfig(self.vis_item, image=self.gif_photos[self.gif_index])
        self.animate_gif()

    def load_visual(self):
        path = self._run_safe_dialog(lambda: filedialog.askopenfilename(filetypes=[("Images", "*.gif *.png *.jpg *.jpeg")]))
        if path:
            self.load_visual_from_path(path, save_setting=True)

    def load_visual_from_path(self, path, save_setting=True):
        if save_setting:
            self.settings["manual_visual_path"] = path
            self.save_json(SETTINGS_FILE, self.settings)

        def worker():
            try:
                img = Image.open(path)
                delay = max(35, min(150, int(img.info.get("duration", 45) or 45)))
                raw_frames = []
                for idx, frame in enumerate(ImageSequence.Iterator(img)):
                    if idx >= 60:
                        break
                    f = frame.convert("RGBA")
                    if f.width > 420 or f.height > 420:
                        f.thumbnail((420, 420), LANCZOS)
                    raw_frames.append(f)
            except Exception:
                return
            if raw_frames:
                self.ui_call(lambda: self._apply_loaded_visual(raw_frames, delay))

        threading.Thread(target=worker, daemon=True).start()

    def _apply_loaded_visual(self, frames, delay):
        if self.gif_job:
            self.after_cancel(self.gif_job)
            self.gif_job = None
        self.gif_delay = delay
        self.vis_pil_frames = frames
        self.current_bg_pil = frames[0].convert("RGB")
        self.apply_background_mode()
        self.apply_accent_theme()
        self.gif_index = 0
        self._refresh_visual_display()
        self.sync_mini_player()

    def try_load_track_cover(self, title):
        manual = self.settings.get("manual_visual_path", "")
        if manual and os.path.exists(manual):
            return
        cover_path = os.path.join(COVERS_DIR, f"{safe_name(title)}.jpg")
        if os.path.exists(cover_path):
            self.load_visual_from_path(cover_path, save_setting=False)
        else:
            self.clear_visual()

    def animate_gif(self):
        if self.gif_job:
            self.after_cancel(self.gif_job)
            self.gif_job = None
        if self._is_quitting:
            return
        if self.state() in ("iconic", "withdrawn"):
            self.gif_job = self.after(250, self.animate_gif)
            return
        if self.vinyl_photos:
            if self.is_playing and not self.is_paused:
                self.vinyl_angle_idx = (self.vinyl_angle_idx + 1) % len(self.vinyl_photos)
                self.stage.itemconfig(self.vis_item, image=self.vinyl_photos[self.vinyl_angle_idx])
            self.gif_job = self.after(55, self.animate_gif)
        elif self.gif_photos:
            self.stage.itemconfig(self.vis_item, image=self.gif_photos[self.gif_index])
            if len(self.gif_photos) > 1:
                self.gif_index = (self.gif_index + 1) % len(self.gif_photos)
                self.gif_job = self.after(self.gif_delay, self.animate_gif)

    def paste_and_download(self):
        try:
            url = self.clipboard_get().strip()
        except Exception:
            self.show_toast("Буфер обмена пуст!")
            return
        if not url.startswith("http"):
            self.show_toast("Скопируй ссылку (http...)")
            return
        self._last_dl_text = ""
        self.btn_link.set_disabled(True)
        self.btn_link.set_text("⏳ Старт...")
        threading.Thread(target=self.download_worker, args=(url,), daemon=True).start()

    def _on_dl_progress(self, d):
        status = d.get("status")
        txt = ""
        if status == "downloading":
            tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            dl = d.get("downloaded_bytes") or 0
            if tot > 0:
                txt = f"⏳ {int(dl * 100 / tot)}%"
        elif status == "finished":
            txt = "⏳ Конверт..."
        if txt and txt != self._last_dl_text:
            self._last_dl_text = txt
            self.ui_call(lambda t=txt: self.btn_link.set_text(t))

    def _ydl_download(self, url, extra_opts=None):
        ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
        is_explicit_playlist = "/playlist" in url.lower()
        opts = {
            "format": "bestaudio/best",
            "outtmpl": os.path.join(TRACKS_DIR, "%(title)s.%(ext)s"),
            "noplaylist": not is_explicit_playlist,
            "quiet": True, "no_warnings": True,
            "ignoreerrors": "only_download" if is_explicit_playlist else False,
            "socket_timeout": 15, "retries": 3, "fragment_retries": 3,
            "source_address": "0.0.0.0",
            "ffmpeg_location": ffmpeg_exe,
            "js_runtimes": build_js_runtimes(),
            "remote_components": ["ejs:github"],
            "progress_hooks": [self._on_dl_progress],
        }
        if extra_opts:
            opts.update(extra_opts)

        last_mp3, last_title = None, None
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            if not info:
                return None, None
            entries = info.get("entries") if "entries" in info else [info]
            for item in entries:
                if not item:
                    continue
                raw_file = ydl.prepare_filename(item)
                title = item.get("title", "Track")
                mp3_file = os.path.splitext(raw_file)[0] + ".mp3"
                if not raw_file.endswith(".mp3") and os.path.exists(raw_file):
                    cmd = [ffmpeg_exe, "-y", "-i", raw_file, "-vn"]
                    if self.settings.get("normalize_audio", True):
                        cmd += ["-af", "loudnorm=I=-14:TP=-1.5:LRA=11"]
                    cmd += ["-ab", "192k", mp3_file]
                    try:
                        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WIN, timeout=90)
                        if os.path.exists(mp3_file):
                            os.remove(raw_file)
                    except Exception:
                        pass
                target_file = mp3_file if os.path.exists(mp3_file) else raw_file
                if not os.path.exists(target_file):
                    continue

                song_name = item.get("track") or title
                artist_name = item.get("artist") or item.get("uploader") or item.get("channel") or ""
                if not item.get("track") and " - " in title:
                    song_name, artist_name = split_artist_title(title)
                file_stem = os.path.splitext(os.path.basename(target_file))[0]
                thumb_url = item.get("thumbnail") or ""
                source_url = item.get("webpage_url") or url

                entry = dict(self.track_meta.get(file_stem, {}))
                entry["title"] = song_name
                if artist_name:
                    entry["artist"] = artist_name
                if thumb_url:
                    entry["thumb_url"] = thumb_url
                if source_url:
                    entry["source_url"] = source_url
                self.track_meta[file_stem] = entry
                self.save_json(META_FILE, self.track_meta)

                if thumb_url:
                    cover_path = os.path.join(COVERS_DIR, f"{safe_name(file_stem)}.jpg")
                    if not os.path.exists(cover_path):
                        try:
                            req = urllib.request.Request(thumb_url, headers={"User-Agent": "Mozilla/5.0"})
                            with urllib.request.urlopen(req, timeout=8) as r:
                                tmp = cover_path + ".tmp"
                                with open(tmp, "wb") as cf:
                                    cf.write(r.read())
                            Image.open(tmp).convert("RGB").save(cover_path, "JPEG", quality=90)
                            os.remove(tmp)
                        except Exception:
                            pass
                last_mp3, last_title = target_file, file_stem
        return last_mp3, last_title

    def download_worker(self, url):
        err_msg = ""
        last_mp3, last_title = None, None
        for extra in (None, {"extractor_args": {"youtube": {"player_client": ["android_vr", "ios"]}}, "format": "bestaudio/best/b"}):
            try:
                last_mp3, last_title = self._ydl_download(url, extra)
                if last_mp3 and os.path.exists(last_mp3):
                    break
            except Exception as e:
                err_msg = str(e)

        self.ui_call(self.refresh_playlist)
        if last_mp3 and os.path.exists(last_mp3):
            self.ui_call(lambda p=last_mp3, t=last_title: self.start_playback(p, t))
        else:
            short = "Поставь Deno для YouTube" if ("JavaScript" in err_msg or "format" in err_msg or not err_msg) else "Ошибка скачивания"
            self.ui_call(lambda s=short: self.show_toast(f"❌ {s}", 3200))
        self.ui_call(lambda: (self.btn_link.set_disabled(False), self.btn_link.set_text("🔗 Ссылка")))

    def load_track(self):
        path = self._run_safe_dialog(lambda: filedialog.askopenfilename(filetypes=[("Audio", "*.mp3 *.wav *.ogg *.m4a *.flac *.opus")]))
        if path:
            self.start_playback(path, os.path.splitext(os.path.basename(path))[0])

    # ================= ПЛЕЕР, КЭШ МЕТАДАННЫХ И АУДИО-ПРОФИЛЬ =================

    def fetch_meta_duration_and_wave_worker(self, path, title, token):
        ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
        cached = self.track_meta.get(title, {})
        dur = float(cached.get("duration", 0.0))
        tag_title, tag_artist = "", ""

        if dur <= 0:
            try:
                res = subprocess.run([ffmpeg_exe, "-i", path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="ignore", creationflags=NO_WIN, timeout=15)
                m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", res.stderr)
                if m:
                    dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
                mt = re.search(r"^\s*title\s*:\s*(.+)$", res.stderr, re.MULTILINE | re.IGNORECASE)
                ma = re.search(r"^\s*artist\s*:\s*(.+)$", res.stderr, re.MULTILINE | re.IGNORECASE)
                if mt:
                    tag_title = mt.group(1).strip()
                if ma:
                    tag_artist = ma.group(1).strip()
                if dur > 0:
                    entry = dict(cached)
                    entry["duration"] = round(dur, 2)
                    if tag_title and "title" not in entry:
                        entry["title"] = tag_title
                    if tag_artist and "artist" not in entry:
                        entry["artist"] = tag_artist
                    self.track_meta[title] = entry
                    self.save_json(META_FILE, self.track_meta)
            except Exception:
                pass

        cover_path = os.path.join(COVERS_DIR, f"{safe_name(title)}.jpg")
        extracted_cover = False
        if not os.path.exists(cover_path):
            try:
                subprocess.run([ffmpeg_exe, "-y", "-i", path, "-an", "-vcodec", "mjpeg", "-frames:v", "1", cover_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WIN, timeout=15)
                if os.path.exists(cover_path) and os.path.getsize(cover_path) > 0:
                    extracted_cover = True
                elif os.path.exists(cover_path):
                    os.remove(cover_path)
            except Exception:
                pass

        wave_path = os.path.join(WAVES_DIR, f"{safe_name(title)}.json")
        env = []
        if os.path.exists(wave_path):
            env = self.load_json(wave_path, [])
        else:
            try:
                raw = subprocess.check_output(
                    [ffmpeg_exe, "-i", path, "-vn", "-ac", "1", "-ar", "2000", "-f", "s16le", "-"],
                    stderr=subprocess.DEVNULL, creationflags=NO_WIN, timeout=20,
                )
                samples = array.array("h")
                samples.frombytes(raw[:len(raw) - (len(raw) % 2)])
                chunk = 100
                peaks = [max((abs(samples[j]) for j in range(i, min(i + chunk, len(samples)))), default=0) for i in range(0, len(samples), chunk)]
                mx = max(peaks) or 1
                env = [round(p / mx, 3) for p in peaks]
                self.save_json(wave_path, env)
            except Exception:
                env = []

        self.ui_call(lambda: self.apply_meta_duration_and_wave(dur, tag_title, tag_artist, extracted_cover, env, title, token))

    def apply_meta_duration_and_wave(self, dur, tag_title, tag_artist, extracted_cover, env, raw_title, token):
        if token != self.track_started_at:
            return
        if dur > 0:
            self.track_duration = dur
            self.progress_slider.set_range(0.0, max(1.0, dur))
            self.stage.itemconfig(self.time_tot_item, text=fmt_time(dur))
        if tag_title or tag_artist:
            meta = self.track_meta.get(raw_title, {})
            song = meta.get("title") or tag_title or split_artist_title(raw_title)[0]
            artist = meta.get("artist") or tag_artist or split_artist_title(raw_title)[1]
            self.current_song_display, self.current_artist_display = song, artist
            self.stage.itemconfig(self.title_item, text=song)
            self.stage.itemconfig(self.artist_item, text=artist)
            self.reposition_left_controls()
        if env:
            self.audio_env = env
            self.wake_animation()
        if extracted_cover:
            self.try_load_track_cover(raw_title)
        self.sync_mini_player()
        self.update_discord_rpc()

    def start_playback(self, path, title):
        if self._fade_job:
            self.after_cancel(self._fade_job)
            self._fade_job = None
        try:
            pygame.mixer.music.load(path)
            pygame.mixer.music.set_volume(float(self.settings.get("volume", 0.8)))
            pygame.mixer.music.play()
        except Exception:
            self.show_toast("❌ Формат файла не поддерживается")
            return

        self.is_paused = self.is_seeking = False
        self.is_playing = True
        self.seek_offset = self.track_duration = 0.0
        self.track_started_at = time.time()
        self.current_title, self.current_path, self._last_time_str = title, path, "00:00"
        self.audio_env = []
        self.btn_play.set_text("⏸")
        self._update_main_like_btn()

        if path in self.playlist:
            self.current_track_idx = self.playlist.index(path)
        if self.playlist_visible and self.pl_mode == "all":
            self._update_playlist_active_highlight()

        self.progress_slider.set_range(0.0, 1.0)
        self.progress_slider.set(0.0)
        self.stage.itemconfig(self.time_cur_item, text="00:00")
        self.stage.itemconfig(self.time_tot_item, text="--:--")

        meta = self.track_meta.get(title)
        song, artist = (meta.get("title", title), meta.get("artist", "Неизвестный исполнитель")) if meta else split_artist_title(title)
        self.current_song_display, self.current_artist_display = song, artist
        self.stage.itemconfig(self.title_item, text=song)
        self.stage.itemconfig(self.artist_item, text=artist)
        self.reposition_left_controls()

        self.lyric_offset = float(self.track_offsets.get(title, self.settings.get("default_offset", 1.5)))
        self.lyrics_synced = False
        self.update_status_label()
        self.lyrics, self.current_line = [], -1
        self.draw_canvas_lyrics(["Ищу текст с таймингами..."])

        if self.osd_window is not None:
            self.osd_window.set_text(f"🎵 {song}", self._last_accent_tuple[3])

        self.try_load_track_cover(title)
        self.sync_mini_player()
        self.update_discord_rpc()
        threading.Thread(target=self.fetch_meta_duration_and_wave_worker, args=(path, title, self.track_started_at), daemon=True).start()
        threading.Thread(target=self.fetch_lyrics, args=(f"{artist} {song}" if meta else title,), daemon=True).start()

    def get_current_pos(self):
        if not self.is_playing:
            return 0.0
        try:
            ms = pygame.mixer.music.get_pos()
        except Exception:
            return self.seek_offset
        return self.seek_offset if ms < 0 else self.seek_offset + (ms / 1000.0)

    def seek_relative(self, delta):
        if self.is_playing:
            self.seek_to(self.get_current_pos() + delta)

    def on_seek_start(self, _val):
        if self.is_playing and self.track_duration > 0:
            self.is_seeking = True

    def on_seek_preview(self, val):
        if self.is_seeking:
            t_str = fmt_time(val)
            if t_str != self._last_time_str:
                self._last_time_str = t_str
                self.stage.itemconfig(self.time_cur_item, text=t_str)

    def on_seek_end(self, val):
        if self.is_playing and self.track_duration > 0:
            self.is_seeking = False
            self.seek_to(val)
        else:
            self.is_seeking = False

    def seek_to(self, sec):
        if not self.is_playing:
            return
        sec = max(0.0, min(sec, self.track_duration - 0.4)) if self.track_duration > 1.0 else max(0.0, sec)
        was_paused = self.is_paused
        try:
            pygame.mixer.music.play(start=sec)
        except pygame.error:
            try:
                pygame.mixer.music.play()
                pygame.mixer.music.set_pos(sec)
            except Exception:
                return
        self.seek_offset, self.track_started_at = sec, time.time()
        self.current_line, self.manual_scroll_until = -1, 0.0
        if was_paused:
            pygame.mixer.music.pause()
            self.is_paused = True
        else:
            pygame.mixer.music.set_volume(float(self.settings.get("volume", 0.8)))
        self._last_time_str = fmt_time(sec)
        self.stage.itemconfig(self.time_cur_item, text=self._last_time_str)
        if self.track_duration > 0:
            self.progress_slider.set(sec)
        self.sync_mini_player()
        self.update_discord_rpc()
        self.wake_animation()

    def _animate_fade(self, target_vol, step, on_done=None):
        if self._fade_job:
            self.after_cancel(self._fade_job)
            self._fade_job = None
        cur = pygame.mixer.music.get_volume()
        nxt = cur + step
        done = (step > 0 and nxt >= target_vol) or (step < 0 and nxt <= target_vol)
        if done:
            pygame.mixer.music.set_volume(target_vol)
            if on_done:
                on_done()
        else:
            pygame.mixer.music.set_volume(max(0.0, min(1.0, nxt)))
            self._fade_job = self.after(18, lambda: self._animate_fade(target_vol, step, on_done))

    def toggle_play(self):
        if not self.is_playing:
            if self.playlist:
                self.play_from_playlist(0)
            return
        target_vol = float(self.settings.get("volume", 0.8))
        use_fade = bool(self.settings.get("fade_audio", True))

        if self.is_paused:
            self.is_paused = False
            self.btn_play.set_text("⏸")
            if use_fade:
                pygame.mixer.music.set_volume(0.0)
                pygame.mixer.music.unpause()
                self._animate_fade(target_vol, max(0.04, target_vol / 8))
            else:
                pygame.mixer.music.set_volume(target_vol)
                pygame.mixer.music.unpause()
            self.wake_animation()
        else:
            self.is_paused = True
            self.btn_play.set_text("▶")
            if use_fade and target_vol > 0.05:
                def finish_pause():
                    if self.is_paused:
                        pygame.mixer.music.pause()
                        pygame.mixer.music.set_volume(target_vol)
                self._animate_fade(0.0, -max(0.04, target_vol / 8), on_done=finish_pause)
            else:
                pygame.mixer.music.pause()
        self.sync_mini_player()
        self.update_discord_rpc()

    # ================= СУБТИТРЫ С ЗАТУХАНИЕМ ГЛУБИНЫ И АНИМАЦИЯ =================

    def prompt_lyrics_search(self):
        def _ask():
            dialog = ctk.CTkInputDialog(text="Введи «Исполнитель - Название» для поиска текста:", title="Поиск текста песни")
            return dialog.get_input()

        query = self._run_safe_dialog(_ask)
        if query and query.strip():
            self.draw_canvas_lyrics(["Ищу текст..."])
            threading.Thread(target=self.fetch_lyrics, args=(query.strip(), True), daemon=True).start()

    def wake_animation(self):
        if self._anim_idle and self._anim_job:
            self.after_cancel(self._anim_job)
            self._anim_idle = False
            self._anim_job = self.after(15, self.smooth_animation_loop)

    def on_mouse_wheel(self, event, delta=None):
        if not self.canvas_items:
            return
        _, H, _, _, rx = self.get_layout_metrics()
        if event.x < rx - 40:
            return
        d = delta if delta is not None else event.delta
        step = (d / 120.0) * 70.0
        min_cam = self.line_y[0] - max(200, H // 2 - 40)
        max_cam = self.line_y[-1] - max(200, H // 2 - 40)
        self.target_cam_y = max(min_cam, min(max_cam, self.target_cam_y - step))
        self.manual_scroll_until = time.time() + 2.5
        self.wake_animation()

    def update_status_label(self):
        tag = "LIVE • " if self.lyrics_synced else "Сдвиг: "
        cnt = f"  |  Трек {self.current_track_idx + 1}/{len(self.playlist)}" if (self.current_track_idx >= 0 and self.playlist) else ""
        self.stage.itemconfig(self.status_item, text=f"💬 {tag}{self.lyric_offset:+.1f}с{cnt}")

    def shift_offset(self, delta):
        self.lyric_offset = round(self.lyric_offset + delta, 2)
        if self.current_title:
            self.track_offsets[self.current_title] = self.lyric_offset
            self.save_json(OFFSETS_FILE, self.track_offsets)
        self.update_status_label()

    def get_base_font_size(self):
        return {"Мелкий": 18, "Средний": 22, "Крупный": 26}.get(self.settings.get("font_scale", "Средний"), 22)

    def draw_canvas_lyrics(self, lines_list):
        W, H, _, _, rx = self.get_layout_metrics()
        wrap_w = max(220, W - rx - 60)
        base_fs = self.get_base_font_size()

        for item_id in self.canvas_items:
            self.stage.delete(item_id)
        self.canvas_items, self.line_y, self.line_h, self.line_w, self.line_fs, self.line_col = [], [], [], [], [], []

        y = int(H * 0.40)
        for i, text in enumerate(lines_list):
            item_id = self.stage.create_text(rx, y, text=text, anchor="nw", width=wrap_w, fill="#70708a", font=("Segoe UI", base_fs, "bold"))
            if self.lyrics:
                self.stage.tag_bind(item_id, "<Button-1>", lambda e, idx=i: self.on_lyric_click(idx))
                self.stage.tag_bind(item_id, "<Enter>", lambda e: self.stage.configure(cursor="hand2"))
                self.stage.tag_bind(item_id, "<Leave>", lambda e: self.stage.configure(cursor=""))
            bbox = self.stage.bbox(item_id)
            lh = (bbox[3] - bbox[1]) if bbox else 45
            self.canvas_items.append(item_id)
            self.line_y.append(y)
            self.line_h.append(lh)
            self.line_w.append(0.0)
            self.line_fs.append(base_fs)
            self.line_col.append("#70708a")
            y += lh + 26
        self.cam_y = self.target_cam_y = 0.0
        self.stage.tag_raise("hud")
        self.stage.tag_raise("toast")
        self.wake_animation()

    def on_lyric_click(self, idx):
        if self.lyrics and self.is_playing and 0 <= idx < len(self.lyrics):
            self.manual_scroll_until = 0.0
            self.seek_to(max(0.0, self.lyrics[idx][0] - self.lyric_offset + 0.05))

    def relayout_lyrics(self):
        if not self.canvas_items:
            return
        W, H, _, _, rx = self.get_layout_metrics()
        y = int(H * 0.40)
        for i, item_id in enumerate(self.canvas_items):
            self.line_y[i] = y
            self.stage.coords(item_id, rx, y - self.cam_y)
            y += self.line_h[i] + 26
        if time.time() >= self.manual_scroll_until and 0 <= self.current_line < len(self.line_y):
            self.target_cam_y = self.line_y[self.current_line] - max(200, H // 2 - 40)

    def parse_lrc(self, lrc_text):
        parsed = []
        for line in lrc_text.splitlines():
            m = re.match(r"\[(\d+):(\d+\.\d+)\](.*)", line)
            if m and m.group(3).strip():
                parsed.append((int(m.group(1)) * 60 + float(m.group(2)), m.group(3).strip()))
        return parsed

    def fetch_lyrics(self, query_name, force_refresh=False):
        lrc_path = os.path.join(LYRICS_DIR, f"{safe_name(self.current_title or query_name)}.lrc")
        if not force_refresh and os.path.exists(lrc_path):
            try:
                with open(lrc_path, "r", encoding="utf-8") as f:
                    parsed = self.parse_lrc(f.read())
                if parsed:
                    self.lyrics, self.lyrics_synced = parsed, True
                    self.ui_call(lambda: self.draw_canvas_lyrics([t for _, t in parsed]))
                    self.ui_call(self.update_status_label)
                    return
            except Exception:
                pass
        clean = re.sub(r"\(.*?\)|\[.*?\]|Неизвестный исполнитель", "", query_name).strip()
        try:
            lrc = syncedlyrics.search(clean)
            if lrc:
                parsed = self.parse_lrc(lrc)
                if parsed:
                    try:
                        with open(lrc_path, "w", encoding="utf-8") as f:
                            f.write(lrc)
                    except Exception:
                        pass
                    self.lyrics, self.lyrics_synced = parsed, True
                    self.ui_call(lambda: self.draw_canvas_lyrics([t for _, t in parsed]))
                    self.ui_call(self.update_status_label)
                    return
                plain = [ln.strip() for ln in lrc.splitlines() if ln.strip()]
                if plain:
                    self.lyrics, self.lyrics_synced = [], False
                    self.ui_call(lambda: self.draw_canvas_lyrics(plain))
                    self.ui_call(self.update_status_label)
                    return
            self.lyrics_synced = False
            self.ui_call(lambda: self.draw_canvas_lyrics(["Текст с таймингами не найден :(", "Нажми 🔍 вверху справа, чтобы найти вручную"]))
        except Exception:
            self.lyrics_synced = False
            self.ui_call(lambda: self.draw_canvas_lyrics(["Ошибка сети при поиске текста"]))

    def update_lyrics_loop(self):
        if self._is_quitting:
            return
        if self.sleep_deadline > 0:
            rem = self.sleep_deadline - time.time()
            if rem <= 0:
                self.sleep_deadline = 0.0
                self.seg_sleep.set("Выкл")
                self.lbl_sleep.configure(text="Таймер сна: Выкл")
                if self.is_playing and not self.is_paused:
                    self.toggle_play()
            else:
                m, s = divmod(int(rem), 60)
                self.lbl_sleep.configure(text=f"Таймер сна: {m:02d}:{s:02d}")

        if self.is_playing and not self.is_paused:
            self._stat_accum += 0.095
            if self._stat_accum >= 5.0:
                add_s = int(self._stat_accum)
                self._stat_accum -= add_s
                self.stats["total_seconds"] = int(self.stats.get("total_seconds", 0)) + add_s
                if self.current_title:
                    tmap = self.stats.setdefault("tracks", {})
                    tmap[self.current_title] = int(tmap.get(self.current_title, 0)) + add_s
                if self.stats["total_seconds"] % 30 < 5:
                    self.save_json(STATS_FILE, self.stats)

            if (time.time() - self.track_started_at) > 0.6 and not pygame.mixer.music.get_busy():
                rep = self.settings.get("repeat_mode", "off")
                if rep == "one":
                    self.seek_to(0.0)
                elif rep == "all" and (self.playlist or self.play_queue):
                    self.next_track()
                elif self.play_queue:
                    self.next_track()
                elif self.settings.get("auto_next", True) and self.playlist:
                    if self.settings.get("shuffle_mode") or self.current_track_idx < len(self.playlist) - 1:
                        self.next_track()
                    else:
                        self.stop_playback()
                else:
                    self.stop_playback()
                self.after(100, self.update_lyrics_loop)
                return

            cur_pos = self.get_current_pos()
            if self.state() not in ("iconic", "withdrawn") and not self.is_seeking:
                t_str = fmt_time(cur_pos)
                if t_str != self._last_time_str:
                    self._last_time_str = t_str
                    self.stage.itemconfig(self.time_cur_item, text=t_str)
                if self.track_duration > 0:
                    self.progress_slider.set(min(cur_pos, self.track_duration))

            if self.mini_window is not None:
                self.sync_mini_player()

            if self.lyrics:
                pos = cur_pos + self.lyric_offset
                idx = -1
                for i, (sec, _) in enumerate(self.lyrics):
                    if pos >= sec:
                        idx = i
                    else:
                        break
                if 0 <= idx < len(self.canvas_items):
                    changed = idx != self.current_line
                    self.current_line = idx
                    if changed:
                        cur_text = self.lyrics[idx][1]
                        if self.osd_window is not None:
                            self.osd_window.set_text(cur_text, self._last_accent_tuple[3])
                        self.update_discord_rpc(lyric_line=cur_text)
                    H = max(600, self.stage.winfo_height())
                    target = self.line_y[idx] - max(200, H // 2 - 40)
                    if time.time() >= self.manual_scroll_until and (changed or abs(self.target_cam_y - target) > 8):
                        self.target_cam_y = target
                        self.wake_animation()
        self.after(95, self.update_lyrics_loop)

    def _update_visualizer_bars(self):
        if not self.settings.get("show_visualizer", True):
            return False
        _, H, lx, lw, _ = self.get_layout_metrics()
        top_y = max(20, int(H * 0.04))
        glass_h = min(256, max(200, int(H * 0.34)))
        spec_y = top_y + 42 + glass_h + 24

        active = False
        if self.is_playing and not self.is_paused:
            active = True
            cur_pos = self.get_current_pos()
            idx = int(cur_pos * 20)
            energy = self.audio_env[idx] if 0 <= idx < len(self.audio_env) else (0.35 + 0.25 * math.sin(cur_pos * 6.0))
        else:
            energy = 0.0

        step = lw / len(self.spec_bars)
        n = len(self.spec_bars)
        t = time.time()
        for i, bar in enumerate(self.spec_bars):
            shape = 1.0 - 0.55 * abs(i - n / 2) / (n / 2)
            wave = 0.65 + 0.35 * math.sin(t * 7.5 + i * 0.75) if active else 0.0
            target = energy * shape * wave
            cur = self.spec_vals[i]
            nxt = cur + (target - cur) * (0.38 if target > cur else 0.18)
            if abs(nxt - cur) > 0.005 or nxt > 0.01:
                active = True
            self.spec_vals[i] = nxt if nxt > 0.005 else 0.0
            bx = lx + int(i * step + step * 0.5)
            h_bar = 2 + self.spec_vals[i] * 18
            self.stage.coords(bar, bx, spec_y - h_bar * 0.5, bx, spec_y + h_bar * 0.5)
        return active

    def smooth_animation_loop(self):
        if self._is_quitting:
            return
        if self.state() in ("iconic", "withdrawn"):
            self._anim_idle = True
            self._anim_job = self.after(250, self.smooth_animation_loop)
            return

        vis_moving = self._update_visualizer_bars()
        base_fs = self.get_base_font_size()
        size_changed = weight_changed = False

        for i, item_id in enumerate(self.canvas_items):
            target_w = 1.0 if i == self.current_line else (0.35 if abs(i - self.current_line) == 1 else 0.0)
            w = self.line_w[i]
            if abs(target_w - w) > 0.01:
                weight_changed = True
                w += (target_w - w) * 0.16
                self.line_w[i] = w
                f_size = int(base_fs + 10 * w)
                if f_size != self.line_fs[i]:
                    self.line_fs[i] = f_size
                    self.stage.itemconfig(item_id, font=("Segoe UI", f_size, "bold"))
                    bbox = self.stage.bbox(item_id)
                    self.line_h[i] = (bbox[3] - bbox[1]) if bbox else 45
                    size_changed = True

        if size_changed:
            self.relayout_lyrics()

        diff = self.target_cam_y - self.cam_y
        moving = abs(diff) > 0.15
        if moving:
            move = diff * 0.14
            self.cam_y += move
            for item_id in self.canvas_items:
                self.stage.move(item_id, 0, -move)

        if moving or size_changed or weight_changed:
            H = max(600, self.stage.winfo_height())
            top_limit = max(86, int(H * 0.04) + 42)
            center_y = (top_limit + H) * 0.5
            half_span = max(140.0, (H - top_limit) * 0.48)
            for i, item_id in enumerate(self.canvas_items):
                sy = self.line_y[i] - self.cam_y
                dist = abs(sy - center_y)
                fade = max(0.0, 1.0 - max(0.0, dist - half_span * 0.52) / (half_span * 0.48))
                if sy < top_limit - 10 or sy > H + 10 or fade <= 0.02:
                    if self.line_col[i] != "":
                        self.line_col[i] = ""
                        self.stage.itemconfig(item_id, state="hidden")
                else:
                    w = self.line_w[i]
                    base_c = int(112 + (255 - 112) * w)
                    r = int(12 + (base_c - 12) * fade)
                    g = int(12 + (base_c - 12) * fade)
                    b = int(18 + (min(255, base_c + 16) - 18) * fade)
                    hex_c = f"#{r:02x}{g:02x}{b:02x}"
                    if hex_c != self.line_col[i]:
                        was_hidden = (self.line_col[i] == "")
                        self.line_col[i] = hex_c
                        if was_hidden:
                            self.stage.itemconfig(item_id, state="normal", fill=hex_c)
                        else:
                            self.stage.itemconfig(item_id, fill=hex_c)

        if moving or size_changed or weight_changed or vis_moving:
            self._anim_idle = False
            self._anim_job = self.after(30 if (moving or size_changed or weight_changed) else 45, self.smooth_animation_loop)
        else:
            self._anim_idle = True
            self._anim_job = self.after(110, self.smooth_animation_loop)


if __name__ == "__main__":
    try:
        app = PlayerApp()
        app.mainloop()
    except Exception as e:
        log_error("Fatal mainloop error", e)
        raise