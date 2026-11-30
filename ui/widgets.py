import sys
import colorsys
import tkinter as tk
import customtkinter as ctk
from PIL import Image, ImageDraw, ImageTk, ImageFilter, ImageChops
from core.config import ACCENT_PRESETS, fmt_time

BILINEAR = getattr(Image, "Resampling", Image).BILINEAR
LANCZOS = getattr(Image, "Resampling", Image).LANCZOS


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


class GlassButton:
    """Стеклянная кнопка с пружинящей тактильной анимацией нажатия."""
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
            canvas.tag_bind(item, "<ButtonPress-1>", self._on_press)
            canvas.tag_bind(item, "<ButtonRelease-1>", self._on_release)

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
        self._apply_offset(0)
        self._refresh_img()

    def _apply_offset(self, dy):
        self.canvas.coords(self.bg_id, self.x, self.y + dy)
        self.canvas.coords(self.txt_id, self.x + self.w // 2, self.y + self.h // 2 + dy)

    def _on_press(self, _e):
        if not self.is_disabled:
            self._apply_offset(2)

    def _on_release(self, _e):
        if not self.is_disabled:
            self._apply_offset(0)
            if self.command:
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
        self._apply_offset(0)


class GlassSlider:
    """Слайдер с умным скраббингом (всплывающая подсказка времени при перетаскивании)."""
    def __init__(self, canvas, from_=0.0, to=1.0, on_start=None, on_change=None, on_end=None, show_tooltip=False):
        self.canvas, self.from_, self.to, self.val = canvas, float(from_), float(to), float(from_)
        self.on_start, self.on_change, self.on_end = on_start, on_change, on_end
        self.show_tooltip = show_tooltip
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

        self.tip_bg = canvas.create_rectangle(0, 0, 0, 0, fill="#1a1a28", outline="#5a5a7a", state="hidden", tags=("toast",))
        self.tip_txt = canvas.create_text(0, 0, text="", fill="#ffffff", font=("Segoe UI", 9, "bold"), state="hidden", tags=("toast",))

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
        if self._dragging and self.show_tooltip:
            self.canvas.coords(self.tip_bg, cx - 22, cy - 30, cx + 22, cy - 11)
            self.canvas.coords(self.tip_txt, cx, cy - 20)
            self.canvas.itemconfig(self.tip_txt, text=fmt_time(self.val))
            self.canvas.itemconfig(self.tip_bg, state="normal")
            self.canvas.itemconfig(self.tip_txt, state="normal")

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
            self.canvas.itemconfig(self.tip_bg, state="hidden")
            self.canvas.itemconfig(self.tip_txt, state="hidden")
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