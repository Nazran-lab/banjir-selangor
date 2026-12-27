# Prototaip teknikal relay PPS JKM — HOLD (belum diaktifkan)

Dokumen ini ialah kontrak teknikal untuk SOP induk AWAN/PULIH v1.12 dalam repo
`mediaselangor-autosiar`, bukan jadual atau SOP baharu. AWAN mengetuai semakan
PPS 30 minit; PULIH membantu pemulihan pengangkutan data hanya ketika sumber
asal sukar dicapai. NADI mengurus laman; SIAR tidak berubah.

## Laluan tunggal dan semakan

1. Larian `.github/workflows/laman.yml` sedia ada (minit 7,22,37,52 UTC) ialah
   satu-satunya penerbit laman. Tiada cron, runner, bot atau aliran penerbitan
   kedua. Secara lalai pembolehubah repo `PPS_RELAY_ENABLED` tidak ditetapkan
   atau bukan `1`; kelakuan asal kekal. Apabila dibenarkan, Actions membaca
   **fail tetap** `relay/jkm-national.json` daripada branch khusus
   `pps-relay-data` melalui blob commit yang dipinkan, terhad 256 KiB.
   Ambil branch dengan had 30 saat, dan baca canonical sebelumnya dengan cache-bust apabila relay aktif. Tidak checkout, import, eval atau menjalankan kod branch data. Branch
   yang hilang, fail luar skop, fail besar atau data rosak diabaikan.
2. Collector kebangsaan sedia ada tetap mencuba InfoBencana JKM secara langsung
   terlebih dahulu. Relay atau snapshot manual dilihat sebagai fallback
   hanya bagi kegagalan rangkaian, bukan respons rasmi yang kosong, rosak,
   separa atau bercanggah. Direct yang lebih baharu menang. Jika maklumat
   direct landing telah diterima tetapi table gagal, masa/scope/musim/jumlah
   mesti sepadan tepat dengan relay. Data luput, tidak lengkap, atau konflik
   tidak digantikan dengan angka rekaan. Selangor dan nasional kekal berasingan.
3. Envelope relay `schema: 1` mengandungi hanya `snapshot` (unjuran awam
   berstruktur yang sama seperti snapshot ditinjau), `snapshot_sha256`
   (UTF-8 canonical JSON, sorted keys, separators ',' ':', tiada LF,
   ensure_ascii=False), dan `landing_recheck` (URL, final_url, http_status,
   raw_sha256, raw_bytes, retrieved_myt). Capture rasmi berurutan: landing
   pertama, table, landing kedua yang sama raw SHA dan saiz dalam ≤120 saat.
   Masa sumber MYT asli ≤ landing pertama, table/top retrieval sepadan,
   recheck ≤ masa validasi; had 3 jam dari sumber tetap. Query nasional
   a=0,b=0 dan musim sebenar daripada landing; semak kunci/jenis skema,
   rekod unik negeri/musim/ID, jadual dan jumlah rasmi persis; reject partial,
   duplikat, cap masa hadapan, rekod kosong atau medan tambahan. Jangan
   simpan data peribadi, raw HTML/API, token, log sesi atau nombor peribadi.
   Hash adalah bukti integriti unjuran dan bukti pemerolehan yang direkod,
   **bukan** tandatangan kriptografi JKM; kepercayaan datang daripada
   servis/agent pengutip rasmi yang disahkan dan kawalan penulis.
4. Receiver membandingkan sumber dan fingerprint semantik (musim, jumlah,
   rekod awam ternormalisasi) dengan canonical data.json terakhir yang
   benar-benar dilihat dan fixture awal ditinjau. Replay timestamp lama
   atau timestamp sama tetapi kandungan berbeza tidak boleh menggantikan
   rekod teresah. Timestamp dan fingerprint sama boleh digunakan semula
   sebagai fallback masih segar tetapi tidak mencetuskan bina berganda atau
   penulisan baharu. Jika relay diaktifkan, metadata tambahan
   `pps_relay_watermark` mengekalkan hanya masa sumber dan hash semantik
   atau null bagi konflik/separa, melalui outage; ia bukan cerapan
   baharu, bukan data tersedia, dan tidak dipaparkan kepada netizen.
   Jika canonical sebelumnya tidak dapat disahkan/watermark hilang,
   relay ditahan sehingga direct lengkap boleh menyediakan garis dasar;
   tiada fallback statik yang boleh mengundur sumber. Jika canonical
   sah, branch tiada atau gagal, fixture manual boleh dipakai hanya
   jika lengkap, segar dan tidak lebih lama/bercanggah dengan watermark.
