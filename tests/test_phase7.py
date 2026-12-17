"""Fase 7: logika, blok pengulang, macro lain, pesan, screenshot, laporan."""
import numpy as np
import pytest

from app.actions.input_backend import DryRunBackend
from app.actions.logic import calculate
from app.core.locator import Locator
from app.core.player import Player, PlayerCallbacks, RunOptions
from app.core.safety import RunToken
from app.core.schema import Macro
from app.storage.macro_repo import MacroRepository
from tests.test_phase4 import step
from tests.test_phase6 import make_book


def run(steps, tmp_path, macro_dir=None, ask=None, token=None, dry_run=False, states=None,
        single_step=False, start_index=0, name="Uji"):
    token = token or RunToken()
    backend = DryRunBackend()
    macro = Macro(name=name, steps=steps)
    cb = PlayerCallbacks(ask=ask, step_state=(lambda i, s: states.append((i, s)))
                         if states is not None else (lambda i, s: None))
    player = Player(macro, macro_dir or tmp_path / "macros" / "uji", tmp_path / "logs",
                    RunOptions(countdown_s=0, dry_run=dry_run, single_step=single_step,
                               start_index=start_index),
                    token=token, backend=backend,
                    locator=Locator(token, {}, list_windows=lambda: [], own_pid=1),
                    callbacks=cb, screenshot=lambda *_: "")
    player.ctx.extra.update({"grab": lambda l, t, w, h: np.full((h, w, 3), 200, np.uint8),
                             "area_rect": lambda area: (0, 0, 40, 30)})
    result = player.run()
    if player.report_thread is not None:
        player.report_thread.join(10)
    typed = [c[1] for c in backend.calls if c[0] == "type"]
    return result, typed, player


def T(text):
    return step("type_text", text=text)


# ---------------------------------------------------------------- variabel
def test_calculate():
    assert calculate("1+2*3") == "7" and calculate("(10 - 4) / 4") == "1.5"
    assert calculate("1.250.000 + 12,5") == "1250012.5" and calculate("-3 % 2") == "1"
    for bad in ("__import__('os')", "a+1", "1/0", "2**10"):
        with pytest.raises(Exception):
            calculate(bad)


def test_set_variable_and_counter(tmp_path):
    steps = [step("set_variable", name="Nama Lengkap", value="Ani"),
             step("set_variable", name="n", value="5"),
             step("set_variable", name="n", value="={{n}} + 1"),
             T("{{Nama Lengkap}}-{{n}}")]
    result, typed, _ = run(steps, tmp_path)
    assert result.ok and typed == ["Ani-6"]
    result, _, _ = run([step("set_variable", name="1salah", value="x")], tmp_path)
    assert not result.ok and "Nama variabel" in result.message


# ---------------------------------------------------------------- jika
@pytest.mark.parametrize("left,op,right,expected", [
    ("10", ">", "9", "ya"), ("abc", "==", "ABC ", "ya"), ("x", "kosong", "", "tidak"),
    ("Lunas total", "mengandung", "lunas", "ya")])
def test_if_else_branches(tmp_path, left, op, right, expected):
    steps = [step("if_else", left=left, operator=op, right=right), T("ya"),
             step("else"), T("tidak"), step("end"), T("akhir")]
    result, typed, _ = run(steps, tmp_path)
    assert result.ok and typed == [expected, "akhir"]


def test_nested_if_inside_loop_with_index(tmp_path):
    steps = [step("loop", count=4, index_variable="i"),
             step("if_else", left="{{i}}", operator=">=", right="3"), T("besar{{i}}"),
             step("else"), T("kecil{{i}}"), step("end"),
             step("end"), T("selesai")]
    result, typed, _ = run(steps, tmp_path)
    assert result.ok and typed == ["kecil1", "kecil2", "besar3", "besar4", "selesai"]


def test_loop_failure_stops_macro_and_disabled_loop_skips(tmp_path):
    steps = [step("loop", count=3), step("set_variable", name="", value="x"), step("end"),
             T("tidak sampai")]
    result, typed, _ = run(steps, tmp_path)
    assert not result.ok and result.failed_index == 1 and typed == []
    off = step("loop", count=3)
    off.enabled = False
    result, typed, _ = run([off, T("isi"), step("end"), T("akhir")], tmp_path)
    assert result.ok and typed == ["akhir"]


def test_repeat_until(tmp_path):
    steps = [step("set_variable", name="n", value="0"),
             step("repeat_until", left="{{n}}", operator=">=", right="3", max_iterations=10),
             step("set_variable", name="n", value="={{n}}+1"), T("{{n}}"),
             step("end")]
    result, typed, _ = run(steps, tmp_path)
    assert result.ok and typed == ["1", "2", "3"]
    steps[1].params["max_iterations"] = 2
    result, typed, _ = run(steps, tmp_path)
    assert not result.ok and result.failed_index == 1 and "batas putaran" in result.message
    assert typed == ["1", "2"]


def test_excel_loop_with_inner_loop(tmp_path):
    f = make_book(tmp_path / "n.xlsx", [("A", "x", 1), ("B", "y", 2)])
    steps = [step("excel_open", path=str(f)),
             step("excel_for_each_row", status_column="", note_column=""),
             step("loop", count=2, index_variable="k"), T("{{No Resi}}{{k}}"), step("end"),
             step("end")]
    result, typed, _ = run(steps, tmp_path)
    assert result.ok and typed == ["A1", "A2", "B1", "B2"]


