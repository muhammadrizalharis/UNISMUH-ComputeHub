# Rencana: Hosting Web Pengguna ("Web Saya")

Status: **Fase 1 SELESAI — dirilis sebagai v2.1.0 (10 Des 2026).** Fase 2 dan 3 belum dikerjakan.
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
- Semua pengguna ComputeHub dapat mengajukan web/API/bot yang **tetap menyala** selama server
  menyala, dan **menyala lagi sendiri** setelah server reboot atau aplikasinya crash.
- Dua cara akses, bisa dipakai bersamaan:
  - **Domain milik pengguna** (lewat akun Cloudflare pengguna sendiri), terbuka ke internet.
    Kampus tidak perlu membuka port atau menyediakan IP publik.
  - **Jaringan kampus**: `http://<alamat server>:<port>`, hanya bisa dibuka dari jaringan
    kampus/server. Untuk pengguna yang tidak punya domain.
- Batas jumlah web, CPU, RAM, dan masa berlaku diatur seperti batas lain: bawaan per peran,
  dan dapat diubah per pengguna di **Kelola Kebijakan**.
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
3. **Admin meninjau** dan menyetujui atau menolak dengan alasan. Batas sumber daya dan masa
   berlaku otomatis mengikuti kebijakan pengguna (bawaan peran atau Kelola Kebijakan); admin bisa
   mengubahnya saat menyetujui. Pengguna mendapat notifikasi.
4. **Pengguna memilih cara akses** (salah satu atau keduanya):
   - **Jaringan kampus** (tanpa domain): ComputeHub memberi port tetap dari rentang khusus, dan
     web dibuka di `http://<alamat server>:<port>` dari jaringan kampus. Tanpa langkah tambahan.
   - **Domain sendiri**: di akun Cloudflare pengguna, Zero Trust → Networks → Tunnels → buat
     tunnel → salin **token**, lalu tempel di ComputeHub (disimpan terenkripsi, tidak pernah
     ditampilkan lagi). Di Cloudflare, tambahkan *Public Hostname* (mis. `toko.domainsaya.id`)
     dengan service `http://app:<port>`. Halaman ComputeHub menampilkan nilai ini siap salin.
5. **Deploy**: ComputeHub menjalankan langkah instal (mis. `npm ci`) lalu menyalakan web.
   Pengguna melihat status, log, dan pemakaian CPU/RAM; tombol **Deploy ulang**, **Hentikan**,
   **Nyalakan**.
6. **Masa berlaku**: notifikasi 7 hari sebelum habis; pengguna bisa meminta perpanjangan. Bila
   habis, web dihentikan (berkas tetap ada di Penyimpanan).

## 4. Arsitektur

```
 Internet ──► Cloudflare (domain milik pengguna)          Jaringan kampus
                   │  (koneksi KELUAR dari server)           │  http://<alamat server>:<port>
                   ▼                                         │  (port dari rentang 21000–21999)
   ┌──────────── jaringan pribadi per web: ch-web-<id> ──────┼──────┐
   │  ch-web-<id>-tunnel (cloudflared, token pengguna)       │      │
   │          │  http://app:<port>                           │      │
   │          ▼                                              ▼      │
   │  ch-web-<id> (alias "app"): Node/Python/statis, tanpa GPU      │
   │          └─ /app  ⇐  Penyimpanan pengguna: Web/<nama-web>/     │
   └────────────────────────────────────────────────────────────────┘
        Keluar ke internet: boleh (npm, pip, API luar)
        Keluar ke jaringan kampus/LAN, layanan server lain: DIBLOKIR
```

- **Akses jaringan kampus:** port web dipublikasikan hanya di antarmuka jaringan kampus server
  (bukan semua antarmuka), dari rentang khusus **21000–21999** yang saat ini kosong. Port tetap
  per web (tidak berubah saat deploy ulang atau reboot). Sidecar tunnel hanya dibuat bila
  pengguna memakai domain sendiri.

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
- **Akses masuk:**
  - Jaringan kampus: siapa pun di jaringan kampus bisa membuka web lewat `alamat server:port`.
    Halaman/login di dalam web menjadi tanggung jawab pemiliknya; ComputeHub mengingatkan hal ini.
  - Domain sendiri: terbuka ke internet lewat Cloudflare milik pengguna.
  - Tidak ada port lain yang dibuka; port di luar rentang web tidak pernah dipublikasikan.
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
- **Ketentuan pemakaian** harus disetujui pengguna saat mengajukan (lihat Bagian 6a).

