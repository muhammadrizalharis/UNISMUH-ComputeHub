# Rencana: Hosting Web Pengguna ("Web Saya")

Status: **RANCANGAN — belum dikerjakan.** Menunggu keputusan kebijakan (Bagian 10) dari admin
dan Kepala IT sebelum implementasi dimulai.
Disusun atas permintaan admin (Muhammad Rizal Haris), 10 Desember 2026.

## 1. Latar belakang

Beberapa pengguna (mahasiswa dan dosen) ingin menjalankan aplikasi yang **aktif terus**: web
hasil tugas akhir, API model, bot Telegram, atau dasbor riset. Saat ini ComputeHub tidak punya
wadah untuk itu:

| Fasilitas | Batas | Cocok untuk web 24 jam? |
|---|---|---|
| Job Batch | Sisa kuota GPU harian; selalu memesan GPU | Tidak |
| Notebook | Maks. 8 jam per sesi | Tidak |
| Devbox | Maks. 12 jam (izin admin "jalan terus" maks. 7 hari) | Tidak |

Semua fasilitas di atas juga berhenti saat server dipelihara dan **tidak menyala lagi sendiri**.
Sejak v2.0.5, Bantuan menyarankan aplikasi semacam ini dijalankan di hosting luar.

Padahal server yang sama sudah menjalankan beberapa web milik admin secara andal, dengan pola:
**container Docker yang menyala ulang otomatis** + **Cloudflare Tunnel** (domain milik pemilik
web, tanpa IP publik dan tanpa membuka port kampus). Rancangan ini menawarkan pola yang sama
kepada pengguna ComputeHub, dengan batas dan pengawasan.

## 2. Tujuan dan batasan

**Tujuan**
- Pengguna yang disetujui dapat menjalankan web/API/bot yang **tetap menyala** selama server
  menyala, dan **menyala lagi sendiri** setelah server reboot atau aplikasinya crash.
- **Domain tetap milik pengguna** (lewat akun Cloudflare pengguna sendiri). Kampus tidak perlu
  membuka port atau menyediakan IP publik.
- Tidak mengganggu fungsi utama ComputeHub (GPU untuk riset) maupun layanan lain di server.

**Di luar cakupan (tidak didukung)**
- Pemakaian GPU untuk layanan 24 jam (GPU tetap untuk Job/Notebook/Devbox).
- Server email, VPN/proxy, torrent, game server, penambangan kripto, hosting berkas publik besar.
- Jaminan ketersediaan (SLA). Web ikut mati saat server dipelihara atau mati.

## 3. Alur pengguna

1. **Siapkan kode** di Penyimpanan, folder `Web/<nama-web>/`. Kode bisa diunggah atau dikerjakan
   di Devbox (VS Code), sehingga alurnya: kembangkan di Devbox → jalankan sebagai Web.
2. **Ajukan permohonan** di menu baru **Web Saya**: nama, tujuan, jenis (Node.js / Python /
   situs statis), perintah instal dan perintah jalan, port, perkiraan pengunjung.
3. **Admin meninjau** dan menyetujui dengan masa berlaku (mis. 3 bulan) dan batas sumber daya,
   atau menolak dengan alasan. Pengguna mendapat notifikasi.
4. **Pengguna menghubungkan domain**:
   - Di akun Cloudflare-nya: Zero Trust → Networks → Tunnels → buat tunnel → salin **token**.
   - Tempel token di ComputeHub (disimpan terenkripsi, tidak pernah ditampilkan lagi).
   - Di Cloudflare, tambahkan *Public Hostname* (mis. `toko.domainsaya.id`) dengan service
     `http://app:<port>`. Halaman ComputeHub menampilkan nilai ini siap salin.
5. **Deploy**: ComputeHub menjalankan langkah instal (mis. `npm ci`) lalu menyalakan web.
   Pengguna melihat status, log, dan pemakaian CPU/RAM; tombol **Deploy ulang**, **Hentikan**,
   **Nyalakan**.
6. **Masa berlaku**: notifikasi 7 hari sebelum habis; pengguna bisa meminta perpanjangan. Bila
   habis, web dihentikan (berkas tetap ada di Penyimpanan).

## 4. Arsitektur

```
 Internet ──► Cloudflare (domain milik pengguna)
                   │  (koneksi KELUAR dari server; tidak ada port masuk)
                   ▼
   ┌──────────── jaringan pribadi per web: ch-web-<id> ─────────────┐
   │  ch-web-<id>-tunnel (cloudflared, token pengguna)              │
   │          │  http://app:<port>                                  │
   │          ▼                                                     │
   │  ch-web-<id> (alias "app"): Node/Python/statis, tanpa GPU      │
   │          └─ /app  ⇐  Penyimpanan pengguna: Web/<nama-web>/     │
   └────────────────────────────────────────────────────────────────┘
        Keluar ke internet: boleh (npm, pip, API luar)
        Ke jaringan kampus/LAN, layanan server lain: DIBLOKIR
```

