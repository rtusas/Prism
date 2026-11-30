import os
import sys
import json
import time
import ctypes
import threading
import urllib.request
from ctypes import wintypes
from core.config import APP_VERSION, DISCORD_CLIENT_ID, GITHUB_REPO, GITHUB_URL, log_error

try:
    import winreg
except ImportError:
    winreg = None

try:
    from pypresence import Presence
except ImportError:
    Presence = None


def set_windows_autostart(enabled, entry_script):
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
                    cmd = f'"{exe}" "{os.path.abspath(entry_script)}" --minimized'
                winreg.SetValueEx(key, "PrismPlayer", 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, "PrismPlayer")
                except FileNotFoundError:
                    pass
    except Exception:
        pass


def check_github_updates(on_update_found):
    if not GITHUB_REPO:
        return

    def worker():
        try:
            url = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
            req = urllib.request.Request(url, headers={"User-Agent": "PrismPlayer"})
            with urllib.request.urlopen(req, timeout=6) as r:
                data = json.loads(r.read().decode("utf-8"))
            tag = (data.get("tag_name") or "").strip()
            html_url = data.get("html_url") or GITHUB_URL
            if tag and tag.lstrip("v") != APP_VERSION.lstrip("v"):
                on_update_found(tag, html_url)
        except Exception:
            pass

    threading.Thread(target=worker, daemon=True).start()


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


class DiscordRPC:
    def __init__(self):
        self._lock = threading.Lock()
        self._client = None
        self._last_try = 0.0
        self.enabled = True
        self.incognito = False

    def connect_async(self, on_connected=None):
        if Presence is None or not self.enabled:
            return
        cid = DISCORD_CLIENT_ID.strip()
        if not cid.isdigit():
            return
        now = time.time()
        if now - self._last_try < 8.0:
            return
        self._last_try = now

        def worker():
            ok = False
            with self._lock:
                if self._client is not None:
                    return
                try:
                    rpc = Presence(cid)
                    rpc.connect()
                    self._client = rpc
                    ok = True
                except Exception:
                    self._client = None
            if ok and on_connected:
                on_connected()

        threading.Thread(target=worker, daemon=True).start()

    def clear_async(self):
        def worker():
            with self._lock:
                if self._client is not None:
                    try:
                        self._client.clear()
                    except Exception:
                        pass
        threading.Thread(target=worker, daemon=True).start()

    def close(self):
        with self._lock:
            if self._client is not None:
                try:
                    self._client.close()
                except Exception:
                    pass
                self._client = None

    def update(self, *, is_playing, is_paused, song, artist, duration, pos, large_text, thumb_url="", source_url="", lyric_line=None):
        if not self.enabled or self.incognito:
            return
        if self._client is None:
            self.connect_async()
            return

        def worker():
            with self._lock:
                if self._client is None:
                    return
                try:
                    kw = {"large_text": large_text}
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
                        kw["state"] = artist
                    elif is_paused:
                        kw["details"] = song[:120]
                        kw["state"] = f"⏸ На паузе • {artist[:90]}"
                    else:
                        kw["state"] = f"🎤 {lyric_line[:115]}" if lyric_line else artist[:120]
                        kw["details"] = song[:120]
                        if duration > 0:
                            now_t = int(time.time())
                            kw["start"] = now_t - int(pos)
                            kw["end"] = now_t + max(1, int(duration - pos))

                    try:
                        self._client.update(**kw)
                    except Exception:
                        kw.pop("buttons", None)
                        kw.pop("large_image", None)
                        self._client.update(**kw)
                except Exception:
                    self._client = None

        threading.Thread(target=worker, daemon=True).start()