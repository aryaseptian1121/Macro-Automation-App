"""Model data macro MacroFlow: format JSON, definisi jenis step, dan validasi.

Modul ini murni logika (tanpa Qt) supaya bisa dites dan dipakai oleh UI,
recorder, maupun player.

Struktur blok
-------------
Daftar step disimpan datar (flat). Step pembuka blok (``if_else``,
``if_text_exists``, ``loop``, ``repeat_until``, ``excel_for_each_row``,
``excel_for_each_cell``,
``block``) ditutup oleh step ``end``. Step ``else`` boleh muncul satu kali di
dalam blok ``if_else`` atau ``if_text_exists``. Step ``block`` adalah blok
bernama yang dilewati saat jalan normal, dan hanya dijalankan oleh
``on_error = "jalankan_blok"`` lewat field ``on_error_block``.
"""
from __future__ import annotations

import copy
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

SCHEMA_VERSION = 1


class MacroFormatError(Exception):
    """File atau data macro tidak sesuai format."""


# ---------------------------------------------------------------------------
# Pilihan-pilihan yang dipakai banyak step
# ---------------------------------------------------------------------------

ON_ERROR_CHOICES: tuple[tuple[str, str], ...] = (
    ("stop", "Hentikan macro"),
    ("skip", "Lewati step ini"),
    ("retry", "Ulangi step"),
    ("jalankan_blok", "Jalankan blok error"),
)
ON_ERROR_VALUES = tuple(v for v, _ in ON_ERROR_CHOICES)

LOCATOR_CHOICES: tuple[tuple[str, str], ...] = (
    ("uia", "Elemen UIA"),
    ("image", "Gambar template"),
    ("ocr", "Teks OCR"),
    ("relative", "Koordinat relatif jendela"),
    ("absolute", "Koordinat layar absolut"),
)
DEFAULT_LOCATOR_ORDER = ["uia", "image", "ocr", "relative"]

TEXT_MATCH_CHOICES: tuple[tuple[str, str], ...] = (
    ("persis", "Persis sama"),
    ("mengandung", "Mengandung"),
    ("mirip", "Mirip (toleran salah baca)"),
)

WINDOW_MATCH_CHOICES: tuple[tuple[str, str], ...] = (
    ("mengandung", "Judul mengandung"),
    ("persis", "Judul persis sama"),
    ("regex", "Pola regex"),
)

MOUSE_BUTTON_CHOICES: tuple[tuple[str, str], ...] = (
    ("left", "Kiri"),
    ("right", "Kanan"),
    ("middle", "Tengah"),
)

COMPARE_CHOICES: tuple[tuple[str, str], ...] = (
    ("==", "sama dengan"),
    ("!=", "tidak sama dengan"),
    (">", "lebih besar dari"),
    (">=", "lebih besar atau sama dengan"),
    ("<", "lebih kecil dari"),
    ("<=", "lebih kecil atau sama dengan"),
    ("mengandung", "mengandung"),
    ("tidak_mengandung", "tidak mengandung"),
    ("kosong", "kosong"),
    ("tidak_kosong", "tidak kosong"),
)

EXCEL_MODE_CHOICES: tuple[tuple[str, str], ...] = (
    ("auto", "Otomatis (COM jika file sedang terbuka)"),
    ("openpyxl", "File tertutup (openpyxl)"),
    ("com", "Excel yang sedang terbuka (COM)"),
)

CELL_DIRECTION_CHOICES: tuple[tuple[str, str], ...] = (
    ("bawah", "Ke bawah (A2, A3, A4…)"),
    ("samping", "Ke samping (A2, B2, C2…)"),
)

CELL_STOP_CHOICES: tuple[tuple[str, str], ...] = (
    ("kosong", "Sampai ketemu sel kosong"),
    ("sampai", "Sampai baris/kolom tertentu"),
    ("jumlah", "Sejumlah putaran"),
)

MESSAGE_KIND_CHOICES: tuple[tuple[str, str], ...] = (
    ("info", "Informasi"),
    ("peringatan", "Peringatan"),
    ("tanya", "Pertanyaan Ya/Tidak"),
)

FILE_CONDITION_CHOICES: tuple[tuple[str, str], ...] = (
    ("ada", "File muncul"),
    ("hilang", "File hilang"),
)

WINDOW_CONDITION_CHOICES: tuple[tuple[str, str], ...] = (
    ("muncul", "Jendela muncul"),
    ("aktif", "Jendela aktif (di depan)"),
    ("hilang", "Jendela tertutup"),
)

# ---------------------------------------------------------------------------
# Definisi parameter dan jenis step
# ---------------------------------------------------------------------------

PARAM_KINDS = (
    "str",       # satu baris teks
    "text",      # teks banyak baris
    "int",
    "float",
    "bool",
    "choice",    # salah satu dari choices
    "file",      # path file
    "image",     # path PNG relatif ke folder macro
    "point",     # {"x": int, "y": int}
    "rect",      # {"x", "y", "w", "h"}; w/h 0 berarti seluruh layar
    "locators",  # list urutan locator
    "color",     # "#RRGGBB"
)


@dataclass(frozen=True)
class ParamSpec:
    key: str
    label: str
    kind: str
    default: Any = None
    choices: tuple[tuple[str, str], ...] = ()
    help: str = ""
    minimum: float | None = None
    maximum: float | None = None
    group: str = "Parameter"

    def default_value(self) -> Any:
        return copy.deepcopy(self.default)


@dataclass(frozen=True)
class StepType:
    type: str
    category: str
    label: str
    description: str
    params: tuple[ParamSpec, ...] = ()
    opens_block: bool = False
    allows_else: bool = False
    structural: bool = False
    default_timeout_s: float = 10.0

    def param(self, key: str) -> ParamSpec | None:
        for spec in self.params:
            if spec.key == key:
                return spec
        return None

    def default_params(self) -> dict[str, Any]:
        return {spec.key: spec.default_value() for spec in self.params}


