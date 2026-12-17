<p align="center">
  <img src="assets/app_icon.png" alt="Logo MacroFlow" width="120">
</p>

# MacroFlow

Perekam dan pemutar macro desktop Windows untuk pekerjaan operasional dan olah data.
Rekam klik dan ketikan sekali, lalu putar ulang sebanyak yang dibutuhkan. Semua teks
aplikasi berbahasa Indonesia dan aplikasi berjalan sepenuhnya offline.

Spesifikasi lengkap ada di [MACROFLOW.md](MACROFLOW.md).

## Status

Masih dalam pengembangan. Fase yang sudah selesai:

- [x] **Fase 1:** kerangka aplikasi, format JSON, simpan/muat, daftar step.
- [x] **Fase 2:** rekam dan playback mouse dan keyboard, STOP DARURAT F12, DPI awareness.
- [x] **Fase 3:** overlay picker, locator UIA dan template gambar.
- [ ] Fase 4: OCR dan semua step tunggu.
- [ ] Fase 5: buka aplikasi dan kontrol jendela.
- [ ] Fase 6: Excel dan loop per baris.
- [ ] Fase 7: logika, penanganan error, laporan hasil.
- [ ] Fase 8: build `.exe` dengan PyInstaller dan panduan pengguna.

## Fitur saat ini

- Rekam klik kiri/kanan/tengah, dobel klik, drag, scroll, ketikan, hotkey, dan jeda
  antar aksi. Ketikan beruntun digabung menjadi satu step.
- Putar ulang dengan kecepatan 0.5x sampai 3x, hitung mundur, jeda/lanjut, jalankan
  satu step, mulai dari step terpilih, dan mode dry run.
- Hotkey global F9/F10/F12. F12 menghentikan playback dan melepas semua tombol.
- Target klik dicari lewat elemen UIA dan gambar template, dengan koordinat relatif
  jendela sebagai cadangan. Tidak pernah mengklik jika target tidak ditemukan.
- Overlay pilih titik/area di layar dengan kaca pembesar, dan tombol Tes Cari Target.
- Mendukung banyak monitor dan skala layar (DPI Per-Monitor V2).
- Variabel rahasia (misalnya password) disimpan di Windows Credential Manager, tidak
  pernah di file macro.
- Riwayat run, success rate, log realtime dengan filter, dan export log.
- Import/export macro sebagai ZIP.

## Menjalankan dari kode sumber

Butuh Python 3.11 atau lebih baru (64-bit) di Windows 10/11.

```powershell
git clone https://github.com/aryaseptian1121/Macro-Automation-App.git
cd Macro-Automation-App
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python main.py
```

### Buka dengan sekali klik

Buat shortcut **MacroFlow** (dengan logo aplikasi) di Desktop dan Start Menu:

```powershell
.venv\Scripts\python tools\buat_shortcut.py
```

Shortcut menjalankan `pythonw.exe main.py`, jadi tidak ada jendela terminal. Jalankan
ulang perintah ini jika folder proyek dipindah. Shortcut di Start Menu bisa di-pin ke
taskbar (klik kanan → Pin to taskbar).

## Tampilan Editor

- **Kiri:** daftar macro dengan tab kategori (Semua, Otomasi, Input Data, Draft),
  kotak cari, dan titik status run terakhir (hijau berhasil, merah gagal, kuning
  dihentikan). Klik kanan macro untuk mengubah kategori.
- **Tengah:** statistik (step aktif, estimasi durasi, success rate, run terakhir)
  dan daftar step. Tombol ▶ di baris menjalankan step itu saja, ✎ membuka editornya.
  Step yang gagal di run terakhir ditandai garis merah dan badge error.
- **Kanan:** tab Step, Macro (termasuk kategori), dan Variabel.
- **Bawah:** Log & Debugger dengan filter Semua/Info/Error/Peringatan dan Export Log.
- **Toolbar:** kotak cari macro/perintah (Ctrl+K), pilihan kecepatan, dan status.

Riwayat run disimpan di `macros/<folder>/runs.json` (200 run terakhir, tidak ikut di
export ZIP). Success rate hanya menghitung run penuh sungguhan: dry run, satu step, dan
mulai dari tengah tidak dihitung.

## Beranda dan hotkey

Aplikasi terbuka di tab **Beranda**: status, tombol Rekam/Play/Jeda/Stop, indikator
hotkey, info layar dan DPI (posisi kursor langsung), tombol menjalankan semua tes,
dan progres fase. Tab **Editor** berisi daftar macro, daftar step, dan editor step.

| Tombol | Fungsi (berlaku di jendela mana pun)                         |
|--------|--------------------------------------------------------------|
| F9     | Mulai merekam / berhenti merekam                             |
| F10    | Jeda / lanjutkan rekam atau playback                         |
| F12    | STOP DARURAT: hentikan playback dan lepas semua tombol       |

Saat rekam/play jendela MacroFlow mengecil dan pita status muncul di atas layar.
Centang **Dry run** untuk menjalankan macro tanpa klik/ketik sungguhan.

