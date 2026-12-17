"""Variabel macro, termasuk variabel rahasia di Windows Credential Manager.

Nilai variabel rahasia TIDAK PERNAH ditulis ke file macro. Yang disimpan di
JSON hanya ``{"value": "", "secret": true}``; nilainya ada di Credential
Manager dengan nama target ``MacroFlow/<id macro>/<nama variabel>``.
"""
from __future__ import annotations

import re
import sys

CRED_PREFIX = "MacroFlow"
_ERROR_NOT_FOUND = 1168


class SecretStoreError(Exception):
    """Gagal mengakses Windows Credential Manager."""


def secret_target(macro_id: str, name: str) -> str:
    return f"{CRED_PREFIX}/{macro_id}/{name}"


def _win32cred():
    if sys.platform != "win32":
        raise SecretStoreError("Variabel rahasia hanya didukung di Windows.")
    try:
        import win32cred  # type: ignore[import-not-found]
    except ImportError as exc:  # pragma: no cover - pywin32 wajib terpasang
        raise SecretStoreError("pywin32 belum terpasang.") from exc
    return win32cred


def set_secret(macro_id: str, name: str, value: str) -> None:
    win32cred = _win32cred()
    credential = {
        "Type": win32cred.CRED_TYPE_GENERIC,
        "TargetName": secret_target(macro_id, name),
        "UserName": CRED_PREFIX,
        "CredentialBlob": value,
        "Comment": "Variabel rahasia MacroFlow",
        "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
    }
    try:
        win32cred.CredWrite(credential, 0)
    except Exception as exc:
        raise SecretStoreError(f"Gagal menyimpan variabel rahasia '{name}': {exc}") from exc


def get_secret(macro_id: str, name: str) -> str | None:
    """Ambil nilai rahasia. None jika belum pernah diisi."""
    win32cred = _win32cred()
    try:
        cred = win32cred.CredRead(secret_target(macro_id, name),
                                  win32cred.CRED_TYPE_GENERIC, 0)
    except Exception as exc:
        if getattr(exc, "winerror", None) == _ERROR_NOT_FOUND:
            return None
        raise SecretStoreError(f"Gagal membaca variabel rahasia '{name}': {exc}") from exc
    blob = cred.get("CredentialBlob") or b""
    if isinstance(blob, str):
        return blob
    return bytes(blob).decode("utf-16-le")


def delete_secret(macro_id: str, name: str) -> None:
    win32cred = _win32cred()
    try:
        win32cred.CredDelete(secret_target(macro_id, name), win32cred.CRED_TYPE_GENERIC, 0)
    except Exception as exc:
        if getattr(exc, "winerror", None) == _ERROR_NOT_FOUND:
            return
        raise SecretStoreError(f"Gagal menghapus variabel rahasia '{name}': {exc}") from exc


def copy_secret(src_macro_id: str, dst_macro_id: str, name: str) -> bool:
    """Salin rahasia antar macro. True jika ada nilai yang disalin."""
    value = get_secret(src_macro_id, name)
    if value is None:
        return False
    set_secret(dst_macro_id, name, value)
    return True


# Nama variabel boleh berisi spasi dan tanda baca (misalnya {{No Resi}} dari
# header Excel), asal diawali huruf atau garis bawah.
PLACEHOLDER_RE = re.compile(r"\{\{\s*([^\W\d][^{}\n]*?)\s*\}\}")


class VariableError(Exception):
    """Variabel yang dipakai belum ada atau belum diisi."""


class VariableStore:
    """Nilai variabel selama macro berjalan.

    Variabel rahasia baru dibaca dari Credential Manager saat pertama kali
    dipakai, dan nilainya tidak pernah ditulis ke log.
    """

    def __init__(self, macro_id: str, definitions: dict[str, dict]) -> None:
        self.macro_id = macro_id
        self.values: dict[str, str] = {}
        self.secret_names: set[str] = set()
        for name, data in definitions.items():
            if data.get("secret"):
                self.secret_names.add(name)
            else:
                self.values[name] = str(data.get("value", ""))

    def get(self, name: str) -> str:
        if name in self.values:
            return self.values[name]
        if name in self.secret_names:
            value = get_secret(self.macro_id, name)
            if value is None:
                raise VariableError(
                    f"Variabel rahasia '{name}' belum diisi. Isi lewat tab Macro → Variabel.")
            self.values[name] = value
            return value
        raise VariableError(f"Variabel '{name}' belum dibuat. Tambahkan di tab Macro → Variabel.")

    def set(self, name: str, value: str) -> None:
        self.values[name] = str(value)

    def render(self, text: str) -> str:
        return PLACEHOLDER_RE.sub(lambda m: self.get(m.group(1)), str(text))

    def uses_secret(self, text: str) -> bool:
        return any(m.group(1) in self.secret_names for m in PLACEHOLDER_RE.finditer(str(text)))


def rename_secret(macro_id: str, old_name: str, new_name: str) -> None:
    value = get_secret(macro_id, old_name)
    if value is not None:
        set_secret(macro_id, new_name, value)
        delete_secret(macro_id, old_name)