- **Satu jaringan Docker per web.** Web dan tunnel-nya saling terhubung, tetapi tidak bisa
  melihat web lain, Devbox, Job, maupun layanan internal server. Subnet kecil (/28) dipilih
  eksplisit dari rentang khusus agar tidak menghabiskan *address pool* Docker.
- **Kode tidak dibangun dari Dockerfile pengguna (Fase 1).** Web berjalan di atas image runtime
  resmi yang dipilih admin (Node LTS, Python, server statis), dipatok ke digest tertentu.
  Dockerfile kustom baru dipertimbangkan di Fase 3.
- **Langkah instal** berjalan di container sementara dengan batas yang sama dan batas waktu
  (mis. 15 menit). Hasil instal (`node_modules`, `.venv`) disimpan di folder web pengguna.
- **Yang di-mount hanya folder web itu**, bukan seluruh Penyimpanan pengguna.

## 5. Keandalan: tetap menyala dan menyala lagi sendiri

| Kejadian | Perilaku |
|---|---|
| Aplikasi crash | Docker menyalakan ulang otomatis (restart policy), dengan batas percobaan agar tidak berputar tanpa henti. |
| Backend ComputeHub di-restart | **Web tidak terpengaruh** (container berdiri sendiri); backend memungut kembali statusnya saat menyala, seperti Devbox. |
| Server reboot / listrik padam | Backend menyalakan semua web yang disetujui **setelah penyimpanan NFS siap** (lihat catatan). |
| Mode Pemeliharaan ComputeHub | Web yang berjalan tidak dihentikan; deploy baru ditahan. |
| Masa berlaku habis / admin menangguhkan | Web dihentikan, berkas tetap ada. |

**Catatan penting (temuan desain):** penyimpanan pengguna ada di NFS. Bila Docker menyalakan web
saat boot *sebelum* NFS ter-mount, web akan melihat folder kosong. Karena itu penyalaan saat boot
**dikendalikan backend** (yang sudah menunggu NFS siap), bukan oleh restart policy Docker saja.
Perilaku restart policy Docker saat boot diverifikasi ulang saat implementasi.

## 6. Keamanan

- **Container keras:** `--cap-drop ALL`, `no-new-privileges`, proses non-root, batas PID, CPU,
  dan RAM (pola yang sama dengan Job/Devbox), `/tmp` sebagai tmpfs, log dibatasi ukurannya.
- **Penyaringan lalu lintas keluar** (aturan firewall khusus jaringan `ch-web-*`):
  - Blokir alamat privat dan internal (10/8, 172.16/12, 192.168/16, 100.64/10, 169.254/16):
    web tidak bisa menjangkau LAN kampus, VM lain, maupun layanan internal server.
  - Blokir SMTP keluar (port 25) untuk mencegah spam.
  - Aturan dibuat permanen (bertahan reboot).
- **Rahasia** (token tunnel, variabel lingkungan seperti API key) disimpan **terenkripsi** di
  database dengan kunci terpisah dari kunci login; tidak pernah dikirim balik ke browser.
- **Persetujuan admin wajib** untuk setiap web, dengan masa berlaku. Semua tindakan (ajukan,
  setujui, deploy, hentikan, tangguhkan) tercatat di Log Aktivitas Admin dan jejak per web.
- **Deteksi penyalahgunaan:** CPU tinggi terus-menerus (mis. >90% selama >1 jam, indikasi
  penambangan) memicu peringatan admin dan opsi tangguhkan otomatis. Tombol **Tangguhkan**
  untuk admin di setiap web.
- **Ketentuan pemakaian** yang harus disetujui pengguna saat mengajukan (konten terlarang,
  phishing, penambangan, proxy/VPN, data pribadi tanpa izin).

## 7. Sumber daya dan kapasitas

| Batas | Nilai bawaan (dapat diatur admin) |
|---|---|
| Jumlah web per pengguna | Mahasiswa 1, dosen 3, admin tanpa batas |
| Jumlah web di seluruh server | 20 |
| CPU per web | 1 vCPU (maks. 2) |
| RAM per web | 1 GB (maks. 4 GB) |
| Penyimpanan | Masuk kuota Penyimpanan pengguna |
| GPU | Tidak ada |

Perkiraan kasar pada batas penuh (20 web × 1 GB): ±20 GB RAM dan hingga 20 vCPU, sebagian kecil
dari kapasitas server. Pemakaian nyata biasanya jauh lebih rendah karena web kecil banyak diam.

## 8. Data dan backup

