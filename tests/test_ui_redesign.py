"""Tes tampilan baru: kategori & cari macro, statistik run, log & debugger, toolbar."""
import logging
import time
from datetime import datetime, timedelta

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from app.core.player import RunResult  # noqa: E402
from app.core.schema import Macro, new_step  # noqa: E402
from app.storage import run_history  # noqa: E402
from app.storage.logger import ROOT_LOGGER  # noqa: E402
from app.storage.settings import AppPaths, AppSettings  # noqa: E402
from app.ui.log_panel import (FILTER_ERROR, FILTER_INFO, FILTER_WARNING,  # noqa: E402
                              LogPanel)
from app.ui.macro_list_delegate import (ROLE_CATEGORY, ROLE_STATUS,  # noqa: E402
                                        format_when, macro_subtitle)
from app.ui.main_window import MainWindow, estimate_duration_s, format_seconds  # noqa: E402
from app.ui.step_list import ROLE_BADGES, step_badges  # noqa: E402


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


# --------------------------------------------------------------- kategori
def test_category_roundtrip_and_invalid_fallback():
    m = Macro(name="A", category="otomasi")
    assert Macro.from_dict(m.to_dict()).category == "otomasi"
    data = m.to_dict()
    data["category"] = "ngawur"
    assert Macro.from_dict(data).category == "draft"
    data.pop("category")
    assert Macro.from_dict(data).category == "draft"


def test_category_tabs_and_search_filter(window):
    f1, m1 = window.repo.create("Input Faktur")
    m1.category = "input_data"
    window.repo.save(m1, f1)
    f2, m2 = window.repo.create("Backup Harian")
    m2.category = "otomasi"
    window.repo.save(m2, f2)
    window.repo.create("Coba coba")          # default: draft
    window.refresh_macro_list()
    assert sorted(window.visible_macro_names()) == ["Backup Harian", "Coba coba", "Input Faktur"]

    tabs = [window.category_tabs.tabText(i) for i in range(window.category_tabs.count())]
    assert tabs == ["Semua", "Otomasi", "Input Data", "Draft"]
    window.category_tabs.setCurrentIndex(1)
    assert window.visible_macro_names() == ["Backup Harian"]
    window.category_tabs.setCurrentIndex(3)
    assert window.visible_macro_names() == ["Coba coba"]

    window.category_tabs.setCurrentIndex(0)
    window.macro_search.setText("faktur")
    assert window.visible_macro_names() == ["Input Faktur"]
    window.macro_search.setText("zzz")
    assert window.visible_macro_names() == [] and not window.macro_empty.isHidden()
    window.macro_search.clear()
    assert len(window.visible_macro_names()) == 3


def test_set_category_of_other_and_current_macro(window):
    f1, _ = window.repo.create("Satu")
    f2, _ = window.repo.create("Dua")
    window.refresh_macro_list()
    window._select_folder_in_list(f1)
    # Macro lain: langsung tersimpan ke file.
    assert window.set_macro_category(f2, "otomasi")
    assert window.repo.load(f2).category == "otomasi"
    # Macro yang terbuka: lewat panel properti, jadi perlu disimpan.
    assert window.set_macro_category(f1, "input_data")
    assert window.macro.category == "input_data" and window.is_dirty()
    assert window._item_for_folder(f1).data(ROLE_CATEGORY) == "input_data"
    assert window.save_current()
    assert window.repo.load(f1).category == "input_data"


# --------------------------------------------------------- riwayat run
def _result(status, duration=1.0, failed_index=-1, message=""):
    r = RunResult(status=status, message=message)
    r.duration_s = duration
    r.failed_index = failed_index
    return r


def test_run_history_stats(tmp_path):
    t0 = datetime(2026, 12, 1, 9, 0)
    recs = [
        run_history.make_record(_result("berhasil", 4.0), "", False, False, False, t0),
        run_history.make_record(_result("gagal", 2.0, 1, "Target tidak ketemu"), "s2",
                                False, False, False, t0 + timedelta(minutes=1)),
        # dry run, satu step, dan mulai dari tengah tidak dihitung di success rate
        run_history.make_record(_result("berhasil"), "", True, False, False),
        run_history.make_record(_result("berhasil"), "", False, True, False),
        run_history.make_record(_result("berhasil"), "", False, False, True),
        run_history.make_record(_result("berhasil", 6.0), "", False, False, False,
                                t0 + timedelta(minutes=5)),
    ]
    for r in recs:
        run_history.append(tmp_path, r)
    s = run_history.load_stats(tmp_path)
    assert (s.total, s.success) == (3, 2)
    assert s.success_rate == pytest.approx(2 / 3)
    assert s.avg_success_duration_s == pytest.approx(5.0)
    assert s.last_status == "berhasil" and s.last_failed_step_id == ""
    assert s.last_time == "2026-12-01T09:05:00"


