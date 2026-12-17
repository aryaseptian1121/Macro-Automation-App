# MacroFlow: Instruksi Proyek

## Peran

Kamu senior Python developer yang ahli otomasi desktop Windows. Bangun aplikasi desktop **MacroFlow**, macro recorder yang berdiri sendiri, untuk pekerjaan operasional dan olah data. Pengguna bukan programmer ahli. Semua teks UI dan pesan error memakai bahasa Indonesia.

## Aturan kerja

- Kerjakan per FASE. Setelah satu fase, jelaskan cara menjalankan dan mengujinya, lalu tunggu konfirmasi saya.
- Tulis file lengkap, tanpa placeholder atau TODO.
- Cek dokumentasi resmi sesuai versi library yang terpasang. Jangan mengarang nama fungsi. Kunci versi di `requirements.txt`.
- Jangan klaim fitur berhasil kalau belum dites.
- Setelah tiap fase, perbarui centang di bagian "Fase" pada file ini.

## Stack

Python 3.11+, Windows 10/11, harus bisa jalan offline.

PySide6, pynput, pywinauto (backend `uia`), pywin32, mss, opencv-python, numpy, rapidocr + onnxruntime, openpyxl, psutil, pyperclip, pytest, PyInstaller.

## Struktur folder

```
main.py
app/ui/        main_window, step_list, step_editor, overlay_picker, log_panel
app/core/      recorder, player, locator, waiter, variables, safety
app/actions/   mouse, keyboard, ocr, image, excel, app_launcher, window, logic
app/storage/   macro_repo, settings, logger
macros/  assets/  logs/  backups/  tests/
```

Pisahkan UI dari logika. Perekaman dan playback jalan di thread terpisah, komunikasi ke UI lewat signal Qt.

## Format macro

JSON dengan field `schema_version`.

- Macro: `name`, `description`, `target_window`, `variables`, `settings`, `steps`.
- Step: `id`, `type`, `label`, `enabled`, `params`, `timeout_s`, `retry`, `delay_after_ms`, `on_error` (`stop` | `skip` | `retry` | `jalankan_blok`).
- Gambar template disimpan sebagai PNG di folder milik macro, pakai path relatif.

## Perekaman

- Tombol Rekam, Jeda, Stop. Hotkey global: F9 mulai/stop, F10 jeda, F12 STOP DARURAT.
- Rekam klik kiri/kanan/tengah, dobel klik, drag, scroll, ketikan, hotkey, dan jeda antar aksi. Gerakan mouse penuh bersifat opsional.
- Gabungkan ketikan beruntun menjadi satu step `type_text`.
- Abaikan klik pada jendela MacroFlow sendiri.
- Saat klik, simpan: koordinat layar, koordinat relatif jendela, judul dan proses jendela, info elemen UIA (`automation_id`, `name`, `control_type`), potongan gambar sekitar titik, dan offset titik kliknya. Ambil gambar SEBELUM tampilan berubah akibat klik.
- Isi kolom password tidak boleh direkam. Sediakan variabel rahasia yang disimpan di Windows Credential Manager.

## Akurasi klik

- Aktifkan DPI awareness Per-Monitor V2 sebelum UI dibuat. Dukung multi monitor, termasuk koordinat negatif.
- Locator mencoba berurutan:
  1. Elemen UIA
  2. Template matching OpenCV (ambang default 0.85)
  3. Teks OCR
  4. Koordinat relatif jendela
- Urutan dan ambang bisa diatur per step.
- Kalau ada lebih dari satu kecocokan, pilih yang terdekat dengan posisi rekaman. Kalau tetap ambigu, anggap gagal.
- Jangan pernah klik jika target tidak ditemukan.
- Fokuskan jendela target sebelum klik.
- Tombol "Tes Cari Target" menyorot posisi yang ditemukan tanpa mengklik.

## Pilih titik dan area

Overlay transparan seluruh layar untuk memilih satu titik atau kotak area, dengan kaca pembesar dan tampilan koordinat. Dipakai untuk klik manual, area OCR, dan template gambar. Esc untuk batal.

## Jenis step