def _point(x: int = 0, y: int = 0) -> dict[str, int]:
    return {"x": x, "y": y}


def _rect() -> dict[str, int]:
    return {"x": 0, "y": 0, "w": 0, "h": 0}


P = ParamSpec

TARGET_PARAMS: tuple[ParamSpec, ...] = (
    P("pos", "Posisi layar", "point", _point(), group="Target",
      help="Koordinat layar saat direkam. Bisa negatif pada multi monitor."),
    P("rel_pos", "Posisi relatif jendela", "point", _point(), group="Target",
      help="Koordinat terhadap pojok kiri atas jendela target."),
    P("window_title", "Judul jendela", "str", "", group="Target"),
    P("window_process", "Proses jendela", "str", "", group="Target",
      help="Nama file proses, misalnya notepad.exe."),
    P("window_class", "Kelas jendela", "str", "", group="Target",
      help="Nama kelas Windows, misalnya Shell_TrayWnd untuk taskbar. Berguna untuk "
           "jendela tanpa judul."),
    P("uia_automation_id", "UIA automation_id", "str", "", group="Target"),
    P("uia_name", "UIA name", "str", "", group="Target"),
    P("uia_control_type", "UIA control_type", "str", "", group="Target"),
    P("uia_offset", "Offset klik di elemen UIA", "point", _point(), group="Target",
      help="Titik klik dihitung dari pojok kiri atas elemen saat direkam."),
    P("uia_size", "Ukuran elemen UIA (lebar, tinggi)", "point", _point(), group="Target",
      help="Ukuran elemen saat direkam. Jika elemen berubah ukuran, offset ikut "
           "diskalakan. 0 = tidak diketahui."),
    P("image", "Gambar template", "image", "", group="Target",
      help="PNG di folder macro (path relatif)."),
    P("image_offset", "Offset klik di gambar", "point", _point(), group="Target",
      help="Posisi titik klik dihitung dari pojok kiri atas gambar."),
    P("image_scale", "Skala layar saat gambar diambil", "float", 0.0,
      minimum=0.0, maximum=5.0, group="Target",
      help="1.0 = 100 %. Jika skala layar sekarang berbeda, gambar diskalakan "
           "otomatis. 0 = tidak diketahui (tidak diskalakan)."),
    P("ocr_text", "Teks OCR", "str", "", group="Target"),
    P("locator_order", "Urutan pencarian target", "locators",
      list(DEFAULT_LOCATOR_ORDER), group="Pencarian",
      help="Dicoba dari atas ke bawah. Hilangkan centang untuk menonaktifkan."),
    P("threshold", "Ambang kecocokan gambar", "float", 0.85,
      minimum=0.5, maximum=1.0, group="Pencarian"),
)

OCR_MATCH_PARAMS: tuple[ParamSpec, ...] = (
    P("area", "Area OCR", "rect", _rect(),
      help="Lebar/tinggi 0 berarti seluruh layar utama. Pilih area sekecil mungkin: "
           "OCR area kecil butuh kurang dari 1 detik, seluruh layar bisa 5-10 detik."),
    P("text", "Teks", "str", ""),
    P("match_mode", "Mode cocok", "choice", "mengandung", TEXT_MATCH_CHOICES),
    P("ignore_case", "Abaikan huruf besar/kecil", "bool", True),
    P("min_confidence", "Confidence minimum", "float", 0.5, minimum=0.0, maximum=1.0),
    P("similarity", "Kemiripan minimum (mode mirip)", "float", 0.8,
      minimum=0.5, maximum=1.0),
)

POLL_PARAM = P("poll_ms", "Interval cek (ms)", "int", 300, minimum=50, maximum=60000,
               group="Lanjutan")

WINDOW_PARAMS: tuple[ParamSpec, ...] = (
    P("window_title", "Judul jendela", "str", ""),
    P("title_match", "Cara cocok judul", "choice", "mengandung", WINDOW_MATCH_CHOICES),
    P("window_process", "Proses jendela", "str", "",
      help="Opsional, misalnya notepad.exe."),
)

CONDITION_PARAMS: tuple[ParamSpec, ...] = (
    P("left", "Nilai kiri", "str", "", help="Boleh berisi {{variabel}}."),
    P("operator", "Operator", "choice", "==", COMPARE_CHOICES),
    P("right", "Nilai kanan", "str", ""),
)

