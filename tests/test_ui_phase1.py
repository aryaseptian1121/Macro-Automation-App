"""Tes UI Fase 1 tanpa menampilkan jendela (platform Qt offscreen)."""
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QMimeData, QModelIndex, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.core.schema import new_step  # noqa: E402
from app.storage.settings import AppPaths, AppSettings  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402
from app.ui.step_list import MIME_ROWS, StepTableModel  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def window(qapp, tmp_path):
    paths = AppPaths.for_base(tmp_path)
    settings = AppSettings(paths.settings_file)
    w = MainWindow(paths, settings)
    folder, _ = w.repo.create("Uji UI")
    w.refresh_macro_list()
    w._select_folder_in_list(folder)
    assert w.macro is not None and w.current_folder == folder
    yield w
    w.step_list.undo_stack.setClean()
    w._props_dirty = False
    w.close()
    w.deleteLater()
    qapp.processEvents()


def types(w):
    return [s.type for s in w.step_list.model.steps]


def test_add_block_inserts_end_and_undo_redo(window):
    sl = window.step_list
    sl.add_step("click")
    sl.add_step("loop")
    assert types(window) == ["click", "loop", "end"]
    assert window.is_dirty()
    sl.undo_stack.undo()
    assert types(window) == ["click"]
    sl.undo_stack.redo()
    assert types(window) == ["click", "loop", "end"]


def test_duplicate_delete_move(window):
    sl = window.step_list
    for t in ("click", "type_text", "hotkey"):
        sl.add_step(t)
    sl.select_row(0)
    sl.duplicate_selected()
    assert types(window) == ["click", "click", "type_text", "hotkey"]
    assert sl.model.steps[0].id != sl.model.steps[1].id
    sl.select_row(3)
    sl.move_selected(-1)
    assert types(window) == ["click", "click", "hotkey", "type_text"]
    sl.delete_selected()
    assert types(window) == ["click", "click", "type_text"]
    for _ in range(3):
        sl.undo_stack.undo()
    assert types(window) == ["click", "type_text", "hotkey"]


def test_checkbox_toggle_via_model_is_undoable(window):
    sl = window.step_list
    sl.add_step("click")
    idx = sl.model.index(0, StepTableModel.COL_ENABLED)
    assert sl.model.setData(idx, Qt.CheckState.Unchecked.value, Qt.ItemDataRole.CheckStateRole)
    assert sl.model.steps[0].enabled is False
    assert sl.model.data(idx, Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Unchecked
    sl.undo_stack.undo()
    assert sl.model.steps[0].enabled is True


def test_drag_drop_reorders(window, qapp):
    sl = window.step_list
    for t in ("click", "type_text", "hotkey", "press_key"):
        sl.add_step(t)
    mime = sl.model.mimeData([sl.model.index(0, 0), sl.model.index(1, 2)])
    assert mime.hasFormat(MIME_ROWS)
    assert sl.model.dropMimeData(mime, Qt.DropAction.MoveAction, 4, 0, QModelIndex())
    qapp.processEvents()
    assert types(window) == ["hotkey", "press_key", "click", "type_text"]
    sl.undo_stack.undo()
    assert types(window) == ["click", "type_text", "hotkey", "press_key"]
    assert not sl.model.dropMimeData(QMimeData(), Qt.DropAction.MoveAction, 0, 0, QModelIndex())


def test_editor_edit_merges_and_saves(window):
    sl = window.step_list
    sl.add_step("type_text")
    step = sl.current_step()
    assert window.editor.current_step().id == step.id
    for text in ("h", "ha", "halo"):
        edited = window.editor.current_step()
        edited.params["text"] = text
        window.editor.stepEdited.emit(edited, f"{edited.id}:text")
    assert sl.model.steps[0].params["text"] == "halo"
    sl.undo_stack.undo()  # tiga ketikan tergabung jadi satu undo
    assert sl.model.steps[0].params["text"] == ""
    sl.undo_stack.redo()
    assert window.save_current()
    assert not window.is_dirty()
    loaded = window.repo.load(window.current_folder)
    assert loaded.steps[0].params["text"] == "halo"


def test_editor_widgets_emit_changes(window):
    sl = window.step_list
    sl.add_step("press_key")
    from PySide6.QtWidgets import QLineEdit, QSpinBox
    content = window.editor.scroll.widget()
    key_edit = [w for w in content.findChildren(QLineEdit) if w.text() == "enter"][0]
    key_edit.setText("tab")
    count_spin = [w for w in content.findChildren(QSpinBox) if w.value() == 1
                  and w.maximum() == 1000][0]
    count_spin.setValue(3)
    assert sl.model.steps[0].params == {"key": "tab", "count": 3}


def test_switching_macro_loads_steps(window):
    sl = window.step_list
    sl.add_step("click")
    assert window.save_current()
    folder2, m2 = window.repo.create("Kedua")
    m2.steps = [new_step("hotkey"), new_step("wait_seconds")]
    window.repo.save(m2, folder2)
    window.refresh_macro_list()
    window._select_folder_in_list(folder2)
    assert window.current_folder == folder2
    assert types(window) == ["hotkey", "wait_seconds"]
    assert not sl.undo_stack.canUndo()


def test_props_change_marks_dirty(window):
    window.props.target_title.setText("Notepad")
    assert window.macro.target_window["title"] == "Notepad"
    assert window.is_dirty()
    assert window.save_current()
    assert window.repo.load(window.current_folder).target_window["title"] == "Notepad"