## 6a. Ketentuan pemakaian (draf, disesuaikan dengan aturan server)

Dengan mengajukan Web, pengguna menyetujui:

1. **Untuk kegiatan akademik/riset dan proyek yang sah.** Admin dapat menolak, menangguhkan, atau
   menghentikan web yang melanggar, tanpa pemberitahuan lebih dulu bila mendesak.
2. **Dilarang:** penambangan kripto; phishing, penipuan, malware; konten melanggar hukum atau
   hak cipta; spam/kirim email massal; proxy/VPN/tor; torrent; memindai atau menyerang jaringan
   kampus maupun pihak lain; menjual akses server ke pihak lain.
3. **Sumber daya mengikuti kebijakan akun** (jumlah web, CPU, RAM, masa berlaku) seperti batas
   ComputeHub lainnya. Web **tidak memakai GPU**. Berkas web memakai kuota Penyimpanan.
4. **Data pribadi pengunjung** menjadi tanggung jawab pemilik web; simpan seperlunya dan lindungi
   dengan login bila perlu.
5. **Tanpa jaminan ketersediaan.** Web berhenti saat server dipelihara, di-reboot, atau listrik
   padam, lalu menyala lagi sendiri setelah server normal. Jadwal pemeliharaan diumumkan di
   ComputeHub.
6. **Rahasia** (token, API key) disimpan terenkripsi, tetapi pemilik tetap bertanggung jawab
   merotasinya bila bocor.
7. Domain milik pengguna sepenuhnya urusan pengguna (biaya, DNS, akun Cloudflare).
8. Aktivitas web (penyalaan, deploy, pemakaian sumber daya) dicatat untuk keamanan dan audit.

## 7. Sumber daya dan kapasitas

Batas diatur dengan mekanisme yang sama seperti kuota lain: **bawaan** di Admin → Pengaturan →
Hosting Web (jumlah web per peran; CPU, RAM, dan masa berlaku untuk semua peran), dan **dapat
diubah per pengguna** di Pengguna → Aksi → **Kelola Kebijakan** (kosong = ikut bawaan; 0 = tanpa
batas).

| Batas | Bawaan awal per peran (dapat diubah) |
|---|---|
| Jumlah web | Mahasiswa 1, dosen 3, admin tanpa batas |
| CPU per web | 1 vCPU |
| RAM per web | 1 GB |
| Masa berlaku | 3 bulan, dapat diperpanjang |
| Penyimpanan | Masuk kuota Penyimpanan pengguna |
| GPU | Tidak ada |

Pengaturan global lain: jumlah web disetujui di seluruh server (awal 20) dan saklar **"Web boleh
menghubungi jaringan kampus & layanan internal server"** (awal: tidak). Pengecualian per web
diberikan administrator utama di menu Hosting Web.

## 7a. Implementasi Fase 1 (v2.1.0)

- Backend: `models/web_app.py`, `services/webapps.py` (supervisor), `services/web_secrets.py`
  (Fernet, kunci di berkas terpisah), `api/routers/web_apps.py`, kolom kebijakan baru.
- Firewall: `scripts/ch-web-firewall` dipasang di host (`/usr/local/sbin/`), dipanggil backend lewat
  container pembantu `nsenter` dengan daftar-putih argumen. Rantai `CH-WEB-FWD` (dari DOCKER-USER)
  dan `CH-WEB-IN` (dari INPUT) untuk semua bridge `chweb+`; disinkronkan saat backend menyala,
  saat pengaturan berubah, dan tiap 10 menit. Belum aktif = web tidak dinyalakan (fail-closed).
- Konfigurasi server (`.env`, tidak di repo): `WEB_LAN_BIND_IP` = alamat jaringan kampus server.
- Frontend: menu **Web Saya** (`/web`) dan **Hosting Web** (`/admin/web`).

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
instal, perintah jalan, port aplikasi, akses jaringan kampus (ya/tidak) + port server tetap,
akses domain (ya/tidak), env (terenkripsi), token tunnel (terenkripsi), status
(`pending`/`approved`/`running`/`stopped`/`suspended`/`rejected`/`expired`), batas CPU/RAM,
disetujui oleh/kapan, kedaluwarsa, terakhir deploy, galat terakhir. Kebijakan per peran dan
override per pengguna mendapat kolom baru: jumlah web maks., CPU per web, RAM per web, masa
berlaku (hari). Semua ditambahkan otomatis lewat schema sync (aditif).

