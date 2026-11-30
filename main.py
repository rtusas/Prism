from core.config import log_error
from ui.main_window import PlayerApp

if __name__ == "__main__":
    try:
        app = PlayerApp(__file__)
        app.mainloop()
    except Exception as e:
        log_error("Fatal mainloop error", e)
        raise