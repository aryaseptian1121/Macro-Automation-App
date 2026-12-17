import json
import zipfile

import pytest   

from app.core.schema import new_step
from app.storage.macro_repo import (MacroRepoError, MacroRepository, safe_folder_name)
from app.storage.settings import AppPaths, AppSettings


@pytest.fixture
def repo(tmp_path):
    paths = AppPaths.for_base(tmp_path)
    return MacroRepository(paths.macros, paths.backups)


def test_create_save_load_roundtrip(repo):
    folder, macro = repo.create("Input Resi", "isi resi harian")
    macro.steps = [new_step("click"), new_step("type_text")]
    macro.steps[1].params["text"] = "0012345678901234567"
    repo.save(macro, folder)
    loaded = repo.load(folder)
    assert loaded.to_dict() == macro.to_dict()
    assert (repo.folder_path(folder) / "assets").is_dir()
    raw = json.loads((repo.folder_path(folder) / "macro.json").read_text(encoding="utf-8"))
    assert raw["schema_version"] == 1


def test_save_keeps_backup_of_previous_version(repo):
    folder, macro = repo.create("A")
    macro.description = "versi 2"
    repo.save(macro, folder)
    bak = repo.folder_path(folder) / "macro.json.bak"
    assert bak.is_file()
    assert json.loads(bak.read_text(encoding="utf-8"))["description"] == ""


def test_names_unique_case_insensitive(repo):
    repo.create("Laporan")
    with pytest.raises(MacroRepoError, match="sudah ada"):
        repo.create("laporan")
    with pytest.raises(MacroRepoError, match="kosong"):
        repo.create("   ")


def test_list_sorted_and_reports_corrupt(repo):
    repo.create("b macro")
    repo.create("A macro")
    bad = repo.macros_dir / "rusak"
    bad.mkdir()
    (bad / "macro.json").write_text("{ini bukan json", encoding="utf-8")
    entries = repo.list()
    assert [e.name for e in entries if not e.error] == ["A macro", "b macro"]
    corrupt = [e for e in entries if e.error]
    assert len(corrupt) == 1 and "rusak" in corrupt[0].error
    with pytest.raises(MacroRepoError):
        repo.load("rusak")


def test_rename_moves_folder(repo):
    folder, _ = repo.create("Lama")
    new_folder = repo.rename(folder, "Baru: tahap/1")
    assert new_folder == "Baru_ tahap_1"
    assert not repo.folder_path(folder).exists()
    assert repo.load(new_folder).name == "Baru: tahap/1"


def test_duplicate_gets_new_id_and_assets(repo):
    folder, macro = repo.create("Asli")
    (repo.assets_dir(folder) / "tombol.png").write_bytes(b"png")
    new_folder = repo.duplicate(folder)
    dup = repo.load(new_folder)
    assert dup.name == "Asli (salinan)"
    assert dup.id != macro.id
    assert (repo.folder_path(new_folder) / "assets" / "tombol.png").read_bytes() == b"png"


def test_delete_moves_to_backups(repo):
    folder, _ = repo.create("Hapus aku")
    dst = repo.delete(folder)
    assert not repo.folder_path(folder).exists()
    assert (dst / "macro.json").is_file()
    assert dst.parent == repo.backups_dir


def test_export_import_zip_roundtrip(repo, tmp_path):
    folder, macro = repo.create("Kirim")
    macro.steps = [new_step("wait_image")]
    macro.steps[0].params["image"] = "assets/logo.png"
    macro.variables = {"pw": {"value": "", "secret": True}}
    repo.save(macro, folder)
    (repo.assets_dir(folder) / "logo.png").write_bytes(b"\x89PNG data")
    zip_path = tmp_path / "kirim.zip"
    repo.export_zip(folder, zip_path)
    with zipfile.ZipFile(zip_path) as zf:
        names = zf.namelist()
    assert "Kirim/macro.json" in names and "Kirim/assets/logo.png" in names
    assert not any(n.endswith(".bak") for n in names)

    imported = repo.import_zip(zip_path)
    m2 = repo.load(imported)
    assert m2.name == "Kirim (2)"
    assert m2.id != macro.id
    assert m2.steps[0].params["image"] == "assets/logo.png"
    assert (repo.folder_path(imported) / "assets" / "logo.png").read_bytes() == b"\x89PNG data"


def test_import_rejects_path_traversal(repo, tmp_path):
    zip_path = tmp_path / "jahat.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("m/macro.json", json.dumps({"schema_version": 1, "name": "jahat"}))
        zf.writestr("m/../../keluar.txt", "x")
    with pytest.raises(MacroRepoError, match="berbahaya"):
        repo.import_zip(zip_path)
    assert not (tmp_path / "keluar.txt").exists()
    assert repo.list() == []


def test_import_rejects_non_macro_zip(repo, tmp_path):
    zip_path = tmp_path / "lain.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("readme.txt", "halo")
    with pytest.raises(MacroRepoError, match="macro.json"):
        repo.import_zip(zip_path)
    bad = tmp_path / "bukan.zip"
    bad.write_text("bukan zip")
    with pytest.raises(MacroRepoError, match="ZIP"):
        repo.import_zip(bad)


def test_import_root_level_macro_json(repo, tmp_path):
    zip_path = tmp_path / "root.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("macro.json", json.dumps({"schema_version": 1, "name": "Root"}))
        zf.writestr("assets/a.png", b"a")
    folder = repo.import_zip(zip_path)
    assert repo.load(folder).name == "Root"
    assert (repo.folder_path(folder) / "assets" / "a.png").is_file()


@pytest.mark.parametrize("name, expected", [
    ("Laporan Harian", "Laporan Harian"),
    ('a<b>c:"d"/e\\f|g?h*', "a_b_c__d__e_f_g_h_"),
    ("CON", "macro_CON"),
    ("...", "macro"),
])
def test_safe_folder_name(name, expected):
    assert safe_folder_name(name) == expected


def test_settings_roundtrip_and_corrupt(tmp_path):
    s = AppSettings(tmp_path / "settings.json")
    s.load()
    s.set("last_macro", "x")
    s.save()
    s2 = AppSettings(tmp_path / "settings.json")
    s2.load()
    assert s2.get("last_macro") == "x"
    assert s2.get("hotkey_stop") == "f12"
    (tmp_path / "settings.json").write_text("{rusak", encoding="utf-8")
    s3 = AppSettings(tmp_path / "settings.json")
    s3.load()
    assert s3.load_error and s3.get("last_macro") == ""
