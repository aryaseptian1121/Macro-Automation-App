"""Titik masuk aplikasi MacroFlow."""
from __future__ import annotations

import sys
import traceback

# DPI awareness harus diatur paling awal: sebelum QApplication dibuat dan
# sebelum library lain (misalnya pywinauto) sempat mengaturnya.
from app.core import dpi

_DPI_RESULT = dpi.enable_per_monitor_v2()

if sys.platform == "win32":
    # Inisialisasi COM thread utama sebagai STA (cocok dengan Qt). Thread lain
    # (pembaca UIA) lalu bebas memakai mode multithreaded.
    import comtypes  # noqa: F401
    import ctypes

    # ID aplikasi sendiri, supaya Windows menampilkan ikon MacroFlow di taskbar
    # (bukan ikon pythonw.exe) dan tidak menggabungkannya dengan program Python lain.
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MacroFlow.App")
    except (AttributeError, OSError):
        pass

# numpy dan OpenCV WAJIB dimuat sebelum QApplication dibuat. Jika dimuat
# pertama kali saat event loop Qt sudah jalan (juga dari thread lain), semua
# timer Qt yang dibuat sesudahnya tidak pernah jalan di Windows, sehingga
# tampilan berhenti diperbarui. Library berat lain (OCR di Fase 4) juga
# harus dimuat di sini.
import cv2  # noqa: E402, F401
import numpy  # noqa: E402, F401

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QIcon  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from app import __version__  # noqa: E402
from app.storage.logger import get_logger, setup_logging  # noqa: E402
from app.storage.settings import APP_NAME, AppPaths, AppSettings, app_base_dir  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402
from app.ui.theme import app_icon_path, apply_dark_theme  # noqa: E402


def _install_excepthook() -> None:
    log = get_logger("app")

    def hook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        details = "".join(traceback.format_exception(exc_type, exc, tb))
        log.critical("Kesalahan tak terduga:\n%s", details)
        if QApplication.instance() is not None:
            QMessageBox.critical(
                None, "Terjadi kesalahan",
                f"Terjadi kesalahan tak terduga:\n\n{exc}\n\n"
                "Detail lengkap ada di file log (folder logs).")

    sys.excepthook = hook


def main() -> int:
    paths = AppPaths.for_base(app_base_dir())
    settings = AppSettings(paths.settings_file)
    settings.load()
    setup_logging(paths.logs, settings.get("log_level"))
    log = get_logger("app")
    log.info("Memulai %s %s (Python %s)", APP_NAME, __version__, sys.version.split()[0])
    log.info("DPI awareness: %s", _DPI_RESULT)
    if settings.load_error:
        log.warning(settings.load_error)
    _install_excepthook()
    if "--self-test" in sys.argv:
        # Tes mandiri tanpa jendela (dipakai untuk memeriksa hasil build .exe).
        from app.selftest import run_cli
        return run_cli(paths.logs)

    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    apply_dark_theme(app)
    icon_path = app_icon_path()
    if icon_path is not None:
        app.setWindowIcon(QIcon(str(icon_path)))
    else:
        log.warning("Logo aplikasi (assets/app_icon.png) tidak ditemukan.")

    window = MainWindow(paths, settings)
    if window.controller.start_hotkeys():
        window.dashboard.set_hotkey_status(True, "Hotkey global aktif.")
    else:
        window.dashboard.set_hotkey_status(False, window.controller.hotkeys.error
                                           or "Hotkey global tidak aktif.")
    window.dashboard.refresh_screen_info()
    window.show()
    # Model OCR butuh ±5 detik untuk dimuat: siapkan di latar supaya step OCR
    # pertama tidak tertahan. Aman karena numpy/OpenCV sudah dimuat di atas.
    from PySide6.QtCore import QTimer
    from app.core.ocr import warm_up_in_background
    QTimer.singleShot(1500, warm_up_in_background)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
