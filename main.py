import os
import sys
import re
import json
import time
import math
import random
import shutil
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
from PIL import Image, ImageDraw, ImageTk, ImageSequence, ImageFilter, ImageEnhance

ctk.set_appearance_mode("dark")
pygame.mixer.init()

if getattr(sys, "frozen", False):
    BASE_DATA = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "PrismPlayer", "data")
else:
    BASE_DATA = "data"

TRACKS_DIR = os.path.join(BASE_DATA, "tracks")
LYRICS_DIR = os.path.join(BASE_DATA, "lyrics")
COVERS_DIR = os.path.join(BASE_DATA, "covers")
for d in (TRACKS_DIR, LYRICS_DIR, COVERS_DIR):
    os.makedirs(d, exist_ok=True)

SETTINGS_FILE = os.path.join(BASE_DATA, "settings.json")
OFFSETS_FILE = os.path.join(BASE_DATA, "offsets.json")
META_FILE = os.path.join(BASE_DATA, "meta.json")

NO_WIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
BILINEAR = getattr(Image, "Resampling", Image).BILINEAR
LANCZOS = getattr(Image, "Resampling", Image).LANCZOS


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


def make_glass_rect(w, h, radius=12, fill=(255, 255, 255, 26), border=(255, 255, 255, 72), inner_border=None):
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((0, 0, w - 1, h - 1), radius=radius, fill=fill, outline=border, width=1)
    if inner_border:
        draw.rounded_rectangle((1, 1, w - 2, h - 2), radius=max(1, radius - 1), outline=inner_border, width=1)
    return ImageTk.PhotoImage(img)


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
        self.img_active = make_glass_rect(self.w, self.h, self.radius, (ar, ag, ab, 75), (ar, ag, ab, 170))

    def _refresh_img(self):
        img = self.img_active if self.is_active else (self.img_hover if (self.is_hover and not self.is_disabled) else self.img_norm)
        self.canvas.itemconfig(self.bg_id, image=img)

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


class PlayerApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Prism Player • by Rypeh")
        self.geometry("1280x720")
        self.attributes("-fullscreen", True)
        self.configure(fg_color="#09090d")

        icon_path = os.path.join(getattr(sys, "_MEIPASS", "."), "icon.ico")
        if os.path.exists(icon_path):
            try:
                self.iconbitmap(icon_path)
            except Exception:
                pass

        self.settings = self.load_json(SETTINGS_FILE, {
            "bg_mode": "rgb", "rgb_quality": "Эконом", "default_offset": 1.5,
            "font_scale": "Средний", "auto_next": True, "repeat_mode": False,
            "shuffle_mode": False, "volume": 0.8, "manual_visual_path": "",
        })
        self.track_offsets = self.load_json(OFFSETS_FILE, {})
        self.track_meta = self.load_json(META_FILE, {})

        self.is_fullscreen = self.is_focused = True
        self.is_paused = self.is_playing = self.is_seeking = False
        self.seek_offset = self.track_duration = self.track_started_at = self.manual_scroll_until = 0.0
        self.current_title = self.current_path = self._last_time_str = self._last_dl_text = ""

        self.vis_pil_frames, self.gif_photos = [], []
        self.gif_index, self.gif_delay, self.gif_job = 0, 45, None
        self.current_bg_pil = self.bg_photo = self.vis_glass_photo = self._rgb_job = None
        self._bg_photo_size = (0, 0)
        self.rgb_phase = 0.0

        self.lyrics, self.lyrics_synced = [], False
        self.canvas_items, self.line_y, self.line_h, self.line_w, self.line_fs, self.line_col, self.line_vis = [], [], [], [], [], [], []
        self.current_line = -1
        self.lyric_offset = float(self.settings.get("default_offset", 1.5))
        self.cam_y = self.target_cam_y = 0.0
        self._last_size = self._glass_size = self._vis_render_size = (0, 0)
        self._anim_job = None
        self._anim_idle = False

        self.playlist, self.current_track_idx = [], -1
        self.playlist_visible = self.settings_visible = False

        self.bind("<FocusIn>", lambda e: self._on_focus(e, True))
        self.bind("<FocusOut>", lambda e: self._on_focus(e, False))
        self.bind("<F11>", lambda e: self.toggle_fullscreen())
        self.bind("<Escape>", lambda e: self.exit_fullscreen())
        self.bind("<space>", lambda e: self.toggle_play())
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
        self.vis_glass_item = self.stage.create_image(0, 0, anchor="nw", tags=("hud",))
        self.vis_placeholder = self.stage.create_text(0, 0, text="Выбери GIF или обложку 🖼", fill="#9898b0", font=("Segoe UI", 13, "bold"), tags=("hud",))
        self.vis_item = self.stage.create_image(0, 0, anchor="nw", tags=("hud",))

        self.title_item = self.stage.create_text(0, 0, text="Трек не выбран", anchor="nw", fill="#ffffff", font=("Segoe UI", 18, "bold"), tags=("hud",))
        self.artist_item = self.stage.create_text(0, 0, text="Выбери файл, плейлист или вставь ссылку", anchor="nw", fill="#a8a8c4", font=("Segoe UI", 13), tags=("hud",))
        self.status_item = self.stage.create_text(0, 0, text="", anchor="nw", fill="#b6b6ca", font=("Segoe UI", 12, "bold"), tags=("hud",))

        self.btn_vis = GlassButton(self.stage, 108, 30, "🖼 Обложка", self.load_visual, radius=11, font=("Segoe UI", 11, "bold"))
        self.btn_cfg = GlassButton(self.stage, 34, 30, "⚙", self.toggle_settings_drawer, radius=11, font=("Segoe UI", 13))
        self.btn_fs = GlassButton(self.stage, 60, 30, "⛶ F11", self.toggle_fullscreen, radius=11, font=("Segoe UI", 11))

        self.time_cur_item = self.stage.create_text(0, 0, text="00:00", anchor="nw", fill="#b0b0c8", font=("Segoe UI", 11, "bold"), tags=("hud",))
        self.time_tot_item = self.stage.create_text(0, 0, text="00:00", anchor="ne", fill="#b0b0c8", font=("Segoe UI", 11, "bold"), tags=("hud",))
        self.progress_slider = GlassSlider(self.stage, 0, 1, on_start=self.on_seek_start, on_change=self.on_seek_preview, on_end=self.on_seek_end)

        self.btn_shuf = GlassButton(self.stage, 42, 38, "🔀", self.toggle_shuffle, radius=12, font=("Segoe UI", 13))
        self.btn_prev = GlassButton(self.stage, 46, 38, "⏮", self.prev_track, radius=12, font=("Segoe UI", 13))
        self.btn_play = GlassButton(self.stage, 140, 38, "▶", self.toggle_play, radius=12, font=("Segoe UI", 15, "bold"), tint=(225, 220, 255))
        self.btn_next = GlassButton(self.stage, 46, 38, "⏭", self.next_track, radius=12, font=("Segoe UI", 13))
        self.btn_rep = GlassButton(self.stage, 42, 38, "🔁", self.toggle_repeat, radius=12, font=("Segoe UI", 13))

        self.btn_pl = GlassButton(self.stage, 104, 34, "📂 Треки", self.toggle_playlist_drawer, radius=11, font=("Segoe UI", 11, "bold"))
        self.btn_file = GlassButton(self.stage, 78, 34, "🎵 Файл", self.load_track, radius=11, font=("Segoe UI", 11, "bold"))
        self.btn_link = GlassButton(self.stage, 130, 34, "🔗 По ссылке", self.paste_and_download, radius=11, font=("Segoe UI", 11, "bold"), tint=(180, 155, 255))

        self.vol_icon_item = self.stage.create_text(0, 0, text="🔊", anchor="nw", fill="#e2e2f2", font=("Segoe UI", 13), tags=("hud",))
        self.vol_slider = GlassSlider(self.stage, 0, 1, on_change=self.set_volume)
        vol = float(self.settings.get("volume", 0.8))
        self.vol_slider.set(vol)
        pygame.mixer.music.set_volume(vol)

        self.off_btns = [
            GlassButton(self.stage, 44, 26, txt, lambda d=delta: self.shift_offset(d), radius=9, font=("Segoe UI", 10, "bold"))
            for txt, delta in [("-1.5с", -1.5), ("-0.5с", -0.5), ("+0.5с", 0.5), ("+1.5с", 1.5)]
        ]

        self.drawer = ctk.CTkFrame(self, fg_color="#14141e", corner_radius=22, border_width=1, border_color="#484864")
        d_top = ctk.CTkFrame(self.drawer, fg_color="transparent")
        d_top.pack(fill="x", padx=18, pady=(14, 8))
        ctk.CTkLabel(d_top, text="📂 Мои треки", font=("Segoe UI", 15, "bold")).pack(side="left")
        ctk.CTkButton(d_top, text="✕", width=30, height=26, fg_color="#262636", command=self.toggle_playlist_drawer).pack(side="right")
        self.pl_scroll = ctk.CTkScrollableFrame(self.drawer, fg_color="#0e0e15", corner_radius=14)
        self.pl_scroll.pack(fill="both", expand=True, padx=14, pady=(0, 14))

        self.settings_drawer = ctk.CTkFrame(self, fg_color="#14141e", corner_radius=22, border_width=1, border_color="#484864")
        self.build_settings_ui()

        self.update_status_label()
        self.update_mode_buttons()
        self.refresh_playlist()
        self.draw_canvas_lyrics(["Выбери трек или вставь ссылку..."])

        manual_vis = self.settings.get("manual_visual_path", "")
        if manual_vis and os.path.exists(manual_vis):
            self.load_visual_from_path(manual_vis, save_setting=False)
        else:
            self.apply_background_mode()

        self.update_lyrics_loop()
        self.smooth_animation_loop()
        self.rgb_background_loop()

    def _on_focus(self, event, focused):
        if event.widget is self:
            self.is_focused = focused

    # ================= JSON И НАСТРОЙКИ =================

    def load_json(self, path, default):
        try:
            if os.path.exists(path):
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(default, dict) and isinstance(data, dict):
                        return {**default, **data}
                    return data
        except Exception:
            pass
        return dict(default)

    def save_json(self, path, data):
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def build_settings_ui(self):
        s_top = ctk.CTkFrame(self.settings_drawer, fg_color="transparent")
        s_top.pack(fill="x", padx=18, pady=(14, 8))
        ctk.CTkLabel(s_top, text="⚙ Настройки", font=("Segoe UI", 16, "bold")).pack(side="left")
        ctk.CTkButton(s_top, text="✕", width=30, height=26, fg_color="#262636", command=self.toggle_settings_drawer).pack(side="right")

        body = ctk.CTkScrollableFrame(self.settings_drawer, fg_color="#0e0e15", corner_radius=14)
        body.pack(fill="both", expand=True, padx=14, pady=(0, 14))

        ctk.CTkLabel(body, text="Задний фон", font=("Segoe UI", 13, "bold")).pack(anchor="w", padx=12, pady=(10, 4))
        mode_map = {"rgb": "Плавающий RGB", "cover": "Обложка", "minimal": "Тёмный"}
        self.seg_bg = ctk.CTkSegmentedButton(body, values=["Плавающий RGB", "Обложка", "Тёмный"], command=self.on_bg_mode_change)
        self.seg_bg.set(mode_map.get(self.settings.get("bg_mode", "rgb"), "Плавающий RGB"))
        self.seg_bg.pack(fill="x", padx=12, pady=(0, 10))

        ctk.CTkLabel(body, text="Режим RGB (нагрузка на ЦП)", font=("Segoe UI", 13, "bold")).pack(anchor="w", padx=12, pady=(2, 4))
        self.seg_rgb_q = ctk.CTkSegmentedButton(body, values=["Статика", "Эконом", "Плавный"], command=self.on_rgb_quality_change)
        self.seg_rgb_q.set(self.settings.get("rgb_quality", "Эконом"))
        self.seg_rgb_q.pack(fill="x", padx=12, pady=(0, 10))

        ctk.CTkLabel(body, text="Размер текста субтитров", font=("Segoe UI", 13, "bold")).pack(anchor="w", padx=12, pady=(2, 4))
        self.seg_font = ctk.CTkSegmentedButton(body, values=["Мелкий", "Средний", "Крупный"], command=self.on_font_scale_change)
        self.seg_font.set(self.settings.get("font_scale", "Средний"))
        self.seg_font.pack(fill="x", padx=12, pady=(0, 10))

        self.lbl_def_off = ctk.CTkLabel(body, text=f"Стартовый сдвиг: {self.settings.get('default_offset', 1.5):+.1f}с", font=("Segoe UI", 12))
        self.lbl_def_off.pack(anchor="w", padx=12, pady=(2, 2))
        self.sl_def_off = ctk.CTkSlider(body, from_=-3.0, to=3.0, number_of_steps=12, command=self.on_default_offset_change)
        self.sl_def_off.set(float(self.settings.get("default_offset", 1.5)))
        self.sl_def_off.pack(fill="x", padx=12, pady=(0, 12))

        self.sw_autonext = ctk.CTkSwitch(body, text="Авто-следующий трек", command=self.on_autonext_toggle)
        if self.settings.get("auto_next", True):
            self.sw_autonext.select()
        self.sw_autonext.pack(anchor="w", padx=12, pady=(4, 14))

        ctk.CTkButton(body, text="🔄 Сбросить свою GIF на обложки треков", height=34, fg_color="#252536", hover_color="#34344c", command=self.reset_manual_visual).pack(fill="x", padx=12, pady=(0, 12))

    def toggle_settings_drawer(self):
        if self.settings_visible:
            self.settings_drawer.place_forget()
            self.settings_visible = False
        else:
            if self.playlist_visible:
                self.drawer.place_forget()
                self.playlist_visible = False
            self.settings_drawer.place(relx=0.05, rely=0.10, relwidth=0.38, relheight=0.78)
            self.settings_drawer.lift()
            self.settings_visible = True

    def on_bg_mode_change(self, val):
        self.settings["bg_mode"] = {"Плавающий RGB": "rgb", "Обложка": "cover", "Тёмный": "minimal"}.get(val, "rgb")
        self.save_json(SETTINGS_FILE, self.settings)
        self.apply_background_mode()
        if self.settings["bg_mode"] == "rgb":
            self.render_rgb_frame()

    def on_rgb_quality_change(self, val):
        self.settings["rgb_quality"] = val
        self.save_json(SETTINGS_FILE, self.settings)
        if self.settings.get("bg_mode") == "rgb":
            self.render_rgb_frame()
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

    def on_autonext_toggle(self):
        self.settings["auto_next"] = bool(self.sw_autonext.get())
        self.save_json(SETTINGS_FILE, self.settings)

    def reset_manual_visual(self):
        self.settings["manual_visual_path"] = ""
        self.save_json(SETTINGS_FILE, self.settings)
        self.clear_visual()
        if self.current_title:
            self.try_load_track_cover(self.current_title)
        self.apply_background_mode()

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
        glass_h = min(276, max(210, int(H * 0.36)))

        ctrl_y = vis_y + glass_h + 14
        self.stage.coords(self.title_item, lx, ctrl_y)
        self.stage.itemconfig(self.title_item, width=lw)
        t_box = self.stage.bbox(self.title_item)
        t_h = (t_box[3] - t_box[1]) if t_box else 28

        artist_y = ctrl_y + t_h + 4
        self.stage.coords(self.artist_item, lx, artist_y)
        self.stage.itemconfig(self.artist_item, width=lw)
        a_box = self.stage.bbox(self.artist_item)
        a_h = (a_box[3] - a_box[1]) if a_box else 20

        prog_y = artist_y + a_h + 16
        self.stage.coords(self.time_cur_item, lx, prog_y + 2)
        self.stage.coords(self.time_tot_item, lx + lw, prog_y + 2)
        self.progress_slider.place(lx + 48, prog_y, lw - 96)

        btns_y = prog_y + 32
        self.btn_shuf.place(lx, btns_y)
        self.btn_prev.place(lx + 48, btns_y)
        play_w = lw - 192
        self.btn_play.place(lx + 100, btns_y, w=play_w)
        self.btn_next.place(lx + 106 + play_w, btns_y)
        self.btn_rep.place(lx + lw - 42, btns_y)

        acts_y = btns_y + 46
        gap = 6
        w_pl = int(lw * 0.30)
        w_file = int(lw * 0.24)
        w_link = lw - w_pl - w_file - 2 * gap
        self.btn_pl.place(lx, acts_y, w=w_pl)
        self.btn_file.place(lx + w_pl + gap, acts_y, w=w_file)
        self.btn_link.place(lx + w_pl + w_file + 2 * gap, acts_y, w=w_link)

        vol_y = acts_y + 42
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
        self.btn_fs.place(lx + lw - 60, top_y)
        self.btn_cfg.place(lx + lw - 100, top_y)

        self.stage.coords(self.status_item, rx, top_y + 4)
        bx = W - int(W * 0.04)
        for btn in reversed(self.off_btns):
            bx -= 44
            btn.place(bx, top_y)
            bx -= 4

        vis_y = top_y + 42
        glass_h = min(276, max(210, int(H * 0.36)))
        if self._glass_size != (lw, glass_h):
            self._glass_size = (lw, glass_h)
            self.vis_glass_photo = make_glass_rect(
                lw, glass_h, radius=26,
                fill=(255, 255, 255, 22),
                border=(255, 255, 255, 85),
                inner_border=(255, 255, 255, 26),
            )
            self.stage.itemconfig(self.vis_glass_item, image=self.vis_glass_photo)

        vis_w, vis_h = lw - 24, glass_h - 24
        self.stage.coords(self.vis_glass_item, lx, vis_y)
        self.stage.coords(self.vis_item, lx + 12, vis_y + 12)
        self.stage.coords(self.vis_placeholder, lx + lw // 2, vis_y + glass_h // 2)
        if self.vis_pil_frames and self._vis_render_size != (vis_w, vis_h):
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
            self.render_rgb_frame()

    def toggle_fullscreen(self):
        self.is_fullscreen = not self.is_fullscreen
        self.attributes("-fullscreen", self.is_fullscreen)

    def exit_fullscreen(self):
        self.is_fullscreen = False
        self.attributes("-fullscreen", False)

    def toggle_playlist_drawer(self):
        if self.playlist_visible:
            self.drawer.place_forget()
            self.playlist_visible = False
        else:
            if self.settings_visible:
                self.settings_drawer.place_forget()
                self.settings_visible = False
            self.refresh_playlist()
            self.drawer.place(relx=0.05, rely=0.10, relwidth=0.38, relheight=0.76)
            self.drawer.lift()
            self.playlist_visible = True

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
                bg = self.current_bg_pil.convert("RGB").resize((W, H), BILINEAR)
                bg = ImageEnhance.Brightness(bg.filter(ImageFilter.GaussianBlur(radius=42))).enhance(0.28)
                self.bg_photo = ImageTk.PhotoImage(bg)
                self._bg_photo_size = (W, H)
                self.stage.itemconfig(self.bg_item, image=self.bg_photo)
            else:
                self.bg_photo = None
                self.stage.itemconfig(self.bg_item, image="")

    def render_rgb_frame(self):
        w, h = 48, 27
        img = Image.new("RGB", (w, h), (9, 9, 13))
        draw = ImageDraw.Draw(img)
        blobs = [
            (0.30, 0.32, 0.40, 0.00, 1.0, 0.8),
            (0.74, 0.28, 0.36, 0.28, -0.8, 1.1),
            (0.38, 0.76, 0.42, 0.55, 0.9, -0.7),
            (0.76, 0.72, 0.38, 0.82, -1.1, -0.9),
        ]
        for cx, cy, rad, off, sx, sy in blobs:
            bx = (cx + 0.18 * math.sin(self.rgb_phase * sx + off * 6.0)) * w
            by = (cy + 0.18 * math.cos(self.rgb_phase * sy + off * 6.0)) * h
            rx, ry = rad * w, rad * h
            r, g, b = colorsys.hsv_to_rgb((self.rgb_phase * 0.08 + off) % 1.0, 0.80, 0.30)
            draw.ellipse((bx - rx, by - ry, bx + rx, by + ry), fill=(int(r * 255), int(g * 255), int(b * 255)))

        W = max(800, self.stage.winfo_width())
        H = max(600, self.stage.winfo_height())
        img = img.filter(ImageFilter.GaussianBlur(radius=7)).resize((W, H), BILINEAR)

        if self.bg_photo is not None and self._bg_photo_size == (W, H):
            self.bg_photo.paste(img)
        else:
            self.bg_photo = ImageTk.PhotoImage(img)
            self._bg_photo_size = (W, H)
            self.stage.itemconfig(self.bg_item, image=self.bg_photo)

    def rgb_background_loop(self):
        q = self.settings.get("rgb_quality", "Эконом")
        if self.settings.get("bg_mode", "rgb") == "rgb" and self.state() != "iconic":
            if q == "Статика":
                if self.bg_photo is None:
                    self.render_rgb_frame()
                self._rgb_job = self.after(600, self.rgb_background_loop)
                return
            self.rgb_phase += 0.05 if q == "Плавный" else 0.08
            self.render_rgb_frame()

        delay = 110 if q == "Плавный" else (700 if not self.is_focused else 320)
        self._rgb_job = self.after(delay, self.rgb_background_loop)

    # ================= ПЛЕЙЛИСТ И КНОПКИ =================

    def nudge_volume(self, delta):
        v = max(0.0, min(1.0, self.vol_slider.get() + delta))
        self.vol_slider.set(v)
        self.set_volume(v)

    def set_volume(self, val):
        v = float(val)
        pygame.mixer.music.set_volume(v)
        self.settings["volume"] = round(v, 2)
        self.save_json(SETTINGS_FILE, self.settings)

    def update_mode_buttons(self):
        self.btn_shuf.set_active(self.settings.get("shuffle_mode", False))
        self.btn_rep.set_active(self.settings.get("repeat_mode", False))

    def toggle_shuffle(self):
        self.settings["shuffle_mode"] = not self.settings.get("shuffle_mode", False)
        self.save_json(SETTINGS_FILE, self.settings)
        self.update_mode_buttons()

    def toggle_repeat(self):
        self.settings["repeat_mode"] = not self.settings.get("repeat_mode", False)
        self.save_json(SETTINGS_FILE, self.settings)
        self.update_mode_buttons()

    def refresh_playlist(self):
        for w in self.pl_scroll.winfo_children():
            w.destroy()
        self.playlist = []
        if not os.path.exists(TRACKS_DIR):
            return
        for fname in sorted(os.listdir(TRACKS_DIR)):
            if fname.lower().endswith((".mp3", ".wav", ".ogg", ".m4a")):
                full_path = os.path.join(TRACKS_DIR, fname)
                self.playlist.append(full_path)
                idx = len(self.playlist) - 1
                title, _ = os.path.splitext(fname)
                is_cur = (full_path == self.current_path)

                row = ctk.CTkFrame(self.pl_scroll, fg_color="transparent")
                row.pack(fill="x", pady=3)
                ctk.CTkButton(
                    row, text=f"{'▶ ' if is_cur else '🎵 '}{title}", anchor="w",
                    fg_color="#3b2e5e" if is_cur else "#191924",
                    hover_color="#4c3c7a" if is_cur else "#2a2a3e",
                    corner_radius=10, command=lambda i=idx: self.play_from_playlist(i),
                ).pack(side="left", fill="x", expand=True, padx=(0, 4))
                ctk.CTkButton(
                    row, text="🗑", width=30, fg_color="#241922", hover_color="#5c2434",
                    corner_radius=10, command=lambda p=full_path: self.delete_track(p),
                ).pack(side="right")

    def delete_track(self, path):
        if path == self.current_path:
            pygame.mixer.music.stop()
            self.is_playing = self.is_paused = False
            self.btn_play.set_text("▶")
            self.current_path = ""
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

    # ================= ВИЗУАЛ И СКАЧИВАНИЕ С YOUTUBE =================

    def clear_visual(self):
        if self.gif_job:
            self.after_cancel(self.gif_job)
            self.gif_job = None
        self.vis_pil_frames, self.gif_photos = [], []
        self.current_bg_pil = None
        self.stage.itemconfig(self.vis_item, image="")
        self.stage.itemconfig(self.vis_placeholder, state="normal")
        self.apply_background_mode()

    def _rebuild_vis_photos(self, w, h):
        self._vis_render_size = (w, h)
        self.gif_photos = [ImageTk.PhotoImage(round_image(f, (w, h), radius=18)) for f in self.vis_pil_frames]
        if self.gif_photos:
            self.gif_index = self.gif_index % len(self.gif_photos)
            self.stage.itemconfig(self.vis_item, image=self.gif_photos[self.gif_index])

    def load_visual(self):
        path = filedialog.askopenfilename(filetypes=[("Images", "*.gif *.png *.jpg *.jpeg")])
        if path:
            self.load_visual_from_path(path, save_setting=True)

    def load_visual_from_path(self, path, save_setting=True):
        try:
            img = Image.open(path)
            self.gif_delay = max(25, min(150, int(img.info.get("duration", 45) or 45)))
            frames = []
            for frame in ImageSequence.Iterator(img):
                f = frame.convert("RGBA")
                if f.width > 460 or f.height > 460:
                    f.thumbnail((460, 460), LANCZOS)
                frames.append(f)
        except Exception:
            return
        if not frames:
            return
        if self.gif_job:
            self.after_cancel(self.gif_job)
            self.gif_job = None
        if save_setting:
            self.settings["manual_visual_path"] = path
            self.save_json(SETTINGS_FILE, self.settings)

        self.vis_pil_frames = frames
        self.current_bg_pil = frames[0].convert("RGB")
        self.apply_background_mode()
        self.stage.itemconfig(self.vis_placeholder, state="hidden")

        _, H, _, lw, _ = self.get_layout_metrics()
        glass_h = min(276, max(210, int(H * 0.36)))
        self._rebuild_vis_photos(lw - 24, glass_h - 24)
        self.gif_index = 0
        self.animate_gif()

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
        if not self.gif_photos:
            return
        if self.state() == "iconic":
            self.gif_job = self.after(200, self.animate_gif)
            return
        self.stage.itemconfig(self.vis_item, image=self.gif_photos[self.gif_index])
        if len(self.gif_photos) > 1:
            self.gif_index = (self.gif_index + 1) % len(self.gif_photos)
            self.gif_job = self.after(self.gif_delay, self.animate_gif)

    def paste_and_download(self):
        try:
            url = self.clipboard_get().strip()
        except Exception:
            self.stage.itemconfig(self.title_item, text="Буфер обмена пуст!")
            return
        if not url.startswith("http"):
            self.stage.itemconfig(self.title_item, text="Скопируй ссылку (http...)")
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
            self.after(0, lambda t=txt: self.btn_link.set_text(t))

    def _ydl_download(self, url, extra_opts=None):
        ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
        is_explicit_playlist = "/playlist" in url.lower()
        opts = {
            "format": "bestaudio/best",
            "outtmpl": os.path.join(TRACKS_DIR, "%(title)s.%(ext)s"),
            "noplaylist": not is_explicit_playlist,
            "quiet": True,
            "no_warnings": True,
            "ignoreerrors": "only_download" if is_explicit_playlist else False,
            "socket_timeout": 15,
            "retries": 3,
            "fragment_retries": 3,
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
                    try:
                        subprocess.run(
                            [ffmpeg_exe, "-y", "-i", raw_file, "-vn", "-ab", "192k", mp3_file],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=NO_WIN, timeout=60,
                        )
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
                if artist_name:
                    self.track_meta[file_stem] = {"title": song_name, "artist": artist_name}
                    self.save_json(META_FILE, self.track_meta)

                thumb_url = item.get("thumbnail")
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
        for extra in (
            None,
            {"extractor_args": {"youtube": {"player_client": ["android_vr", "ios"]}}, "format": "bestaudio/best/b"},
        ):
            try:
                last_mp3, last_title = self._ydl_download(url, extra)
                if last_mp3 and os.path.exists(last_mp3):
                    break
            except Exception as e:
                err_msg = str(e)
                print("yt-dlp error:", err_msg)

        self.after(0, self.refresh_playlist)
        if last_mp3 and os.path.exists(last_mp3):
            self.after(0, lambda p=last_mp3, t=last_title: self.start_playback(p, t))
        else:
            short = "Поставь Deno: winget install DenoLand.Deno" if ("JavaScript" in err_msg or "format" in err_msg or not err_msg) else "Ошибка скачивания (см. консоль)"
            self.after(0, lambda s=short: self.stage.itemconfig(self.title_item, text=s))
        self.after(0, lambda: (self.btn_link.set_disabled(False), self.btn_link.set_text("🔗 По ссылке")))

    def load_track(self):
        path = filedialog.askopenfilename(filetypes=[("Audio", "*.mp3 *.wav *.ogg *.m4a")])
        if path:
            self.start_playback(path, os.path.splitext(os.path.basename(path))[0])

    # ================= ПЛЕЕР, МЕТАДАННЫЕ И ПЕРЕМОТКА =================

    def fetch_meta_and_duration_worker(self, path, title, token):
        dur, tag_title, tag_artist = 0.0, "", ""
        ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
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

        self.after(0, lambda: self.apply_meta_and_duration(dur, tag_title, tag_artist, extracted_cover, title, token))

    def apply_meta_and_duration(self, dur, tag_title, tag_artist, extracted_cover, raw_title, token):
        if token != self.track_started_at:
            return
        if dur > 0:
            self.track_duration = dur
            self.progress_slider.set_range(0.0, max(1.0, dur))
            self.stage.itemconfig(self.time_tot_item, text=fmt_time(dur))
        if tag_title or tag_artist:
            song = tag_title or split_artist_title(raw_title)[0]
            artist = tag_artist or split_artist_title(raw_title)[1]
            self.stage.itemconfig(self.title_item, text=song)
            self.stage.itemconfig(self.artist_item, text=artist)
            self.reposition_left_controls()
        if extracted_cover:
            self.try_load_track_cover(raw_title)

    def start_playback(self, path, title):
        pygame.mixer.music.load(path)
        pygame.mixer.music.play()
        self.is_paused = self.is_seeking = False
        self.is_playing = True
        self.seek_offset = self.track_duration = 0.0
        self.track_started_at = time.time()
        self.current_title, self.current_path, self._last_time_str = title, path, "00:00"
        self.btn_play.set_text("⏸")

        if path in self.playlist:
            self.current_track_idx = self.playlist.index(path)
        if self.playlist_visible:
            self.refresh_playlist()

        self.progress_slider.set_range(0.0, 1.0)
        self.progress_slider.set(0.0)
        self.stage.itemconfig(self.time_cur_item, text="00:00")
        self.stage.itemconfig(self.time_tot_item, text="--:--")

        meta = self.track_meta.get(title)
        song, artist = (meta.get("title", title), meta.get("artist", "Неизвестный исполнитель")) if meta else split_artist_title(title)
        self.stage.itemconfig(self.title_item, text=song)
        self.stage.itemconfig(self.artist_item, text=artist)
        self.reposition_left_controls()

        self.lyric_offset = float(self.track_offsets.get(title, self.settings.get("default_offset", 1.5)))
        self.lyrics_synced = False
        self.update_status_label()
        self.lyrics, self.current_line = [], -1
        self.draw_canvas_lyrics(["Ищу текст с таймингами..."])

        self.try_load_track_cover(title)
        threading.Thread(target=self.fetch_meta_and_duration_worker, args=(path, title, self.track_started_at), daemon=True).start()
        threading.Thread(target=self.fetch_lyrics, args=(f"{artist} {song}" if meta else title,), daemon=True).start()

    def get_current_pos(self):
        if not self.is_playing:
            return 0.0
        ms = pygame.mixer.music.get_pos()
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
        self._last_time_str = fmt_time(sec)
        self.stage.itemconfig(self.time_cur_item, text=self._last_time_str)
        if self.track_duration > 0:
            self.progress_slider.set(sec)
        self.wake_animation()

    def toggle_play(self):
        if not self.is_playing:
            return
        if self.is_paused:
            pygame.mixer.music.unpause()
            self.is_paused = False
            self.btn_play.set_text("⏸")
            self.wake_animation()
        else:
            pygame.mixer.music.pause()
            self.is_paused = True
            self.btn_play.set_text("▶")

    # ================= СУБТИТРЫ, КОЛЁСИКО И АНИМАЦИЯ =================

    def wake_animation(self):
        if self._anim_idle and self._anim_job:
            self.after_cancel(self._anim_job)
            self._anim_idle = False
            self._anim_job = self.after(1, self.smooth_animation_loop)

    def on_mouse_wheel(self, event, delta=None):
        if not self.canvas_items:
            return
        W, H, _, _, rx = self.get_layout_metrics()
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
        self.stage.itemconfig(self.status_item, text=f"💬 {tag}{self.lyric_offset:+.1f}с")

    def shift_offset(self, delta):
        self.lyric_offset = round(self.lyric_offset + delta, 2)
        if self.current_title:
            self.track_offsets[self.current_title] = self.lyric_offset
            self.save_json(OFFSETS_FILE, self.track_offsets)
        self.update_status_label()

    def get_base_font_size(self):
        return {"Мелкий": 18, "Средний": 22, "Крупный": 26}.get(self.settings.get("font_scale", "Средний"), 22)

    def draw_canvas_lyrics(self, lines_list):
        self.update_idletasks()
        W, H, _, _, rx = self.get_layout_metrics()
        wrap_w = max(220, W - rx - 60)
        base_fs = self.get_base_font_size()

        for item_id in self.canvas_items:
            self.stage.delete(item_id)
        self.canvas_items, self.line_y, self.line_h, self.line_w, self.line_fs, self.line_col, self.line_vis = [], [], [], [], [], [], []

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
            self.line_vis.append(True)
            y += lh + 26
        self.cam_y = self.target_cam_y = 0.0
        self.stage.tag_raise("hud")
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

    def fetch_lyrics(self, query_name):
        lrc_path = os.path.join(LYRICS_DIR, f"{safe_name(self.current_title or query_name)}.lrc")
        if os.path.exists(lrc_path):
            try:
                with open(lrc_path, "r", encoding="utf-8") as f:
                    parsed = self.parse_lrc(f.read())
                if parsed:
                    self.lyrics, self.lyrics_synced = parsed, True
                    self.after(0, lambda: self.draw_canvas_lyrics([t for _, t in parsed]))
                    self.after(0, self.update_status_label)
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
                    self.after(0, lambda: self.draw_canvas_lyrics([t for _, t in parsed]))
                    self.after(0, self.update_status_label)
                    return
            self.lyrics_synced = False
            self.after(0, lambda: self.draw_canvas_lyrics(["Текст с таймингами не найден :("]))
        except Exception:
            self.lyrics_synced = False
            self.after(0, lambda: self.draw_canvas_lyrics(["Ошибка сети при поиске текста"]))

    def update_lyrics_loop(self):
        if self.is_playing and not self.is_paused:
            if (time.time() - self.track_started_at) > 0.6 and not pygame.mixer.music.get_busy():
                if self.settings.get("repeat_mode"):
                    self.seek_to(0.0)
                elif self.settings.get("auto_next", True) and self.playlist:
                    self.next_track()
                else:
                    self.is_playing = False
                    self.btn_play.set_text("▶")
                self.after(100, self.update_lyrics_loop)
                return

            cur_pos = self.get_current_pos()
            if self.state() != "iconic" and not self.is_seeking:
                t_str = fmt_time(cur_pos)
                if t_str != self._last_time_str:
                    self._last_time_str = t_str
                    self.stage.itemconfig(self.time_cur_item, text=t_str)
                if self.track_duration > 0:
                    self.progress_slider.set(min(cur_pos, self.track_duration))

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
                    H = max(600, self.stage.winfo_height())
                    target = self.line_y[idx] - max(200, H // 2 - 40)
                    if time.time() >= self.manual_scroll_until and (changed or abs(self.target_cam_y - target) > 8):
                        self.target_cam_y = target
                        self.wake_animation()
        self.after(95, self.update_lyrics_loop)

    def smooth_animation_loop(self):
        if self.state() == "iconic":
            self._anim_idle = True
            self._anim_job = self.after(150, self.smooth_animation_loop)
            return

        base_fs = self.get_base_font_size()
        size_changed = weight_changed = False

        for i, item_id in enumerate(self.canvas_items):
            target_w = 1.0 if i == self.current_line else (0.35 if abs(i - self.current_line) == 1 else 0.0)
            w = self.line_w[i]
            if abs(target_w - w) > 0.01:
                weight_changed = True
                w += (target_w - w) * 0.14
                self.line_w[i] = w
                c = int(112 + (255 - 112) * w)
                hex_c = f"#{c:02x}{c:02x}{min(255, c + 14):02x}"
                f_size = int(base_fs + 10 * w)
                if hex_c != self.line_col[i]:
                    self.line_col[i] = hex_c
                    self.stage.itemconfig(item_id, fill=hex_c)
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
            move = diff * 0.12
            self.cam_y += move
            for item_id in self.canvas_items:
                self.stage.move(item_id, 0, -move)

        if moving or size_changed:
            H = max(600, self.stage.winfo_height())
            top_limit = max(86, int(H * 0.04) + 42)
            for i, item_id in enumerate(self.canvas_items):
                sy = self.line_y[i] - self.cam_y
                show = top_limit <= sy <= H - 20
                if show != self.line_vis[i]:
                    self.line_vis[i] = show
                    self.stage.itemconfig(item_id, state="normal" if show else "hidden")

        if moving or size_changed or weight_changed:
            self._anim_idle = False
            self._anim_job = self.after(16, self.smooth_animation_loop)
        else:
            self._anim_idle = True
            self._anim_job = self.after(95, self.smooth_animation_loop)


if __name__ == "__main__":
    app = PlayerApp()
    app.mainloop()