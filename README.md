<p align="center">
  <img src="assets/app_icon.png" alt="Logo MacroFlow" width="120">
</p>

# MacroFlow

Perekam dan pemutar macro desktop Windows untuk pekerjaan operasional dan olah data.
Rekam klik dan ketikan sekali, lalu putar ulang sebanyak yang dibutuhkan. Semua teks
aplikasi berbahasa Indonesia dan aplikasi berjalan sepenuhnya offline.

Panduan pemakaian ada di [docs/PANDUAN.md](docs/PANDUAN.md). Spesifikasi lengkap ada
di [MACROFLOW.md](MACROFLOW.md).

## Status

Semua fase spesifikasi sudah selesai:

- [x] **Fase 1:** kerangka aplikasi, format JSON, simpan/muat, daftar step.
- [x] **Fase 2:** rekam dan playback mouse dan keyboard, STOP DARURAT F12, DPI awareness.
- [x] **Fase 3:** overlay picker, locator UIA dan template gambar.
- [x] **Fase 4:** OCR dan semua step tunggu.
- [x] **Fase 5:** buka aplikasi dan kontrol jendela.
- [x] **Fase 6:** Excel dan loop per baris.
- [x] **Fase 7:** logika, penanganan error, laporan hasil.
- [x] **Fase 8:** build `.exe` dengan PyInstaller dan panduan pengguna.

## Fitur

- Rekam klik kiri/kanan/tengah, dobel klik, drag, scroll, ketikan, hotkey, dan jeda
  antar aksi. Ketikan beruntun digabung menjadi satu step.
- Putar ulang dengan kecepatan 0.5x sampai 3x, hitung mundur, jeda/lanjut, jalankan
  satu step, mulai dari step terpilih, dan mode dry run.
- Hotkey global F7/F8/F9/F10/F12. F12 menghentikan playback dan melepas semua tombol.
- F8 saat merekam menyisipkan step "tunggu loading" sampai tombol/teks muncul.
- F7 saat merekam menandai satu putaran Excel → web yang lalu diulang untuk tiap sel
  (ke bawah/ke samping sampai sel kosong), dengan status Berhasil/Gagal di Excel.
- Shortcut keyboard berulang (tahan Alt, Tab 3x) direkam dan diputar persis.
- Target klik dicari lewat elemen UIA dan gambar template, dengan koordinat relatif
  jendela sebagai cadangan. Tidak pernah mengklik jika target tidak ditemukan.
- Overlay pilih titik/area di layar dengan kaca pembesar, dan tombol Tes Cari Target.
- OCR offline (RapidOCR): tunggu teks, klik teks, baca teks ke variabel, dan blok
  "Jika teks ada".
- Step tunggu: gambar muncul/hilang, warna piksel, jendela, layar diam, dan file.
- Buka aplikasi/dokumen/URL lalu tunggu jendelanya siap (atau pakai jendela yang sudah
  terbuka), fokuskan, maksimalkan, dan tutup jendela berdasarkan judul atau proses.
- Excel: buka, baca/tulis sel, cari baris, tambah baris, simpan, dan **Ulangi tiap
  baris** dengan kolom Status/Keterangan (bisa dilanjutkan setelah dihentikan).
- Logika: isi variabel (termasuk hitungan `={{n}}+1`), Jika/Selain itu, Ulangi N kali,
  Ulangi sampai, jalankan macro lain, kotak pesan Ya/Tidak, dan screenshot.
- Laporan hasil setiap run (HTML dan CSV) di `logs/laporan`.
- Mendukung banyak monitor dan skala layar (DPI Per-Monitor V2).
- Variabel rahasia (misalnya password) disimpan di Windows Credential Manager, tidak
  pernah di file macro.
- Riwayat run, success rate, log realtime dengan filter, dan export log.
- Import/export macro sebagai ZIP.

## Excel

1. Tambahkan step **Buka Excel** (pilih file, sheet, dan mode).
   - **Otomatis**: jika file sedang terbuka di Excel, MacroFlow memakai Excel itu
     (COM); jika tidak, file dibaca/ditulis langsung (openpyxl, Excel tidak perlu
     dibuka).
   - Pakai mode COM untuk file berisi grafik, gambar, pivot, atau format `.xls`/`.xlsb`.
2. **Ulangi tiap baris** menjalankan isi blok untuk setiap baris data. Isi tiap kolom
   tersedia sebagai variabel dengan nama header, misalnya `{{No Resi}}` (atau
   `{{No_Resi}}`), plus `{{baris}}` = nomor baris.
3. Setelah tiap baris, kolom **Status** diisi `Berhasil`/`Gagal`/`Dihentikan` dan kolom
   **Keterangan** berisi pesan error atau waktu selesai. Kolom dibuat otomatis jika belum
   ada, dan file disimpan setiap baris.