STEP_TYPE_LIST: tuple[StepType, ...] = (
    # ---------------- Mouse ----------------
    StepType("click", "Mouse", "Klik", "Klik pada target (kiri, kanan, atau tengah).",
             TARGET_PARAMS + (
                 P("button", "Tombol mouse", "choice", "left", MOUSE_BUTTON_CHOICES),
             )),
    StepType("double_click", "Mouse", "Dobel klik", "Dobel klik kiri pada target.",
             TARGET_PARAMS),
    StepType("right_click", "Mouse", "Klik kanan", "Klik kanan pada target.",
             TARGET_PARAMS),
    StepType("drag", "Mouse", "Drag", "Tekan di target lalu geser ke posisi akhir.",
             TARGET_PARAMS + (
                 P("end_pos", "Posisi akhir (layar)", "point", _point(), group="Akhir drag"),
                 P("end_rel_pos", "Posisi akhir (relatif jendela)", "point", _point(),
                   group="Akhir drag"),
                 P("button", "Tombol mouse", "choice", "left", MOUSE_BUTTON_CHOICES,
                   group="Akhir drag"),
                 P("duration_ms", "Durasi geser (ms)", "int", 300, minimum=0,
                   maximum=60000, group="Akhir drag"),
             )),
    StepType("scroll", "Mouse", "Scroll", "Scroll roda mouse di posisi target.",
             TARGET_PARAMS + (
                 P("dx", "Scroll horizontal (klik)", "int", 0, minimum=-1000, maximum=1000),
                 P("dy", "Scroll vertikal (klik)", "int", -3, minimum=-1000, maximum=1000,
                   help="Negatif = ke bawah."),
             )),
    StepType("move", "Mouse", "Gerakkan mouse", "Pindahkan kursor ke target tanpa klik.",
             TARGET_PARAMS),
    # ---------------- Keyboard ----------------
    StepType("type_text", "Keyboard", "Ketik teks", "Ketik teks pada jendela aktif.", (
        P("text", "Teks", "text", "", help="Boleh berisi {{variabel}}."),
        P("use_clipboard", "Tempel lewat clipboard", "bool", False,
          help="Lebih cepat dan aman untuk teks panjang atau karakter khusus."),
        P("interval_ms", "Jeda antar huruf (ms)", "int", 0, minimum=0, maximum=2000),
    )),
    StepType("press_key", "Keyboard", "Tekan tombol", "Tekan satu tombol keyboard.", (
        P("key", "Tombol", "str", "enter", help="Contoh: enter, tab, esc, f5, a."),
        P("count", "Jumlah tekan", "int", 1, minimum=1, maximum=1000),
    )),
    StepType("hotkey", "Keyboard", "Kombinasi tombol", "Tekan kombinasi tombol sekaligus.", (
        P("keys", "Kombinasi", "str", "ctrl+s", help="Pisahkan dengan +, contoh ctrl+shift+s."),
        P("count", "Jumlah tekan tombol terakhir", "int", 1, minimum=1, maximum=50,
          help="Ctrl/Alt/Shift/Win tetap ditahan selama tombol terakhir ditekan berulang. "
               "Contoh alt+tab 3x = pindah ke jendela ketiga."),
    )),
    # ---------------- OCR ----------------
    StepType("ocr_wait_text", "OCR", "Tunggu teks (OCR)",
             "Tunggu sampai teks terbaca di area.", OCR_MATCH_PARAMS + (POLL_PARAM,),
             default_timeout_s=30.0),
    StepType("ocr_click_text", "OCR", "Klik teks (OCR)", "Cari teks di area lalu klik.",
             OCR_MATCH_PARAMS + (
                 P("occurrence", "Kemunculan ke-", "int", 1, minimum=1, maximum=100,
                   help="Jika teks muncul beberapa kali."),
                 P("button", "Tombol mouse", "choice", "left", MOUSE_BUTTON_CHOICES),
             )),
    StepType("ocr_read_to_variable", "OCR", "Baca teks ke variabel",
             "Baca teks dari area lalu simpan ke variabel.", (
                 P("area", "Area OCR", "rect", _rect()),
                 P("variable", "Nama variabel", "str", "hasil_ocr"),
                 P("pattern", "Ambil dengan regex (opsional)", "str", "",
                   help="Jika diisi, hanya bagian yang cocok yang disimpan."),
                 P("min_confidence", "Confidence minimum", "float", 0.5,
                   minimum=0.0, maximum=1.0),
             )),
    StepType("if_text_exists", "OCR", "Jika teks ada",
             "Jalankan isi blok jika teks terbaca di area.", OCR_MATCH_PARAMS,
             opens_block=True, allows_else=True, default_timeout_s=5.0),
    # ---------------- Tunggu ----------------
    StepType("wait_seconds", "Tunggu", "Tunggu (detik)", "Diam selama beberapa detik.", (
        P("seconds", "Detik", "float", 1.0, minimum=0.0, maximum=86400.0),
    )),
    StepType("wait_text", "Tunggu", "Tunggu teks muncul",
             "Tunggu sampai teks terlihat di area.", OCR_MATCH_PARAMS + (POLL_PARAM,),
             default_timeout_s=30.0),
    StepType("wait_text_gone", "Tunggu", "Tunggu teks hilang",
             "Tunggu sampai teks tidak terlihat lagi.", OCR_MATCH_PARAMS + (POLL_PARAM,),
             default_timeout_s=30.0),
    StepType("wait_image", "Tunggu", "Tunggu gambar muncul",
             "Tunggu sampai gambar template terlihat.", (
                 P("image", "Gambar template", "image", ""),
                 P("area", "Area cari", "rect", _rect()),
                 P("threshold", "Ambang kecocokan", "float", 0.85, minimum=0.5, maximum=1.0),
                 POLL_PARAM,
             ), default_timeout_s=30.0),
    StepType("wait_image_gone", "Tunggu", "Tunggu gambar hilang",
             "Tunggu sampai gambar template tidak terlihat lagi.", (
                 P("image", "Gambar template", "image", ""),
                 P("area", "Area cari", "rect", _rect()),
                 P("threshold", "Ambang kecocokan", "float", 0.85, minimum=0.5, maximum=1.0),
                 POLL_PARAM,
             ), default_timeout_s=30.0),
    StepType("wait_pixel_color", "Tunggu", "Tunggu warna piksel",
             "Tunggu sampai warna piksel di titik tertentu sesuai.", (
                 P("pos", "Titik", "point", _point()),
                 P("color", "Warna", "color", "#FFFFFF"),
                 P("tolerance", "Toleransi (0-255)", "int", 10, minimum=0, maximum=255),
                 POLL_PARAM,
             ), default_timeout_s=30.0),
    StepType("wait_window", "Tunggu", "Tunggu jendela",
             "Tunggu jendela muncul, aktif, atau tertutup.", WINDOW_PARAMS + (
                 P("condition", "Kondisi", "choice", "muncul", WINDOW_CONDITION_CHOICES),
                 POLL_PARAM,
             ), default_timeout_s=30.0),
    StepType("wait_screen_stable", "Tunggu", "Tunggu layar diam",
             "Tunggu sampai area tidak berubah selama waktu tertentu.", (
                 P("area", "Area", "rect", _rect()),
                 P("stable_ms", "Lama diam (ms)", "int", 1000, minimum=100, maximum=600000),
                 P("tolerance", "Toleransi perubahan (%)", "float", 0.5,
                   minimum=0.0, maximum=100.0),
                 POLL_PARAM,
             ), default_timeout_s=30.0),
    StepType("wait_file", "Tunggu", "Tunggu file",
             "Tunggu file muncul atau hilang.", (
                 P("path", "Path file", "file", "", help="Boleh pola seperti *.pdf."),
                 P("condition", "Kondisi", "choice", "ada", FILE_CONDITION_CHOICES),
                 P("min_size_bytes", "Ukuran minimum (byte)", "int", 0, minimum=0,
                   maximum=2_000_000_000),
                 POLL_PARAM,
             ), default_timeout_s=60.0),
    # ---------------- Aplikasi ----------------
    StepType("open_app", "Aplikasi", "Buka aplikasi",
             "Buka exe, shortcut, dokumen, atau URL lalu tunggu jendelanya siap.", (
                 P("path", "Path / URL", "file", ""),
                 P("args", "Argumen", "str", ""),
                 P("working_dir", "Folder kerja", "str", ""),
                 P("window_title", "Judul jendela yang ditunggu", "str", ""),
                 P("title_match", "Cara cocok judul", "choice", "mengandung",
                   WINDOW_MATCH_CHOICES),
                 P("window_process", "Proses jendela", "str", ""),
                 P("reuse_existing", "Pakai jendela yang sudah terbuka", "bool", True),
             ), default_timeout_s=30.0),
    StepType("focus_window", "Aplikasi", "Fokuskan jendela",
             "Bawa jendela ke depan.", WINDOW_PARAMS),
    StepType("maximize_window", "Aplikasi", "Maksimalkan jendela",
             "Maksimalkan jendela.", WINDOW_PARAMS),
    StepType("close_window", "Aplikasi", "Tutup jendela", "Tutup jendela.", WINDOW_PARAMS),
    # ---------------- Excel ----------------
    StepType("excel_open", "Excel", "Buka Excel", "Buka workbook untuk dibaca/ditulis.", (
        P("path", "File Excel", "file", ""),
        P("sheet", "Sheet aktif", "str", "", help="Kosong = sheet pertama."),
        P("mode", "Mode", "choice", "auto", EXCEL_MODE_CHOICES),
    ), default_timeout_s=30.0),
    StepType("excel_read_cell", "Excel", "Baca sel", "Baca isi sel ke variabel.", (
        P("sheet", "Sheet", "str", ""),
        P("cell", "Sel", "str", "A1"),
        P("variable", "Nama variabel", "str", "nilai"),
    )),
    StepType("excel_write_cell", "Excel", "Tulis sel", "Tulis nilai ke sel.", (
        P("sheet", "Sheet", "str", ""),
        P("cell", "Sel", "str", "A1"),
        P("value", "Nilai", "str", ""),
        P("as_text", "Simpan sebagai teks", "bool", True,
          help="Aman untuk nomor resi/AWB panjang."),
    )),
    StepType("excel_for_each_row", "Excel", "Ulangi tiap baris",
             "Jalankan isi blok untuk setiap baris data.", (
                 P("sheet", "Sheet", "str", ""),
                 P("header_row", "Baris header", "int", 1, minimum=1, maximum=1_048_576),
                 P("start_row", "Mulai baris", "int", 0, minimum=0, maximum=1_048_576,
                   help="0 = tepat setelah header."),
                 P("end_row", "Sampai baris", "int", 0, minimum=0, maximum=1_048_576,
                   help="0 = sampai baris terakhir berisi data."),
                 P("filter_column", "Filter: kolom", "str", ""),
                 P("filter_operator", "Filter: operator", "choice", "==", COMPARE_CHOICES),
                 P("filter_value", "Filter: nilai", "str", ""),
                 P("status_column", "Kolom status", "str", "Status"),
                 P("note_column", "Kolom keterangan", "str", "Keterangan"),
                 P("skip_success", "Lewati baris berstatus Berhasil", "bool", True),
             ), opens_block=True, default_timeout_s=0.0),
    StepType("excel_for_each_cell", "Excel", "Ulangi tiap sel",
             "Jalankan isi blok untuk tiap sel, bergeser ke bawah atau ke samping "
             "sampai sel kosong.", (
                 P("path", "File Excel", "file", "",
                   help="Kosong = workbook dari step 'Buka Excel' sebelumnya."),
                 P("sheet", "Sheet", "str", ""),
                 P("start_cell", "Sel pertama", "str", "A2"),
                 P("direction", "Arah", "choice", "bawah", CELL_DIRECTION_CHOICES),
                 P("stop_mode", "Berhenti", "choice", "kosong", CELL_STOP_CHOICES),
                 P("stop_at", "Batas", "str", "",
                   help="Untuk 'sampai': nomor baris (ke bawah) atau huruf kolom "
                        "(ke samping). Untuk 'jumlah': banyak putaran."),
                 P("delay_ms", "Jeda antar putaran (ms)", "int", 0, minimum=0,
                   maximum=600_000),
                 P("variable", "Variabel isi sel", "str", "sel"),
                 P("status_at", "Tulis status di", "str", "",
                   help="Huruf kolom (ke bawah) atau nomor baris (ke samping) untuk "
                        "Berhasil/Gagal. Kosong = tidak ditulis."),
                 P("skip_success", "Lewati sel berstatus Berhasil", "bool", True),
                 P("max_rounds", "Batas putaran (pengaman)", "int", 10_000, minimum=1,
                   maximum=1_000_000),
             ), opens_block=True, default_timeout_s=0.0),
    StepType("excel_copy_cell", "Excel", "Salin sel Excel",
             "Baca isi sel ke variabel dan clipboard (pengganti Ctrl+C di Excel).", (
                 P("sheet", "Sheet", "str", "", help="Kosong = sheet yang sedang dipakai."),
                 P("cell", "Sel", "str", "A2"),
                 P("follow_loop", "Ikut bergeser tiap putaran", "bool", True,
                   help="Di dalam 'Ulangi tiap sel': sel ikut pindah sesuai putaran."),
                 P("variable", "Nama variabel", "str", "sel"),
                 P("to_clipboard", "Salin ke clipboard", "bool", True,
                   help="Supaya Ctrl+V di aplikasi lain menempelkan isi sel ini."),
             )),
    StepType("excel_find_row", "Excel", "Cari baris", "Cari nomor baris berdasarkan isi kolom.", (
        P("sheet", "Sheet", "str", ""),
        P("header_row", "Baris header", "int", 1, minimum=1, maximum=1_048_576),
        P("column", "Kolom", "str", ""),
        P("value", "Nilai dicari", "str", ""),
        P("match_mode", "Mode cocok", "choice", "persis", TEXT_MATCH_CHOICES),
        P("variable", "Simpan nomor baris ke variabel", "str", "baris"),
    )),
    StepType("excel_append_row", "Excel", "Tambah baris", "Tambah baris baru di akhir data.", (
        P("sheet", "Sheet", "str", ""),
        P("header_row", "Baris header", "int", 1, minimum=1, maximum=1_048_576),
        P("values", "Isi kolom", "text", "",
          help="Satu baris per kolom, format NamaKolom=nilai."),
    )),
    StepType("excel_save", "Excel", "Simpan Excel", "Simpan workbook.", (
        P("save_as", "Simpan sebagai (opsional)", "file", ""),
    ), default_timeout_s=30.0),
    # ---------------- Logika ----------------
    StepType("set_variable", "Logika", "Isi variabel", "Isi atau ubah nilai variabel.", (
        P("name", "Nama variabel", "str", ""),
        P("value", "Nilai", "str", "", help="Boleh berisi {{variabel}}."),
    )),
    StepType("if_else", "Logika", "Jika / selain itu",
             "Jalankan isi blok jika kondisi benar.", CONDITION_PARAMS,
             opens_block=True, allows_else=True),
    StepType("loop", "Logika", "Ulangi N kali", "Ulangi isi blok beberapa kali.", (
        P("count", "Jumlah ulang", "int", 3, minimum=1, maximum=1_000_000),
        P("index_variable", "Variabel nomor putaran", "str", "putaran"),
    ), opens_block=True, default_timeout_s=0.0),
    StepType("repeat_until", "Logika", "Ulangi sampai",
             "Ulangi isi blok sampai kondisi benar.", CONDITION_PARAMS + (
                 P("max_iterations", "Batas putaran", "int", 100, minimum=1,
                   maximum=1_000_000),
             ), opens_block=True, default_timeout_s=0.0),
    StepType("run_macro", "Logika", "Jalankan macro lain", "Jalankan macro lain lalu kembali.", (
        P("macro_name", "Nama macro", "str", ""),
    ), default_timeout_s=0.0),
    StepType("message_box", "Logika", "Tampilkan pesan", "Tampilkan kotak pesan.", (
        P("title", "Judul", "str", "MacroFlow"),
        P("message", "Pesan", "text", ""),
        P("kind", "Jenis", "choice", "info", MESSAGE_KIND_CHOICES),
        P("variable", "Simpan jawaban ke variabel", "str", "",
          help="Untuk jenis Pertanyaan: berisi ya/tidak."),
    ), default_timeout_s=0.0),
    StepType("screenshot", "Logika", "Screenshot", "Simpan tangkapan layar ke file PNG.", (
        P("path", "Simpan ke", "file", "", help="Kosong = folder logs."),
        P("area", "Area", "rect", _rect()),
        P("variable", "Simpan path ke variabel", "str", ""),
    )),
    # ---------------- Struktur blok ----------------
    StepType("else", "Struktur", "Selain itu",
             "Bagian yang dijalankan jika kondisi blok tidak terpenuhi.", structural=True,
             default_timeout_s=0.0),
    StepType("end", "Struktur", "Akhir blok", "Menutup blok terdekat.", structural=True,
             default_timeout_s=0.0),
    StepType("block", "Struktur", "Blok penanganan error",
             "Blok bernama yang hanya dijalankan oleh on_error 'Jalankan blok error'.", (
                 P("name", "Nama blok", "str", "tangani_error"),
             ), opens_block=True, default_timeout_s=0.0),
)