def test_run_history_failed_last_and_limit(tmp_path):
    for i in range(run_history.MAX_RECORDS + 5):
        run_history.append(tmp_path, run_history.make_record(_result("berhasil"), "",
                                                             False, False, False))
    run_history.append(tmp_path, run_history.make_record(
        _result("gagal", 1.0, 0, "Jendela tidak ditemukan"), "abc", False, False, False))
    assert len(run_history.load(tmp_path)) == run_history.MAX_RECORDS
    s = run_history.load_stats(tmp_path)
    assert s.last_failed_step_id == "abc"
    assert s.last_failed_message == "Jendela tidak ditemukan"


def test_run_history_corrupt_file_is_ignored(tmp_path):
    (tmp_path / run_history.HISTORY_FILE).write_text("{rusak", encoding="utf-8")
    assert run_history.load(tmp_path) == []
    assert run_history.load_stats(tmp_path).success_rate is None


def test_runs_json_not_exported(window, tmp_path):
    import zipfile
    folder, _ = window.repo.create("Ekspor")
    run_history.append(window.repo.folder_path(folder), run_history.make_record(
        _result("berhasil"), "", False, False, False))
    out = tmp_path / "x.zip"
    window.repo.export_zip(folder, out)
    with zipfile.ZipFile(out) as z:
        assert not any(n.endswith(run_history.HISTORY_FILE) for n in z.namelist())


def test_dry_run_recorded_and_failed_step_badge(window, qapp):
    window.create_demo_macro()
    window.macro.settings["countdown_s"] = 0
    window.act_dry_run.setChecked(True)
    window.play()
    assert wait_until(qapp, lambda: not window.controller.busy)
    records = run_history.load(window.repo.folder_path(window.current_folder))
    assert len(records) == 1 and records[0]["dry_run"] and records[0]["status"] == "berhasil"
    item = window._item_for_folder(window.current_folder)
    assert item.data(ROLE_STATUS) == "berhasil"
    assert "Berhasil" in window.chip_last.text()
    # Dry run tidak dihitung di success rate.
    assert window.chip_rate.text().endswith("-")

    # Simulasi run gagal di step 3: badge error muncul di baris itu.
    step_id = window.step_list.model.steps[2].id
    window._run_folder = window.current_folder
    window._run_meta = {"ids": [s.id for s in window.step_list.model.steps],
                        "dry_run": False, "single_step": False, "partial": False}
    window._on_run_finished(_result("gagal", 1.5, 2, "Target tidak ketemu: tombol OK"))
    assert window.step_list.model.errors == {step_id: "Target tidak ketemu: tombol OK"}
    badges = window.step_list.model.data(window.step_list.model.index(2, 0),
                                         ROLE_BADGES)
    assert badges[0] == ("Error: Target tidak ketemu", "error")
    assert "0%" in window.chip_rate.text() and window.chip_rate.property("tone") == "bad"

    # Dibuka ulang: badge error dari run terakhir tetap ada.
    folder = window.current_folder
    window._show_macro(None, None)
    window.load_macro(folder)
    assert window.step_list.model.errors == {step_id: "Target tidak ketemu: tombol OK"}


def test_row_run_button_plays_single_step(window, qapp):
    window.create_demo_macro()
    window.macro.settings["countdown_s"] = 0
    window.act_dry_run.setChecked(True)
    window.step_list.runStepRequested.emit(3)
    assert wait_until(qapp, lambda: not window.controller.busy)
    assert window.controller.last_result.executed == 1
    assert window.step_list.model.run_states == {3: "berhasil"}
    rec = run_history.load(window.repo.folder_path(window.current_folder))[-1]
    assert rec["single_step"] and not rec["partial"]


# ----------------------------------------------------------- chip & toolbar
def test_estimate_and_format():
    a = new_step("wait_seconds")
    a.params["seconds"] = 2.0
    b = new_step("click")
    b.delay_after_ms = 1000
    c = new_step("click")
    c.enabled = False
    assert estimate_duration_s([a, b, c], 1.0) == pytest.approx(2.0 + 1.0 + 0.3 * 2)
    assert estimate_duration_s([b], 2.0) == pytest.approx(0.5 + 0.3)
    assert format_seconds(3.25) == "3.2 s" or format_seconds(3.25) == "3.3 s"
    assert format_seconds(42) == "42 s"
    assert format_seconds(125) == "2m 05s"


