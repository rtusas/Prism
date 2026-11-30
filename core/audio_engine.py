import os
import re
import time
import array
import shutil
import subprocess
import threading
import pygame
import imageio_ffmpeg
from core.config import (
    TRACKS_DIR, COVERS_DIR, WAVES_DIR, META_FILE, NO_WIN,
    safe_name, split_artist_title
)


class AudioEngine:
    def __init__(self, store, ui_queue):
        self.store = store
        self.ui_queue = ui_queue
        try:
            pygame.mixer.init()
        except Exception:
            pass

        self.is_playing = False
        self.is_paused = False
        self.seek_offset = 0.0
        self.track_duration = 0.0
        self.track_started_at = 0.0
        self.volume = 0.8
        self._fade_cancel = False

    def set_volume(self, val):
        self.volume = max(0.0, min(1.0, float(val)))
        if not self.is_paused:
            try:
                pygame.mixer.music.set_volume(self.volume)
            except Exception:
                pass

    def load_and_play(self, path):
        self._fade_cancel = True
        pygame.mixer.music.load(path)
        pygame.mixer.music.set_volume(self.volume)
        pygame.mixer.music.play()
        self.is_playing = True
        self.is_paused = False
        self.seek_offset = 0.0
        self.track_duration = 0.0
        self.track_started_at = time.time()
        return self.track_started_at

    def get_pos(self):
        if not self.is_playing:
            return 0.0
        try:
            ms = pygame.mixer.music.get_pos()
        except Exception:
            return self.seek_offset
        return self.seek_offset if ms < 0 else self.seek_offset + (ms / 1000.0)

    def is_busy(self):
        try:
            return pygame.mixer.music.get_busy()
        except Exception:
            return False

    def seek(self, sec):
        if not self.is_playing:
            return False
        sec = max(0.0, min(sec, self.track_duration - 0.4)) if self.track_duration > 1.0 else max(0.0, sec)
        was_paused = self.is_paused
        try:
            pygame.mixer.music.play(start=sec)
        except pygame.error:
            try:
                pygame.mixer.music.play()
                pygame.mixer.music.set_pos(sec)
            except Exception:
                return False
        self.seek_offset = sec
        self.track_started_at = time.time()
        if was_paused:
            pygame.mixer.music.pause()
            self.is_paused = True
        else:
            pygame.mixer.music.set_volume(self.volume)
        return True

    def stop(self):
        self._fade_cancel = True
        try:
            pygame.mixer.music.stop()
        except Exception:
            pass
        self.is_playing = False
        self.is_paused = False

    def toggle_pause(self, use_fade=True, after_fn=None):
        if not self.is_playing:
            return
        self._fade_cancel = False
        if self.is_paused:
            self.is_paused = False
            if use_fade:
                pygame.mixer.music.set_volume(0.0)
                pygame.mixer.music.unpause()
                self._fade_step(self.volume, max(0.04, self.volume / 8), after_fn)
            else:
                pygame.mixer.music.set_volume(self.volume)
                pygame.mixer.music.unpause()
        else:
            self.is_paused = True
            if use_fade and self.volume > 0.05 and after_fn:
                def _done():
                    if self.is_paused:
                        pygame.mixer.music.pause()
                        pygame.mixer.music.set_volume(self.volume)
                self._fade_step(0.0, -max(0.04, self.volume / 8), after_fn, on_done=_done)
            else:
                pygame.mixer.music.pause()

    def _fade_step(self, target, step, after_fn, on_done=None):
        if self._fade_cancel or not after_fn:
            return
        cur = pygame.mixer.music.get_volume()
        nxt = cur + step
        done = (step > 0 and nxt >= target) or (step < 0 and nxt <= target)
        if done:
            pygame.mixer.music.set_volume(target)
            if on_done:
                on_done()
        else:
            pygame.mixer.music.set_volume(max(0.0, min(1.0, nxt)))
            after_fn(18, lambda: self._fade_step(target, step, after_fn, on_done))

    def fetch_meta_and_wave_async(self, path, title, token, track_meta, on_ready):
        def worker():
            ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
            cached = track_meta.get(title, {})
            dur = float(cached.get("duration", 0.0))
            tag_title, tag_artist = "", ""

            if dur <= 0:
                try:
                    res = subprocess.run(
                        [ffmpeg_exe, "-i", path],
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                        text=True, encoding="utf-8", errors="ignore",
                        creationflags=NO_WIN, timeout=15,
                    )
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
                        track_meta[title] = entry
                        self.store.save(META_FILE, track_meta)
                except Exception:
                    pass

            cover_path = os.path.join(COVERS_DIR, f"{safe_name(title)}.jpg")
            extracted_cover = False
            if not os.path.exists(cover_path):
                try:
                    subprocess.run(
                        [ffmpeg_exe, "-y", "-i", path, "-an", "-vcodec", "mjpeg", "-frames:v", "1", cover_path],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WIN, timeout=15,
                    )
                    if os.path.exists(cover_path) and os.path.getsize(cover_path) > 0:
                        extracted_cover = True
                    elif os.path.exists(cover_path):
                        os.remove(cover_path)
                except Exception:
                    pass

            wave_path = os.path.join(WAVES_DIR, f"{safe_name(title)}.json")
            env = []
            if os.path.exists(wave_path):
                env = self.store.load(wave_path, [])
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
                    self.store.save(wave_path, env)
                except Exception:
                    env = []

            self.ui_queue.put(lambda: on_ready(dur, tag_title, tag_artist, extracted_cover, env, title, token))

        threading.Thread(target=worker, daemon=True).start()

    def apply_fx_async(self, full_path, fx_type, eq_bands=None, on_done=None):
        """Создаёт версию трека с эффектом: slowed, nightcore, 8d, bass, eq."""
        stem = os.path.splitext(os.path.basename(full_path))[0]
        filters = {
            "slowed": (" (Slowed + Reverb)", "asetrate=44100*0.84,aresample=44100,aecho=0.8:0.88:60:0.4"),
            "nightcore": (" (Nightcore)", "asetrate=44100*1.22,aresample=44100"),
            "8d": (" (8D Audio)", "apulsator=hz=0.125"),
            "bass": (" (Bass Boost)", "bass=g=8:f=110:w=0.6"),
        }
        if fx_type == "eq" and eq_bands:
            freqs = [60, 230, 910, 3600, 14000]
            eq_str = ",".join(f"equalizer=f={f}:width_type=o:width=2:g={g}" for f, g in zip(freqs, eq_bands))
            suffix, af_filter = " (EQ)", eq_str
        else:
            suffix, af_filter = filters.get(fx_type, filters["slowed"])

        out_path = os.path.join(TRACKS_DIR, f"{stem}{suffix}.mp3")
        if os.path.exists(out_path) and fx_type != "eq":
            if on_done:
                on_done(True, f"Версия {suffix.strip()} уже есть!", out_path)
            return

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
                if on_done:
                    self.ui_queue.put(lambda: on_done(True, f"✅ {suffix.strip()} готов!", out_path))
            except Exception:
                if on_done:
                    self.ui_queue.put(lambda: on_done(False, "❌ Ошибка обработки аудио", ""))

        threading.Thread(target=worker, daemon=True).start()