## Mencari target klik

Saat merekam klik, MacroFlow menyimpan jendela target, info elemen UIA, potongan
gambar 64×64 di sekitar titik klik, dan skala layar. Saat diputar, target dicari
menurut **Urutan pencarian target** di editor step (bisa diubah per step):

1. **Elemen UIA**: dicocokkan lewat automation_id (atau name) dan control_type di dalam
   jendela target. Titik klik mengikuti posisi klik di dalam elemen, juga jika elemen
   pindah atau berubah ukuran.
2. **Gambar template**: dicari di jendela target dengan OpenCV (ambang default 0.85).
   Jika skala layar berbeda dari saat direkam (100/125/150 %), gambar diskalakan otomatis.
   Gambar yang hampir satu warna ditolak karena bisa cocok di mana saja.
3. **Teks OCR**: menyusul di Fase 4.
4. **Koordinat relatif jendela** dan **koordinat layar**: cadangan. Jika berada setelah
   UIA/gambar, cadangan baru dipakai setelah metode utama diberi waktu 1 detik.

Jika ada beberapa kecocokan, dipilih yang terdekat dengan posisi rekaman. Jika dua
kecocokan sama dekat, step dianggap gagal. Jendela target dibawa ke depan sebelum
dicari dan sebelum diklik.

Di editor step (jenis klik, drag, scroll, gerak mouse):

- **🎯 Pilih target di layar**: jendela MacroFlow mengecil, lalu klik titik di layar.
  Posisi, jendela, elemen UIA, dan gambar target diambil ulang dari titik itu.
- **✂ Ambil dari layar** (di baris Gambar template): tarik kotak untuk menyimpan gambar
  template baru ke folder `assets` macro.
- **🔍 Tes cari target**: mencari target dan menyorot posisinya **tanpa mengklik**, lalu
  menampilkan metode yang dipakai (dan skor gambar).
- Parameter area (step OCR/tunggu) punya tombol **Pilih area di layar**, dan posisi
  akhir drag punya tombol 🎯.

Di overlay: klik untuk memilih titik, tarik untuk memilih area, tombol panah menggeser
kursor 1 piksel (Shift = 10 piksel), Enter memilih titik di kursor, Esc atau klik kanan
membatalkan.

## Menjalankan tes

```powershell
.venv\Scripts\python -m pytest
```

## Struktur proyek

```
main.py            titik masuk aplikasi
app/ui/            jendela utama, daftar step, editor step, panel log, tema
app/core/          perekam, pemutar, locator, DPI, keamanan (F12), skema macro
app/actions/       aksi mouse, keyboard, dan tunggu
app/storage/       penyimpanan macro, pengaturan, logger, riwayat run
tests/             unit test (pytest)
tools/             skrip bantu, misalnya pembuat shortcut
assets/            ikon aplikasi
```

## Folder data

Folder di bawah ini dibuat otomatis saat aplikasi pertama kali jalan dan tidak ikut
di-commit ke repo (lihat `.gitignore`).

| Folder     | Isi                                                                     |
|------------|-------------------------------------------------------------------------|
| `macros/`  | Satu folder per macro: `macro.json`, `macro.json.bak`, `assets/*.png`   |
| `logs/`    | Log harian `macroflow_YYYY-MM-DD.log`                                   |
| `backups/` | Macro yang dihapus (bisa dipulihkan) dan cadangan file Excel            |

Pengaturan jendela dan hotkey disimpan di `settings.json` (juga tidak di-commit).

## Format macro (`macro.json`)

```json
{
  "schema_version": 1,
  "id": "…",
  "name": "Input resi",
  "description": "",
  "target_window": {"title": "Notepad", "process": "notepad.exe"},
  "variables": {
    "kota": {"value": "Jakarta", "secret": false},
    "password": {"value": "", "secret": true}
  },
  "settings": {"speed": 1.0, "countdown_s": 3, "default_timeout_s": 10.0,
               "minimize_on_run": true, "record_mouse_move": false},
  "steps": [
    {
      "id": "a1b2c3d4e5f6",
      "type": "click",
      "label": "",
      "enabled": true,
      "params": {"pos": {"x": 100, "y": 200}, "…": "…"},
      "timeout_s": 10.0,
      "retry": 0,
      "delay_after_ms": 0,
      "on_error": "stop",
      "on_error_block": ""
    }
  ]
}
```

- `on_error`: `stop`, `skip`, `retry`, atau `jalankan_blok`. Untuk `jalankan_blok`,
  isi `on_error_block` dengan nama step "Blok penanganan error" (`block`).
- Blok (`if_else`, `if_text_exists`, `loop`, `repeat_until`, `excel_for_each_row`,
  `block`) ditutup dengan step `end`. `else` boleh dipakai satu kali di dalam blok Jika.
- Nilai variabel rahasia tidak pernah ditulis ke file. Nilainya disimpan di
  Windows Credential Manager dengan nama `MacroFlow/<id macro>/<nama variabel>`.