STEP_TYPES: dict[str, StepType] = {t.type: t for t in STEP_TYPE_LIST}
CATEGORIES: tuple[str, ...] = tuple(dict.fromkeys(t.category for t in STEP_TYPE_LIST))


def get_step_type(type_name: str) -> StepType | None:
    return STEP_TYPES.get(type_name)


def type_label(type_name: str) -> str:
    st = STEP_TYPES.get(type_name)
    return st.label if st else f"? {type_name}"


# ---------------------------------------------------------------------------
# Step dan Macro
# ---------------------------------------------------------------------------

def new_id() -> str:
    return uuid.uuid4().hex[:12]


@dataclass
class Step:
    type: str
    params: dict[str, Any] = field(default_factory=dict)
    label: str = ""
    enabled: bool = True
    timeout_s: float = 10.0
    retry: int = 0
    delay_after_ms: int = 0
    on_error: str = "stop"
    on_error_block: str = ""
    id: str = field(default_factory=new_id)

    @property
    def step_type(self) -> StepType | None:
        return STEP_TYPES.get(self.type)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type,
            "label": self.label,
            "enabled": self.enabled,
            "params": copy.deepcopy(self.params),
            "timeout_s": self.timeout_s,
            "retry": self.retry,
            "delay_after_ms": self.delay_after_ms,
            "on_error": self.on_error,
            "on_error_block": self.on_error_block,
        }

    def copy(self, new_identity: bool = False) -> "Step":
        clone = Step.from_dict(self.to_dict())
        if new_identity:
            clone.id = new_id()
        return clone

    @classmethod
    def from_dict(cls, data: Any, where: str = "step") -> "Step":
        if not isinstance(data, dict):
            raise MacroFormatError(f"{where}: harus berupa objek JSON.")
        type_name = data.get("type")
        if not isinstance(type_name, str) or not type_name:
            raise MacroFormatError(f"{where}: field 'type' wajib diisi.")
        params = data.get("params", {})
        if params is None:
            params = {}
        if not isinstance(params, dict):
            raise MacroFormatError(f"{where}: field 'params' harus berupa objek.")
        st = STEP_TYPES.get(type_name)
        merged: dict[str, Any] = st.default_params() if st else {}
        merged.update(copy.deepcopy(params))

        on_error = data.get("on_error", "stop")
        if on_error not in ON_ERROR_VALUES:
            raise MacroFormatError(
                f"{where}: nilai on_error '{on_error}' tidak dikenal. "
                f"Pilihan: {', '.join(ON_ERROR_VALUES)}."
            )
        step_id = data.get("id") or new_id()
        default_timeout = st.default_timeout_s if st else 10.0
        return cls(
            id=str(step_id),
            type=type_name,
            label=_as_str(data.get("label", ""), f"{where}.label"),
            enabled=_as_bool(data.get("enabled", True), f"{where}.enabled"),
            params=merged,
            timeout_s=_as_float(data.get("timeout_s", default_timeout), f"{where}.timeout_s",
                                minimum=0.0),
            retry=_as_int(data.get("retry", 0), f"{where}.retry", minimum=0),
            delay_after_ms=_as_int(data.get("delay_after_ms", 0), f"{where}.delay_after_ms",
                                   minimum=0),
            on_error=on_error,
            on_error_block=_as_str(data.get("on_error_block", ""), f"{where}.on_error_block"),
        )


