# Lembangan JPS Selangor – Fasa 1/2 (HOLD dataset rasmi)

**Draf semakan, jangan merge/deploy:** GIS layer /2 menghasilkan HTML Application Error ("Could not access any server machines") pada dua cubaan terkawal 27 Dis 2026. Audit PULIH sebelum itu mengesahkan 98 Feature polygon, 9 ID unik, EPSG:4326, tetapi tidak menyimpan bita mentah. Tiada dataset GIS produksi atau poligon rekaan dalam folder ini. Fixture dalam `test_lembangan.py` sahaja ialah poligon **rekaan ujian**, tidak diterbitkan.

Sumber rasmi:
- https://jpsselgis.selangor.gov.my/gis/rest/services/AppHydro/Informasi_Sungai/FeatureServer/2
- query yang telah dijalankan: `where=1%3D1&outFields=NAME%2CID_BASIN&returnGeometry=true&outSR=4326&f=geojson&resultRecordCount=1000` (sekali untuk aset versi terkunci, bukan pada jadual collector).
- ID_BASIN diaudit PULIH: 16,17,18,19,20,21,22,23,54. 98 polygon bukan 98 lembangan; ID54 dikaitkan dengan Pahang (80 bahagian). Jangan tafsir polygon sebagai daerah Selangor.

## Sebelum merge
1. Tunggu sumber pulih. Ambil dan simpan bita GeoJSON rasmi sekali; jangan guna fail HTML, anggaran atau dataset rekaan. Sahkan schema, CRS, 98 features/9 ID unik serta nama, topology geometri sebenar (valid ring/lubang/dalaman dan identiti part) menggunakan pemeriksaan GIS bebas. Jika sumber berubah, audit semula sebelum membuat versi baharu.
2. Simpan gzip bita asal pada `lembangan-jps-2026-12-27.geojson.gz` dan metadata `lembangan-jps-2026-12-27.geojson.meta.json` dengan keys: source (URL layer rasmi), crs ("EPSG:4326"), sha256_geojson (SHA256 bita asal dinyahmampat), retrieved_myt (masa sebenar ambil ISO +08:00), source_updated (null jika tidak diketahui), features (98), basins (9). Gunakan nama tarikh versi sebenar jika diambil hari lain dan ubah constant STATIC dalam PR yang sama. Uji padanan terhadap audit bebas PULIH (163/197 sensor sungai, 215/217 titik hujan, 25/29 sah; snapshot 06:36 27 Dis). Perbezaan kerana sempadan 20 m, identiti atau dedup mesti dihuraikan, bukan diabaikan.
3. Uji `python laman_banjir.py --contoh <snapshot sah> --keluar <preview>` dan `python -m unittest discover`; semak UI pada 320/390/768/desktop (keyboard, 44 px target, kontras, map/HOLD paparan, radius kekal), semak payload dan regresi amaran sebelum meminta kelulusan merge. Jangan terus deploy kerana draft PR.
4. Lapisan setiap ID diterbitkan sebagai GeoJSON yang tidak diubah bentuk (gzip sasaran ≤150,000 bait). Fail yang melampaui bajet ditahan secara eksplisit; ringkasan teks kekal. Tiada pemotongan/simplifikasi senyap atau kutipan ulangan. QA sebenar saiz dan masa render belum boleh disahkan sehingga aset rasmi ada.

**Provenans hujan:** koordinat peta daripada JPS Selangor; nilai hujan hanya daripada jadual JPS Malaysia (Public InfoBanjir) yang telah dipadankan oleh pengumpul sedia ada. Titik yang belum mempunyai cerapan bukan bacaan 0 mm; sumber cerapan tidak disahkan. Sempadan GIS ialah sumber lain dan dilabel berasingan.
