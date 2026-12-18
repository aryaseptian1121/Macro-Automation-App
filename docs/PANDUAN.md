# Panduan Pengguna MacroFlow

MacroFlow merekam klik dan ketikan Anda sekali, lalu mengulanginya sebanyak yang
dibutuhkan. Panduan ini untuk pengguna sehari-hari dan tidak butuh pengetahuan
pemrograman.

## 1. Membuka aplikasi

- Klik dua kali **MacroFlow** di Desktop atau Start Menu, atau buka
  `dist\MacroFlow\MacroFlow.exe`.
- Data Anda (macro, log, cadangan Excel, pengaturan) disimpan di folder yang sama
  dengan `MacroFlow.exe`. Untuk memindahkan aplikasi ke komputer lain, salin seluruh
  folder `MacroFlow`.
- Aplikasi berjalan offline. Tidak ada data yang dikirim ke internet.

### Bagian-bagian jendela

- **Daftar Flow (kiri):** semua flow (macro) yang sudah disimpan. Klik untuk memilih,
  klik dua kali untuk membuka di Editor, atau klik tombol **▶** di kartunya untuk
  langsung menjalankan. Titik warna menunjukkan hasil run terakhir: hijau berhasil,
  merah gagal, kuning dihentikan, abu-abu belum pernah dijalankan.
- **Navigasi (kiri bawah):** Beranda, Buka Editor, Flow tersimpan, Buka folder laporan.
- **Flow tersimpan:** buka dari navigasi, tekan **Ctrl+3**, atau menu
  **Flow → Lihat semua flow tersimpan**. Di sini terlihat semua flow dalam tabel, dan
  isi langkah flow yang dipilih tampil di kanan tanpa perlu membuka Editor. Dari sini
  Anda juga bisa menjalankan, menduplikat, mengganti nama, meng-export, dan menghapus flow.
- **Menu Flow → Buka flow / Jalankan flow:** pilih flow langsung dari menu.
- **Gambar latar:** ganti lewat **Tampilan → Ganti gambar latar…**.

## 2. Tombol penting (berlaku di jendela mana pun)

| Tombol | Fungsi |
|--------|--------|
| **F9** | Mulai merekam / berhenti merekam |
| **F10** | Jeda / lanjutkan rekaman atau playback |
| **F12** | **STOP DARURAT**: hentikan macro dan lepas semua tombol |
| **F8** | Saat merekam: tambahkan "tunggu loading" (lihat bagian 4) |
| **F7** | Saat merekam: tandai awal/akhir satu putaran Excel (lihat bagian 5) |

Selama rekam atau putar, jendela MacroFlow mengecil dan pita status muncul di atas
layar.

## 3. Merekam macro pertama

1. Klik **Baru** di panel kiri lalu beri nama, misalnya `Input Resi`.
2. Buka aplikasi yang akan diotomasi.
3. Tekan **F9**. Lakukan pekerjaan seperti biasa: klik, ketik, pakai shortcut.
4. Tekan **F9** lagi untuk berhenti. Step hasil rekaman muncul di daftar step.
5. Klik **Simpan** (Ctrl+S).
6. Klik **Play** (atau tekan F5 saat jendela MacroFlow aktif). Setelah hitung mundur 3 detik, macro berjalan.

Tips:

- Centang **Dry run** untuk mencoba macro tanpa klik/ketik sungguhan. Log
  menampilkan apa yang akan dilakukan.
- Tombol ▶ di baris step menjalankan satu step saja.
- Jika ada password, buat **variabel rahasia** di tab Macro → Variabel. Ketikan di
  kolom password tidak pernah direkam.

## 4. Menunggu loading (F8)

Masalah paling umum pada macro: aplikasi kadang lambat, sehingga macro mengklik
tombol yang belum muncul. Solusinya, saat merekam:

1. Klik sesuatu yang memicu loading (misalnya tombol **Cari**).
2. Tunggu sampai tombol atau teks yang Anda butuhkan **sudah terlihat**.
3. Tekan **F8**. Rekaman dijeda dan layar meredup.
4. Tarik kotak di sekitar tombol/teks itu. Tekan Esc untuk batal.
5. Pilih:
   - **Tunggu gambar ini muncul**: cocok untuk tombol atau ikon.
   - **Tunggu teks “…” muncul**: cocok untuk tulisan seperti "Data tersimpan".
     Teks dibaca otomatis.
6. Rekaman lanjut. Klik tombol tersebut seperti biasa.

Saat diputar, macro menunggu sampai tombol/teks itu muncul (paling lama 60 detik),
lalu baru melanjutkan. Jika muncul cepat, macro juga lanjut cepat. Jika tidak muncul
dalam 60 detik, macro berhenti dengan pesan yang jelas. Batas waktunya bisa diubah di
editor step.

