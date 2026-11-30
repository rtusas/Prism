import os
import sys
import time
import math
import colorsys
import random
import threading
import webbrowser
import tkinter as tk
import customtkinter as ctk
from tkinter import filedialog
from PIL import Image, ImageDraw, ImageTk, ImageSequence, ImageFilter, ImageEnhance

from core.config import (
    APP_VERSION, TRACKS_DIR, LYRICS_DIR, COVERS_DIR, WAVES_DIR,
    SETTINGS_FILE, OFFSETS_FILE, META_FILE, FAVORITES_FILE, STATS_FILE,
    AUDIO_EXTS, ACCENT_PRESETS, DEFAULT_SETTINGS,
    JsonStore, log_error, safe_name, fmt_time, split_artist_title
)
from core.events import EventBus, UIQueue
from core.audio_engine import AudioEngine
from core.downloader import YouTubeDownloader
from core.lyrics_parser import LyricsEngine
from core.integrations import GlobalMediaKeys, DiscordRPC, set_windows_autostart, check_github_updates
from ui.widgets import (
    BILINEAR, LANCZOS, extract_accent_from_image, round_image, make_vinyl_base,
    make_ambient_glow, make_glass_rect, GlassButton, GlassSlider,
    LyricsOverlayWindow, MiniPlayerWindow
)

try:
    import pystray
except ImportError:
    pystray = None