- Kode dan berkas web ada di Penyimpanan pengguna, jadi **ikut backup harian** yang sudah ada.
- **Database:** Fase 1 hanya mendukung berkas lokal (mis. SQLite) di folder web. Pengguna
  diingatkan bahwa backup berkas database yang sedang ditulis bisa tidak konsisten; disarankan
  ekspor berkala. Database terkelola (PostgreSQL per web + dump masuk backup) di Fase 3.
- Log aplikasi disimpan terbatas (mis. 3 × 10 MB per web) dan bisa dilihat di halaman web.

## 9. Rincian teknis (untuk implementasi)

**Model data** — tabel baru `web_apps`: id, user_id, nama, slug, runtime, path sumber, perintah
instal, perintah jalan, port, env (terenkripsi), token tunnel (terenkripsi), status
(`pending`/`approved`/`running`/`stopped`/`suspended`/`rejected`/`expired`), batas CPU/RAM,
disetujui oleh/kapan, kedaluwarsa, terakhir deploy, galat terakhir. Ditambahkan otomatis lewat
schema sync (aditif).

**API** (prefix `/api/v1`)
- Pengguna: `GET/POST /web-apps`, `PATCH /web-apps/{id}` (konfigurasi, env, token),
  `POST /web-apps/{id}/deploy|start|stop`, `GET /web-apps/{id}/logs`, `DELETE /web-apps/{id}`.
- Admin: `GET /admin/web-apps`, `POST /admin/web-apps/{id}/approve|reject|suspend|extend`.

**Layanan backend** — `services/webapps.py` mengikuti pola `devbox.py`: pengelola state,
penyalaan saat startup (setelah NFS siap), loop pemantau (status container, CPU/RAM, masa berlaku,
peringatan), adopsi container saat backend restart.

**Antarmuka** — menu **Web Saya** (pengguna) dan **Admin → Hosting Web** (tinjau, setujui,
tangguhkan, pemakaian). Bantuan, bot Bantuan, panduan PDF, dan catatan rilis diperbarui.

## 10. Keputusan yang dibutuhkan (admin + Kepala IT)

1. **Izin dasar:** bolehkah server kampus menjalankan web milik pengguna yang terbuka ke internet
   (lewat Cloudflare Tunnel milik pengguna)?
2. **Siapa yang boleh mengajukan:** dosen dan admin saja, atau mahasiswa juga (mis. dengan
   rekomendasi dosen pembimbing)?
3. **Batas bawaan** di Bagian 7 dan **masa berlaku** bawaan (usul: 3 bulan, dapat diperpanjang).
4. **Ketentuan pemakaian** dan konsekuensi pelanggaran.
5. **Penyaringan keluar** di Bagian 6: cukup, atau perlu daftar blokir tambahan sesuai kebijakan
   jaringan kampus?
6. Perlukah opsi **subdomain kampus** untuk pengguna tanpa domain sendiri (butuh DNS wildcard dan
   sertifikat dari tim IT)?

## 11. Tahapan dan perkiraan usaha

Ukuran usaha: S = beberapa jam, M = 1–2 hari, L = beberapa hari.

| Fase | Isi | Usaha |
|---|---|---|
| 0 | Keputusan Bagian 10, ketentuan pemakaian | — |
| 1 | Permohonan + persetujuan admin, runtime Node/Python/statis, jaringan per web + tunnel pengguna, penyaringan keluar, batas sumber daya, log, penyalaan saat boot, menu Web Saya + Admin, dokumentasi, tes | L |
| 2 | Ambil kode dari repo Git, grafik pemakaian, tangguhkan otomatis saat CPU tak wajar, opsi subdomain kampus (bila disetujui) | M |
| 3 | Dockerfile kustom (build terbatas), database PostgreSQL terkelola + dump ke backup | L |

## 12. Risiko dan mitigasi

| Risiko | Mitigasi |
|---|---|
| Web dipakai untuk konten terlarang/phishing atas nama server kampus | Persetujuan admin, ketentuan pemakaian, tombol tangguhkan, jejak audit; domain milik pengguna sehingga tanggung jawab jelas |
| Penambangan kripto / beban CPU berlebihan | Batas CPU per web, deteksi CPU tinggi, tangguhkan otomatis |
| Web menyerang jaringan kampus atau layanan internal | Jaringan per web + blokir alamat privat/internal |
| Kebocoran token/API key | Enkripsi di database, tidak pernah ditampilkan ulang |
| Web menghabiskan RAM server bersama | Batas RAM per web dan batas jumlah web |
| Folder kosong saat boot (NFS belum siap) | Penyalaan saat boot oleh backend setelah NFS siap |
| Harapan "selalu menyala" | Dinyatakan tanpa SLA; jadwal pemeliharaan diumumkan seperti biasa |
