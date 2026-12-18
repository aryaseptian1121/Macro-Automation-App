"""Tes tampilan kaca: latar, sidebar Daftar Flow, tombol ▶, dan halaman Flow Tersimpan."""
import time
from datetime import datetime, timedelta

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QPointF, QSize, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox, QStyleOptionViewItem  # noqa: E402

from app.core.schema import new_step  # noqa: E402
from app.storage.settings import AppPaths, AppSettings  # noqa: E402
from app.ui.flow_library import preview_lines  # noqa: E402
from app.ui.glass import Backdrop, GlassFrame, blur_image  # noqa: E402
from app.ui.macro_list_delegate import (MacroItemDelegate, flow_subtitle,  # noqa: E402
                                        relative_when)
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


def make_flow(window, name, n_steps=3):
    folder, macro = window.repo.create(name)
    macro.steps = [new_step("wait_seconds") for _ in range(n_steps)]
    window.repo.save(macro, folder)
    return folder


# ------------------------------------------------------------- waktu relatif
def test_relative_when_and_flow_subtitle():
    now = datetime(2026, 12, 18, 12, 0)
    assert relative_when(None, now) == ""
    assert relative_when(now - timedelta(seconds=20), now) == "Baru saja"
    assert relative_when(now - timedelta(minutes=2), now) == "2 mnt lalu"
    assert relative_when(now - timedelta(hours=1, minutes=5), now) == "1 jam lalu"
    assert relative_when(datetime(2026, 12, 17, 23, 0), now) == "Kemarin"
    assert relative_when(datetime(2026, 12, 15, 9, 0), now) == "3 hari lalu"
    assert relative_when(datetime(2026, 11, 1, 9, 0), now) == "01/11/2026"
    assert flow_subtitle(13, "2026-12-18T11:58:00", now=now) == "13 langkah • 2 mnt lalu"
    # Belum pernah dijalankan: pakai waktu file diubah.
    modified = (now - timedelta(days=2)).timestamp()
    assert flow_subtitle(6, "", modified, now=now) == "6 langkah • 2 hari lalu"
    assert flow_subtitle(0) == "0 langkah"


# ------------------------------------------------------------------ latar
def test_backdrop_blur_and_resize(qapp, tmp_path):
    img = QImage(400, 200, QImage.Format.Format_RGB32)
    img.fill(QColor("#802040"))
    for x in range(0, 400, 20):          # pola garis supaya efek blur terlihat
        for y in range(200):
            img.setPixelColor(x, y, QColor("white"))
    path = tmp_path / "latar.png"
    assert img.save(str(path))
    small = blur_image(img)
    assert not small.isNull() and small.width() < img.width()

    b = Backdrop()
    assert not b.load(tmp_path / "tidak_ada.jpg") and not b.loaded
    assert b.load(path) and b.loaded
    b.resize(QSize(300, 300))
    assert b.sharp.size() == QSize(300, 300) and b.blurred.size() == QSize(300, 300)
    # Versi buram lebih halus: kontras antar piksel tetangga jauh lebih kecil.
    sharp, blur = b.sharp.toImage(), b.blurred.toImage()

    def contrast(im):
        return sum(abs(im.pixelColor(x, 150).red() - im.pixelColor(x + 1, 150).red())
                   for x in range(0, 290))
    assert contrast(blur) < contrast(sharp) / 3


def test_window_background_and_glass_paint(window, qapp, tmp_path):
    assert window.backdrop.loaded, "assets/background.jpg harus ada"
    window.resize(1200, 760)
    window.show()
    qapp.processEvents()
    assert window.backdrop.sharp.size() == window.size()
    shot = window.grab()
    assert not shot.isNull()
    assert isinstance(window.sidebar, GlassFrame) and isinstance(window.log_panel, GlassFrame)

    # Ganti latar lalu kembali ke bawaan.
    img = QImage(64, 64, QImage.Format.Format_RGB32)
    img.fill(QColor("#123456"))
    custom = tmp_path / "custom.png"
    img.save(str(custom))
    window.set_background(str(custom))
    assert window.backdrop.path == custom
    assert window.settings.get("background_image") == str(custom)
    window.set_background("")
    assert window.backdrop.path is not None and window.backdrop.path.name == "background.jpg"


# ------------------------------------------------------------ navigasi
def test_pages_and_nav_buttons(window):
    assert window.tabs.tabBar().isHidden()
    assert [window.tabs.tabText(i) for i in range(3)] == ["Beranda", "Editor", "Flow Tersimpan"]
    window.nav_library.click()
    assert window.tabs.currentWidget() is window.library
    assert window.nav_library.isChecked()
    window.act_editor.trigger()
    assert window.tabs.currentWidget() is window.top_split and window.nav_editor.isChecked()
    window.act_home.trigger()
    assert window.tabs.currentWidget() is window.dashboard and window.nav_home.isChecked()
    assert window.toolbar.widgetForAction(window.act_play).objectName() == "tbPlay"
    assert "Ready" in window.ready_label.text()


def test_sidebar_counts_and_double_click_opens_editor(window):
    f1 = make_flow(window, "Login Portal", 13)
    make_flow(window, "Sync CRM", 2)
    window.refresh_macro_list()
    assert window.flow_count.text() == "2"
    item = window._item_for_folder(f1)
    assert item.data(Qt.ItemDataRole.UserRole + 2).startswith("13 langkah • ")
    window.macro_list.itemDoubleClicked.emit(item)
    assert window.current_folder == f1
    assert window.tabs.currentWidget() is window.top_split
    assert "Login Portal aktif" in window.ready_label.text()


