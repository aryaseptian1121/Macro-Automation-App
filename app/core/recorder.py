"""Perekam aksi mouse dan keyboard.

Dua bagian:

``StepBuilder``
    Logika murni (tanpa hook/Windows) yang mengubah urutan event mentah
    menjadi daftar ``Step``: klik, dobel klik, drag, scroll, ketikan
    (digabung), tombol, kombinasi tombol, dan jeda antar aksi. Bisa dites
    tanpa menyentuh mouse/keyboard sungguhan.

``Recorder``
    Memasang hook global pynput. Callback hook hanya melakukan pekerjaan cepat
    (cek jendela MacroFlow sendiri, ambil potongan gambar SEBELUM klik
    diteruskan ke aplikasi), lalu mengirim event ke thread pemroses. Thread
    pemroses membaca info jendela dan elemen UIA, menyimpan PNG, lalu
    memberi makan ``StepBuilder``.
"""
from __future__ import annotations

import math
import queue
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from app.core.keys import MODIFIERS, combo_text, key_from_pynput
from app.core.schema import Step, new_step
from app.storage.logger import get_logger

log = get_logger("recorder")

TEXT_BREAK_S = 2.0       # jeda lebih lama dari ini memutus gabungan ketikan
KEY_REPEAT_MERGE_S = 1.0 # tombol sama berturut-turut digabung jadi "×N"
SCROLL_MERGE_S = 1.0
SCROLL_MERGE_PX = 12
MOVE_MIN_PX = 15
MOVE_MIN_S = 0.05
CROP_SIZE = 64           # potongan gambar sekitar titik klik (piksel)

PASSWORD_LABEL = ("⚠ Isi kolom password tidak direkam. Isi teks dengan variabel rahasia, "
                  "misalnya {{password}}, lalu aktifkan step ini.")

CLICK_TYPES = ("click", "double_click", "right_click")
TARGET_TYPES = CLICK_TYPES + ("drag", "scroll", "move")


@dataclass
class ClickContext:
    """Info target yang dikumpulkan saat tombol mouse ditekan."""
    window_title: str = ""
    window_process: str = ""
    window_class: str = ""
    win_left: int = 0
    win_top: int = 0
    has_window: bool = False
    uia: dict[str, Any] = field(default_factory=dict)
    image: str = ""                 # path relatif, misalnya assets/klik_ab12.png
    image_offset: tuple[int, int] = (0, 0)
    scale: float = 0.0              # skala layar di titik klik (1.0 = 100 %)


@dataclass
class RecEvent:
    kind: str          # down, up, scroll, move, key_down, key_up, resume
    t: float
    x: int = 0
    y: int = 0
    button: str = ""   # left, right, middle
    dx: int = 0
    dy: int = 0
    key: str = ""
    char: str = ""
    password: bool = False
    ctx: ClickContext | None = None


TASKBAR_CLASSES = ("Shell_TrayWnd", "Shell_SecondaryTrayWnd")


def _is_taskbar(params: dict[str, Any]) -> bool:
    cls = str(params.get("window_class", ""))
    if cls:
        return cls in TASKBAR_CLASSES
    return (str(params.get("window_process", "")).lower() == "explorer.exe"
            and not params.get("window_title"))


def _round_ms(seconds: float) -> int:
    return max(0, int(round(seconds * 100)) * 10)


