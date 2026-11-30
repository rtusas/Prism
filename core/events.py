import queue
import threading
from core.config import log_error


class EventBus:
    """Шина событий для связи модулей без жёсткой привязки к UI."""
    def __init__(self, ui_queue=None):
        self._subs = {}
        self._lock = threading.Lock()
        self._ui_queue = ui_queue

    def subscribe(self, event_name, callback):
        with self._lock:
            self._subs.setdefault(event_name, []).append(callback)

    def emit(self, event_name, *args, **kwargs):
        with self._lock:
            callbacks = list(self._subs.get(event_name, ()))
        for cb in callbacks:
            try:
                cb(*args, **kwargs)
            except Exception as e:
                log_error(f"EventBus '{event_name}'", e)

    def emit_ui(self, event_name, *args, **kwargs):
        if self._ui_queue is not None:
            self._ui_queue.put(lambda: self.emit(event_name, *args, **kwargs))
        else:
            self.emit(event_name, *args, **kwargs)


class UIQueue:
    """Потокобезопасная очередь вызовов в главный поток Tkinter."""
    def __init__(self):
        self._q = queue.SimpleQueue()

    def put(self, fn):
        self._q.put(fn)

    def drain(self, max_items=20):
        for _ in range(max_items):
            try:
                fn = self._q.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception as e:
                log_error("UIQueue task", e)