4. Baris yang gagal dicatat lalu macro lanjut ke baris berikutnya. Jika macro
   dihentikan (F12) lalu dijalankan lagi, baris yang sudah `Berhasil` dilewati.

Sebelum penulisan pertama, file asli disalin ke folder `backups/` (20 cadangan terakhir
per file). Nilai ditulis sebagai teks supaya nomor resi panjang atau angka berawalan 0
tidak berubah. Dry run hanya membaca, tidak menulis apa pun.

## Logika dan laporan

- **Jika / Selain itu**: bandingkan dua nilai (boleh berisi `{{variabel}}`). Jika kedua
  sisi angka, dibandingkan sebagai angka (format `1.250.000` dan `12,5` didukung);
  selain itu sebagai teks tanpa membedakan huruf besar/kecil.
- **Isi variabel**: nilai yang diawali `=` dihitung, misalnya `={{n}} + 1`.
- **Ulangi N kali** menyimpan nomor putaran di variabel (bawaan `{{putaran}}`).
  **Ulangi sampai** menjalankan isi blok lalu mengecek kondisi, dengan batas putaran.
- **Jalankan macro lain** memakai nama macro di daftar kiri. Variabel ikut terbawa ke
  macro tersebut dan hasilnya kembali ke macro pemanggil (maksimal 5 tingkat).
- **Tampilkan pesan** jenis Pertanyaan menyimpan `ya`/`tidak` ke variabel. Saat pesan
  terbuka, F12 tetap bisa menghentikan macro.
- **Penanganan error per step**: berhenti, lewati, ulangi, atau jalankan blok error.
  Setiap kegagalan disertai screenshot di folder `logs`.
- Setiap run penuh menghasilkan laporan HTML dan CSV di `logs/laporan` (status, durasi,
  dan pesan setiap step, termasuk baris Excel ke berapa). Buka lewat menu
  **Jalankan → Buka laporan terakhir**.

## Build aplikasi (.exe)

```powershell
.venv\Scripts\python tools\build_exe.py
```

PyInstaller sudah termasuk di `requirements.txt`.

Hasilnya `dist\MacroFlow\MacroFlow.exe` (sekitar 380 MB, build ±8 menit). Folder
`dist\MacroFlow` berisi semua yang dibutuhkan, termasuk model OCR, jadi komputer
tujuan tidak perlu Python. Salin seluruh folder itu untuk memindahkan aplikasi.

- Data (macro, log, cadangan, pengaturan) disimpan di samping exe dan tidak dihapus
  saat build ulang. Build pertama menyalin macro dan pengaturan dari folder proyek.
- Setelah build, `tools\buat_shortcut.py` membuat shortcut Desktop/Start Menu ke exe.
- Periksa hasil build dengan `dist\MacroFlow\MacroFlow.exe --self-test`. Hasilnya ada
  di `dist\MacroFlow\logs\selftest.txt` (OCR, UIA, layar, Excel, COM, input, playback).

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

Jika `dist\MacroFlow\MacroFlow.exe` sudah ada, shortcut membuka exe tersebut. Jika
belum, shortcut menjalankan `pythonw.exe main.py` (tanpa jendela terminal); tambahkan
`--source` untuk memaksa cara ini. Jalankan ulang perintah ini jika folder dipindah. Shortcut di Start Menu bisa di-pin ke
taskbar (klik kanan → Pin to taskbar).

## Tampilan

Latar jendela memakai gambar `assets/background.jpg` dengan panel kaca buram di atasnya.
Gambar latar bisa diganti lewat **Tampilan → Ganti gambar latar…** (kembali ke bawaan:
**Tampilan → Pakai gambar latar bawaan**).

- **Atas:** logo, menu (File, Edit, Flow, Jalankan, Tampilan, Bantuan), kotak cari
  macro/perintah (Ctrl+K), pilihan kecepatan, dan status. Di bawahnya tombol Rekam (F9),
  Play (F5), Dari step terpilih, Satu step, Dry run, Simpan, Undo, Redo.
- **Kiri (selalu tampil): Daftar Flow.** Semua flow tersimpan dengan kotak cari, tab
  kategori, titik status run terakhir (hijau berhasil, merah gagal, kuning dihentikan,
  emas = flow aktif), jumlah langkah, dan kapan terakhir dijalankan/diubah. Klik = pilih,
  klik dua kali = buka di Editor, tombol ▶ = langsung jalankan, klik kanan = kategori,
  ganti nama, duplikat, export, hapus. Di bawahnya navigasi Beranda, Buka Editor, Flow
  tersimpan, dan Buka folder laporan.
- **Halaman Beranda (Ctrl+1):** status, aksi cepat, hotkey global, info layar & DPI,
  tes otomatis, progres fase.
