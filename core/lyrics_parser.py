import os
import re
import threading
import syncedlyrics
from core.config import LYRICS_DIR, safe_name


def parse_lrc(lrc_text):
    parsed = []
    for line in lrc_text.splitlines():
        m = re.match(r"\[(\d+):(\d+\.\d+)\](.*)", line)
        if m and m.group(3).strip():
            parsed.append((int(m.group(1)) * 60 + float(m.group(2)), m.group(3).strip()))
    return parsed


class LyricsEngine:
    def __init__(self, ui_queue):
        self.ui_queue = ui_queue

    def fetch_async(self, query_name, cache_key, force_refresh=False, on_result=None):
        def worker():
            lrc_path = os.path.join(LYRICS_DIR, f"{safe_name(cache_key)}.lrc")
            if not force_refresh and os.path.exists(lrc_path):
                try:
                    with open(lrc_path, "r", encoding="utf-8") as f:
                        parsed = parse_lrc(f.read())
                    if parsed and on_result:
                        self.ui_queue.put(lambda: on_result(parsed, True, None))
                        return
                except Exception:
                    pass

            clean = re.sub(r"\(.*?\)|\[.*?\]|Неизвестный исполнитель", "", query_name).strip()
            try:
                lrc = syncedlyrics.search(clean)
                if lrc:
                    parsed = parse_lrc(lrc)
                    if parsed:
                        try:
                            with open(lrc_path, "w", encoding="utf-8") as f:
                                f.write(lrc)
                        except Exception:
                            pass
                        if on_result:
                            self.ui_queue.put(lambda: on_result(parsed, True, None))
                        return
                    plain = [ln.strip() for ln in lrc.splitlines() if ln.strip()]
                    if plain and on_result:
                        self.ui_queue.put(lambda: on_result([], False, plain))
                        return
                if on_result:
                    self.ui_queue.put(lambda: on_result([], False, ["Текст с таймингами не найден :(", "Нажми 🔍 вверху справа, чтобы найти вручную"]))
            except Exception:
                if on_result:
                    self.ui_queue.put(lambda: on_result([], False, ["Ошибка сети при поиске текста"]))

        threading.Thread(target=worker, daemon=True).start()