def new_step(type_name: str) -> Step:
    st = STEP_TYPES.get(type_name)
    if st is None:
        raise MacroFormatError(f"Jenis step '{type_name}' tidak dikenal.")
    return Step(type=type_name, params=st.default_params(), timeout_s=st.default_timeout_s)


DEFAULT_MACRO_SETTINGS: dict[str, Any] = {
    "speed": 1.0,               # 0.5 - 3.0, hanya memengaruhi jeda
    "countdown_s": 3,           # hitung mundur sebelum mulai
    "default_timeout_s": 10.0,  # timeout untuk step baru hasil rekaman
    "minimize_on_run": True,    # jendela MacroFlow mengecil saat rekam/play
    "record_mouse_move": False, # rekam gerakan mouse penuh
}

VARIABLE_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

CATEGORY_CHOICES: tuple[tuple[str, str], ...] = (
    ("otomasi", "Otomasi"),
    ("input_data", "Input Data"),
    ("draft", "Draft"),
)
DEFAULT_CATEGORY = "draft"


@dataclass
class Macro:
    name: str
    description: str = ""
    category: str = DEFAULT_CATEGORY
    target_window: dict[str, str] = field(
        default_factory=lambda: {"title": "", "process": ""})
    variables: dict[str, dict[str, Any]] = field(default_factory=dict)
    settings: dict[str, Any] = field(default_factory=lambda: dict(DEFAULT_MACRO_SETTINGS))
    steps: list[Step] = field(default_factory=list)
    id: str = field(default_factory=lambda: uuid.uuid4().hex)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "target_window": dict(self.target_window),
            "variables": copy.deepcopy(self.variables),
            "settings": copy.deepcopy(self.settings),
            "steps": [s.to_dict() for s in self.steps],
        }

    @classmethod
    def from_dict(cls, data: Any) -> "Macro":
        if not isinstance(data, dict):
            raise MacroFormatError("Isi file macro harus berupa objek JSON.")
        data = migrate(data)

        name = data.get("name")
        if not isinstance(name, str) or not name.strip():
            raise MacroFormatError("Field 'name' wajib diisi.")

        tw = data.get("target_window") or {}
        if not isinstance(tw, dict):
            raise MacroFormatError("Field 'target_window' harus berupa objek.")
        target_window = {
            "title": _as_str(tw.get("title", ""), "target_window.title"),
            "process": _as_str(tw.get("process", ""), "target_window.process"),
        }

        raw_vars = data.get("variables") or {}
        if not isinstance(raw_vars, dict):
            raise MacroFormatError("Field 'variables' harus berupa objek.")
        variables: dict[str, dict[str, Any]] = {}
        for vname, vdata in raw_vars.items():
            if not VARIABLE_NAME_RE.match(str(vname)):
                raise MacroFormatError(
                    f"Nama variabel '{vname}' tidak valid. Pakai huruf, angka, dan _ "
                    "(tidak boleh diawali angka).")
            if isinstance(vdata, dict):
                secret = _as_bool(vdata.get("secret", False), f"variables.{vname}.secret")
                value = "" if secret else _as_str(
                    _scalar_to_str(vdata.get("value", "")), f"variables.{vname}.value")
            else:
                secret, value = False, _scalar_to_str(vdata)
            variables[str(vname)] = {"value": value, "secret": secret}

        raw_settings = data.get("settings") or {}
        if not isinstance(raw_settings, dict):
            raise MacroFormatError("Field 'settings' harus berupa objek.")
        settings = dict(DEFAULT_MACRO_SETTINGS)
        settings.update(raw_settings)
        settings["speed"] = min(3.0, max(0.5, _as_float(settings["speed"], "settings.speed")))

        raw_steps = data.get("steps") or []
        if not isinstance(raw_steps, list):
            raise MacroFormatError("Field 'steps' harus berupa daftar.")
        steps = [Step.from_dict(s, where=f"Step #{i + 1}") for i, s in enumerate(raw_steps)]
        seen: set[str] = set()
        for s in steps:
            if s.id in seen:
                s.id = new_id()
            seen.add(s.id)

        category = data.get("category", DEFAULT_CATEGORY)
        if category not in dict(CATEGORY_CHOICES):
            category = DEFAULT_CATEGORY

        return cls(
            id=str(data.get("id") or uuid.uuid4().hex),
            name=name.strip(),
            description=_as_str(data.get("description", ""), "description"),
            category=category,
            target_window=target_window,
            variables=variables,
            settings=settings,
            steps=steps,
        )