def test_play_button_on_flow_card(window, qapp, monkeypatch):
    f1 = make_flow(window, "Satu")
    f2 = make_flow(window, "Dua")
    window.refresh_macro_list()
    window._select_folder_in_list(f1)
    played = []
    monkeypatch.setattr(window, "play", lambda *a, **k: played.append(window.current_folder))

    # Klik di area tombol ▶ kartu "Dua": flow itu dipilih lalu dijalankan.
    delegate: MacroItemDelegate = window.macro_delegate
    item = window._item_for_folder(f2)
    index = window.macro_list.indexFromItem(item)
    option = QStyleOptionViewItem()
    option.rect = window.macro_list.visualRect(index)
    if option.rect.isEmpty():
        from PySide6.QtCore import QRect
        option.rect = QRect(0, 0, 260, 64)
    pos = QPointF(delegate.play_rect(option.rect).center())
    for kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
        ev = QMouseEvent(kind, pos, pos, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier)
        assert delegate.editorEvent(ev, window.macro_list.model(), option, index)
    assert played == [f2] and window.current_folder == f2

    # Klik di luar tombol tidak dianggap ▶.
    outside = QPointF(option.rect.left() + 20, option.rect.center().y())
    ev = QMouseEvent(QEvent.Type.MouseButtonPress, outside, outside, Qt.MouseButton.LeftButton,
                     Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    assert not delegate.editorEvent(ev, window.macro_list.model(), option, index)

    # Menu Flow > Jalankan flow juga lewat play_flow.
    window.play_flow(f1)
    assert played == [f2, f1]


# ----------------------------------------------------- Flow Tersimpan
def test_preview_lines_indent_blocks():
    steps = [new_step("click"), new_step("loop"), new_step("type_text"), new_step("end")]
    steps[2].enabled = False
    lines = preview_lines(steps)
    assert [depth for _t, depth, _e in lines] == [0, 0, 1, 0]
    assert lines[0][0].strip().startswith("1.")
    assert lines[2][2] is False


def test_library_lists_previews_and_actions(window, monkeypatch):
    f1 = make_flow(window, "Export Laporan Excel", 4)
    f2 = make_flow(window, "Backup Database", 2)
    m = window.repo.load(f2)
    m.description = "Cadangkan database harian"
    window.repo.save(m, f2)
    window.refresh_macro_list()
    lib = window.library
    window.show_page(lib)
    assert lib.table.rowCount() == 2 and lib.count_label.text() == "2"
    assert sorted(lib.visible_names()) == ["Backup Database", "Export Laporan Excel"]

    assert lib.select_folder(f2)
    assert lib.preview_title.text() == "Backup Database"
    assert lib.preview_list.count() == 2
    assert "Cadangkan database harian" in lib.preview_desc.text()
    assert "2 langkah" in lib.preview_meta.text()
    assert lib.btn_play.isEnabled() and lib.btn_open.isEnabled()

    lib.search.setText("export")
    assert lib.visible_names() == ["Export Laporan Excel"]
    lib.search.clear()

    # Buka di Editor
    lib.select_folder(f1)
    lib.btn_open.click()
    assert window.current_folder == f1 and window.tabs.currentWidget() is window.top_split

    # Jalankan dari halaman Flow Tersimpan
    played = []
    monkeypatch.setattr(window, "play", lambda *a, **k: played.append(window.current_folder))
    window.show_page(lib)
    lib.select_folder(f2)
    lib.btn_play.click()
    assert played == [f2]

    # Duplikat lewat halaman ini
    lib.select_folder(f1)
    lib.btn_dup.click()
    assert lib.table.rowCount() == 3

    # Hapus (konfirmasi Ya)
    monkeypatch.setattr(QMessageBox, "question",
                        staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes))
    lib.select_folder(f2)
    lib.btn_delete.click()
    assert not window.repo.exists(f2)
    assert lib.table.rowCount() == 2


def test_library_disabled_while_busy(window):
    f1 = make_flow(window, "Satu")
    window.refresh_macro_list()
    window.library.select_folder(f1)
    window._on_state_changed("memutar")
    assert not window.library.btn_play.isEnabled() and not window.library.btn_delete.isEnabled()
    assert not window.btn_add_macro.isEnabled()
    window._on_state_changed("siap")
    assert window.library.btn_play.isEnabled() and window.btn_add_macro.isEnabled()


def test_flow_menu_lists_saved_flows(window):
    make_flow(window, "Alpha")
    make_flow(window, "Beta")
    window.refresh_macro_list()
    window._fill_flow_menu(window.menu_open_flow, window.open_flow)
    texts = [a.text() for a in window.menu_open_flow.actions()]
    assert texts[0].startswith("Alpha") and texts[1].startswith("Beta")
    window.menu_open_flow.actions()[1].trigger()
    assert window.macro is not None and window.macro.name == "Beta"
    assert window.tabs.currentWidget() is window.top_split


def test_command_box_opens_library(window):
    assert window.run_command("Perintah: Lihat semua flow tersimpan")
    assert window.tabs.currentWidget() is window.library
    time.sleep(0)  # tidak ada event loop tertunda
