"""Penyimpanan macro di disk.

Setiap macro punya folder sendiri di ``macros/``::

    macros/<nama folder>/macro.json
    macros/<nama folder>/macro.json.bak   (versi sebelum simpan terakhir)
    macros/<nama folder>/assets/*.png     (gambar template, path relatif)
"""
from __future__ import annotations

import json
import re
import shutil
import uuid
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath

from app.core import variables
from app.core.schema import Macro, MacroFormatError
from app.storage import run_history
from app.storage.logger import get_logger
from app.storage.run_history import HISTORY_FILE
from app.storage.settings import atomic_write_text

MACRO_FILE = "macro.json"
BACKUP_SUFFIX = ".bak"
ASSETS_DIR = "assets"
MAX_ZIP_TOTAL_BYTES = 500 * 1024 * 1024
MAX_ZIP_FILES = 5000

_INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
             *(f"LPT{i}" for i in range(1, 10))}

log = get_logger("storage")


class MacroRepoError(Exception):
    """Kesalahan saat menyimpan, memuat, atau mengelola file macro."""


@dataclass
class MacroEntry:
    folder: str
    name: str
    description: str = ""
    step_count: int = 0
    modified: float = 0.0
    error: str = ""
    category: str = ""
    last_status: str = ""      # berhasil / gagal / dihentikan / "" (belum pernah)
    last_time: str = ""


def safe_folder_name(name: str) -> str:
    cleaned = _INVALID_CHARS.sub("_", name).strip().rstrip(". ")
    cleaned = re.sub(r"\s+", " ", cleaned)[:60].rstrip(". ")
    if not cleaned or cleaned.upper().split(".")[0] in _RESERVED:
        cleaned = f"macro_{cleaned}" if cleaned else "macro"
    return cleaned


