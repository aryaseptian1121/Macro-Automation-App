"""Fase 7 (UI): kotak pesan dari thread playback dan menu laporan."""
import time

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from app.core.player import RunOptions  # noqa: E402
from app.core.schema import Macro  # noqa: E402
from app.ui.run_controller import RunController  # noqa: E402
from tests.test_phase4 import step  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    yield QApplication.instance() or QApplication([])


def wait_for(qapp, cond, timeout=15.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        qapp.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


@pytest.mark.parametrize("button,expect_ok", [(QMessageBox.StandardButton.Yes, False),
                                              (QMessageBox.StandardButton.No, True)])
def test_message_box_from_playback_thread(qapp, tmp_path, monkeypatch, button, expect_ok):
    shown = []

    def fake_exec(self):
        shown.append((self.windowTitle(), self.text()))
        return button
    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    c = RunController(tmp_path / "logs")
    results = []
    c.runFinished.connect(results.append)
    steps = [step("message_box", title="Konfirmasi", message="Lanjut?", kind="tanya",
                  variable="jawab"),
             step("if_else", left="{{jawab}}", operator="==", right="ya"),
             step("set_variable", name="", value=""),     # gagal jika dijawab Ya
             step("end")]
    assert c.start_playback(Macro(name="Tanya", steps=steps), tmp_path,
                            RunOptions(countdown_s=0))
    assert wait_for(qapp, lambda: results)
    assert shown == [("Konfirmasi", "Lanjut?")]
    assert results[0].ok is expect_ok


def test_stop_while_message_box_waits(qapp, tmp_path, monkeypatch):
    c = RunController(tmp_path / "logs")
    holders = []
    # Jangan tampilkan dialog: simpan permintaan saja, lalu tekan Stop.
    monkeypatch.setattr(RunController, "_on_ask",
                        lambda self, t, m, k, h: holders.append(h))
    results = []
    c.runFinished.connect(results.append)
    c.start_playback(Macro(name="Stop", steps=[step("message_box", message="x")]), tmp_path,
                     RunOptions(countdown_s=0))
    assert wait_for(qapp, lambda: holders)
    c.stop()
    assert wait_for(qapp, lambda: results)
    assert results[0].status == "dihentikan" and holders[0].get("cancelled")


def test_open_latest_report_menu(qapp, tmp_path, monkeypatch):
    from app.storage.settings import AppPaths, AppSettings
    from app.ui import main_window as mw
    opened = []
    monkeypatch.setattr(mw.os, "startfile", lambda p: opened.append(p), raising=False)
    monkeypatch.setattr(mw.QMessageBox, "information", lambda *a, **k: opened.append("info"))
    paths = AppPaths.for_base(tmp_path)
    w = mw.MainWindow(paths, AppSettings(paths.settings_file))
    w.open_latest_report()
    assert opened == ["info"]
    rep = paths.logs / "laporan"
    rep.mkdir(parents=True)
    (rep / "20260101_000000_A.html").write_text("x", encoding="utf-8")
    w.open_latest_report()
    assert opened[-1].endswith("20260101_000000_A.html")
    w._mark_clean()
    w.close()
