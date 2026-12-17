import json

import pytest

from app.core.schema import (LOCATOR_CHOICES, PARAM_KINDS, SCHEMA_VERSION, STEP_TYPE_LIST,
                             STEP_TYPES, Macro, MacroFormatError, Step, analyze_structure,
                             new_step, summarize)

SPEC_TYPES = {
    "click", "double_click", "right_click", "drag", "scroll", "move",
    "type_text", "press_key", "hotkey",
    "ocr_wait_text", "ocr_click_text", "ocr_read_to_variable", "if_text_exists",
    "wait_seconds", "wait_text", "wait_text_gone", "wait_image", "wait_image_gone",
    "wait_pixel_color", "wait_window", "wait_screen_stable", "wait_file",
    "open_app", "focus_window", "maximize_window", "close_window",
    "excel_open", "excel_read_cell", "excel_write_cell", "excel_for_each_row",
    "excel_find_row", "excel_append_row", "excel_save",
    "set_variable", "if_else", "loop", "repeat_until", "run_macro", "message_box", "screenshot",
}


def test_all_spec_step_types_defined():
    missing = SPEC_TYPES - set(STEP_TYPES)
    assert not missing, f"Jenis step belum didefinisikan: {missing}"


@pytest.mark.parametrize("st", STEP_TYPE_LIST, ids=lambda s: s.type)
def test_param_specs_consistent(st):
    keys = [p.key for p in st.params]
    assert len(keys) == len(set(keys)), "kunci parameter duplikat"
    for p in st.params:
        assert p.kind in PARAM_KINDS
        if p.kind == "choice":
            assert p.default in [v for v, _ in p.choices]
        if p.kind == "locators":
            valid = {v for v, _ in LOCATOR_CHOICES}
            assert set(p.default) <= valid
        if p.kind in ("int", "float") and p.minimum is not None:
            assert p.default >= p.minimum
        if p.kind in ("int", "float") and p.maximum is not None:
            assert p.default <= p.maximum


@pytest.mark.parametrize("st", STEP_TYPE_LIST, ids=lambda s: s.type)
def test_new_step_roundtrip_and_summary(st):
    step = new_step(st.type)
    data = json.loads(json.dumps(step.to_dict()))
    again = Step.from_dict(data)
    assert again.to_dict() == step.to_dict()
    assert isinstance(summarize(step), str)


def test_default_params_are_independent_copies():
    a, b = new_step("click"), new_step("click")
    a.params["locator_order"].append("absolute")
    a.params["pos"]["x"] = 99
    assert b.params["locator_order"] == ["uia", "image", "ocr", "relative"]
    assert b.params["pos"]["x"] == 0


def test_macro_roundtrip_has_schema_version():
    m = Macro(name="Uji")
    m.steps = [new_step("click"), new_step("type_text")]
    m.variables = {"kota": {"value": "Jakarta", "secret": False}}
    d = m.to_dict()
    assert d["schema_version"] == SCHEMA_VERSION
    for key in ("name", "description", "target_window", "variables", "settings", "steps"):
        assert key in d
    step_keys = set(d["steps"][0])
    assert {"id", "type", "label", "enabled", "params", "timeout_s", "retry",
            "delay_after_ms", "on_error"} <= step_keys
    m2 = Macro.from_dict(json.loads(json.dumps(d)))
    assert m2.to_dict() == d


def test_future_schema_version_rejected():
    with pytest.raises(MacroFormatError, match="lebih baru"):
        Macro.from_dict({"schema_version": SCHEMA_VERSION + 1, "name": "x", "steps": []})


def test_missing_schema_version_migrated():
    m = Macro.from_dict({"name": "lama", "steps": [{"type": "wait_seconds"}]})
    assert m.to_dict()["schema_version"] == SCHEMA_VERSION
    assert m.steps[0].params["seconds"] == 1.0


def test_secret_value_never_loaded_from_file():
    m = Macro.from_dict({"name": "x", "variables": {"pw": {"value": "bocor", "secret": True}}})
    assert m.variables["pw"] == {"value": "", "secret": True}


@pytest.mark.parametrize("bad, msg", [
    ({"steps": []}, "name"),
    ({"name": "x", "steps": "bukan list"}, "steps"),
    ({"name": "x", "steps": [{"params": {}}]}, "type"),
    ({"name": "x", "steps": [{"type": "click", "on_error": "meledak"}]}, "on_error"),
    ({"name": "x", "steps": [{"type": "click", "retry": -1}]}, "retry"),
    ({"name": "x", "steps": [{"type": "click", "enabled": "ya"}]}, "enabled"),
    ({"name": "x", "variables": {"1salah": "a"}}, "variabel"),
])
def test_invalid_macro_rejected_with_clear_message(bad, msg):
    with pytest.raises(MacroFormatError, match=msg):
        Macro.from_dict(bad)


def test_unknown_step_type_preserved():
    m = Macro.from_dict({"name": "x", "steps": [{"type": "fitur_masa_depan",
                                                 "params": {"a": 1}}]})
    assert m.steps[0].params == {"a": 1}
    info = analyze_structure(m.steps)
    assert 0 in info.problems


def test_duplicate_step_ids_fixed():
    m = Macro.from_dict({"name": "x", "steps": [{"type": "click", "id": "a"},
                                                {"type": "click", "id": "a"}]})
    assert m.steps[0].id != m.steps[1].id


def _types(*names):
    steps = []
    for n in names:
        s = new_step(n)
        steps.append(s)
    return steps


def test_structure_valid_nested():
    steps = _types("loop", "if_else", "click", "else", "click", "end", "end", "click")
    info = analyze_structure(steps)
    assert info.problems == {}
    assert info.depths == [0, 1, 2, 1, 2, 1, 0, 0]


def test_structure_unclosed_and_stray():
    info = analyze_structure(_types("loop", "click"))
    assert 0 in info.problems
    info = analyze_structure(_types("click", "end"))
    assert 1 in info.problems
    info = analyze_structure(_types("loop", "else", "end"))
    assert 1 in info.problems
    info = analyze_structure(_types("if_else", "else", "else", "end"))
    assert 2 in info.problems


def test_structure_error_blocks():
    steps = _types("click", "block", "message_box", "end")
    steps[0].on_error = "jalankan_blok"
    steps[0].on_error_block = "tangani_error"
    info = analyze_structure(steps)
    assert info.problems == {}
    assert info.block_names == {"tangani_error": 1}

    steps[0].on_error_block = "tidak_ada"
    assert 0 in analyze_structure(steps).problems

    nested = _types("loop", "block", "end", "end")
    assert 1 in analyze_structure(nested).problems


def test_summary_uses_label_when_set():
    s = new_step("click")
    s.label = "Klik tombol Simpan"
    assert summarize(s) == "Klik tombol Simpan"