class MacroRepository:
    def __init__(self, macros_dir: Path, backups_dir: Path):
        self.macros_dir = Path(macros_dir)
        self.backups_dir = Path(backups_dir)
        self.macros_dir.mkdir(parents=True, exist_ok=True)
        self.backups_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ path
    def folder_path(self, folder: str) -> Path:
        path = (self.macros_dir / folder).resolve()
        if path.parent != self.macros_dir.resolve():
            raise MacroRepoError(f"Nama folder macro tidak valid: {folder}")
        return path

    def macro_file(self, folder: str) -> Path:
        return self.folder_path(folder) / MACRO_FILE

    def assets_dir(self, folder: str) -> Path:
        path = self.folder_path(folder) / ASSETS_DIR
        path.mkdir(parents=True, exist_ok=True)
        return path

    def exists(self, folder: str) -> bool:
        return self.macro_file(folder).is_file()

    # ------------------------------------------------------------------ baca
    def list(self) -> list[MacroEntry]:
        entries: list[MacroEntry] = []
        for child in self.macros_dir.iterdir():
            mf = child / MACRO_FILE
            if not child.is_dir() or not mf.is_file():
                continue
            try:
                macro = self._read(mf)
                run = run_history.load_stats(child)
                entries.append(MacroEntry(child.name, macro.name, macro.description,
                                          len(macro.steps), mf.stat().st_mtime,
                                          category=macro.category,
                                          last_status=run.last_status,
                                          last_time=run.last_time))
            except MacroRepoError as exc:
                entries.append(MacroEntry(child.name, child.name, modified=mf.stat().st_mtime,
                                          error=str(exc)))
        entries.sort(key=lambda e: e.name.casefold())
        return entries

    def load(self, folder: str) -> Macro:
        mf = self.macro_file(folder)
        if not mf.is_file():
            raise MacroRepoError(f"Macro '{folder}' tidak ditemukan.")
        return self._read(mf)

    @staticmethod
    def _read(path: Path) -> Macro:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except OSError as exc:
            raise MacroRepoError(f"Tidak bisa membaca {path.name}: {exc.strerror or exc}") from exc
        except json.JSONDecodeError as exc:
            raise MacroRepoError(
                f"File {path.name} rusak (baris {exc.lineno}, kolom {exc.colno}): {exc.msg}. "
                f"Coba pulihkan dari {path.name}{BACKUP_SUFFIX}.") from exc
        try:
            return Macro.from_dict(raw)
        except MacroFormatError as exc:
            raise MacroRepoError(f"Format macro tidak valid: {exc}") from exc

    def names(self, exclude_folder: str | None = None) -> set[str]:
        return {e.name.casefold() for e in self.list() if e.folder != exclude_folder}

    # ----------------------------------------------------------------- tulis
    def save(self, macro: Macro, folder: str) -> None:
        mf = self.macro_file(folder)
        mf.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(macro.to_dict(), ensure_ascii=False, indent=2)
        if mf.is_file():
            try:
                shutil.copy2(mf, mf.with_name(MACRO_FILE + BACKUP_SUFFIX))
            except OSError as exc:
                log.warning("Gagal membuat cadangan %s: %s", mf, exc)
        try:
            atomic_write_text(mf, text)
        except OSError as exc:
            raise MacroRepoError(f"Gagal menyimpan macro: {exc.strerror or exc}") from exc
        log.info("Macro '%s' disimpan (%d step).", macro.name, len(macro.steps))

    def _validate_new_name(self, name: str, exclude_folder: str | None = None) -> str:
        name = name.strip()
        if not name:
            raise MacroRepoError("Nama macro tidak boleh kosong.")
        if len(name) > 100:
            raise MacroRepoError("Nama macro maksimal 100 karakter.")
        if name.casefold() in self.names(exclude_folder):
            raise MacroRepoError(f"Macro bernama '{name}' sudah ada. Pakai nama lain.")
        return name

    def unique_folder(self, name: str) -> str:
        base = safe_folder_name(name)
        candidate, n = base, 2
        while (self.macros_dir / candidate).exists():
            candidate = f"{base} ({n})"
            n += 1
        return candidate

    def unique_name(self, name: str) -> str:
        existing = self.names()
        candidate, n = name, 2
        while candidate.casefold() in existing:
            candidate = f"{name} ({n})"
            n += 1
        return candidate

    def create(self, name: str, description: str = "") -> tuple[str, Macro]:
        name = self._validate_new_name(name)
        macro = Macro(name=name, description=description)
        folder = self.unique_folder(name)
        self.folder_path(folder).mkdir(parents=True)
        (self.folder_path(folder) / ASSETS_DIR).mkdir()
        self.save(macro, folder)
        return folder, macro

    def rename(self, folder: str, new_name: str) -> str:
        new_name = self._validate_new_name(new_name, exclude_folder=folder)
        macro = self.load(folder)
        macro.name = new_name
        new_folder = folder
        if safe_folder_name(new_name) != folder:
            new_folder = self.unique_folder(new_name)
            try:
                self.folder_path(folder).rename(self.folder_path(new_folder))
            except OSError as exc:
                raise MacroRepoError(
                    f"Gagal mengganti nama folder macro: {exc.strerror or exc}. "
                    "Pastikan tidak ada file macro yang sedang dibuka program lain.") from exc
        self.save(macro, new_folder)
        return new_folder

    def duplicate(self, folder: str, new_name: str | None = None) -> str:
        macro = self.load(folder)
        new_name = self._validate_new_name(new_name or self.unique_name(f"{macro.name} (salinan)"))
        new_folder = self.unique_folder(new_name)
        shutil.copytree(self.folder_path(folder), self.folder_path(new_folder),
                        ignore=shutil.ignore_patterns(MACRO_FILE + BACKUP_SUFFIX, HISTORY_FILE))
        old_id = macro.id
        macro.id = uuid.uuid4().hex
        macro.name = new_name
        self.save(macro, new_folder)
        self._copy_secrets(macro, old_id)
        return new_folder

    def delete(self, folder: str) -> Path:
        """Pindahkan folder macro ke backups (tidak dihapus permanen)."""
        src = self.folder_path(folder)
        if not src.is_dir():
            raise MacroRepoError(f"Macro '{folder}' tidak ditemukan.")
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        dst = self.backups_dir / f"terhapus_{folder}_{stamp}"
        try:
            shutil.move(str(src), str(dst))
        except OSError as exc:
            raise MacroRepoError(f"Gagal menghapus macro: {exc.strerror or exc}") from exc
        log.info("Macro '%s' dipindah ke %s", folder, dst)
        return dst

    # ------------------------------------------------------------ zip
    def export_zip(self, folder: str, zip_path: Path) -> None:
        src = self.folder_path(folder)
        if not (src / MACRO_FILE).is_file():
            raise MacroRepoError(f"Macro '{folder}' tidak ditemukan.")
        zip_path = Path(zip_path)
        tmp = zip_path.with_name(zip_path.name + ".tmp")
        try:
            with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for file in sorted(src.rglob("*")):
                    if not file.is_file() or file.name.endswith(BACKUP_SUFFIX) \
                            or file.relative_to(src).as_posix() == HISTORY_FILE:
                        continue
                    arcname = PurePosixPath(folder, *file.relative_to(src).parts)
                    zf.write(file, str(arcname))
            tmp.replace(zip_path)
        except OSError as exc:
            tmp.unlink(missing_ok=True)
            raise MacroRepoError(f"Gagal membuat ZIP: {exc.strerror or exc}") from exc
        log.info("Macro '%s' diekspor ke %s", folder, zip_path)

    def import_zip(self, zip_path: Path) -> str:
        zip_path = Path(zip_path)
        try:
            zf = zipfile.ZipFile(zip_path)
        except (OSError, zipfile.BadZipFile) as exc:
            raise MacroRepoError(f"File ZIP tidak bisa dibuka: {exc}") from exc
        with zf:
            infos = [i for i in zf.infolist() if not i.is_dir()]
            if len(infos) > MAX_ZIP_FILES:
                raise MacroRepoError("ZIP berisi terlalu banyak file.")
            if sum(i.file_size for i in infos) > MAX_ZIP_TOTAL_BYTES:
                raise MacroRepoError("Isi ZIP terlalu besar.")

            candidates = [PurePosixPath(i.filename) for i in infos
                          if PurePosixPath(i.filename).name == MACRO_FILE]
            if not candidates:
                raise MacroRepoError("ZIP tidak berisi macro.json, bukan export MacroFlow.")
            root = min(candidates, key=lambda p: len(p.parts)).parent

            members: list[tuple[zipfile.ZipInfo, PurePosixPath]] = []
            for info in infos:
                p = PurePosixPath(info.filename.replace("\\", "/"))
                if p.is_absolute() or ".." in p.parts or (p.parts and ":" in p.parts[0]):
                    raise MacroRepoError(f"ZIP berisi path berbahaya: {info.filename}")
                try:
                    rel = p.relative_to(root) if root.parts else p
                except ValueError:
                    continue  # file di luar folder macro diabaikan
                if rel.name.endswith(BACKUP_SUFFIX):
                    continue
                members.append((info, rel))

            macro_raw = zf.read(str(root / MACRO_FILE) if root.parts else MACRO_FILE)
            try:
                macro = Macro.from_dict(json.loads(macro_raw.decode("utf-8")))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise MacroRepoError(f"macro.json di dalam ZIP rusak: {exc}") from exc
            except MacroFormatError as exc:
                raise MacroRepoError(f"Format macro di dalam ZIP tidak valid: {exc}") from exc

            macro.name = self.unique_name(macro.name)
            existing_ids = set()
            for entry in self.list():
                if not entry.error:
                    try:
                        existing_ids.add(self.load(entry.folder).id)
                    except MacroRepoError:
                        pass
            if macro.id in existing_ids:
                macro.id = uuid.uuid4().hex
            # Nilai rahasia tidak pernah ikut di ZIP.
            for var in macro.variables.values():
                if var.get("secret"):
                    var["value"] = ""

            folder = self.unique_folder(macro.name)
            dest = self.folder_path(folder)
            dest.mkdir(parents=True)
            try:
                for info, rel in members:
                    if rel == PurePosixPath(MACRO_FILE):
                        continue
                    target = (dest / Path(*rel.parts)).resolve()
                    if dest.resolve() not in target.parents:
                        raise MacroRepoError(f"ZIP berisi path berbahaya: {info.filename}")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info) as src, open(target, "wb") as out:
                        shutil.copyfileobj(src, out)
                (dest / ASSETS_DIR).mkdir(exist_ok=True)
                self.save(macro, folder)
            except BaseException:
                shutil.rmtree(dest, ignore_errors=True)
                raise
        log.info("Macro '%s' diimpor dari %s", macro.name, zip_path)
        return folder

    # ------------------------------------------------------------ helper
    @staticmethod
    def _copy_secrets(macro: Macro, old_id: str) -> None:
        for name, var in macro.variables.items():
            if not var.get("secret"):
                continue
            try:
                variables.copy_secret(old_id, macro.id, name)
            except variables.SecretStoreError as exc:
                log.warning("Variabel rahasia '%s' tidak ikut tersalin: %s", name, exc)