**API** (prefix `/api/v1`)
- Pengguna: `GET/POST /web-apps`, `PATCH /web-apps/{id}` (konfigurasi, env, token),
  `POST /web-apps/{id}/deploy|start|stop`, `GET /web-apps/{id}/logs`, `DELETE /web-apps/{id}`.
- Admin: `GET /admin/web-apps`, `POST /admin/web-apps/{id}/approve|reject|suspend|extend`.

**Layanan backend** — `services/webapps.py` mengikuti pola `devbox.py`: pengelola state,
penyalaan saat startup (setelah NFS siap), loop pemantau (status container, CPU/RAM, masa berlaku,
peringatan), adopsi container saat backend restart.

**Antarmuka** — menu **Web Saya** (pengguna) dan **Admin → Hosting Web** (tinjau, setujui,
tangguhkan, pemakaian); kolom baru di **Kelola Kebijakan** dan Pengaturan peran. Bantuan, bot
Bantuan, panduan PDF, dan catatan rilis diperbarui (termasuk mencabut kalimat "aplikasi 24 jam
tidak didukung").

## 10. Keputusan (admin, 10 Desember 2026)

| # | Pertanyaan | Keputusan |
|---|---|---|
| 1 | Bolehkah web pengguna terbuka ke internet? | **Boleh.** |
| 2 | Siapa yang boleh mengajukan? | **Semua pengguna ComputeHub** (tetap lewat persetujuan admin). |
| 3 | Batas dan masa berlaku | **Diatur lewat kebijakan:** bawaan per peran + Kelola Kebijakan per pengguna. |
| 4 | Ketentuan pemakaian | **Disesuaikan dengan aturan server** → Bagian 6a. |
| 5 | Akses | **Bisa dibuka dari jaringan kampus** di `alamat server:port` web. Lalu lintas *keluar* dari web ke jaringan kampus/layanan internal tetap diblokir (Bagian 6). |
| 6 | Pengguna tanpa domain | **Pilihan pengguna:** pakai domain sendiri (internet), atau tanpa domain lewat jaringan kampus/server saja. Subdomain kampus tidak dibuat. |

## 11. Tahapan dan perkiraan usaha

Ukuran usaha: S = beberapa jam, M = 1–2 hari, L = beberapa hari.

| Fase | Isi | Usaha |
|---|---|---|
| 1 | Permohonan + persetujuan admin, runtime Node/Python/statis, akses jaringan kampus (port tetap) dan domain sendiri (tunnel pengguna), jaringan per web, penyaringan keluar, batas lewat kebijakan per peran/Kelola Kebijakan, log, penyalaan saat boot, menu Web Saya + Admin, ketentuan pemakaian, dokumentasi, tes | L |
| 2 | Ambil kode dari repo Git, grafik pemakaian, tangguhkan otomatis saat CPU tak wajar | M |
| 3 | Dockerfile kustom (build terbatas), database PostgreSQL terkelola + dump ke backup | L |

## 12. Risiko dan mitigasi

| Risiko | Mitigasi |
|---|---|
| Web dipakai untuk konten terlarang/phishing atas nama server kampus | Persetujuan admin, ketentuan pemakaian, tombol tangguhkan, jejak audit; domain milik pengguna sehingga tanggung jawab jelas |
| Penambangan kripto / beban CPU berlebihan | Batas CPU per web, deteksi CPU tinggi, tangguhkan otomatis |
| Web menyerang jaringan kampus atau layanan internal | Jaringan per web + blokir lalu lintas keluar ke alamat privat/internal |
| Web jaringan kampus dibuka siapa saja di kampus | Diingatkan di halaman web; pemilik memasang login bila perlu; port hanya di antarmuka jaringan kampus |
| Kebocoran token/API key | Enkripsi di database, tidak pernah ditampilkan ulang |
| Web menghabiskan RAM server bersama | Batas RAM per web dan batas jumlah web |
| Folder kosong saat boot (NFS belum siap) | Penyalaan saat boot oleh backend setelah NFS siap |
| Harapan "selalu menyala" | Dinyatakan tanpa SLA; jadwal pemeliharaan diumumkan seperti biasa |