def test_single_step_on_loop_runs_only_opener(tmp_path):
    states = []
    steps = [step("loop", count=3), T("isi"), step("end")]
    result, typed, _ = run(steps, tmp_path, single_step=True, states=states)
    assert result.ok and typed == [] and states == [(0, "mulai"), (0, "berhasil")]


def test_stop_inside_loop(tmp_path):
    token = RunToken()
    states = []

    def on_state(i, s):
        states.append((i, s))
        if len([x for x in states if x == (1, "mulai")]) == 3:
            token.stop("uji")

    macro_steps = [step("loop", count=100), T("x"), step("end")]
    player = Player(Macro(name="u", steps=macro_steps), tmp_path, tmp_path,
                    RunOptions(countdown_s=0), token=token, backend=DryRunBackend(),
                    locator=Locator(token, {}, list_windows=lambda: [], own_pid=1),
                    callbacks=PlayerCallbacks(step_state=on_state), screenshot=lambda *_: "")
    result = player.run()
    assert result.status == "dihentikan" and player.executed == 1 + 2


# ------------------------------------------------------------ macro lain
def test_run_macro_shares_variables_and_reports_failure(tmp_path):
    repo = MacroRepository(tmp_path / "macros", tmp_path / "backups")
    child_folder, child = repo.create("Isi Form")
    child.steps = [T("anak {{nama}}"), step("set_variable", name="hasil", value="ok")]
    repo.save(child, child_folder)
    parent_folder, _ = repo.create("Utama")
    steps = [step("set_variable", name="nama", value="Ani"),
             step("run_macro", macro_name="isi form"), T("induk {{hasil}}")]
    result, typed, _ = run(steps, tmp_path, macro_dir=repo.folder_path(parent_folder))
    assert result.ok, result.message
    assert typed == ["anak Ani", "induk ok"]

    child.steps = [step("set_variable", name="", value="")]
    repo.save(child, child_folder)
    result, _, _ = run(steps, tmp_path, macro_dir=repo.folder_path(parent_folder))
    assert not result.ok and "Macro 'Isi Form' gagal di step 1" in result.message
    result, _, _ = run([step("run_macro", macro_name="Tidak Ada")], tmp_path,
                       macro_dir=repo.folder_path(parent_folder))
    assert "tidak ditemukan" in result.message


def test_run_macro_recursion_is_limited(tmp_path):
    repo = MacroRepository(tmp_path / "macros", tmp_path / "backups")
    fa, a = repo.create("A")
    fb, b = repo.create("B")
    a.steps = [step("run_macro", macro_name="B")]
    b.steps = [step("run_macro", macro_name="A")]
    repo.save(a, fa)
    repo.save(b, fb)
    result, _, _ = run([step("run_macro", macro_name="A")], tmp_path,
                       macro_dir=repo.folder_path(fb), name="Luar")
    assert not result.ok and "bersarang" in result.message


# ------------------------------------------------------- pesan & screenshot
def test_message_box_ask_and_default(tmp_path):
    asked = []

    def ask(title, message, kind):
        asked.append((title, message, kind))
        return "tidak"

    steps = [step("set_variable", name="x", value="5"),
             step("message_box", title="Cek", message="Nilai {{x}}?", kind="tanya",
                  variable="jawab"),
             step("if_else", left="{{jawab}}", operator="==", right="ya"), T("lanjut"),
             step("else"), T("batal"), step("end")]
    result, typed, _ = run(steps, tmp_path, ask=ask)
    assert result.ok and asked == [("Cek", "Nilai 5?", "tanya")] and typed == ["batal"]
    result, typed, _ = run(steps, tmp_path, ask=None)
    assert result.ok and typed == ["lanjut"]


def test_screenshot_step(tmp_path):
    from app.core.image_match import read_image
    steps = [step("screenshot", path="", variable="p"), T("{{p}}"),
             step("screenshot", path=str(tmp_path / "hasil" / "layar.png"))]
    result, typed, player = run(steps, tmp_path)
    assert result.ok
    shot = read_image(typed[0])
    assert shot.shape[:2] == (30, 40)
    assert (tmp_path / "hasil" / "layar.png").is_file()


# ---------------------------------------------------------------- laporan
def test_report_written_with_contexts(tmp_path):
    steps = [step("loop", count=2, index_variable="i"), T("a{{i}}"), step("end"),
             step("set_variable", name="", value="")]
    steps[3].on_error = "skip"
    result, _, player = run(steps, tmp_path)
    assert result.ok and result.report.endswith(".html")
    html = open(result.report, encoding="utf-8").read()
    assert "Laporan run: Uji" in html and "1 dari 2" in html and "Gagal" in html
    csv_text = open(result.report[:-5] + ".csv", encoding="utf-8-sig").read()
    lines = csv_text.strip().splitlines()
    assert lines[0].startswith("No;Step;Konteks;Status")
    assert len(lines) == 1 + 1 + 2 + 1          # header + loop + 2 isi + gagal


def test_no_report_for_single_step(tmp_path):
    result, _, _ = run([T("x")], tmp_path, single_step=True)
    assert result.ok and result.report == ""