def test_macro_subtitle_and_when():
    now = datetime(2026, 12, 17, 15, 0)
    assert format_when("2026-12-17T14:32:00", now) == "14:32"
    assert format_when("2026-12-16T09:05:00", now) == "16/12 09:05"
    assert format_when("", now) == "" and format_when("bukan tanggal", now) == ""
    assert macro_subtitle(5, "", "") == "5 Step · Belum dijalankan"
    assert macro_subtitle(3, "gagal", "").startswith("3 Step · Gagal")


def test_speed_combo_syncs_with_macro(window):
    window.create_demo_macro()
    assert window.speed_combo.currentText() == "1x"
    window.speed_combo.setCurrentIndex(window.speed_combo.findText("2x"))
    assert window.macro.settings["speed"] == 2.0 and window.is_dirty()
    assert window.props.speed.value() == pytest.approx(2.0)
    window.props.speed.setValue(1.3)
    assert window.speed_combo.currentText() == "1.3x"


def test_status_pill_follows_state(window):
    window._on_state_changed("merekam")
    assert "Merekam" in window.status_pill.text()
    assert window.status_pill.property("state") == "merekam"
    assert not window.speed_combo.isEnabled() and not window.macro_search.isEnabled()
    window._on_state_changed("siap")
    assert window.status_pill.property("state") == "siap"
    assert window.speed_combo.isEnabled()


def test_command_search_opens_macro_and_runs_action(window):
    f1, _ = window.repo.create("Laporan Bulanan")
    window.repo.create("Lain")
    window.refresh_macro_list()
    assert "Macro: Laporan Bulanan" in window.command_model.stringList()
    assert window.run_command("Macro: Laporan Bulanan")
    assert window.current_folder == f1
    assert window.tabs.currentWidget() is window.top_split
    window.act_dry_run.setChecked(False)
    assert window.run_command("dry run")           # cocok satu perintah
    assert window.act_dry_run.isChecked()
    assert not window.run_command("tidak ada yang cocok sama sekali")


def test_right_tabs_and_record_button(window):
    tabs = [window.right_tabs.tabText(i) for i in range(window.right_tabs.count())]
    assert tabs == ["Step", "Macro", "Variabel"]
    assert window.right_tabs.widget(2) is window.props.var_panel
    assert window.toolbar.widgetForAction(window.act_record).objectName() == "tbRecord"
    assert "Memory:" in window.perf_label.text()


def test_step_badges_and_delegate_paint(window, qapp):
    s = new_step("type_text")
    s.params["text"] = "halo"
    s.delay_after_ms = 500
    s.retry = 2
    badges = step_badges(s)
    assert ("Text", "normal") in badges and ("Delay: 500 ms", "normal") in badges
    assert ("Ulang 2×", "normal") in badges
    s.enabled = False
    assert ("Nonaktif", "muted") in step_badges(s)

    window.create_demo_macro()
    view = window.step_list.view
    view.resize(900, 400)
    pix = view.grab()              # memanggil paint() delegate untuk tiap baris
    assert not pix.isNull()
    assert window.step_list.model.columnCount() == 5


# -------------------------------------------------------------- log panel
def test_log_panel_filters_counts_and_export(qapp, tmp_path):
    panel = LogPanel(tmp_path)
    root = logging.getLogger(ROOT_LOGGER)
    old_level = root.level
    root.setLevel(logging.DEBUG)
    try:
        log = root.getChild("tes")
        log.info("info satu")
        log.warning("awas")
        log.error("rusak")
        log.error("rusak lagi")
        qapp.processEvents()
        assert panel.filter_tabs.tabText(FILTER_ERROR) == "Error (2)"
        assert panel.filter_tabs.tabText(FILTER_WARNING) == "Peringatan (1)"
        assert len(panel.visible_lines()) == 4
        panel.set_filter(FILTER_ERROR)
        assert [line.split("  ", 1)[1] for line in panel.visible_lines()] == \
            ["rusak", "rusak lagi"]
        assert panel.view.toPlainText().count("rusak") == 2
        assert "PERINGATAN" not in panel.export_text()
        panel.set_filter(FILTER_INFO)
        assert "info satu" in panel.export_text() and "rusak" not in panel.export_text()
        panel.clear()
        assert panel.filter_tabs.tabText(FILTER_ERROR) == "Error"
    finally:
        root.setLevel(old_level)
        panel.detach()
        panel.deleteLater()