def migrate(data: dict[str, Any]) -> dict[str, Any]:
    """Naikkan data lama ke SCHEMA_VERSION. Mengembalikan salinan."""
    data = copy.deepcopy(data)
    version = data.get("schema_version", 0)
    if not isinstance(version, int) or isinstance(version, bool) or version < 0:
        raise MacroFormatError("Field 'schema_version' harus berupa bilangan bulat.")
    if version > SCHEMA_VERSION:
        raise MacroFormatError(
            f"Macro ini dibuat dengan MacroFlow versi lebih baru (format {version}). "
            f"Versi ini hanya mendukung format sampai {SCHEMA_VERSION}.")
    if version == 0:
        # Format 0: belum ada schema_version; strukturnya sama dengan versi 1.
        data["schema_version"] = 1
    return data


# ---------------------------------------------------------------------------
# Validasi struktur blok
# ---------------------------------------------------------------------------

@dataclass
class StructureInfo:
    depths: list[int]
    problems: dict[int, str]       # index step -> pesan masalah
    block_names: dict[str, int]    # nama blok error -> index step "block"


def analyze_structure(steps: list[Step]) -> StructureInfo:
    depths: list[int] = []
    problems: dict[int, str] = {}
    block_names: dict[str, int] = {}
    stack: list[tuple[int, bool]] = []  # (index pembuka, sudah ada else)

    def add_problem(i: int, msg: str) -> None:
        problems[i] = f"{problems[i]} {msg}" if i in problems else msg

    for i, step in enumerate(steps):
        st = STEP_TYPES.get(step.type)
        if st is None:
            depths.append(len(stack))
            add_problem(i, f"Jenis step '{step.type}' tidak dikenal.")
            continue
        if step.type == "end":
            if stack:
                stack.pop()
                depths.append(len(stack))
            else:
                depths.append(0)
                add_problem(i, "'Akhir blok' tanpa pembuka blok.")
            continue
        if step.type == "else":
            if not stack:
                depths.append(0)
                add_problem(i, "'Selain itu' harus berada di dalam blok Jika.")
                continue
            opener_idx, has_else = stack[-1]
            opener = STEP_TYPES[steps[opener_idx].type]
            depths.append(len(stack) - 1)
            if not opener.allows_else:
                add_problem(i, f"'Selain itu' tidak boleh di dalam blok '{opener.label}'.")
            elif has_else:
                add_problem(i, "Blok ini sudah punya 'Selain itu'.")
            else:
                stack[-1] = (opener_idx, True)
            continue
        depths.append(len(stack))
        if step.type == "block":
            if stack:
                add_problem(i, "Blok penanganan error harus berada di tingkat paling luar.")
            name = str(step.params.get("name", "")).strip()
            if not name:
                add_problem(i, "Nama blok penanganan error wajib diisi.")
            elif name in block_names:
                add_problem(i, f"Nama blok '{name}' dipakai lebih dari sekali.")
            else:
                block_names[name] = i
        if st.opens_block:
            stack.append((i, False))

    for opener_idx, _ in stack:
        add_problem(opener_idx, "Blok ini belum ditutup dengan 'Akhir blok'.")

    for i, step in enumerate(steps):
        if step.on_error == "jalankan_blok":
            name = step.on_error_block.strip()
            if not name:
                add_problem(i, "Pilih nama blok untuk 'Jalankan blok error'.")
            elif name not in block_names:
                add_problem(i, f"Blok penanganan error '{name}' tidak ditemukan.")

    return StructureInfo(depths=depths, problems=problems, block_names=block_names)


