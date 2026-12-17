"""Akses UI Automation (UIA) lewat comtypes.

Objek ``UiaClient`` harus dibuat dan dipakai di SATU thread yang sama. Jangan
dipanggil dari thread hook mouse/keyboard: panggilan UIA bisa lambat jika
aplikasi target macet, dan Windows akan mencabut hook yang terlalu lama
merespons. Batas waktu transaksi UIA diatur supaya aplikasi yang macet tidak
menahan playback selamanya.
"""
from __future__ import annotations

from typing import Any

from app.storage.logger import get_logger

log = get_logger("uia")

TREE_SCOPE_SUBTREE = 7
TRANSACTION_TIMEOUT_MS = 3000
CONNECTION_TIMEOUT_MS = 2000
MAX_ELEMENTS = 50

Rect = tuple[int, int, int, int]  # left, top, right, bottom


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
            self._module = module
            try:
                # CUIAutomation8 (Windows 8+) mendukung batas waktu transaksi.
                self._iuia = comtypes.CoCreateInstance(
                    uia.CUIAutomation8._reg_clsid_, interface=uia.IUIAutomation2,
                    clsctx=comtypes.CLSCTX_INPROC_SERVER)
                self._iuia.TransactionTimeout = TRANSACTION_TIMEOUT_MS
                self._iuia.ConnectionTimeout = CONNECTION_TIMEOUT_MS
            except Exception:
                self._iuia = comtypes.CoCreateInstance(
                    uia.CUIAutomation._reg_clsid_, interface=uia.IUIAutomation,
                    clsctx=comtypes.CLSCTX_INPROC_SERVER)
            self._control_types = {
                getattr(module, n): n[len("UIA_"):-len("ControlTypeId")]
                for n in dir(module) if n.startswith("UIA_") and n.endswith("ControlTypeId")}
            self._control_ids = {name: cid for cid, name in self._control_types.items()}
        except Exception as exc:
            raise UiaError(f"UI Automation tidak bisa dipakai: {exc}") from exc

    @staticmethod
    def _rect(element: Any) -> Rect:
        r = element.CurrentBoundingRectangle
        return int(r.left), int(r.top), int(r.right), int(r.bottom)

    def _describe(self, element: Any) -> dict[str, Any]:
        info: dict[str, Any] = {
            "automation_id": str(element.CurrentAutomationId or ""),
            "name": str(element.CurrentName or ""),
            "control_type": self._control_types.get(int(element.CurrentControlType), ""),
            "is_password": bool(element.CurrentIsPassword),
        }
        try:
            info["rect"] = self._rect(element)
        except Exception:
            pass
        return info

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

    def find_elements(self, hwnd: int, automation_id: str = "", name: str = "",
                      control_type: str = "") -> list[Rect]:
        """Kotak layar semua elemen terlihat di jendela ``hwnd`` yang cocok.

        Dicocokkan dengan automation_id jika ada (lebih stabil), selain itu
        dengan name. control_type selalu ikut dicocokkan jika diketahui.
        Melempar UiaError jika UIA gagal dibaca.
        """
        m = self._module
        conds = []
        if automation_id:
            conds.append(self._iuia.CreatePropertyCondition(m.UIA_AutomationIdPropertyId,
                                                            automation_id))
        elif name:
            conds.append(self._iuia.CreatePropertyCondition(m.UIA_NamePropertyId, name))
        else:
            return []
        ctype_id = self._control_ids.get(control_type)
        if ctype_id is not None:
            conds.append(self._iuia.CreatePropertyCondition(m.UIA_ControlTypePropertyId,
                                                            ctype_id))
        cond = conds[0] if len(conds) == 1 else self._iuia.CreateAndCondition(*conds)
        try:
            root = self._iuia.ElementFromHandle(int(hwnd))
            found = root.FindAll(TREE_SCOPE_SUBTREE, cond)
        except Exception as exc:
            raise UiaError(f"elemen UIA tidak bisa dibaca ({exc})") from exc
        rects: list[Rect] = []
        if not found:
            return rects
        for i in range(min(int(found.Length), MAX_ELEMENTS)):
            try:
                element = found.GetElement(i)
                if element.CurrentIsOffscreen:
                    continue
                rect = self._rect(element)
            except Exception:
                continue
            if rect[2] > rect[0] and rect[3] > rect[1]:
                rects.append(rect)
        return rects