class StepBuilder:
    def __init__(self, double_click_ms: int = 500, double_click_px: int = 4,
                 drag_px: int = 6, record_moves: bool = False,
                 default_timeout_s: float = 10.0) -> None:
        self.double_click_s = double_click_ms / 1000.0
        self.double_click_px = max(1, double_click_px)
        self.drag_px = drag_px
        self.record_moves = record_moves
        self.default_timeout_s = default_timeout_s
        self.steps: list[Step] = []
        self.password_skipped = 0
        self._last_end: float | None = None
        self._last_kind = ""
        self._downs: dict[str, RecEvent] = {}
        self._last_click: tuple[float, int, int] | None = None
        self._mods: set[str] = set()
        self._mod_used: set[str] = set()
        # Kombinasi yang modifier-nya masih ditahan: (step, modifier, tombol).
        # Tombol yang sama ditekan lagi tanpa melepas modifier = count + 1
        # (misalnya Alt ditahan lalu Tab 3x).
        self._combo: tuple[Step, frozenset[str], str] | None = None
        self._last_move: tuple[float, int, int] | None = None

    # ------------------------------------------------------------ util
    def _start_step(self, step: Step, t: float, kind: str) -> Step:
        if self.steps and self._last_end is not None:
            self.steps[-1].delay_after_ms += _round_ms(t - self._last_end)
        step.timeout_s = self.default_timeout_s if step.type in TARGET_TYPES else step.timeout_s
        self.steps.append(step)
        self._last_end = t
        self._last_kind = kind
        return step

    def _extend(self, t: float) -> None:
        self._last_end = t

    def _gap(self, t: float) -> float:
        return math.inf if self._last_end is None else t - self._last_end

    @staticmethod
    def _apply_target(step: Step, x: int, y: int, ctx: ClickContext | None) -> None:
        p = step.params
        p["pos"] = {"x": int(x), "y": int(y)}
        if ctx is None or not ctx.has_window:
            p["locator_order"] = ["absolute"]
            return
        p["rel_pos"] = {"x": int(x - ctx.win_left), "y": int(y - ctx.win_top)}
        p["window_title"] = ctx.window_title
        p["window_process"] = ctx.window_process
        p["window_class"] = ctx.window_class
        p["uia_automation_id"] = str(ctx.uia.get("automation_id", ""))
        p["uia_name"] = str(ctx.uia.get("name", ""))
        p["uia_control_type"] = str(ctx.uia.get("control_type", ""))
        rect = ctx.uia.get("rect")
        if (isinstance(rect, (tuple, list)) and len(rect) == 4
                and rect[0] <= x < rect[2] and rect[1] <= y < rect[3]):
            p["uia_offset"] = {"x": int(x - rect[0]), "y": int(y - rect[1])}
            p["uia_size"] = {"x": int(rect[2] - rect[0]), "y": int(rect[3] - rect[1])}
        if ctx.image:
            p["image"] = ctx.image
            p["image_offset"] = {"x": int(ctx.image_offset[0]), "y": int(ctx.image_offset[1])}
            if ctx.scale > 0:
                p["image_scale"] = round(float(ctx.scale), 3)

    # ------------------------------------------------------------ input
    def feed(self, ev: RecEvent) -> None:
        handler = getattr(self, f"_on_{ev.kind}", None)
        if handler is not None:
            handler(ev)

    def insert(self, step: Step, t: float) -> None:
        """Sisipkan step buatan (misalnya tunggu loading) di posisi rekaman sekarang.

        Waktu menunggu sebelum step ini TIDAK ditambahkan sebagai jeda step
        sebelumnya: step tunggu itulah yang menggantikan jeda tetap.
        """
        self.steps.append(step)
        self._last_end = t
        self._last_kind = "insert"
        self._last_click = None
        self._combo = None

    def _on_resume(self, ev: RecEvent) -> None:
        # Waktu selama dijeda tidak dihitung sebagai jeda antar aksi.
        if self._last_end is not None:
            self._last_end = ev.t
        self._downs.clear()

    def _on_down(self, ev: RecEvent) -> None:
        self._downs[ev.button] = ev

    def _on_up(self, ev: RecEvent) -> None:
        down = self._downs.pop(ev.button, None)
        if down is None:
            return
        dist = math.hypot(ev.x - down.x, ev.y - down.y)
        if dist > self.drag_px:
            step = new_step("drag")
            self._apply_target(step, down.x, down.y, down.ctx)
            step.params["end_pos"] = {"x": int(ev.x), "y": int(ev.y)}
            if down.ctx is not None and down.ctx.has_window:
                step.params["end_rel_pos"] = {"x": int(ev.x - down.ctx.win_left),
                                              "y": int(ev.y - down.ctx.win_top)}
            step.params["button"] = ev.button
            step.params["duration_ms"] = max(50, _round_ms(ev.t - down.t))
            self._start_step(step, down.t, "drag")
            self._extend(ev.t)
            self._last_click = None
            return

        if ev.button == "left" and self._is_double_click(down):
            last = self.steps[-1]
            last.type = "double_click"
            last.params.pop("button", None)
            self._extend(ev.t)
            self._last_click = None
            return

        if ev.button == "right":
            step = new_step("right_click")
        else:
            step = new_step("click")
            step.params["button"] = ev.button
        self._apply_target(step, down.x, down.y, down.ctx)
        self._start_step(step, down.t, "click")
        self._extend(ev.t)
        self._last_click = (down.t, down.x, down.y) if ev.button == "left" else None

    def _is_double_click(self, down: RecEvent) -> bool:
        if self._last_click is None or not self.steps or self._last_kind != "click":
            return False
        last = self.steps[-1]
        if last.type != "click" or last.params.get("button", "left") != "left":
            return False
        t0, x0, y0 = self._last_click
        return (down.t - t0 <= self.double_click_s
                and abs(down.x - x0) <= self.double_click_px
                and abs(down.y - y0) <= self.double_click_px)

    def _on_scroll(self, ev: RecEvent) -> None:
        if self.steps and self._last_kind == "scroll" and self._gap(ev.t) <= SCROLL_MERGE_S:
            last = self.steps[-1]
            pos = last.params.get("pos", {})
            if (abs(pos.get("x", 0) - ev.x) <= SCROLL_MERGE_PX
                    and abs(pos.get("y", 0) - ev.y) <= SCROLL_MERGE_PX):
                last.params["dx"] = int(last.params.get("dx", 0)) + ev.dx
                last.params["dy"] = int(last.params.get("dy", 0)) + ev.dy
                self._extend(ev.t)
                return
        step = new_step("scroll")
        self._apply_target(step, ev.x, ev.y, ev.ctx)
        step.params["dx"] = ev.dx
        step.params["dy"] = ev.dy
        self._start_step(step, ev.t, "scroll")
        self._last_click = None

    def _on_move(self, ev: RecEvent) -> None:
        if not self.record_moves or self._downs:
            return
        if self._last_move is not None:
            t0, x0, y0 = self._last_move
            if ev.t - t0 < MOVE_MIN_S or math.hypot(ev.x - x0, ev.y - y0) < MOVE_MIN_PX:
                return
        self._last_move = (ev.t, ev.x, ev.y)
        step = new_step("move")
        self._apply_target(step, ev.x, ev.y, None)
        self._start_step(step, ev.t, "move")

    def _on_key_down(self, ev: RecEvent) -> None:
        key = ev.key
        if not key:
            return
        if key in MODIFIERS:
            if key not in self._mods:
                self._mods.add(key)
                self._mod_used.discard(key)
            return
        self._last_click = None
        combo_mods = self._mods - {"shift"}
        if combo_mods or (self._mods and not ev.char):
            self._mod_used |= self._mods
            mods = frozenset(self._mods)
            if (self._combo is not None and self.steps and self.steps[-1] is self._combo[0]
                    and self._combo[1] == mods and self._combo[2] == key):
                combo_step = self._combo[0]
                combo_step.params["count"] = int(combo_step.params.get("count", 1)) + 1
                self._extend(ev.t)
                return
            step = new_step("hotkey")
            step.params["keys"] = combo_text(sorted(self._mods) + [key])
            step.params["count"] = 1
            self._start_step(step, ev.t, "hotkey")
            self._combo = (step, mods, key)
            return
        if ev.char and key not in ("enter", "tab"):
            self._mod_used |= self._mods
            self._add_char(ev)
            return
        if key == "backspace" and self._last_kind == "text" and self.steps \
                and self._gap(ev.t) <= TEXT_BREAK_S:
            last = self.steps[-1]
            text = str(last.params.get("text", ""))
            if text:
                last.params["text"] = text[:-1]
                if not last.params["text"]:
                    self.steps.pop()
                    self._last_kind = ""
                self._extend(ev.t)
                return
        self._press_key(key, ev.t)

    def _add_char(self, ev: RecEvent) -> None:
        kind = "password" if ev.password else "text"
        if self.steps and self._last_kind == kind and self._gap(ev.t) <= TEXT_BREAK_S:
            if kind == "text":
                self.steps[-1].params["text"] = str(self.steps[-1].params.get("text", "")) + ev.char
            else:
                self.password_skipped += 1
            self._extend(ev.t)
            return
        step = new_step("type_text")
        if kind == "password":
            step.enabled = False
            step.label = PASSWORD_LABEL
            self.password_skipped += 1
        else:
            step.params["text"] = ev.char
        self._start_step(step, ev.t, kind)

    def _press_key(self, key: str, t: float) -> None:
        if (self.steps and self._last_kind == "key" and self._gap(t) <= KEY_REPEAT_MERGE_S
                and self.steps[-1].params.get("key") == key):
            self.steps[-1].params["count"] = int(self.steps[-1].params.get("count", 1)) + 1
            self._extend(t)
            return
        step = new_step("press_key")
        step.params["key"] = key
        step.params["count"] = 1
        self._start_step(step, t, "key")

    def _on_key_up(self, ev: RecEvent) -> None:
        key = ev.key
        if key in MODIFIERS and key in self._mods:
            self._mods.discard(key)
            self._combo = None
            # Alt atau Win ditekan sendirian (misalnya membuka menu Start).
            if key in ("alt", "win") and key not in self._mod_used:
                self._press_key(key, ev.t)
            self._mod_used.discard(key)

    # ------------------------------------------------------------ hasil
    def finish(self, trim_taskbar_clicks: bool = False) -> list[Step]:
        """Daftar step hasil rekaman.

        ``trim_taskbar_clicks`` membuang klik di akhir rekaman yang jatuh di
        taskbar Windows, misalnya klik untuk memunculkan jendela MacroFlow
        lalu menekan Stop.
        """
        steps = list(self.steps)
        if trim_taskbar_clicks:
            while steps and steps[-1].type in CLICK_TYPES and _is_taskbar(steps[-1].params):
                steps.pop()
        if steps:
            steps[-1].delay_after_ms = 0
        return steps