# ---------------------------------------------------------------------------
# Ringkasan step untuk daftar
# ---------------------------------------------------------------------------

def _short(text: Any, limit: int = 40) -> str:
    s = str(text).replace("\n", " ⏎ ")
    return s if len(s) <= limit else s[: limit - 1] + "…"


def _target_summary(p: dict[str, Any]) -> str:
    parts = []
    if p.get("uia_name"):
        parts.append(f"“{_short(p['uia_name'], 30)}”")
    elif p.get("uia_automation_id"):
        parts.append(f"id={_short(p['uia_automation_id'], 30)}")
    elif p.get("ocr_text"):
        parts.append(f"teks “{_short(p['ocr_text'], 30)}”")
    if p.get("image"):
        parts.append("🖼")
    pos = p.get("pos") or {}
    parts.append(f"({pos.get('x', 0)}, {pos.get('y', 0)})")
    if p.get("window_title"):
        parts.append(f"di “{_short(p['window_title'], 30)}”")
    elif p.get("window_class") in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
        parts.append("di taskbar")
    elif p.get("window_class"):
        parts.append(f"di [{_short(p['window_class'], 30)}]")
    return " ".join(parts)


def _area_summary(area: Any) -> str:
    if not isinstance(area, dict) or not area.get("w") or not area.get("h"):
        return "seluruh layar"
    return f"area {area.get('x')},{area.get('y')} {area.get('w')}×{area.get('h')}"


def _cond_summary(p: dict[str, Any]) -> str:
    op = dict(COMPARE_CHOICES).get(p.get("operator", ""), p.get("operator", ""))
    if p.get("operator") in ("kosong", "tidak_kosong"):
        return f"{_short(p.get('left', ''), 25)} {op}"
    return f"{_short(p.get('left', ''), 25)} {op} {_short(p.get('right', ''), 25)}"


def _cell_loop_summary(p: dict[str, Any]) -> str:
    arrow = "⬇ ke bawah" if p.get("direction", "bawah") == "bawah" else "➡ ke samping"
    mode = p.get("stop_mode", "kosong")
    stop_at = str(p.get("stop_at", "")).strip()
    if mode == "sampai" and stop_at:
        until = f"sampai {'baris' if p.get('direction', 'bawah') == 'bawah' else 'kolom'} {stop_at}"
    elif mode == "jumlah" and stop_at:
        until = f"{stop_at} kali"
    else:
        until = "sampai kosong"
    text = f"{p.get('start_cell', '')} {arrow} {until}"
    if str(p.get("status_at", "")).strip():
        text += f", status di {p.get('status_at')}"
    return text