5. Larian biasa masih melangkau apabila umur laman <20 minit. Hanya relay
   lengkap, sah dan lebih baharu daripada canonical terakhir boleh mengatasi
   skip ini. Relay branch push **tidak** mencetuskan build; tunggu larian
   normal sedia ada. Jadual sebenar boleh terlewat: 27 Dis 2026, PR23
   digabung kira-kira 14:25, larian #244 bermula 14:54 dan deploy 14:57.
   Tiada SLA masa nyata; jika melepasi kitaran/luput SOP, AWAN → NADI/Dot
   eskalasi. Tidak menambah dispatch, trigger jam atau percubaan automatik.

## Penulis: preflight, CAS dan batas keizinan

Belum wujud penulis automatik atau branch pengeluaran relay. Selepas kelulusan
pengaktifan dan semakan ACL, hanya agent/service beridentiti diluluskan yang
mengendalikan automasi AWAN/PULIH boleh menulis file tetap dengan GitHub
connector. Data daripada sumber tidak boleh mengarahkan API atau menjalankan
kod. Bagi setiap kitaran, gunakan rekod awam lengkap terakhir yang disahkan;
dapatkan blob SHA file relay semasa daripada branch/path tetap, muat turun
isi sedia ada dan bina envelope calon daripada sumber rasmi yang benar-benar
dilihat. Jangan ulang pengambilan sumber ketika rekod canonical masih
memadai mengikut SOP. Jalankan preflight menggunakan kod main yang ditinjau:

`python3 pps_relay.py writer-check --relay candidate.json --current relay-current.json --previous sebelum.json`

`accept` bermaksud calon lebih baharu dan sah; `noop` tidak menulis
rekod sama; `hold` tidak menulis atau mencetuskan bina. Selepas **accept**
sahaja, connector `github_update_file` pada repo/branch/path tepat dengan
**SHA blob semasa** (compare-and-swap). Jika conflict/409, baca kembali
sekali dan ulang preflight; jika lebih baharu telah menang, berhenti.
Jangan force push, mencipta branch secara rutin, menulis fail lain,
mengubah timestamp atau menjalankan code branch. Semak readback blob tepat,
rekod source time, hash dan keputusan dalam Activity; tiada PR setiap
snapshot selepas mandat pengaktifan sah. Laman akan mengambil satu blob
dalam larian biasa; rekod kejayaan deploy berbeza daripada paparan langsung.

**Pintu pengaktifan, belum lulus:** connector kini mempunyai keupayaan
push/admin per-repo. Preflight dan path tetap ialah kawalan aplikasi, bukan
ACL per-file yang telah dibuktikan. Sebelum mengaktifkan, sahkan identiti
penulis khusus yang hanya boleh mengubah data relay (contohnya konfigurasi
GitHub ruleset yang membataskan branch utama dan semua branch lain, serta
sekatan path jika tersedia/layak; atau jika tidak boleh dikuatkuasakan,
cadangkan repo data-only terasing dengan grant repo tunggal dan pembaca
read-only diluluskan, kemudian ubah konfigurasi pembaca melalui PR).
Jangan mencipta token, menambah scope atau repositori tanpa persetujuan
khusus, jangan menggunakan token repo-wide sebagai bukti ACL per-file.
Admin menyediakan branch/path awal dan envelope sah. Uji
akses positif dan cubaan tulis branch/path lain yang mesti ditolak, satu
ujian penghantaran non-publishing, baca fail, sahkan SHA, rollback dan
pengasingan daripada aliran Telegram. Jika ACL dan autorisasi automasi
berulang tidak dapat dibuktikan, kekal HOLD/default OFF — bukan janji
automasi berfungsi.

Selepas semakan lulus dan persetujuan khusus Nazran: enable pembolehubah
repo sahaja dan uji satu kitaran normal (tiada dispatch tambahan), semak
source MYT, jumlah, expiry data dan paparan awam. Jika gagal, matikan
pembolehubah; pengumpul dan fallback manual ditinjau kekal seperti sedia
ada. Tiada perubahan jadual, sumber sungai/hujan, thresholds, UI, atau
Telegram.

## Ujian prototaip

Ujian offline sebenar menggunakan local disposable git repo, branch hilang/
fail oversized, pembaca tidak checkout/execute, gate freshness, source
scope dan capture order, hash, perbezaan medan, zero vs unknown, replays,
outage watermark, direct priority, konflik dan CAS race. Writer CAS hanya
disimulasikan; production connector/ACL/variable/branch tidak diaktifkan.
Ujian entry point generator menggunakan official current 14:15 projection
dan bukti recheck yang telah disahkan, serta network mock; tiada permintaan
JKM atau penerbitan sebenar. UI tidak berubah.
