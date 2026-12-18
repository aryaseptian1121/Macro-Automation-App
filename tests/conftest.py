import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Tes UI berjalan tanpa menampilkan jendela.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _one_qapplication():
    """Satu QApplication untuk seluruh sesi tes.

    Tiap modul tes UI memakai ``QApplication.instance()``; tanpa pegangan ini,
    QApplication bisa terhapus di akhir satu modul lalu dibuat ulang di modul
    berikutnya, yang kadang membuat Qt crash (abort) secara acak.
    """
    try:
        import cv2  # noqa: F401  (numpy/cv2 harus dimuat sebelum QApplication)
        import numpy  # noqa: F401
        from PySide6.QtWidgets import QApplication
    except ImportError:
        yield None
        return
    app = QApplication.instance() or QApplication([])
    yield app
