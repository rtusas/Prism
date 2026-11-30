import os
import subprocess
import threading
import urllib.request
import yt_dlp
import imageio_ffmpeg
from PIL import Image
from core.config import (
    TRACKS_DIR, COVERS_DIR, META_FILE, NO_WIN,
    safe_name, split_artist_title, build_js_runtimes
)


class YouTubeDownloader:
    def __init__(self, store, ui_queue):
        self.store = store
        self.ui_queue = ui_queue

    def search_async(self, query, on_results):
        def worker():
            results = []
            try:
                opts = {
                    "quiet": True, "no_warnings": True,
                    "extract_flat": True, "skip_download": True,
                    "js_runtimes": build_js_runtimes(),
                }
                with yt_dlp.YoutubeDL(opts) as ydl:
                    info = ydl.extract_info(f"ytsearch6:{query}", download=False)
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
            self.ui_queue.put(lambda: on_results(results))

        threading.Thread(target=worker, daemon=True).start()

    def download_async(self, url, track_meta, normalize=True, on_progress=None, on_done=None):
        def _hook(d):
            if not on_progress:
                return
            status = d.get("status")
            txt = ""
            if status == "downloading":
                tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                dl = d.get("downloaded_bytes") or 0
                if tot > 0:
                    txt = f"⏳ {int(dl * 100 / tot)}%"
            elif status == "finished":
                txt = "⏳ Конверт..."
            if txt:
                self.ui_queue.put(lambda t=txt: on_progress(t))

        def _ydl_run(extra_opts=None):
            ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
            is_playlist = "list=" in url.lower() or "/playlist" in url.lower()
            opts = {
                "format": "bestaudio/best",
                "outtmpl": os.path.join(TRACKS_DIR, "%(title)s.%(ext)s"),
                "noplaylist": not is_playlist,
                "quiet": True, "no_warnings": True,
                "ignoreerrors": "only_download" if is_playlist else False,
                "socket_timeout": 15, "retries": 3, "fragment_retries": 3,
                "source_address": "0.0.0.0",
                "ffmpeg_location": ffmpeg_exe,
                "js_runtimes": build_js_runtimes(),
                "remote_components": ["ejs:github"],
                "progress_hooks": [_hook],
            }
            if extra_opts:
                opts.update(extra_opts)

            last_mp3, last_title = None, None
            count = 0
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
                if not info:
                    return None, None, 0
                entries = info.get("entries") if "entries" in info else [info]
                for item in entries:
                    if not item:
                        continue
                    raw_file = ydl.prepare_filename(item)
                    title = item.get("title", "Track")
                    mp3_file = os.path.splitext(raw_file)[0] + ".mp3"
                    if not raw_file.endswith(".mp3") and os.path.exists(raw_file):
                        cmd = [ffmpeg_exe, "-y", "-i", raw_file, "-vn"]
                        if normalize:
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

                    entry = dict(track_meta.get(file_stem, {}))
                    entry["title"] = song_name
                    if artist_name:
                        entry["artist"] = artist_name
                    if thumb_url:
                        entry["thumb_url"] = thumb_url
                    if source_url:
                        entry["source_url"] = source_url
                    track_meta[file_stem] = entry
                    self.store.save(META_FILE, track_meta)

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
                    count += 1
            return last_mp3, last_title, count

        def worker():
            err_msg = ""
            last_mp3, last_title, count = None, None, 0
            for extra in (None, {"extractor_args": {"youtube": {"player_client": ["android_vr", "ios"]}}, "format": "bestaudio/best/b"}):
                try:
                    last_mp3, last_title, count = _ydl_run(extra)
                    if last_mp3 and os.path.exists(last_mp3):
                        break
                except Exception as e:
                    err_msg = str(e)

            if on_done:
                self.ui_queue.put(lambda: on_done(last_mp3, last_title, count, err_msg))

        threading.Thread(target=worker, daemon=True).start()