- **Halaman Editor (Ctrl+2):** statistik (step aktif, estimasi durasi, success rate, run
  terakhir) dan daftar step di tengah; tab Step, Macro, dan Variabel di kanan. Tombol ▶
  di baris menjalankan step itu saja, ✎ membuka editornya. Step yang gagal di run
  terakhir ditandai garis merah dan badge error.
- **Halaman Flow tersimpan (Ctrl+3, atau menu Flow → Lihat semua flow tersimpan):**
  tabel semua flow (nama, kategori, jumlah langkah, terakhir dijalankan, status, kapan
  diubah) yang bisa dicari dan diurutkan, plus pratinjau urutan langkah flow yang dipilih
  (blok Jika/Ulangi menjorok ke dalam). Tombol: Buka di Editor, Jalankan, Duplikat, Ganti
  nama, Export ZIP, Buka folder, Hapus.
- **Menu Flow:** Buka flow ▸ dan Jalankan flow ▸ berisi daftar semua flow tersimpan.
- **Bawah:** Log & Debugger dengan filter Semua/Info/Error/Peringatan dan Export Log.

Riwayat run disimpan di `macros/<folder>/runs.json` (200 run terakhir, tidak ikut di
export ZIP). Success rate hanya menghitung run penuh sungguhan: dry run, satu step, dan
mulai dari tengah tidak dihitung.

## Beranda dan hotkey

Aplikasi terbuka di tab **Beranda**: status, tombol Rekam/Play/Jeda/Stop, indikator
hotkey, info layar dan DPI (posisi kursor langsung), tombol menjalankan semua tes,
dan progres fase. Tab **Editor** berisi daftar macro, daftar step, dan editor step.

| Tombol | Fungsi (berlaku di jendela mana pun)                         |
|--------|--------------------------------------------------------------|
| F7     | Saat merekam: tandai awal/akhir satu putaran Excel (lihat di bawah) |
| F8     | Saat merekam: sisipkan step "tunggu loading" (lihat di bawah) |
| F9     | Mulai merekam / berhenti merekam                             |
| F10    | Jeda / lanjutkan rekam atau playback                         |
| F12    | STOP DARURAT: hentikan playback dan lepas semua tombol       |

Saat rekam/play jendela MacroFlow mengecil dan pita status muncul di atas layar.

### Tunggu loading saat merekam (F8)

Jika di tengah rekaman aplikasi sedang loading, tunggu sampai tombol atau teks yang
dituju muncul, lalu tekan **F8**:

1. Rekaman otomatis dijeda dan layar meredup.
2. Tarik kotak di sekitar tombol/teks yang baru muncul (Esc = batal).
3. Pilih **Tunggu gambar ini muncul** atau **Tunggu teks “…” muncul** (teks dibaca
   otomatis dengan OCR).
4. Rekaman lanjut. Lanjutkan klik tombol tersebut seperti biasa.

Saat diputar, macro menunggu sampai tombol/teks itu terlihat (paling lama 60 detik,
bisa diubah di editor step) lalu baru lanjut. Lama loading saat merekam tidak disimpan
sebagai jeda tetap, jadi macro tetap cepat saat loading singkat dan tetap aman saat
loading lama.

### Ulangi tiap sel Excel saat merekam (F7)

Untuk pola "salin sel di Excel → pindah ke web → tempel → kembali" yang diulang sampai
data habis, cukup rekam satu putaran:

1. Di Excel (file sudah disimpan), klik sel pertama, misalnya `A2`. Tekan **F9**.
2. Tekan **F7**, kerjakan satu putaran, lalu tekan **F7** lagi.
3. Pilih arah (⬇ ke bawah / ➡ ke samping), kapan berhenti (sel kosong, baris/kolom
   tertentu, atau N kali), jeda antar putaran, dan kolom status.

Hasilnya blok **Ulangi tiap sel**. Ctrl+C di Excel diganti step **Salin sel Excel**
(isi sel dibaca langsung lewat COM, ikut bergeser tiap putaran, dan ditaruh di
clipboard), sedangkan Alt+Tab diganti **Fokuskan jendela** tujuan. Putaran yang gagal
ditandai `Gagal: alasan` dan macro lanjut ke sel berikutnya; sel berstatus `Berhasil`
dilewati saat dijalankan ulang. Step yang sudah direkam juga bisa dibungkus lewat
tombol **🔁 Jadikan pengulangan** di Editor.

### Shortcut keyboard berulang (Alt+Tab 2x, 3x, …)

