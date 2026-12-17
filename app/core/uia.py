"""Akses UI Automation (UIA) lewat comtypes.

Objek ``UiaClient`` harus dibuat dan dipakai di SATU thread yang sama (thread
itu diinisialisasi sebagai COM multithreaded apartment). Jangan dipanggil dari
thread hook mouse/keyboard: panggilan UIA bisa lambat jika aplikasi target
macet, dan Windows akan mencabut hook yang terlalu lama merespons.
"""
from __future__ import annotations

from typing import Any

from app.storage.logger import get_logger

log = get_logger("uia")


class UiaError(Exception):
    """UIA tidak tersedia atau gagal dibaca."""


class UiaClient:
    def __init__(self) -> None:
        try:
            import comtypes
            import comtypes.client

            try:
                comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
            except OSError:
                pass  # thread sudah diinisialisasi COM sebelumnya
            module = comtypes.client.GetModule("UIAutomationCore.dll")
            from comtypes.gen import UIAutomationClient as uia  # type: ignore

            self._uia = uia
            self._iuia = comtypes.CoCreateInstance(
                uia.CUIAutomation._reg_clsid_, interface=uia.IUIAutomation,
                clsctx=comtypes.CLSCTX_INPROC_SERVER)
            self._control_types = {
                getattr(module, n): n[len("UIA_"):-len("ControlTypeId")]
                for n in dir(module) if n.startswith("UIA_") and n.endswith("ControlTypeId")}
        except Exception as exc:
            raise UiaError(f"UI Automation tidak bisa dipakai: {exc}") from exc

    def _describe(self, element: Any) -> dict[str, Any]:
        return {
            "automation_id": str(element.CurrentAutomationId or ""),
            "name": str(element.CurrentName or ""),
            "control_type": self._control_types.get(int(element.CurrentControlType), ""),
            "is_password": bool(element.CurrentIsPassword),
        }

    def element_at(self, x: int, y: int) -> dict[str, Any]:
        """Info elemen UIA di titik layar. Dict kosong jika gagal."""
        try:
            element = self._iuia.ElementFromPoint(self._uia.tagPOINT(int(x), int(y)))
            return self._describe(element) if element else {}
        except Exception as exc:
            log.debug("UIA di (%s, %s) gagal dibaca: %s", x, y, exc)
            return {}

    def focused_is_password(self) -> bool:
        try:
            element = self._iuia.GetFocusedElement()
            return bool(element and element.CurrentIsPassword)
        except Exception as exc:
            log.debug("Elemen fokus UIA gagal dibaca: %s", exc)
            return False