class PlayerApp(ctk.CTk):
    def __init__(self, entry_script):
        super().__init__()
        self.entry_script = entry_script
        self.title(f"Prism Player {APP_VERSION} • by Rypeh")
        self.geometry("1280x720")
        self.configure(fg_color="#09090d")

        self.store = JsonStore()
        self.ui_queue = UIQueue()
        self.bus = EventBus(self.ui_queue)
        self.audio = AudioEngine(self.store, self.ui_queue)
        self.yt = YouTubeDownloader(self.store, self.ui_queue)
        self.lrc_engine = LyricsEngine(self.ui_queue)
        self.rpc = DiscordRPC()

        self.settings = self.store.load(SETTINGS_FILE, DEFAULT_SETTINGS)
        if isinstance(self.settings.get("repeat_mode"), bool):
            self.settings["repeat_mode"] = "one" if self.settings["repeat_mode"] else "off"

        self.track_offsets = self.store.load(OFFSETS_FILE, {})
        self.track_meta = self.store.load(META_FILE, {})
        self.favorites = set(self.store.load(FAVORITES_FILE, []))
        self.stats = self.store.load(STATS_FILE, {"total_seconds": 0, "tracks": {}})

        self.is_fullscreen = bool(self.settings.get("start_fullscreen", False))
        self.icon_path = self._find_icon_path()
        if self.icon_path:
            try:
                self.iconbitmap(self.icon_path)
            except Exception:
                pass

        self.is_focused = True
        self.is_seeking = False
        self.manual_scroll_until = 0.0
        self.current_title = self.current_path = self._last_time_str = self._last_dl_text = ""
        self.current_song_display = "Трек не выбран"
        self.current_artist_display = "Выбери файл, поиск или вставь ссылку"
        self._marquee_offset = 0

        self.vis_pil_frames, self.gif_photos, self.vinyl_photos = [], [], []
        self.gif_index, self.gif_delay, self.gif_job = 0, 45, None
        self.vinyl_angle_idx = 0
        self.current_bg_pil = self.bg_photo = self.vis_glass_photo = self.glow_photo = self.lrc_pill_photo = self.bar_bg_photo = self._rgb_job = None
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
        self._anim_job = self._toast_job = None
        self._anim_idle = False

        self.playlist, self.play_queue, self.current_track_idx = [], [], -1
        self.pl_row_widgets = {}
        self.pl_thumb_cache = {}
        self._pl_gen = 0
        self.pl_mode = "all"
        self.playlist_visible = self.settings_visible = self.search_visible = self.only_favs_filter = False
        self.sleep_deadline = 0.0
        self.mini_window = self.tray_icon = self.osd_window = None
        self.osd_enabled = False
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

        self.bar_bg_item = self.stage.create_image(0, 0, anchor="nw", tags=("hud",))

        self.title_item = self.stage.create_text(0, 0, text=self.current_song_display, anchor="nw", fill="#ffffff", font=("Segoe UI", 14, "bold"), tags=("hud",))
        self.btn_like_main = GlassButton(self.stage, 32, 28, "🤍", self.toggle_current_favorite, radius=9, font=("Segoe UI", 12))
        self.artist_item = self.stage.create_text(0, 0, text=self.current_artist_display, anchor="nw", fill="#a8a8c4", font=("Segoe UI", 11), tags=("hud",))
        self.status_item = self.stage.create_text(0, 0, text="", anchor="nw", fill="#b6b6ca", font=("Segoe UI", 12, "bold"), tags=("hud",))
        self.lrc_pill_item = self.stage.create_image(0, 0, anchor="nw", tags=("hud",))

        # Верхняя панель инструментов
        self.btn_vis = GlassButton(self.stage, 84, 30, "🖼 Обл.", self.load_visual, radius=11, font=("Segoe UI", 11, "bold"))
        self.btn_mini = GlassButton(self.stage, 66, 30, "📌 Мини", self.enter_mini_mode, radius=11, font=("Segoe UI", 11, "bold"))
        self.btn_file = GlassButton(self.stage, 70, 30, "🎵 Файл", self.load_track, radius=11, font=("Segoe UI", 11, "bold"))
        self.btn_yt = GlassButton(self.stage, 78, 30, "🔎 Поиск", self.toggle_search_drawer, radius=11, font=("Segoe UI", 11, "bold"))
        self.btn_link = GlassButton(self.stage, 92, 30, "🔗 Ссылка", self.paste_and_download, radius=11, font=("Segoe UI", 11, "bold"), tint=(180, 155, 255))

        # Нижняя панель Spotify: центр
        self.btn_shuf = GlassButton(self.stage, 36, 32, "🔀", self.toggle_shuffle, radius=10, font=("Segoe UI", 12))
        self.btn_prev = GlassButton(self.stage, 40, 32, "⏮", self.prev_track, radius=10, font=("Segoe UI", 12))
        self.btn_play = GlassButton(self.stage, 54, 34, "▶", self.toggle_play, radius=14, font=("Segoe UI", 14, "bold"), tint=(225, 220, 255))
        self.btn_next = GlassButton(self.stage, 40, 32, "⏭", self.next_track, radius=10, font=("Segoe UI", 12))
        self.btn_rep = GlassButton(self.stage, 36, 32, "🔁", self.toggle_repeat, radius=10, font=("Segoe UI", 12))

        self.time_cur_item = self.stage.create_text(0, 0, text="00:00", anchor="ne", fill="#b0b0c8", font=("Segoe UI", 10, "bold"), tags=("hud",))
        self.time_tot_item = self.stage.create_text(0, 0, text="00:00", anchor="nw", fill="#b0b0c8", font=("Segoe UI", 10, "bold"), tags=("hud",))
        self.progress_slider = GlassSlider(self.stage, 0, 1, on_start=self.on_seek_start, on_change=self.on_seek_preview, on_end=self.on_seek_end, show_tooltip=True)

        # Нижняя панель Spotify: справа
        self.btn_pl = GlassButton(self.stage, 88, 30, "📂 Треки", self.toggle_playlist_drawer, radius=10, font=("Segoe UI", 11, "bold"))
        self.btn_osd = GlassButton(self.stage, 32, 30, "💬", self.toggle_osd_lyrics, radius=10, font=("Segoe UI", 12))
        self.btn_incognito = GlassButton(self.stage, 32, 30, "👁", self.toggle_discord_incognito, radius=10, font=("Segoe UI", 12))
        self.btn_cfg = GlassButton(self.stage, 32, 30, "⚙", self.toggle_settings_drawer, radius=10, font=("Segoe UI", 13))
        self.btn_fs = GlassButton(self.stage, 52, 30, "⛶ F11", self.toggle_fullscreen, radius=10, font=("Segoe UI", 11))

        self.vol_icon_item = self.stage.create_text(0, 0, text="🔊", anchor="nw", fill="#e2e2f2", font=("Segoe UI", 12), tags=("hud",))
        self.vol_slider = GlassSlider(self.stage, 0, 1, on_change=self.set_volume)
        vol = float(self.settings.get("volume", 0.8))
        self.vol_slider.set(vol)
        self.audio.set_volume(vol)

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
        self.clear_visual()

        self.media_keys = GlobalMediaKeys(
            on_play_pause=lambda: self.ui_queue.put(self.toggle_play),
            on_next=lambda: self.ui_queue.put(self.next_track),
            on_prev=lambda: self.ui_queue.put(self.prev_track),
            on_stop=lambda: self.ui_queue.put(self.stop_playback),
        )
        self.media_keys.enabled = bool(self.settings.get("global_media_keys", True))
        self.media_keys.start()
        self.setup_tray_icon()

        self.rpc.enabled = bool(self.settings.get("discord_rpc", True))
        if self.rpc.enabled:
            self.rpc.connect_async(lambda: self.ui_queue.put(self.update_discord_rpc))

        if self.settings.get("check_updates", True):
            check_github_updates(lambda tag, url: self.ui_queue.put(lambda: self._on_update_available(tag, url)))

        if "--minimized" in sys.argv and pystray is not None:
            self.after(250, self.hide_to_tray)
        elif self.is_fullscreen:
            self.after(280, lambda: self.attributes("-fullscreen", True) if not self._is_quitting else None)

        self._drain_ui_queue()
        self.update_lyrics_loop()
        self.smooth_animation_loop()
        self.rgb_background_loop()
        self._marquee_loop()

    def report_callback_exception(self, exc, val, tb):
        log_error("Tkinter callback error", val)

    def _drain_ui_queue(self):
        if not self._is_quitting:
            self.ui_queue.drain(20)
            self.after(35, self._drain_ui_queue)

    def _on_update_available(self, tag, url):
        self.show_toast(f"🚀 Доступна новая версия {tag}! Кликни в Настройках → Система", 4500)
        if hasattr(self, "lbl_update_info"):
            self.lbl_update_info.configure(text=f"Доступно обновление: {tag}")
            self.btn_update_link.configure(state="normal", command=lambda: webbrowser.open(url))

    def _find_icon_path(self):
        for base in (getattr(sys, "_MEIPASS", ""), os.path.dirname(os.path.abspath(self.entry_script)), "."):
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
        tw = min(500, max(180, len(message) * 9 + 46))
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

    def _marquee_loop(self):
        if self._is_quitting:
            return
        if self.audio.is_playing and not self.audio.is_paused and len(self.current_song_display) > 24:
            txt = self.current_song_display + "   •   "
            self._marquee_offset = (self._marquee_offset + 1) % len(txt)
            shifted = (txt[self._marquee_offset:] + txt[:self._marquee_offset])[:24]
            self.stage.itemconfig(self.title_item, text=shifted)
        self.after(260, self._marquee_loop)

    # ================= ТРЕЙ, МИНИ-ПЛЕЕР, OSD И DISCORD =================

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
            pystray.MenuItem("Открыть Prism Player", lambda _i, _m: self.ui_queue.put(self.show_from_tray), default=True),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("▶ / ⏸ Пауза / Играть", lambda _i, _m: self.ui_queue.put(self.toggle_play)),
            pystray.MenuItem("⏭ Следующий трек", lambda _i, _m: self.ui_queue.put(self.next_track)),
            pystray.MenuItem("⏮ Предыдущий трек", lambda _i, _m: self.ui_queue.put(self.prev_track)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("💬 Субтитры поверх экрана", lambda _i, _m: self.ui_queue.put(self.toggle_osd_lyrics)),
            pystray.MenuItem("👁 Режим Инкогнито", lambda _i, _m: self.ui_queue.put(self.toggle_discord_incognito)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("✕ Выход", lambda _i, _m: self.ui_queue.put(self.quit_app)),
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
        self.store.save(STATS_FILE, self.stats)
        self.audio.stop()
        if getattr(self, "media_keys", None):
            self.media_keys.stop()
        for win in (self.osd_window, self.mini_window):
            if win is not None:
                try:
                    win.destroy()
                except Exception:
                    pass
        if self.tray_icon is not None:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
        self.rpc.close()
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
        t_str = f"{fmt_time(self.audio.get_pos())} / {fmt_time(self.audio.track_duration) if self.audio.track_duration > 0 else '--:--'}"
        self.mini_window.sync(
            self.current_song_display, self.current_artist_display, t_str,
            self.audio.is_playing, self.audio.is_paused, cover, self._last_accent_tuple[3],
            self.rpc.incognito,
        )

    def toggle_discord_incognito(self):
        self.rpc.incognito = not self.rpc.incognito
        self.btn_incognito.set_active(self.rpc.incognito)
        self.btn_incognito.set_text("🙈" if self.rpc.incognito else "👁")
        if self.rpc.incognito:
            self.rpc.clear_async()
            self.show_toast("🙈 Инкогнито: статус Discord скрыт")
        else:
            self.update_discord_rpc()
            self.show_toast("👁 Статус Discord снова виден")
        self.sync_mini_player()

    def update_discord_rpc(self, lyric_line=None):
        preset = self.settings.get("accent_preset", "Фиолетовый")
        idx_info = f"Трек {self.current_track_idx + 1}/{len(self.playlist)}" if (self.current_track_idx >= 0 and self.playlist) else "Prism Player"
        meta = self.track_meta.get(self.current_title, {}) if self.current_title else {}
        artist = self.current_artist_display if self.audio.is_playing else f"Ожидание • {len(self.playlist)} треков"
        self.rpc.update(
            is_playing=self.audio.is_playing,
            is_paused=self.audio.is_paused,
            song=self.current_song_display,
            artist=artist,
            duration=self.audio.track_duration,
            pos=self.audio.get_pos(),
            large_text=f"{idx_info} • Тема: {preset}",
            thumb_url=meta.get("thumb_url", ""),
            source_url=meta.get("source_url", ""),
            lyric_line=lyric_line,
        )

    # ================= ПОИСК YOUTUBE =================

    def _build_search_ui(self):
        top = ctk.CTkFrame(self.search_drawer, fg_color="transparent")
        top.pack(fill="x", padx=18, pady=(14, 8))
        ctk.CTkLabel(top, text="🔎 Поиск музыки в YouTube", font=("Segoe UI", 16, "bold"), text_color="#ffffff").pack(side="left")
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
            self.search_drawer.place(relx=0.18, rely=0.12, relwidth=0.64, relheight=0.72)
            self.search_drawer.lift()
            self.search_visible = True
            self.yt_search_entry.focus_set()

    def run_yt_search(self):
        q = self.yt_search_entry.get().strip()
        if not q:
            return
        for w in self.yt_results_scroll.winfo_children():
            w.destroy()
        ctk.CTkLabel(self.yt_results_scroll, text="⏳ Ищу на YouTube...", font=("Segoe UI", 13), text_color="#ffffff").pack(pady=24)
        self.btn_yt_go.configure(state="disabled")
        self.yt.search_async(q, self._render_yt_results)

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
            ctk.CTkLabel(info_f, text=item["title"], anchor="w", text_color="#ffffff", font=("Segoe UI", 12, "bold")).pack(fill="x")
            dur = fmt_time(item["duration"]) if item["duration"] else "--:--"
            ctk.CTkLabel(info_f, text=f"{item['channel']}  •  {dur}", anchor="w", font=("Segoe UI", 11), text_color="#9898b4").pack(fill="x")
            ctk.CTkButton(
                card, text="⬇ Скачать", width=96, height=32, fg_color=accent_dark,
                command=lambda u=item["url"]: self._start_download(u),
            ).pack(side="right", padx=12)

    def _start_download(self, url):
        self._close_all_drawers()
        self._last_dl_text = ""
        self.btn_link.set_disabled(True)
        self.btn_link.set_text("⏳ Старт...")
        self.show_toast("⏳ Начинаю скачивание...")
        self.yt.download_async(
            url, self.track_meta,
            normalize=bool(self.settings.get("normalize_audio", True)),
            on_progress=self._on_dl_progress,
            on_done=self._on_dl_done,
        )

    def _on_dl_progress(self, txt):
        if txt != self._last_dl_text:
            self._last_dl_text = txt
            self.btn_link.set_text(txt)

    def _on_dl_done(self, last_mp3, last_title, count, err_msg):
        self.refresh_playlist()
        if last_mp3 and os.path.exists(last_mp3):
            if count > 1:
                self.show_toast(f"✅ Импортировано треков: {count}", 3000)
            self.start_playback(last_mp3, last_title)
        else:
            short = "Поставь Deno для YouTube" if ("JavaScript" in err_msg or "format" in err_msg or not err_msg) else "Ошибка скачивания"
            self.show_toast(f"❌ {short}", 3200)
        self.btn_link.set_disabled(False)
        self.btn_link.set_text("🔗 Ссылка")

    def paste_and_download(self):
        try:
            url = self.clipboard_get().strip()
        except Exception:
            self.show_toast("Буфер обмена пуст!")
            return
        if not url.startswith("http"):
            self.show_toast("Скопируй ссылку на трек или плейлист YouTube")
            return
        self._start_download(url)

    # ================= ПЛЕЙЛИСТ (SPOTIFY-СТИЛЬ), ОЧЕРЕДЬ, ЭФФЕКТЫ =================

    def _build_playlist_ui(self):
        d_top = ctk.CTkFrame(self.drawer, fg_color="transparent")
        d_top.pack(fill="x", padx=18, pady=(14, 6))
        self.lbl_pl_title = ctk.CTkLabel(d_top, text="📂 Мои треки (0)", text_color="#ffffff", font=("Segoe UI", 15, "bold"))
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
        win.title("Редактирование и эффекты")
        win.geometry("460x360")
        win.configure(fg_color="#180f0f")
        win.transient(self)
        win.attributes("-topmost", True)

        ctk.CTkLabel(win, text="Название трека:", text_color="#ffffff", font=("Segoe UI", 12, "bold")).pack(anchor="w", padx=18, pady=(14, 2))
        e_song = ctk.CTkEntry(win, fg_color="#180f0f")
        e_song.insert(0, def_song)
        e_song.pack(fill="x", padx=18, pady=(0, 8))

        ctk.CTkLabel(win, text="Исполнитель:", text_color="#ffffff", font=("Segoe UI", 12, "bold")).pack(anchor="w", padx=18, pady=(4, 2))
        e_art = ctk.CTkEntry(win, fg_color="#180f0f")
        e_art.insert(0, def_art)
        e_art.pack(fill="x", padx=18, pady=(0, 12))

        def save_edit():
            s, a = e_song.get().strip(), e_art.get().strip()
            if s:
                entry = dict(self.track_meta.get(stem, {}))
                entry["title"] = s
                entry["artist"] = a or "Неизвестный исполнитель"
                self.track_meta[stem] = entry
                self.store.save(META_FILE, self.track_meta)
                if full_path == self.current_path:
                    self.current_song_display, self.current_artist_display = s, entry["artist"]
                    self.stage.itemconfig(self.title_item, text=s[:24])
                    self.stage.itemconfig(self.artist_item, text=self.current_artist_display[:28])
                    self.sync_mini_player()
                    self.update_discord_rpc()
                self.show_toast("✅ Метаданные обновлены")
            win.destroy()

        ctk.CTkButton(win, text="💾 Сохранить метаданные", fg_color=self._last_accent_tuple[3], command=save_edit).pack(fill="x", padx=18, pady=(0, 12))

        ctk.CTkLabel(win, text="Аудио-эффекты (создаст копию с эффектом):", font=("Segoe UI", 12, "bold"), text_color="#b4b4cc").pack(anchor="w", padx=18, pady=(0, 6))
        fx_row = ctk.CTkFrame(win, fg_color="transparent")
        fx_row.pack(fill="x", padx=18)
        for label, fx in [("🌀 Slowed", "slowed"), ("⚡ Nightcore", "nightcore"), ("🎧 8D Audio", "8d"), ("🔊 Bass Boost", "bass")]:
            ctk.CTkButton(
                fx_row, text=label, width=98, fg_color="#232336", hover_color="#383854",
                command=lambda f=fx: (win.destroy(), self._run_fx(full_path, f)),
            ).pack(side="left", expand=True, padx=2)

        ctk.CTkButton(
            win, text="🎚 5-полосный эквалайзер", fg_color="#1f2838", hover_color="#2d3b54",
            command=lambda: (win.destroy(), self.open_eq_modal(full_path)),
        ).pack(fill="x", padx=18, pady=(10, 0))

    def open_eq_modal(self, full_path):
        win = ctk.CTkToplevel(self)
        win.title("5-полосный эквалайзер")
        win.geometry("420x280")
        win.configure(fg_color="#14141e")
        win.transient(self)
        win.attributes("-topmost", True)

        ctk.CTkLabel(win, text="🎚 Настройка частот (дБ):", text_color="#ffffff", font=("Segoe UI", 14, "bold")).pack(pady=(14, 8))
        sliders = []
        bands = [("60 Гц (Саб-бас)", 0), ("230 Гц (Бас)", 0), ("910 Гц (Середина)", 0), ("3.6 кГц (Вокал)", 0), ("14 кГц (Верх)", 0)]
        for name, default in bands:
            row = ctk.CTkFrame(win, fg_color="transparent")
            row.pack(fill="x", padx=18, pady=4)
            ctk.CTkLabel(row, text=name, width=140, anchor="w", text_color="#ffffff", font=("Segoe UI", 11)).pack(side="left")
            sl = ctk.CTkSlider(row, from_=-10, to=10, number_of_steps=20)
            sl.set(default)
            sl.pack(side="right", fill="x", expand=True)
            sliders.append(sl)

        def apply_eq():
            vals = [round(s.get(), 1) for s in sliders]
            win.destroy()
            self._run_fx(full_path, "eq", eq_bands=vals)

        ctk.CTkButton(win, text="✅ Применить эквалайзер", fg_color=self._last_accent_tuple[3], command=apply_eq).pack(fill="x", padx=18, pady=14)

    def _run_fx(self, full_path, fx_type, eq_bands=None):
        self.show_toast("⏳ Обрабатываю аудио...")
        self.audio.apply_fx_async(
            full_path, fx_type, eq_bands=eq_bands,
            on_done=lambda ok, msg, _p: (self.refresh_playlist(), self.show_toast(msg)),
        )

    # ================= МЕНЮ НАСТРОЕК (БЕЛЫЙ ТЕКСТ И РОВНЫЕ УГЛЫ) =================

    def _setting_card(self, parent, title, subtitle=""):
        card = ctk.CTkFrame(parent, fg_color="#181824", corner_radius=14, border_width=1, border_color="#27273a")
        card.pack(fill="x", padx=6, pady=5)
        left = ctk.CTkFrame(card, fg_color="transparent")
        left.pack(side="left", fill="both", expand=True, padx=14, pady=10)
        lbl_t = ctk.CTkLabel(left, text=title, anchor="w", text_color="#ffffff", font=("Segoe UI", 13, "bold"))
        lbl_t.pack(fill="x")
        if subtitle:
            ctk.CTkLabel(left, text=subtitle, anchor="w", font=("Segoe UI", 11), text_color="#b4b4cc").pack(fill="x")
        right = ctk.CTkFrame(card, fg_color="transparent")
        right.pack(side="right", padx=14, pady=10)
        return card, lbl_t, right

    def build_settings_ui(self):
        s_top = ctk.CTkFrame(self.settings_drawer, fg_color="transparent")
        s_top.pack(fill="x", padx=20, pady=(16, 10))
        ctk.CTkLabel(s_top, text=f"⚙ Настройки Prism Player {APP_VERSION}", text_color="#ffffff", font=("Segoe UI", 18, "bold")).pack(side="left")
        ctk.CTkButton(s_top, text="✕", width=32, height=28, fg_color="#242436", corner_radius=10, command=self.toggle_settings_drawer).pack(side="right")

        body = ctk.CTkFrame(self.settings_drawer, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=18, pady=(0, 18))

        nav = ctk.CTkFrame(body, fg_color="#0d0d14", width=185, corner_radius=16)
        nav.pack(side="left", fill="y", padx=(0, 12))
        nav.pack_propagate(False)

        self.settings_content = ctk.CTkFrame(body, fg_color="#0d0d14", corner_radius=16)
        self.settings_content.pack(side="right", fill="both", expand=True)

        self.set_pages, self.nav_buttons = {}, {}
        for key, label in [("view", "🎨 Оформление"), ("player", "🎵 Плеер и звук"), ("lyrics", "💬 Текст песен"), ("stats", "📊 Статистика"), ("system", "⚙ Система")]:
            btn = ctk.CTkButton(nav, text=label, anchor="w", height=38, corner_radius=12, text_color="#ffffff", fg_color="transparent", hover_color="#1d1d2c", font=("Segoe UI", 12, "bold"), command=lambda k=key: self.show_settings_page(k))
            btn.pack(fill="x", padx=10, pady=(10 if key == "view" else 3, 0))
            self.nav_buttons[key] = btn
            self.set_pages[key] = ctk.CTkScrollableFrame(self.settings_content, fg_color="transparent", corner_radius=12)

        self.themeable_switches, self.themeable_sliders, self.themeable_segs, self.themeable_btns = [], [], [], []

        p_view = self.set_pages["view"]
        _, _, r = self._setting_card(p_view, "Задний фон", "RGB, обложка трека, своя картинка или тёмный")
        mode_map = {"rgb": "RGB", "cover": "Обложка", "custom": "Свой фон", "minimal": "Тёмный"}
        self.seg_bg = ctk.CTkSegmentedButton(r, values=["RGB", "Обложка", "Свой фон", "Тёмный"], command=self.on_bg_mode_change)
        self.seg_bg.set(mode_map.get(self.settings.get("bg_mode", "rgb"), "RGB"))
        self.seg_bg.pack()
        self.themeable_segs.append(self.seg_bg)

        _, _, r = self._setting_card(p_view, "Свой самостоятельный фон", "Выбрать любую картинку на задний фон")
        ctk.CTkButton(r, text="🖼 Выбрать", width=110, fg_color="#252536", command=self.pick_custom_bg).pack()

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

        _, self.lbl_blur, r = self._setting_card(p_view, f"Размытие фона: {int(self.settings.get('cover_blur', 42))}", "Для режимов «Обложка» и «Свой фон»")
        self.sl_blur = ctk.CTkSlider(r, width=160, from_=0, to=80, number_of_steps=16, command=self.on_cover_blur_change)
        self.sl_blur.set(float(self.settings.get("cover_blur", 42)))
        self.sl_blur.pack()
        self.themeable_sliders.append(self.sl_blur)

        _, self.lbl_bright, r = self._setting_card(p_view, f"Яркость фона: {int(self.settings.get('cover_brightness', 0.28) * 100)}%", "Затемнение фоновой картинки")
        self.sl_bright = ctk.CTkSlider(r, width=160, from_=0.10, to=0.80, number_of_steps=14, command=self.on_cover_bright_change)
        self.sl_bright.set(float(self.settings.get("cover_brightness", 0.28)))
        self.sl_bright.pack()
        self.themeable_sliders.append(self.sl_bright)

        _, _, r = self._setting_card(p_view, "Сбросить обложку трека", "Убрать привязанную к текущему треку GIF / картинку")
        ctk.CTkButton(r, text="🔄 Сбросить", width=110, fg_color="#252536", command=self.reset_track_visual).pack()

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

        _, self.lbl_update_info, r = self._setting_card(p_sys, f"Версия: {APP_VERSION}", "Проверка обновлений на GitHub")
        self.btn_update_link = ctk.CTkButton(r, text="⬇ Скачать", width=100, state="disabled", fg_color="#252536")
        self.btn_update_link.pack()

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
        self.set_pages[key].pack(fill="both", expand=True, padx=14, pady=14)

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
        card.pack(fill="x", padx=6, pady=6)
        ctk.CTkLabel(card, text="🏆 Топ-5 любимых треков", anchor="w", text_color="#ffffff", font=("Segoe UI", 14, "bold")).pack(fill="x", padx=14, pady=(12, 6))
        if not top:
            ctk.CTkLabel(card, text="Послушай музыку немного, и здесь появится твой топ!", anchor="w", text_color="#b4b4cc").pack(fill="x", padx=14, pady=(0, 12))
        else:
            for idx, (name, sec) in enumerate(top, 1):
                m = max(1, int(sec) // 60)
                ctk.CTkLabel(card, text=f"{idx}. {name}  —  {m} мин", anchor="w", text_color="#ffffff", font=("Segoe UI", 12)).pack(fill="x", padx=14, pady=3)
            ctk.CTkFrame(card, height=8, fg_color="transparent").pack()

    def _reset_stats(self):
        self.stats = {"total_seconds": 0, "tracks": {}}
        self.store.save(STATS_FILE, self.stats)
        self._rebuild_stats_page()
        self.show_toast("Статистика сброшена")

    def _toggle_bool(self, key, sw):
        self.settings[key] = bool(sw.get())
        self.store.save(SETTINGS_FILE, self.settings)

    def on_autostart_toggle(self, sw):
        val = bool(sw.get())
        self.settings["autostart"] = val
        self.store.save(SETTINGS_FILE, self.settings)
        set_windows_autostart(val, self.entry_script)
        self.show_toast("✅ Автозапуск включён" if val else "Автозапуск отключён")

    def on_visualizer_toggle(self):
        val = bool(self.sw_vis.get())
        self.settings["show_visualizer"] = val
        self.store.save(SETTINGS_FILE, self.settings)
        for b in self.spec_bars:
            self.stage.itemconfig(b, state="normal" if val else "hidden")

    def on_cover_style_change(self, val):
        self.settings["cover_style"] = val
        self.store.save(SETTINGS_FILE, self.settings)
        self._refresh_visual_display()

    def _refresh_visual_display(self):
        _, H, lx, lw, _, _ = self.get_layout_metrics()
        glass_h = lw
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
        self.store.save(SETTINGS_FILE, self.settings)

    def on_discord_toggle(self):
        val = bool(self.sw_rpc.get())
        self.settings["discord_rpc"] = val
        self.rpc.enabled = val
        self.store.save(SETTINGS_FILE, self.settings)
        if val:
            self.rpc.connect_async(lambda: self.ui_queue.put(self.update_discord_rpc))
        else:
            self.rpc.clear_async()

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
            os.startfile(os.path.abspath("data"))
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
            _, H, lx, lw, _, _ = self.get_layout_metrics()
            vis_y = 76
            glass_h = self._glass_size[1]
            self.glow_photo = make_ambient_glow(lw, glass_h, self._last_accent_tuple[0])
            self.stage.itemconfig(self.glow_item, image=self.glow_photo)
            self.stage.coords(self.glow_item, lx - 40, vis_y - 40)

    def on_accent_change(self, val):
        self.settings["accent_preset"] = val
        self.store.save(SETTINGS_FILE, self.settings)
        self.apply_accent_theme()
        self.update_discord_rpc()

    def on_cover_blur_change(self, val):
        self.settings["cover_blur"] = int(val)
        self.lbl_blur.configure(text=f"Размытие фона: {int(val)}")
        self.store.save(SETTINGS_FILE, self.settings)
        if self.settings.get("bg_mode") in ("cover", "custom"):
            self.apply_background_mode()

    def on_cover_bright_change(self, val):
        self.settings["cover_brightness"] = round(float(val), 2)
        self.lbl_bright.configure(text=f"Яркость фона: {int(float(val) * 100)}%")
        self.store.save(SETTINGS_FILE, self.settings)
        if self.settings.get("bg_mode") in ("cover", "custom"):
            self.apply_background_mode()

    def toggle_settings_drawer(self):
        was = self.settings_visible
        self._close_all_drawers()
        if not was:
            self._update_cache_label()
            if self.active_settings_page == "stats":
                self._rebuild_stats_page()
            self.settings_drawer.place(relx=0.14, rely=0.07, relwidth=0.72, relheight=0.78)
            self.settings_drawer.lift()
            self.settings_visible = True

    def pick_custom_bg(self):
        path = self._run_safe_dialog(lambda: filedialog.askopenfilename(filetypes=[("Images", "*.png *.jpg *.jpeg *.webp")]))
        if path:
            self.settings["custom_bg_path"] = path
            self.settings["bg_mode"] = "custom"
            self.store.save(SETTINGS_FILE, self.settings)
            self.seg_bg.set("Свой фон")
            self.apply_background_mode()
            self.show_toast("🖼 Свой фон установлен!")

    def on_bg_mode_change(self, val):
        self.settings["bg_mode"] = {"RGB": "rgb", "Обложка": "cover", "Свой фон": "custom", "Тёмный": "minimal"}.get(val, "rgb")
        self.store.save(SETTINGS_FILE, self.settings)
        self.apply_background_mode()
        if self.settings["bg_mode"] == "rgb":
            self.trigger_rgb_frame()

    def on_rgb_quality_change(self, val):
        self.settings["rgb_quality"] = val
        self.store.save(SETTINGS_FILE, self.settings)
        if self.settings.get("bg_mode") == "rgb":
            self.trigger_rgb_frame()
            if self._rgb_job:
                self.after_cancel(self._rgb_job)
                self._rgb_job = None
            self.rgb_background_loop()

    def on_font_scale_change(self, val):
        self.settings["font_scale"] = val
        self.store.save(SETTINGS_FILE, self.settings)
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
        self.store.save(SETTINGS_FILE, self.settings)

    def reset_track_visual(self):
        if self.current_title and self.current_title in self.track_meta:
            self.track_meta[self.current_title].pop("visual_path", None)
            self.store.save(META_FILE, self.track_meta)
        self.clear_visual()
        if self.current_title:
            self.try_load_track_cover(self.current_title)
        self.apply_background_mode()
        self.show_toast("🔄 Возвращена обложка трека")

    # ================= АДАПТИВНАЯ ВЁРСТКА SPOTIFY =================

    def get_layout_metrics(self, W=None, H=None):
        W = W or max(800, self.stage.winfo_width())
        H = H or max(600, self.stage.winfo_height())
        bar_h = 92
        lx = int(W * 0.04)
        lw = min(330, max(230, int(min(W * 0.28, (H - bar_h - 140) * 0.72))))
        rx = lx + lw + int(W * 0.05)
        return W, H, lx, lw, rx, bar_h

    def reposition_left_controls(self, W=None, H=None):
        W, H, lx, lw, _, bar_h = self.get_layout_metrics(W, H)
        bar_y = H - bar_h
        vis_y = 76
        glass_h = lw

        spec_y = vis_y + glass_h + 26
        step = lw / len(self.spec_bars)
        for i, bar in enumerate(self.spec_bars):
            bx = lx + int(i * step + step * 0.5)
            h_bar = 2 + self.spec_vals[i] * 18
            self.stage.coords(bar, bx, spec_y - h_bar * 0.5, bx, spec_y + h_bar * 0.5)
            self.stage.itemconfig(bar, state="normal" if self.settings.get("show_visualizer", True) else "hidden")

        # Нижняя панель Spotify — слева (название, исполнитель, лайк)
        self.stage.coords(self.title_item, lx, bar_y + 18)
        self.stage.itemconfig(self.title_item, width=210)
        self.btn_like_main.place(lx + 218, bar_y + 16)
        self.stage.coords(self.artist_item, lx, bar_y + 48)
        self.stage.itemconfig(self.artist_item, width=250)

        # Центр (кнопки + прогресс)
        cx = W // 2
        by = bar_y + 10
        self.btn_shuf.place(cx - 122, by)
        self.btn_prev.place(cx - 78, by)
        self.btn_play.place(cx - 27, by - 1)
        self.btn_next.place(cx + 38, by)
        self.btn_rep.place(cx + 86, by)

        prog_w = min(380, max(180, int(W * 0.30)))
        py = bar_y + 54
        self.stage.coords(self.time_cur_item, cx - prog_w // 2 - 8, py + 4)
        self.progress_slider.place(cx - prog_w // 2, py, prog_w)
        self.stage.coords(self.time_tot_item, cx + prog_w // 2 + 8, py + 4)

        # Справа (очередь, OSD, инкогнито, настройки, F11, громкость)
        rx_end = W - 24
        self.btn_fs.place(rx_end - 52, bar_y + 12)
        self.btn_cfg.place(rx_end - 88, bar_y + 12)
        self.btn_incognito.place(rx_end - 124, bar_y + 12)
        self.btn_osd.place(rx_end - 160, bar_y + 12)
        self.btn_pl.place(rx_end - 254, bar_y + 12)

        self.stage.coords(self.vol_icon_item, rx_end - 146, bar_y + 52)
        self.vol_slider.place(rx_end - 120, bar_y + 50, 120)

    def on_stage_resize(self, event):
        W, H = event.width, event.height
        if W < 200 or H < 200 or (W, H) == self._last_size:
            return
        self._last_size = (W, H)
        _, _, lx, lw, rx, bar_h = self.get_layout_metrics(W, H)
        bar_y = H - bar_h

        self.bar_bg_photo = make_glass_rect(W, bar_h, radius=0, fill=(14, 14, 22, 215), border=(255, 255, 255, 34))
        self.stage.itemconfig(self.bar_bg_item, image=self.bar_bg_photo)
        self.stage.coords(self.bar_bg_item, 0, bar_y)

        top_y = 20
        self.btn_vis.place(lx, top_y)
        self.btn_mini.place(lx + 90, top_y)
        self.btn_file.place(lx + 162, top_y)
        self.btn_yt.place(lx + 238, top_y)
        self.btn_link.place(lx + 322, top_y)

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

        vis_y = 76
        glass_h = lw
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

        if self.settings.get("bg_mode") in ("cover", "custom"):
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
            self.drawer.place(relx=0.04, rely=0.09, relwidth=0.52, relheight=0.74)
            self.drawer.lift()
            self.refresh_playlist()

    def apply_background_mode(self):
        self._bg_photo_size = (0, 0)
        mode = self.settings.get("bg_mode", "rgb")
        if mode == "minimal":
            self.bg_photo = None
            self.stage.itemconfig(self.bg_item, image="")
        elif mode in ("cover", "custom"):
            src_pil = None
            if mode == "custom":
                cpath = self.settings.get("custom_bg_path", "")
                if cpath and os.path.exists(cpath):
                    try:
                        src_pil = Image.open(cpath).convert("RGB")
                    except Exception:
                        src_pil = None
            elif self.current_bg_pil is not None:
                src_pil = self.current_bg_pil.convert("RGB")

            if src_pil is not None:
                W = max(800, self.stage.winfo_width())
                H = max(600, self.stage.winfo_height())
                blur = int(self.settings.get("cover_blur", 42))
                bright = float(self.settings.get("cover_brightness", 0.28))

                def worker():
                    try:
                        bg = src_pil.resize((W, H), BILINEAR)
                        if blur > 0:
                            bg = bg.filter(ImageFilter.GaussianBlur(radius=blur))
                        bg = ImageEnhance.Brightness(bg).enhance(bright)
                        self.ui_queue.put(lambda im=bg, sz=(W, H): self._apply_bg_pil(im, sz))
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
                self.ui_queue.put(lambda im=out, sz=(W, H): self._apply_bg_pil(im, sz))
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

    # ================= ПЛЕЙЛИСТ И ИЗБРАННОЕ =================

    def nudge_volume(self, delta):
        v = max(0.0, min(1.0, self.vol_slider.get() + delta))
        self.vol_slider.set(v)
        self.set_volume(v)

    def set_volume(self, val):
        v = float(val)
        self.audio.set_volume(v)
        self.settings["volume"] = round(v, 2)
        self.store.save(SETTINGS_FILE, self.settings)

    def update_mode_buttons(self):
        self.btn_shuf.set_active(self.settings.get("shuffle_mode", False))
        rep = self.settings.get("repeat_mode", "off")
        self.btn_rep.set_text("🔂" if rep == "one" else "🔁")
        self.btn_rep.set_active(rep != "off")

    def toggle_shuffle(self):
        self.settings["shuffle_mode"] = not self.settings.get("shuffle_mode", False)
        self.store.save(SETTINGS_FILE, self.settings)
        self.update_mode_buttons()
        self.show_toast("🔀 Перемешивание вкл" if self.settings["shuffle_mode"] else "Перемешивание выкл")

    def toggle_repeat(self):
        order = ["off", "all", "one"]
        cur = self.settings.get("repeat_mode", "off")
        nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else "off"
        self.settings["repeat_mode"] = nxt
        self.store.save(SETTINGS_FILE, self.settings)
        self.update_mode_buttons()
        self.show_toast({"off": "Повтор выключен", "all": "🔁 Повтор плейлиста", "one": "🔂 Повтор одного трека"}[nxt])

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
        self.store.save(FAVORITES_FILE, sorted(self.favorites))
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
            wid["main"].configure(fg_color=accent_dark if is_cur else "#161622")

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
                ctk.CTkLabel(self.pl_scroll, text="Очередь пуста — нажми «⏭+» или «+» рядом с треком", text_color="#b4b4cc").pack(pady=30)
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

    def _get_spotify_thumb(self, stem):
        if stem in self.pl_thumb_cache:
            return self.pl_thumb_cache[stem]
        cov = os.path.join(COVERS_DIR, f"{safe_name(stem)}.jpg")
        if os.path.exists(cov):
            try:
                im = round_image(Image.open(cov), (32, 32), radius=6)
                ctk_im = ctk.CTkImage(light_image=im, dark_image=im, size=(32, 32))
                self.pl_thumb_cache[stem] = ctk_im
                return ctk_im
            except Exception:
                pass
        return None

    def _render_playlist_batch(self, items, start, gen):
        if gen != self._pl_gen or not self.playlist_visible or self.pl_mode != "all" or self._is_quitting:
            return
        accent_dark = self._last_accent_tuple[3]
        end = min(len(items), start + 10)
        for idx, full_path, fname, title, is_fav in items[start:end]:
            is_cur = (full_path == self.current_path)
            meta = self.track_meta.get(title, {})
            song, art = (meta.get("title", title), meta.get("artist", "")) if meta else split_artist_title(title)
            dur_s = fmt_time(meta["duration"]) if meta.get("duration") else ""
            disp = f"{song[:26]} — {art[:16]}  {dur_s}".strip() if art != "Неизвестный исполнитель" else f"{song[:34]}  {dur_s}".strip()

            row = ctk.CTkFrame(self.pl_scroll, fg_color="transparent")
            row.pack(fill="x", pady=3)
            thumb = self._get_spotify_thumb(title)
            b_main = ctk.CTkButton(
                row, text=disp, image=thumb, compound="left", anchor="w", height=40,
                fg_color=accent_dark if is_cur else "#161622",
                hover_color="#35354f", corner_radius=10,
                command=lambda i=idx: self.play_from_playlist(i),
            )
            b_main.pack(side="left", fill="x", expand=True, padx=(0, 4))
            ctk.CTkButton(row, text="⏭+", width=34, height=34, fg_color="#1d1d2a", hover_color="#33334a", corner_radius=10, command=lambda p=full_path: self.queue_track_next(p)).pack(side="left", padx=(0, 3))
            ctk.CTkButton(row, text="+", width=26, height=34, fg_color="#1d1d2a", hover_color="#33334a", corner_radius=10, command=lambda p=full_path: self.queue_track(p)).pack(side="left", padx=(0, 3))
            ctk.CTkButton(row, text="✏️", width=28, height=34, fg_color="#1d1d2a", hover_color="#33334a", corner_radius=10, command=lambda p=full_path: self.edit_track_modal(p)).pack(side="left", padx=(0, 3))
            b_fav = ctk.CTkButton(row, text="❤️" if is_fav else "🤍", width=28, height=34, fg_color="#381f2d" if is_fav else "#1d1d2a", hover_color="#522a40", corner_radius=10, command=lambda fn=fname: self.toggle_favorite(fn))
            b_fav.pack(side="left", padx=(0, 3))
            ctk.CTkButton(row, text="🗑", width=28, height=34, fg_color="#241922", hover_color="#5c2434", corner_radius=10, command=lambda p=full_path: self.delete_track(p)).pack(side="right")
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
        if self.audio.get_pos() > 3.0 and self.current_track_idx >= 0:
            self.seek_to(0.0)
            return
        self.play_from_playlist((self.current_track_idx - 1) % len(self.playlist))

    def stop_playback(self):
        self.audio.stop()
        self.btn_play.set_text("▶")
        self.sync_mini_player()
        self.update_discord_rpc()

    # ================= ВИЗУАЛ (ПРИВЯЗАН К ТРЕКУ), ВИНИЛ И ФАЙЛЫ =================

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
        _, _, lx, lw, _, _ = self.get_layout_metrics()
        self._place_vis_item(lx, 76, lw, lw)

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
        if not self.current_title:
            self.show_toast("Сначала выбери трек, чтобы привязать к нему GIF/обложку!")
            return
        path = self._run_safe_dialog(lambda: filedialog.askopenfilename(filetypes=[("Images", "*.gif *.png *.jpg *.jpeg")]))
        if path:
            self.load_visual_from_path(path, save_for_track=True)

    def load_visual_from_path(self, path, save_for_track=False):
        if save_for_track and self.current_title:
            entry = dict(self.track_meta.get(self.current_title, {}))
            entry["visual_path"] = path
            self.track_meta[self.current_title] = entry
            self.store.save(META_FILE, self.track_meta)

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
                self.ui_queue.put(lambda: self._apply_loaded_visual(raw_frames, delay))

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
        custom_vis = self.track_meta.get(title, {}).get("visual_path", "")
        if custom_vis and os.path.exists(custom_vis):
            self.load_visual_from_path(custom_vis, save_for_track=False)
            return
        cover_path = os.path.join(COVERS_DIR, f"{safe_name(title)}.jpg")
        if os.path.exists(cover_path):
            self.load_visual_from_path(cover_path, save_for_track=False)
        else:
            self.clear_visual()

    def animate_gif(self):
        if self.gif_job:
            self.after_cancel(self.gif_job)
            self.gif_job = None
        if self._is_quitting:
            return
        if self.state() in ("iconic", "withdrawn") or not self.is_focused:
            self.gif_job = self.after(280, self.animate_gif)
            return
        if self.vinyl_photos:
            if self.audio.is_playing and not self.audio.is_paused:
                self.vinyl_angle_idx = (self.vinyl_angle_idx + 1) % len(self.vinyl_photos)
                self.stage.itemconfig(self.vis_item, image=self.vinyl_photos[self.vinyl_angle_idx])
            self.gif_job = self.after(55, self.animate_gif)
        elif self.gif_photos:
            self.stage.itemconfig(self.vis_item, image=self.gif_photos[self.gif_index])
            if len(self.gif_photos) > 1 and (not self.audio.is_playing or not self.audio.is_paused):
                self.gif_index = (self.gif_index + 1) % len(self.gif_photos)
                self.gif_job = self.after(self.gif_delay, self.animate_gif)

    def load_track(self):
        path = self._run_safe_dialog(lambda: filedialog.askopenfilename(filetypes=[("Audio", "*.mp3 *.wav *.ogg *.m4a *.flac *.opus")]))
        if path:
            self.start_playback(path, os.path.splitext(os.path.basename(path))[0])

    # ================= УПРАВЛЕНИЕ ВОСПРОИЗВЕДЕНИЕМ =================

    def _on_meta_wave_ready(self, dur, tag_title, tag_artist, extracted_cover, env, raw_title, token):
        if token != self.audio.track_started_at:
            return
        if dur > 0:
            self.audio.track_duration = dur
            self.progress_slider.set_range(0.0, max(1.0, dur))
            self.stage.itemconfig(self.time_tot_item, text=fmt_time(dur))
        if tag_title or tag_artist:
            meta = self.track_meta.get(raw_title, {})
            song = meta.get("title") or tag_title or split_artist_title(raw_title)[0]
            artist = meta.get("artist") or tag_artist or split_artist_title(raw_title)[1]
            self.current_song_display, self.current_artist_display = song, artist
            self.stage.itemconfig(self.title_item, text=song[:24])
            self.stage.itemconfig(self.artist_item, text=artist[:28])
        if env:
            self.audio_env = env
            self.wake_animation()
        if extracted_cover:
            self.try_load_track_cover(raw_title)
        self.sync_mini_player()
        self.update_discord_rpc()

    def start_playback(self, path, title):
        try:
            token = self.audio.load_and_play(path)
        except Exception:
            self.show_toast("❌ Формат файла не поддерживается")
            return

        self.is_seeking = False
        self._marquee_offset = 0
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
        self.stage.itemconfig(self.title_item, text=song[:24])
        self.stage.itemconfig(self.artist_item, text=artist[:28])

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
        self.audio.fetch_meta_and_wave_async(path, title, token, self.track_meta, self._on_meta_wave_ready)
        self.lrc_engine.fetch_async(f"{artist} {song}" if meta else title, title, on_result=self._on_lyrics_ready)

    def _on_lyrics_ready(self, parsed, synced, plain_lines):
        if synced and parsed:
            self.lyrics, self.lyrics_synced = parsed, True
            self.draw_canvas_lyrics([t for _, t in parsed])
        else:
            self.lyrics, self.lyrics_synced = [], False
            self.draw_canvas_lyrics(plain_lines or ["Текст не найден"])
        self.update_status_label()

    def seek_relative(self, delta):
        if self.audio.is_playing:
            self.seek_to(self.audio.get_pos() + delta)

    def on_seek_start(self, _val):
        if self.audio.is_playing and self.audio.track_duration > 0:
            self.is_seeking = True

    def on_seek_preview(self, val):
        if self.is_seeking:
            t_str = fmt_time(val)
            if t_str != self._last_time_str:
                self._last_time_str = t_str
                self.stage.itemconfig(self.time_cur_item, text=t_str)

    def on_seek_end(self, val):
        if self.audio.is_playing and self.audio.track_duration > 0:
            self.is_seeking = False
            self.seek_to(val)
        else:
            self.is_seeking = False

    def seek_to(self, sec):
        if not self.audio.seek(sec):
            return
        self.current_line, self.manual_scroll_until = -1, 0.0
        self._last_time_str = fmt_time(sec)
        self.stage.itemconfig(self.time_cur_item, text=self._last_time_str)
        if self.audio.track_duration > 0:
            self.progress_slider.set(sec)
        self.sync_mini_player()
        self.update_discord_rpc()
        self.wake_animation()

    def toggle_play(self):
        if not self.audio.is_playing:
            if self.playlist:
                self.play_from_playlist(0)
            return
        self.audio.toggle_pause(use_fade=bool(self.settings.get("fade_audio", True)), after_fn=self.after)
        self.btn_play.set_text("▶" if self.audio.is_paused else "⏸")
        if not self.audio.is_paused:
            self.wake_animation()
        self.sync_mini_player()
        self.update_discord_rpc()

    # ================= СУБТИТРЫ И АНИМАЦИЯ =================

    def prompt_lyrics_search(self):
        def _ask():
            return ctk.CTkInputDialog(text="Введи «Исполнитель - Название» для поиска текста:", title="Поиск текста песни").get_input()

        query = self._run_safe_dialog(_ask)
        if query and query.strip():
            self.draw_canvas_lyrics(["Ищу текст..."])
            self.lrc_engine.fetch_async(query.strip(), self.current_title or query.strip(), force_refresh=True, on_result=self._on_lyrics_ready)

    def wake_animation(self):
        if self._anim_idle and self._anim_job:
            self.after_cancel(self._anim_job)
            self._anim_idle = False
            self._anim_job = self.after(15, self.smooth_animation_loop)

    def on_mouse_wheel(self, event, delta=None):
        if not self.canvas_items:
            return
        _, H, _, _, rx, bar_h = self.get_layout_metrics()
        if event.x < rx - 40:
            return
        d = delta if delta is not None else event.delta
        step = (d / 120.0) * 70.0
        usable_h = H - bar_h
        min_cam = self.line_y[0] - max(180, usable_h // 2 - 40)
        max_cam = self.line_y[-1] - max(180, usable_h // 2 - 40)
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
            self.store.save(OFFSETS_FILE, self.track_offsets)
        self.update_status_label()

    def get_base_font_size(self):
        return {"Мелкий": 18, "Средний": 22, "Крупный": 26}.get(self.settings.get("font_scale", "Средний"), 22)

    def draw_canvas_lyrics(self, lines_list):
        W, H, _, _, rx, bar_h = self.get_layout_metrics()
        wrap_w = max(220, W - rx - 60)
        base_fs = self.get_base_font_size()

        for item_id in self.canvas_items:
            self.stage.delete(item_id)
        self.canvas_items, self.line_y, self.line_h, self.line_w, self.line_fs, self.line_col = [], [], [], [], [], []

        y = int((H - bar_h) * 0.40)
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
        if self.lyrics and self.audio.is_playing and 0 <= idx < len(self.lyrics):
            self.manual_scroll_until = 0.0
            self.seek_to(max(0.0, self.lyrics[idx][0] - self.lyric_offset + 0.05))

    def relayout_lyrics(self):
        if not self.canvas_items:
            return
        W, H, _, _, rx, bar_h = self.get_layout_metrics()
        usable_h = H - bar_h
        y = int(usable_h * 0.40)
        for i, item_id in enumerate(self.canvas_items):
            self.line_y[i] = y
            self.stage.coords(item_id, rx, y - self.cam_y)
            y += self.line_h[i] + 26
        if time.time() >= self.manual_scroll_until and 0 <= self.current_line < len(self.line_y):
            self.target_cam_y = self.line_y[self.current_line] - max(180, usable_h // 2 - 40)

    def update_lyrics_loop(self):
        if self._is_quitting:
            return
        if self.sleep_deadline > 0:
            rem = self.sleep_deadline - time.time()
            if rem <= 0:
                self.sleep_deadline = 0.0
                self.seg_sleep.set("Выкл")
                self.lbl_sleep.configure(text="Таймер сна: Выкл")
                if self.audio.is_playing and not self.audio.is_paused:
                    self.toggle_play()
            else:
                m, s = divmod(int(rem), 60)
                self.lbl_sleep.configure(text=f"Таймер сна: {m:02d}:{s:02d}")

        if self.audio.is_playing and not self.audio.is_paused:
            self._stat_accum += 0.095
            if self._stat_accum >= 5.0:
                add_s = int(self._stat_accum)
                self._stat_accum -= add_s
                self.stats["total_seconds"] = int(self.stats.get("total_seconds", 0)) + add_s
                if self.current_title:
                    tmap = self.stats.setdefault("tracks", {})
                    tmap[self.current_title] = int(tmap.get(self.current_title, 0)) + add_s
                if self.stats["total_seconds"] % 30 < 5:
                    self.store.save(STATS_FILE, self.stats)

            if (time.time() - self.audio.track_started_at) > 0.6 and not self.audio.is_busy():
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

            cur_pos = self.audio.get_pos()
            if self.state() not in ("iconic", "withdrawn") and not self.is_seeking:
                t_str = fmt_time(cur_pos)
                if t_str != self._last_time_str:
                    self._last_time_str = t_str
                    self.stage.itemconfig(self.time_cur_item, text=t_str)
                if self.audio.track_duration > 0:
                    self.progress_slider.set(min(cur_pos, self.audio.track_duration))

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
                    _, H, _, _, _, bar_h = self.get_layout_metrics()
                    usable_h = H - bar_h
                    target = self.line_y[idx] - max(180, usable_h // 2 - 40)
                    if time.time() >= self.manual_scroll_until and (changed or abs(self.target_cam_y - target) > 8):
                        self.target_cam_y = target
                        self.wake_animation()
        self.after(95, self.update_lyrics_loop)

    def _update_visualizer_bars(self):
        if not self.settings.get("show_visualizer", True):
            return False
        _, _, lx, lw, _, _ = self.get_layout_metrics()
        spec_y = 76 + lw + 26

        active = False
        if self.audio.is_playing and not self.audio.is_paused:
            active = True
            cur_pos = self.audio.get_pos()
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
            _, H, _, _, _, bar_h = self.get_layout_metrics()
            top_limit = 64
            bot_limit = H - bar_h - 14
            center_y = (top_limit + bot_limit) * 0.5
            half_span = max(120.0, (bot_limit - top_limit) * 0.48)
            for i, item_id in enumerate(self.canvas_items):
                sy = self.line_y[i] - self.cam_y
                dist = abs(sy - center_y)
                fade = max(0.0, 1.0 - max(0.0, dist - half_span * 0.52) / (half_span * 0.48))
                if sy < top_limit - 10 or sy > bot_limit or fade <= 0.02:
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