Shortcut seperti Ctrl+C, Alt+F4, atau Win+D direkam sebagai step **Kombinasi tombol**.
Jika tombol pengubah ditahan lalu tombol terakhir ditekan beberapa kali (misalnya tahan
Alt lalu Tab 3 kali), hasilnya satu step `alt+tab ×3` yang diputar dengan cara yang
sama: Alt ditahan, Tab ditekan 3 kali, lalu Alt dilepas. Jumlahnya bisa diubah di
kolom **Jumlah tekan tombol terakhir** pada editor step.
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
3. **Teks OCR**: jika parameter "Teks OCR" diisi, teks dicari di jendela target (yang
   persis sama didahulukan, lalu yang mengandung).
4. **Koordinat relatif jendela** dan **koordinat layar**: cadangan. Jika berada setelah
   UIA/gambar/OCR, cadangan baru dipakai setelah metode utama diberi waktu 1 detik.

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

## OCR dan step tunggu

OCR berjalan offline: model ikut terpasang di paket `rapidocr`. Mesin OCR dimuat di latar
beberapa detik setelah aplikasi dibuka. Sebelum dibaca, gambar diubah ke grayscale dan
diperbesar 2x.

| Step | Fungsi |
|------|--------|
| Tunggu teks (OCR) / Tunggu teks muncul | Tunggu sampai teks terbaca di area |
| Tunggu teks hilang | Tunggu sampai teks tidak terbaca lagi |
| Klik teks (OCR) | Cari teks lalu klik bagian teks itu (bisa pilih kemunculan ke-N) |
| Baca teks ke variabel | Simpan teks di area ke variabel, opsional diambil dengan regex |
| Jika teks ada | Blok: isi dijalankan jika teks terlihat sebelum batas waktu; boleh punya "Selain itu" |
| Tunggu gambar muncul / hilang | Template matching di area |
| Tunggu warna piksel | Warna #RRGGBB dengan toleransi |
| Tunggu jendela | Jendela muncul, aktif, atau tertutup (judul mengandung/persis/regex) |
| Tunggu layar diam | Area tidak berubah selama waktu tertentu |
| Tunggu file | File muncul (ukurannya sudah tidak berubah) atau hilang; boleh pola `*.pdf` |

- Mode cocok teks: **persis**, **mengandung**, atau **mirip** (toleran salah baca OCR).
- Semua step tunggu memeriksa ulang setiap "Interval cek", bisa dihentikan F12, dan
  gagal dengan pesan jelas saat batas waktu habis. Batas waktu 0 = tanpa batas.
- Saat **dry run**, kondisi tunggu hanya diperiksa sekali dan dicatat di log.
- Tombol **🔍 Tes baca teks di area** / **Tes cari gambar di area** memeriksa area sekali
  dan menampilkan teks yang terbaca, tanpa mengklik.
- **Pilih area sekecil mungkin.** OCR area kecil butuh kurang dari 1 detik, seluruh layar
  bisa 5-10 detik. Log memberi peringatan jika suatu area lambat dibaca.
- Step klik biasa juga bisa mencari target lewat teks: isi **Teks OCR** dan centang
  "Teks OCR" di urutan pencarian.

## Catatan pengujian dan batasan

- Kriteria lulus yang diuji dengan input sungguhan di Windows 11 (1920×1080, 100%):
  buka aplikasi → ketik → Ctrl+S → tutup sebanyak 10x berturut-turut (10/10, dua kali);
  Notepad buka/maksimalkan/tutup; loop Excel 50 baris lewat COM pada workbook yang
  sedang terbuka; loop 50 baris yang dihentikan lalu dilanjutkan; Alt+Tab ×1/×2;
  target tidak ditemukan menghasilkan error yang jelas tanpa klik.
- Skala layar 125%/150% tidak bisa diuji otomatis di mesin pengembangan. Gambar
  template diskalakan sesuai DPI, tetapi untuk hasil terbaik rekam di skala yang sama
  dengan saat diputar, atau ambil ulang gambarnya.
- Notepad Windows 11 menyimpan tab yang belum disimpan antar sesi; menutup jendelanya
  tidak memunculkan dialog "Simpan perubahan?".

## Menjalankan tes

```powershell
.venv\Scripts\python -m pytest
```

## Struktur proyek

```
main.py            titik masuk aplikasi
app/ui/            jendela utama, efek kaca, daftar flow, editor step, panel log, tema
app/core/          perekam, pemutar, locator, OCR, Excel, laporan, DPI, keamanan (F12)
app/actions/       aksi mouse, keyboard, tunggu, OCR, jendela, Excel, logika
app/storage/       penyimpanan macro, pengaturan, logger, riwayat run
app/selftest.py    tes mandiri (MacroFlow.exe --self-test)
tests/             unit test (pytest)
tools/             build_exe.py (build .exe) dan buat_shortcut.py
docs/PANDUAN.md    panduan pengguna
assets/            ikon aplikasi dan gambar latar (background.jpg)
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
