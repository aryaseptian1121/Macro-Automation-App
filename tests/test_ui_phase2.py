"""Tes UI Fase 2: Beranda, macro demo, hasil rekaman, dan playback dry run."""
import time

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from app.core.schema import new_step  # noqa: E402
from app.storage.settings import AppPaths, AppSettings  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def window(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: None))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: None))
    paths = AppPaths.for_base(tmp_path)
    w = MainWindow(paths, AppSettings(paths.settings_file))
    yield w
    w.controller.stop()
    w.step_list.undo_stack.setClean()
    w._props_dirty = False
    w.close()
    w.deleteLater()
    qapp.processEvents()


def wait_until(qapp, cond, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        qapp.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_dashboard_is_first_tab(window):
    assert window.tabs.widget(0) is window.dashboard
    assert window.tabs.tabText(0) == "Beranda"
    assert window.tabs.tabText(1) == "Editor"
    assert window.dashboard.state_label.text() == "Siap"
    assert "belum ada" in window.dashboard.macro_label.text()


def test_demo_macro_created_and_dry_run_plays(window, qapp):
    window.create_demo_macro()
    assert window.macro is not None and window.macro.name == "Demo Notepad"
    assert [s.type for s in window.step_list.model.steps][:4] == \
        ["hotkey", "wait_seconds", "type_text", "press_key"]
    assert "Demo Notepad" in window.dashboard.macro_label.text()

    window.macro.settings["countdown_s"] = 0
    window.dashboard.dry_run_check.setChecked(True)
    assert window.act_dry_run.isChecked()
    window.play()
    assert window.controller.busy
    assert window.step_list.locked and not window.macro_list.isEnabled()
    assert wait_until(qapp, lambda: not window.controller.busy)
    result = window.controller.last_result
    assert result.ok, result.message
    assert result.executed == len(window.step_list.model.steps)
    assert set(window.step_list.model.run_states.values()) == {"berhasil"}
    assert "Berhasil" in window.dashboard.result_label.text()
    assert not window.step_list.locked and window.macro_list.isEnabled()


def test_play_single_step_dry_run(window, qapp):
    window.create_demo_macro()
    window.macro.settings["countdown_s"] = 0
    window.act_dry_run.setChecked(True)
    window.step_list.select_row(2)
    window.play_selected_step()
    assert wait_until(qapp, lambda: not window.controller.busy)
    assert window.controller.last_result.executed == 1
    assert window.step_list.model.run_states == {2: "berhasil"}


def test_record_result_inserted_as_undoable(window):
    folder, _ = window.repo.create("Rekam")
    window.refresh_macro_list()
    window._select_folder_in_list(folder)
    window._run_folder = window.current_folder
    steps = [new_step("click"), new_step("type_text")]
    window._on_record_finished(steps)
    assert [s.type for s in window.step_list.model.steps] == ["click", "type_text"]
    assert window.tabs.currentWidget() is window.top_split
    window.step_list.undo_stack.undo()
    assert window.step_list.model.steps == []


def test_state_changes_lock_and_unlock_ui(window):
    window._on_state_changed("merekam")
    assert window.act_record.text() == "■ Stop rekam"
    assert not window.act_play.isEnabled() and window.act_stop.isEnabled()
    assert window.dashboard.btn_record.text().startswith("■")
    assert window.step_list.locked
    window._on_state_changed("siap")
    assert window.act_play.isEnabled() and not window.act_stop.isEnabled()
    assert not window.step_list.locked


def test_hotkey_flash_and_screen_info(window):
    window.dashboard.flash_hotkey("stop")
    assert "#2f5d2f" in window.dashboard.badges["stop"].styleSheet()
    window.dashboard.refresh_screen_info()
    assert "DPI awareness" in window.dashboard.dpi_label.text()
    assert "Monitor 1" in window.dashboard.monitor_label.text()