_SUMMARIES: dict[str, Callable[[dict[str, Any]], str]] = {
    "click": lambda p: ({"right": "kanan ", "middle": "tengah "}.get(p.get("button"), "")
                        + _target_summary(p)),
    "double_click": _target_summary,
    "right_click": _target_summary,
    "move": _target_summary,
    "drag": lambda p: f"{_target_summary(p)} → ({p['end_pos']['x']}, {p['end_pos']['y']})",
    "scroll": lambda p: f"{p.get('dy', 0)} klik di {_target_summary(p)}",
    "type_text": lambda p: f"“{_short(p.get('text', ''))}”"
                           + (" (clipboard)" if p.get("use_clipboard") else ""),
    "press_key": lambda p: f"{p.get('key', '')}" + (f" ×{p['count']}" if p.get("count", 1) > 1 else ""),
    "hotkey": lambda p: str(p.get("keys", "")) + (f" ×{p['count']}" if p.get("count", 1) > 1 else ""),
    "ocr_wait_text": lambda p: f"“{_short(p.get('text', ''))}” di {_area_summary(p.get('area'))}",
    "ocr_click_text": lambda p: f"“{_short(p.get('text', ''))}” di {_area_summary(p.get('area'))}",
    "ocr_read_to_variable": lambda p: f"{_area_summary(p.get('area'))} → {{{{{p.get('variable', '')}}}}}",
    "if_text_exists": lambda p: f"“{_short(p.get('text', ''))}” di {_area_summary(p.get('area'))}",
    "wait_seconds": lambda p: f"{p.get('seconds', 0)} detik",
    "wait_text": lambda p: f"“{_short(p.get('text', ''))}”",
    "wait_text_gone": lambda p: f"“{_short(p.get('text', ''))}”",
    "wait_image": lambda p: _short(p.get("image", "") or "(belum ada gambar)"),
    "wait_image_gone": lambda p: _short(p.get("image", "") or "(belum ada gambar)"),
    "wait_pixel_color": lambda p: f"{p.get('color')} di ({p['pos']['x']}, {p['pos']['y']})",
    "wait_window": lambda p: f"“{_short(p.get('window_title', ''))}” {p.get('condition', '')}",
    "wait_screen_stable": lambda p: f"{p.get('stable_ms')} ms, {_area_summary(p.get('area'))}",
    "wait_file": lambda p: f"{_short(p.get('path', ''))} {p.get('condition', '')}",
    "open_app": lambda p: _short(p.get("path", "")) + (f" {_short(p['args'], 20)}" if p.get("args") else ""),
    "focus_window": lambda p: f"“{_short(p.get('window_title', ''))}”",
    "maximize_window": lambda p: f"“{_short(p.get('window_title', ''))}”",
    "close_window": lambda p: f"“{_short(p.get('window_title', ''))}”",
    "excel_open": lambda p: _short(p.get("path", "")),
    "excel_read_cell": lambda p: f"{p.get('cell')} → {{{{{p.get('variable', '')}}}}}",
    "excel_write_cell": lambda p: f"{p.get('cell')} = “{_short(p.get('value', ''), 25)}”",
    "excel_for_each_row": lambda p: f"sheet “{p.get('sheet') or '(pertama)'}”, header baris {p.get('header_row')}",
    "excel_for_each_cell": lambda p: _cell_loop_summary(p),
    "excel_copy_cell": lambda p: (f"{p.get('cell')}" + (" (ikut putaran)" if p.get("follow_loop") else "")
                                  + f" → {{{{{p.get('variable', '')}}}}}"
                                  + (" + clipboard" if p.get("to_clipboard") else "")),
    "excel_find_row": lambda p: f"{p.get('column')} = “{_short(p.get('value', ''), 25)}”",
    "excel_append_row": lambda p: _short(p.get("values", "")),
    "excel_save": lambda p: _short(p.get("save_as", "")) or "(file yang sama)",
    "set_variable": lambda p: f"{{{{{p.get('name', '')}}}}} = “{_short(p.get('value', ''), 30)}”",
    "if_else": _cond_summary,
    "loop": lambda p: f"{p.get('count')} kali",
    "repeat_until": lambda p: f"sampai {_cond_summary(p)}",
    "run_macro": lambda p: f"“{p.get('macro_name', '')}”",
    "message_box": lambda p: f"“{_short(p.get('message', ''))}”",
    "screenshot": lambda p: _area_summary(p.get("area")),
    "block": lambda p: f"“{p.get('name', '')}”",
}


def summarize(step: Step) -> str:
    if step.label:
        return step.label
    fn = _SUMMARIES.get(step.type)
    if fn is None:
        return ""
    try:
        return fn(step.params)
    except (KeyError, TypeError, AttributeError):
        return "(parameter tidak lengkap)"


# ---------------------------------------------------------------------------
# Helper konversi
# ---------------------------------------------------------------------------

def _as_str(value: Any, where: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise MacroFormatError(f"{where}: harus berupa teks.")
    return value


def _scalar_to_str(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float, str)):
        return str(value)
    raise MacroFormatError("Nilai variabel harus berupa teks atau angka.")


def _as_bool(value: Any, where: str) -> bool:
    if isinstance(value, bool):
        return value
    raise MacroFormatError(f"{where}: harus true atau false.")


def _as_int(value: Any, where: str, minimum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or int(value) != value:
        raise MacroFormatError(f"{where}: harus berupa bilangan bulat.")
    value = int(value)
    if minimum is not None and value < minimum:
        raise MacroFormatError(f"{where}: tidak boleh kurang dari {minimum}.")
    return value


def _as_float(value: Any, where: str, minimum: float | None = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise MacroFormatError(f"{where}: harus berupa angka.")
    value = float(value)
    if minimum is not None and value < minimum:
        raise MacroFormatError(f"{where}: tidak boleh kurang dari {minimum}.")
    return value