## 5. Ulangi tiap sel Excel (F7)

Untuk pekerjaan berulang seperti: salin teks 1 di Excel → pindah ke web → tempel →
kembali ke Excel → salin teks 2 → … sampai data habis. Cukup rekam **satu putaran**,
MacroFlow yang mengulang sisanya.

1. Simpan file Excel-nya dulu (harus punya nama file).
2. Di Excel, klik **sel pertama** yang mau diproses, misalnya `A2`.
3. Tekan **F9** untuk mulai merekam.
4. Tekan **F7**. Pita status menampilkan "🔁 Putaran mulai di A2".
5. Kerjakan satu putaran seperti biasa: Ctrl+C di Excel → Alt+Tab ke web → klik
   kolom isian → Ctrl+V → Enter → Alt+Tab kembali ke Excel. F8 (tunggu loading)
   tetap bisa dipakai.
6. Tekan **F7** lagi. Pilih:
   - **Arah**: ⬇ ke bawah (A2, A3, A4…) atau ➡ ke samping (A2, B2, C2…).
   - **Berhenti**: sampai ketemu sel kosong, sampai baris/kolom tertentu, atau
     sejumlah putaran.
   - **Jeda antar putaran**.
   - **Status**: kolom (atau baris, jika ke samping) tempat menulis
     **Berhasil**/**Gagal**. Bawaannya kolom kosong pertama di kanan data.
7. Tekan **F9** untuk berhenti merekam, lalu **Simpan**.

Hasilnya satu blok **Ulangi tiap sel** di Editor. Supaya tidak meleset, MacroFlow
otomatis merapikan isinya:

| Yang direkam | Yang dijalankan |
|---|---|
| Ctrl+C di Excel | **Salin sel Excel**: isi sel dibaca langsung dan ditaruh di clipboard; selnya ikut bergeser tiap putaran |
| Alt+Tab | **Fokuskan jendela** tujuan (misalnya "Google Chrome" atau nama file Excel) |
| Ctrl+V dan langkah lain | Tetap seperti direkam |

Jika dalam satu putaran Anda menyalin beberapa sel (misalnya A2 lalu B2), semuanya
ikut bergeser: putaran berikutnya A3 dan B3. Isi sel juga tersedia sebagai variabel
`{{sel}}`, `{{sel2}}`, …, serta `{{baris}}`, `{{kolom}}`, dan `{{putaran}}`.

Jika satu putaran gagal (misalnya web error), sel itu ditandai **Gagal: alasan**, lalu
macro lanjut ke sel berikutnya. Saat dijalankan ulang, sel berstatus **Berhasil**
dilewati, jadi aman untuk melanjutkan pekerjaan yang terputus. F12 tetap bisa
menghentikan kapan saja (sel yang sedang berjalan ditandai **Dihentikan**).

Sudah terlanjur merekam tanpa F7? Pilih step-step satu putaran di Editor, lalu klik
**🔁 Jadikan pengulangan**, isi file Excel dan sel pertama.

## 6. Shortcut keyboard (Alt+Tab, Ctrl+C, …)

Shortcut direkam sebagai step **Kombinasi tombol**. Contoh:

- Tahan **Alt**, tekan **Tab** 2 kali, lepas Alt → step `alt+tab ×2`
  (pindah ke jendela kedua sebelumnya).
- **Ctrl+C**, **Ctrl+V**, **Alt+F4**, **Win+D**, dan seterusnya.

Saat diputar, tombol pengubah (Ctrl/Alt/Shift/Win) ditahan selama tombol terakhir
ditekan berulang, persis seperti saat direkam. Jumlah tekan bisa diubah di kolom
**Jumlah tekan tombol terakhir**.

Catatan: Alt+Tab bergantung pada urutan jendela saat itu. Agar lebih pasti, gunakan
step **Fokuskan jendela** (berdasarkan judul jendela). Di dalam pengulangan F7, Alt+Tab
otomatis diganti menjadi **Fokuskan jendela**.

## 7. Mengubah step

Klik step di daftar, lalu ubah di panel kanan.

- **🎯 Pilih target di layar**: tunjuk ulang tombol yang harus diklik.
- **🔍 Tes cari target**: memeriksa apakah tombol bisa ditemukan sekarang, tanpa
  mengklik.
- **Jeda sesudah**: waktu tunggu tetap setelah step selesai.
- **Jika gagal** dan **Coba ulang**: berhenti, lewati step, ulangi, atau jalankan blok error.
- Tambah step lewat menu **Edit → Tambah step**, misalnya tunggu, Excel, atau logika.

## 8. Mencari tombol walau posisinya berubah

Setiap klik yang direkam menyimpan beberapa cara untuk menemukan tombolnya kembali:

1. **Elemen UIA**: nama/ID tombol dari Windows (paling tepat).
2. **Gambar**: potongan gambar di sekitar titik klik.
3. **Teks OCR**: tulisan pada tombol.
4. **Posisi relatif jendela** dan **posisi layar**: cadangan terakhir.

Jika tombol tidak ditemukan dengan cara mana pun, MacroFlow **tidak** mengklik
sembarang tempat. Macro berhenti, screenshot disimpan di folder `logs`, dan pesannya
menjelaskan apa yang tidak ditemukan.

## 9. Excel dan loop per baris

Contoh: memasukkan 50 nomor resi dari Excel ke aplikasi.

1. Siapkan Excel dengan baris judul (header), misalnya `No Resi | Nama | Jumlah`.
2. Tambah step **Buka Excel** dan pilih filenya.
3. Tambah step **Ulangi tiap baris**, lalu step-step isinya, lalu **Akhir blok**.
4. Di dalam blok, pakai isi kolom sebagai variabel: ketik `{{No Resi}}`,
   `{{Nama}}`, dan seterusnya. `{{baris}}` berisi nomor baris.
5. Jalankan.

Setiap baris yang selesai diberi status di kolom **Status** (`Berhasil`, `Gagal`, atau
`Dihentikan`) dan kolom **Keterangan** (pesan error atau waktu selesai). Kolom ini
dibuat otomatis jika belum ada, dan file disimpan setiap baris.

- Baris yang gagal dicatat lalu macro lanjut ke baris berikutnya.
- Jika Anda menekan F12 di tengah jalan lalu menjalankan lagi, baris yang sudah
  `Berhasil` dilewati, sehingga pekerjaan dilanjutkan dari baris yang belum selesai.
- File asli disalin ke folder `backups` sebelum ditulis.
- Jika file sedang terbuka di Excel, MacroFlow memakai Excel yang terbuka itu
  (mode COM). Jika tidak, file ditulis langsung. Untuk file berisi grafik, gambar,
  atau pivot, buka file di Excel dulu supaya isinya aman.

## 10. Logika

- **Isi variabel**: `nama = Ani`. Nilai berawalan `=` dihitung, misalnya `={{n}} + 1`.
- **Jika / Selain itu**: bandingkan dua nilai, misalnya `{{status}}` sama dengan
  `Lunas`. Angka dibandingkan sebagai angka (mendukung `1.250.000`).
- **Ulangi N kali** dan **Ulangi sampai** (dengan batas putaran supaya tidak macet).
- **Jalankan macro lain**: berguna untuk bagian yang sering dipakai, misalnya login.
- **Tampilkan pesan**: berhenti sebentar dan tanya Ya/Tidak ke pengguna.
- **Buka aplikasi**, **Fokuskan/Maksimalkan/Tutup jendela**.
- **Tunggu**: gambar/teks muncul atau hilang, jendela, warna piksel, layar diam, file
  muncul (misalnya hasil download).

## 11. Melihat hasil

- **Log & Debugger** (panel bawah) menampilkan semua yang terjadi secara langsung.
- Setiap run menghasilkan **laporan** HTML dan CSV. Buka lewat menu
  **Jalankan → Buka laporan terakhir**. Laporan berisi status, durasi, dan pesan setiap
  step, termasuk baris Excel ke berapa.
- Screenshot saat gagal ada di folder `logs`.

## 12. Masalah yang sering terjadi

| Masalah | Penyebab dan solusi |
|---------|---------------------|
| Klik meleset setelah tampilan berubah | Pakai **🎯 Pilih target di layar** lalu **🔍 Tes cari target**. |
| Macro terlalu cepat untuk aplikasi | Tambahkan tunggu loading (F8 saat merekam) atau step **Tunggu**. |
| Skala layar diubah (125%/150%) | Coba **Tes cari target**. Gambar diskalakan otomatis; jika masih gagal, ambil ulang gambarnya. |
| Aplikasi target berjalan sebagai Administrator | Jalankan MacroFlow sebagai Administrator juga (klik kanan → Run as administrator). |
| File Excel "sedang dibuka" | Tutup file di Excel, atau biarkan terbuka dan pilih mode COM. |
| Hotkey F9/F12 tidak bereaksi | Lihat kotak **Hotkey global** di Beranda. Aplikasi lain mungkin memakai tombol yang sama. |
| Ingin memeriksa instalasi | Jalankan `MacroFlow.exe --self-test`, lalu buka `logs\selftest.txt`. |

## 13. Keamanan

- Variabel rahasia (password) disimpan di Windows Credential Manager, tidak pernah di
  file macro atau log.
- F12 selalu menghentikan macro, juga saat macro sedang menunggu.
- Macro tidak pernah mengklik jika target tidak ditemukan.