# ---------------------------------------------------------------------------
# Perekam sungguhan (hook global)
# ---------------------------------------------------------------------------

class Recorder:
    """Rekam mouse dan keyboard ke daftar Step.

    ``on_count`` dipanggil dari thread pemroses setiap kali jumlah step berubah.
    """

    def __init__(self, assets_dir: Path, ignore_keys: set[str] | None = None,
                 record_moves: bool = False, default_timeout_s: float = 10.0,
                 on_count: Callable[[int], None] | None = None) -> None:
        from app.core import winapi

        self._winapi = winapi
        self.assets_dir = Path(assets_dir)
        self.ignore_keys = {k.lower() for k in (ignore_keys or set())}
        self.on_count = on_count
        dbl_w, dbl_h = winapi.double_click_size()
        self.builder = StepBuilder(double_click_ms=winapi.double_click_time_ms(),
                                   double_click_px=max(dbl_w, dbl_h),
                                   record_moves=record_moves,
                                   default_timeout_s=default_timeout_s)
        self.saved_images: list[Path] = []
        self._queue: queue.Queue[RecEvent | tuple | None] = queue.Queue()
        self._paused = threading.Event()
        self._ignored_buttons: set[str] = set()
        self._mouse = None
        self._keyboard = None
        self._worker: threading.Thread | None = None
        self._local = threading.local()
        self._uia = None
        self._uia_failed = False
        self._pw_cache: tuple[float, int, bool] = (0.0, 0, False)
        # Tanda pengulangan (F7): step pembuka blok + info jendela/sel tiap step.
        self._loop_step: Step | None = None
        self._loop_windows: dict[str, Any] = {}
        self._loop_cells: dict[str, Any] = {}
        self._loop_seen: set[str] = set()
        self.loop_result: dict[str, int] | None = None
        self.running = False

    # --------------------------------------------------------------- kontrol
    def start(self) -> None:
        from pynput import keyboard, mouse

        self.assets_dir.mkdir(parents=True, exist_ok=True)
        self._worker = threading.Thread(target=self._process_loop, name="perekam",
                                        daemon=True)
        self._worker.start()
        self._mouse = mouse.Listener(on_click=self._on_click, on_scroll=self._on_scroll,
                                     on_move=self._on_move)
        self._keyboard = keyboard.Listener(on_press=self._on_press,
                                           on_release=self._on_release)
        for listener in (self._mouse, self._keyboard):
            listener.daemon = True
            listener.start()
            listener.wait()
        self.running = True
        log.info("Perekaman dimulai.")

    def pause(self) -> None:
        self._paused.set()

    def insert_step(self, step: Step) -> None:
        """Thread-safe: step disisipkan sesuai urutan event yang sudah masuk."""
        self._queue.put(("insert", step, time.monotonic()))

    def begin_loop(self, step: Step) -> None:
        """F7 pertama: step pembuka ``excel_for_each_cell`` disisipkan di sini."""
        self._queue.put(("loop_begin", step, time.monotonic()))

    def end_loop(self, options: dict[str, Any] | None, end_window: Any = None) -> None:
        """F7 kedua: rapikan putaran lalu tutup blok. ``options`` None = batal."""
        self._queue.put(("loop_end", options, time.monotonic(), end_window))

    @property
    def loop_active(self) -> bool:
        return self._loop_step is not None

    def resume(self) -> None:
        if self._paused.is_set():
            self._paused.clear()
            self._queue.put(RecEvent("resume", time.monotonic()))

    @property
    def paused(self) -> bool:
        return self._paused.is_set()

    def stop(self, trim_taskbar_clicks: bool = False) -> list[Step]:
        for listener in (self._mouse, self._keyboard):
            if listener is not None:
                listener.stop()
        self._mouse = self._keyboard = None
        self._queue.put(None)
        if self._worker is not None:
            self._worker.join(timeout=10)
            self._worker = None
        self.running = False
        if self._loop_step is not None:
            log.warning("Rekaman berhenti sebelum F7 kedua; tanda pengulangan dibatalkan, "
                        "langkah tetap disimpan sebagai step biasa.")
            self._cancel_loop()
        steps = self.builder.finish(trim_taskbar_clicks)
        used = {str(s.params.get("image", "")) for s in steps}
        for path in self.saved_images:
            if f"assets/{path.name}" not in used:
                try:
                    path.unlink()
                except OSError:
                    pass
        if self.builder.password_skipped:
            log.warning("%d ketikan di kolom password tidak direkam. Pakai variabel rahasia.",
                        self.builder.password_skipped)
        log.info("Perekaman selesai: %d step.", len(steps))
        return steps

    # ------------------------------------------------- callback hook (cepat!)
    def _grab_crop(self, x: int, y: int) -> tuple[bytes, tuple[int, int], tuple[int, int]] | None:
        try:
            import mss

            sct = getattr(self._local, "sct", None)
            if sct is None:
                sct = mss.MSS()
                self._local.sct = sct
            vl, vt, vw, vh = self._winapi.virtual_screen()
            half = CROP_SIZE // 2
            left = max(vl, min(x - half, vl + vw - CROP_SIZE))
            top = max(vt, min(y - half, vt + vh - CROP_SIZE))
            shot = sct.grab({"left": left, "top": top, "width": CROP_SIZE, "height": CROP_SIZE})
            return shot.rgb, shot.size, (x - left, y - top)
        except Exception as exc:
            log.debug("Potongan gambar gagal diambil: %s", exc)
            return None

    def _on_click(self, x, y, button, pressed, injected=False) -> None:
        if injected or self._paused.is_set():
            return
        name = getattr(button, "name", "")
        if name not in ("left", "right", "middle"):
            return
        t = time.monotonic()
        if pressed:
            hwnd = self._winapi.window_from_point(x, y)
            if self._winapi.is_own_window(hwnd):
                self._ignored_buttons.add(name)
                return
            crop = self._grab_crop(x, y)  # sebelum aplikasi menerima klik
            self._queue.put(("down", RecEvent("down", t, x=x, y=y, button=name), hwnd, crop))
        else:
            if name in self._ignored_buttons:
                self._ignored_buttons.discard(name)
                return
            self._queue.put(RecEvent("up", t, x=x, y=y, button=name))

    def _on_scroll(self, x, y, dx, dy, injected=False) -> None:
        if injected or self._paused.is_set():
            return
        hwnd = self._winapi.window_from_point(x, y)
        if self._winapi.is_own_window(hwnd):
            return
        self._queue.put(("scroll", RecEvent("scroll", time.monotonic(), x=x, y=y,
                                            dx=int(dx), dy=int(dy)), hwnd, None))

    def _on_move(self, x, y, injected=False) -> None:
        if injected or self._paused.is_set() or not self.builder.record_moves:
            return
        self._queue.put(RecEvent("move", time.monotonic(), x=x, y=y))

    def _on_press(self, key, injected=False) -> None:
        if injected:
            return
        name, char = key_from_pynput(key)
        if not name or name in self.ignore_keys or self._paused.is_set():
            return
        if name not in MODIFIERS and self._winapi.is_own_window(self._winapi.foreground_window()):
            return
        self._queue.put(("key", RecEvent("key_down", time.monotonic(), key=name, char=char)))

    def _on_release(self, key, injected=False) -> None:
        if injected:
            return
        name, _ = key_from_pynput(key)
        if name in MODIFIERS:  # selalu diteruskan supaya status modifier tidak tersangkut
            self._queue.put(RecEvent("key_up", time.monotonic(), key=name))

    # -------------------------------------------------- thread pemroses
    def _uia_client(self):
        if self._uia is None and not self._uia_failed:
            from app.core.uia import UiaClient, UiaError
            try:
                self._uia = UiaClient()
            except UiaError as exc:
                self._uia_failed = True
                log.warning("%s Info elemen UIA tidak direkam.", exc)
        return self._uia

    def _context(self, hwnd: int, x: int, y: int, crop) -> ClickContext:
        ctx = ClickContext()
        info = self._winapi.window_info(hwnd) if hwnd else None
        if info is not None:
            ctx.has_window = True
            ctx.window_title = info.title
            ctx.window_process = info.process
            ctx.window_class = info.class_name
            ctx.win_left, ctx.win_top = info.left, info.top
        client = self._uia_client()
        if client is not None:
            ctx.uia = client.element_at(x, y)
        if crop is not None:
            rgb, size, offset = crop
            try:
                import mss.tools

                name = f"klik_{uuid.uuid4().hex[:10]}.png"
                path = self.assets_dir / name
                mss.tools.to_png(rgb, size, output=str(path))
                self.saved_images.append(path)
                ctx.image = f"assets/{name}"
                ctx.image_offset = offset
                ctx.scale = self._winapi.scale_at(x, y)
            except Exception as exc:
                log.warning("Gambar klik tidak tersimpan: %s", exc)
        return ctx

    def _is_password_focus(self) -> bool:
        now = time.monotonic()
        hwnd = self._winapi.foreground_window()
        t0, h0, value = self._pw_cache
        if now - t0 < 1.0 and h0 == hwnd:
            return value
        client = self._uia_client()
        value = client.focused_is_password() if client is not None else False
        self._pw_cache = (now, hwnd, value)
        return value

    # ------------------------------------------------ pengulangan (F7)
    def _loop_begin(self, step: Step, t: float) -> None:
        if self._loop_step is not None:
            return
        self.builder.insert(step, t)
        self._loop_step = step
        self._loop_windows.clear()
        self._loop_cells.clear()
        self._loop_seen = {s.id for s in self.builder.steps}

    def _loop_index(self) -> int:
        for i, s in enumerate(self.builder.steps):
            if s is self._loop_step:
                return i
        return -1

    def _cancel_loop(self) -> None:
        idx = self._loop_index()
        if idx >= 0:
            del self.builder.steps[idx]
        self._loop_step = None

    def _loop_end(self, options: dict[str, Any] | None, t: float, end_window: Any) -> None:
        from app.core.loop_record import WinRef, apply_loop_options, tidy_block
        from app.core.schema import new_step

        loop = self._loop_step
        if loop is None:
            return
        if options is None:
            self._cancel_loop()
            log.info("Tanda pengulangan dibatalkan.")
            return
        idx = self._loop_index()
        if idx < 0:
            self._loop_step = None
            return
        block = self.builder.steps[idx + 1:]
        apply_loop_options(loop, options)
        loop.delay_after_ms = 0   # waktu antara F7 dan aksi pertama bukan jeda sungguhan
        new_block, stats = tidy_block(
            block, self._loop_windows, self._loop_cells,
            end_window if isinstance(end_window, WinRef) else WinRef(),
            loop_book=str(options.get("book", "")), loop_sheet=str(loop.params.get("sheet", "")),
            loop_path=str(loop.params.get("path", "")),
            variable=str(loop.params.get("variable", "sel")) or "sel")
        self.builder.steps[idx + 1:] = new_block
        end = new_step("end")
        self.builder.insert(end, t)
        self._loop_step = None
        stats["steps"] = len(new_block)
        self.loop_result = stats
        log.info("Pengulangan ditandai: %d step di dalam blok (%d Ctrl+C → baca sel, "
                 "%d Alt+Tab → pindah jendela).", len(new_block), stats["copy"],
                 stats["switch"])

    def _foreground_ref(self) -> Any:
        from app.core.loop_record import WinRef
        try:
            hwnd = self._winapi.foreground_window()
            if not hwnd or self._winapi.is_own_window(hwnd):
                return WinRef()
            info = self._winapi.window_info(hwnd)
        except Exception:
            return WinRef()
        if info is None:
            return WinRef()
        return WinRef(info.title, info.process)

    def _note_loop_steps(self) -> None:
        """Catat jendela aktif (dan sel Excel untuk Ctrl+C) untuk step baru di putaran."""
        from app.core.loop_record import CellRef, is_copy
        for step in self.builder.steps:
            if step.id in self._loop_seen:
                continue
            self._loop_seen.add(step.id)
            win = self._foreground_ref()
            self._loop_windows[step.id] = win
            if is_copy(step) and win.process.casefold() == "excel.exe":
                from app.core.excel import active_cell
                cell = active_cell()
                if cell is not None:
                    self._loop_cells[step.id] = CellRef(cell.book, cell.sheet, cell.address,
                                                        cell.path)
                else:
                    log.warning("Sel aktif Excel tidak terbaca saat Ctrl+C; step Ctrl+C "
                                "dibiarkan apa adanya.")

    def _process_loop(self) -> None:
        count = 0
        while True:
            item = self._queue.get()
            if item is None:
                break
            try:
                if isinstance(item, tuple) and item[0] in ("insert", "loop_begin", "loop_end"):
                    if item[0] == "insert":
                        self.builder.insert(item[1], item[2])
                    elif item[0] == "loop_begin":
                        self._loop_begin(item[1], item[2])
                    else:
                        self._loop_end(item[1], item[2], item[3])
                    if self.on_count is not None:
                        count = len(self.builder.steps)
                        self.on_count(count)
                    continue
                if isinstance(item, tuple):
                    tag = item[0]
                    if tag in ("down", "scroll"):
                        _, ev, hwnd, crop = item
                        ev.ctx = self._context(hwnd, ev.x, ev.y, crop if tag == "down" else None)
                    else:
                        ev = item[1]
                        if ev.char:
                            ev.password = self._is_password_focus()
                else:
                    ev = item
                self.builder.feed(ev)
                if self._loop_step is not None:
                    self._note_loop_steps()
            except Exception:
                log.exception("Event rekaman gagal diproses")
                continue
            if self.on_count is not None and len(self.builder.steps) != count:
                count = len(self.builder.steps)
                self.on_count(count)