- **Mouse:** `click`, `double_click`, `right_click`, `drag`, `scroll`, `move`.
- **Keyboard:** `type_text` (opsi tempel lewat clipboard), `press_key`, `hotkey`.
- **OCR:** `ocr_wait_text`, `ocr_click_text`, `ocr_read_to_variable`, `if_text_exists`. Parameter: area, teks, mode cocok (persis/mengandung/mirip), abaikan huruf besar kecil, confidence minimum. Lakukan preprocessing (grayscale, perbesar 2x).
- **Tunggu:** `wait_seconds`, `wait_text`, `wait_text_gone`, `wait_image`, `wait_image_gone`, `wait_pixel_color`, `wait_window`, `wait_screen_stable`, `wait_file`. Semua pakai polling dengan timeout dan bisa dihentikan F12.
- **Aplikasi:** `open_app` (exe, lnk, dokumen, URL, argumen), `focus_window`, `maximize_window`, `close_window`. `open_app` menunggu jendela siap dan tidak membuka ulang kalau sudah terbuka.
- **Excel:** `excel_open`, `excel_read_cell`, `excel_write_cell`, `excel_for_each_row`, `excel_find_row`, `excel_append_row`, `excel_save`.
- **Logika:** `set_variable`, `if_else`, `loop`, `repeat_until`, `run_macro`, `message_box`, `screenshot`.

## Excel

- openpyxl untuk file tertutup, COM (pywin32) untuk workbook yang sedang terbuka. Deteksi otomatis. Thread playback harus inisialisasi COM.
- Backup file ke folder `backups` sebelum menulis pertama kali.
- `excel_for_each_row`: pilih sheet dan baris header, kolom dipakai lewat `{{NamaKolom}}`, ada filter baris, serta kolom Status dan Keterangan.
- Simpan progres per baris. Baris berstatus Berhasil dilewati saat dijalankan ulang.
- Nomor resi/AWB dibaca dan ditulis sebagai teks supaya angka panjang tidak rusak.
- openpyxl bisa menghilangkan sebagian objek file. Beri peringatan untuk file berisi macro atau objek kompleks dan arahkan ke mode COM.

## Playback dan keamanan

- Play, Pause, Stop, jalankan dari step terpilih, jalankan satu step, mode dry run.
- Kecepatan 0.5x sampai 3x hanya memengaruhi jeda, bukan timeout.
- Hitung mundur 3 detik sebelum mulai.
- F12 menghentikan dalam kurang dari 0.5 detik dan melepas semua tombol yang tertahan.
- Kalau gagal: screenshot, catat log, jalankan `on_error`.

## UI

Tema gelap.

- Kiri: daftar macro.
- Tengah: daftar step (drag untuk urutkan, centang aktif, duplikat, hapus, undo/redo).
- Kanan: editor parameter step.
- Bawah: log realtime.
- Atas: Rekam, Stop, Play, Pause, Simpan.

Step yang sedang jalan disorot. Jendela mengecil saat rekam dan play. Ada import/export macro sebagai ZIP.

## Fase

- [x] 1. Kerangka aplikasi, format JSON, simpan/muat, daftar step.
- [x] 2. Rekam dan playback mouse dan keyboard, F12, DPI awareness.
- [x] 3. Overlay picker, locator UIA dan template gambar.
- [x] 4. OCR dan semua step tunggu.
- [ ] 5. Buka aplikasi dan kontrol jendela.
- [ ] 6. Excel dan loop per baris.
- [ ] 7. Logika, penanganan error, laporan hasil.
- [ ] 8. Unit test, build .exe dengan PyInstaller (pastikan model OCR ikut terbawa), panduan pengguna.

## Kriteria lulus

- Macro membuka Notepad, mengetik, dan menyimpan file, 10 kali berturut-turut tanpa gagal.
- Klik tetap tepat setelah jendela dipindah, di skala layar 100%, 125%, dan 150%.
- Loop 50 baris Excel dummy mengisi status tiap baris dan bisa dilanjutkan setelah dihentikan.
- Target tidak ditemukan menghasilkan error jelas, bukan klik salah.
