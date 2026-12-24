"""peta_met.py - Kad peta amaran dan ramalan cuaca MetMalaysia (PNG).

Peta dijana dari data terbuka MetMalaysia (api.data.gov.my/weather), bukan gambar AI.
- Amaran darat (ribut petir, hujan lebat, hujan berterusan, cuaca buruk): satu kad bagi setiap amaran.
  Daerah yang disebut MET diwarnakan penuh; negeri yang disebut tanpa daerah diwarnakan seluruhnya.
- Ramalan negeri bagi satu hari: setiap negeri diwarnakan ikut ramalan ringkas MET.
Paparan peta mengikut kawasan terlibat: Semenanjung sahaja, Sabah/Sarawak sahaja, atau kedua-duanya
(Semenanjung dan Borneo dipaparkan bersebelahan, laut di antaranya dipendekkan).

Guna:  python3 peta_met.py --amaran amaran.json --ramalan ramalan.json --keluar folder/
Modul ini juga diguna oleh laman_banjir.py (laman awam) dan banjir.py (Telegram peribadi pemilik sahaja,
tidak pernah ke Channel rasmi). Fail sempadan: peta_met_data.json di sebelah skrip ini.
Perlukan Pillow; di runner GitHub Actions Pillow dipasang sekali jika tiada.
"""
import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys

Image = ImageDraw = ImageFont = None

SINI = os.path.dirname(os.path.abspath(__file__))
DATA = next((p for p in (os.path.join(SINI, "peta_met_data"), os.path.join(SINI, "data"))
             if os.path.exists(os.path.join(p, "malaysia.state.min.geojson"))), os.path.join(SINI, "peta_met_data"))
MET_JENIS = ("ribut petir", "hujan lebat", "hujan berterusan", "cuaca buruk")


def sedia():
    """Pastikan Pillow ada (pasang sekali di GitHub Actions). Pulangkan True jika boleh melukis."""
    global Image, ImageDraw, ImageFont
    if Image is not None:
        return True
    try:
        from PIL import Image as I, ImageDraw as D, ImageFont as F
    except ImportError:
        if not os.environ.get("GITHUB_ACTIONS"):
            return False
        for tambahan in (["--break-system-packages"], ["--user"], []):
            try:
                subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "pillow"] + tambahan,
                               check=True, timeout=180, capture_output=True)
                break
            except Exception:
                continue
        try:
            import importlib
            import site
            importlib.invalidate_caches()
            if site.getusersitepackages() not in sys.path:
                sys.path.append(site.getusersitepackages())
            from PIL import Image as I, ImageDraw as D, ImageFont as F
        except Exception:
            return False
    Image, ImageDraw, ImageFont = I, D, F
    return True

W, H = 1080, 1350
SKALA = 2  # lukis dua kali ganda, kemudian kecilkan supaya garisan licin
NAVY = (11, 61, 122)
DAKWAT = (20, 24, 33)
KELABU = (88, 96, 110)
KELABU_MUDA = (226, 231, 238)
LATAR = (244, 246, 250)
PUTIH = (255, 255, 255)
KUNING = (255, 230, 0)
LAUT = (214, 232, 245)
LATAR_PUTIH = (255, 255, 255)
JIRAN = (232, 234, 236)
JIRAN_GARIS = (196, 201, 207)
LUAR_FOKUS = (236, 238, 241)  # negeri lain pada peta zoom negeri
DARAT = (250, 250, 247)
GARIS_NEGERI = (120, 128, 140)
LABEL_NEGERI = (74, 82, 96)  # nama negeri: kelabu gelap, lebih lembut daripada dakwat

# Warna amaran: ribut petir ungu (berbeza daripada tahap hujan), hujan ikut tahap MET
WARNA_AMARAN = {
    "ribut petir": (122, 77, 199),
    "waspada": (240, 180, 0),
    "buruk": (230, 106, 0),
    "bahaya": (198, 40, 40),
}
# Ramalan: dari tiada hujan ke ribut petir di kebanyakan tempat
WARNA_RAMALAN = [
    ("tiada hujan", (250, 250, 247), "Tiada hujan"),
    ("hujan", (150, 199, 236), "Hujan"),
    ("ribut petir beberapa", (167, 139, 222), "Ribut petir di beberapa tempat"),
    ("ribut petir kebanyakan", (106, 61, 186), "Ribut petir di kebanyakan tempat"),
]

FON_TEBAL = ["/usr/share/fonts/opentype/inter/Inter-Bold.otf",
             "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
FON_SEPARA = ["/usr/share/fonts/opentype/inter/Inter-SemiBold.otf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
FON_BIASA = ["/usr/share/fonts/opentype/inter/Inter-Medium.otf",
             "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]

SEMENANJUNG = ("Perlis", "Kedah", "Pulau Pinang", "Perak", "Kelantan", "Terengganu", "Pahang", "Selangor",
               "W.P. Kuala Lumpur", "W.P. Putrajaya", "Negeri Sembilan", "Melaka", "Johor")
BORNEO = ("Sabah", "Sarawak", "W.P. Labuan")
BESAR_SEMENANJUNG = 1.3
KOTAK = {"semenanjung": (99.55, 104.75, 1.15, 6.85), "borneo": (109.45, 119.45, 0.8, 7.45),
         "selangor": (100.72, 102.02, 2.55, 3.98)}
# Fokus Selangor: bila amaran menyebut Selangor, KL atau Putrajaya, peta dekat Selangor dengan nama daerah
ZON_SELANGOR = ("Selangor", "W.P. Kuala Lumpur", "W.P. Putrajaya")
PAPAR_DAERAH = {"Ulu Langat": "Hulu Langat", "Ulu Selangor": "Hulu Selangor"}
GESER_LABEL = {"Petaling": (0.02, -0.06), "Klang": (-0.06, 0.02), "Sepang": (0.03, 0.03),
               "Ulu Langat": (0.07, -0.08), "W.P. Kuala Lumpur": (0.0, 0.03)}  # darjah lon, lat

# Nama negeri seperti MET/ramalan -> nama dalam fail sempadan
NEGERI_ALIAS = {"wp kuala lumpur": "W.P. Kuala Lumpur", "w.p. kuala lumpur": "W.P. Kuala Lumpur",
                "kuala lumpur": "W.P. Kuala Lumpur", "wp putrajaya": "W.P. Putrajaya",
                "w.p. putrajaya": "W.P. Putrajaya", "putrajaya": "W.P. Putrajaya", "wp labuan": "W.P. Labuan",
                "w.p. labuan": "W.P. Labuan", "labuan": "W.P. Labuan", "penang": "Pulau Pinang",
                "n. sembilan": "Negeri Sembilan"}
NAMA_PAPAR = {"W.P. Kuala Lumpur": "Kuala Lumpur", "W.P. Putrajaya": "Putrajaya", "W.P. Labuan": "Labuan"}
SINGKAT = {"Negeri Sembilan": "N. Sembilan", "Pulau Pinang": "P. Pinang"}
# Nama daerah MET -> nama dalam fail sempadan (huruf kecil)
DAERAH_ALIAS = {"hulu langat": "ulu langat", "hulu selangor": "ulu selangor", "larut": "larut dan matang",
                "matang": "larut dan matang", "lojing": "kecil lojing", "meradong": "maradong",
                "seberang perai selatan": "seberang perai selatan", "kota star": "kota setar",
                "alor setar": "kota setar", "kuala muda": "kuala muda"}
# Bahagian Sarawak dan Sabah -> daerah di dalamnya
BAHAGIAN = {
    "Sarawak": {"kuching": ["Kuching", "Bau", "Lundu"], "samarahan": ["Samarahan", "Asajaya", "Simunjan"],
                "serian": ["Serian", "Tebedu"], "sri aman": ["Sri Aman", "Lubok Antu"],
                "betong": ["Betong", "Saratok", "Pusa", "Kabong"],
                "sarikei": ["Sarikei", "Maradong", "Julau", "Pakan"], "sibu": ["Sibu", "Kanowit", "Selangau"],
                "mukah": ["Mukah", "Dalat", "Daro", "Matu", "Tanjung Manis"],
                "bintulu": ["Bintulu", "Tatau", "Sebauh"], "kapit": ["Kapit", "Song", "Belaga", "Bukit Mabong"],
                "miri": ["Miri", "Marudi", "Subis", "Beluru", "Telang Usan"], "limbang": ["Limbang", "Lawas"]},
    "Sabah": {"pantai barat": ["Kota Kinabalu", "Penampang", "Putatan", "Papar", "Tuaran", "Kota Belud", "Ranau"],
              "pedalaman": ["Keningau", "Tambunan", "Tenom", "Nabawan", "Beaufort", "Kuala Penyu", "Sipitang"],
              "kudat": ["Kudat", "Kota Marudu", "Pitas"],
              "sandakan": ["Sandakan", "Beluran", "Kinabatangan", "Telupid", "Tongod"],
              "tawau": ["Tawau", "Lahad Datu", "Semporna", "Kunak", "Kalabakan"]},
}
HARI = ["Isnin", "Selasa", "Rabu", "Khamis", "Jumaat", "Sabtu", "Ahad"]
BULAN = ["Jan", "Feb", "Mac", "Apr", "Mei", "Jun", "Jul", "Ogo", "Sep", "Okt", "Nov", "Dis"]


def _fon(senarai, saiz):
    for p in senarai:
        if os.path.exists(p):
            return ImageFont.truetype(p, saiz * SKALA)
    return ImageFont.load_default(size=saiz * SKALA)


_GABUNG = {}


def _muat(nama):
    """Sempadan dari peta_met_data.json (satu fail, di sebelah skrip), atau dari folder data/."""
    p = os.path.join(SINI, "peta_met_data.json")
    if os.path.exists(p):
        if not _GABUNG:
            with open(p, encoding="utf-8") as f:
                _GABUNG.update(json.load(f))
        return _GABUNG[nama]["features"]
    with open(os.path.join(DATA, nama), encoding="utf-8") as f:
        return json.load(f)["features"]


def _poligon(geom):
    if geom["type"] == "Polygon":
        return [geom["coordinates"]]
    return geom["coordinates"]


# ----------------------------------------------------------------------------- tafsir teks MET
def _pisah_atas(teks, pemisah=","):
    """Pisah ikut koma yang tidak berada di dalam kurungan."""
    out, aras, cur = [], 0, ""
    for c in teks:
        if c == "(":
            aras += 1
        elif c == ")":
            aras -= 1
        if c == pemisah and aras == 0:
            out.append(cur)
            cur = ""
        else:
            cur += c
    out.append(cur)
    return [x.strip() for x in out if x.strip()]


def _senarai_nama(teks):
    bah = re.split(r",\s*|\s+dan\s+", teks)
    return [b.strip() for b in bah if b.strip()]


def _negeri(nama):
    k = nama.strip().lower()
    if k in NEGERI_ALIAS:
        return NEGERI_ALIAS[k]
    for n in SEMENANJUNG + BORNEO:
        if n.lower() == k:
            return n
    return None


def tafsir_kawasan(text_bm):
    """Teks amaran MET -> {negeri: None (seluruh negeri) atau [daerah seperti disebut MET]}."""
    t = re.sub(r"\s+", " ", text_bm or "")
    m = re.search(r"\bdi (?:negeri|negeri-negeri|kawasan) ", t)
    if m:
        t = t[m.end():]
    t = re.split(r"\s+(?:sehingga|dalam tempoh|mulai|pada)\s", t)[0]
    hasil = {}
    for seg in t.split("•"):
        seg = seg.strip().strip(".")
        if not seg:
            continue
        if ":" in seg:  # Sarawak: Limbang, Miri (Marudi ...), ...
            neg, isi = seg.split(":", 1)
            n = _negeri(neg)
            if not n:
                continue
            daerah = []
            for bahagian in _pisah_atas(isi):
                mm = re.match(r"^(.*?)\s*\((.*)\)$", bahagian)
                if mm:
                    daerah += _senarai_nama(mm.group(2))
                else:
                    nb = bahagian.strip()
                    daerah += BAHAGIAN.get(n, {}).get(nb.lower(), [nb])
            hasil.setdefault(n, [])
            if hasil[n] is not None:
                hasil[n] += daerah
            continue
        mm = re.match(r"^(.*?)\s*\((.*)\)$", seg)
        if mm:
            n = _negeri(mm.group(1))
            if not n:
                continue
            daerah = []
            for d in _senarai_nama(mm.group(2)):
                daerah += BAHAGIAN.get(n, {}).get(d.lower(), [d])
            if hasil.get(n, []) is not None:
                hasil[n] = hasil.get(n, []) + daerah
        else:
            n = _negeri(seg)
            if n:
                hasil[n] = None
    return hasil


def teks_papar(text_bm):
    """{negeri: teks kawasan seperti ditulis MET (atau None untuk seluruh negeri)}."""
    t = re.sub(r"\s+", " ", text_bm or "")
    m = re.search(r"\bdi (?:negeri|negeri-negeri|kawasan) ", t)
    if m:
        t = t[m.end():]
    t = re.split(r"\s+(?:sehingga|dalam tempoh|mulai|pada)\s", t)[0]
    out = {}
    for seg in t.split("•"):
        seg = seg.strip().strip(".")
        if ":" in seg:
            neg, isi = seg.split(":", 1)
        else:
            mm = re.match(r"^(.*?)\s*\((.*)\)$", seg)
            neg, isi = (mm.group(1), mm.group(2)) if mm else (seg, None)
        n = _negeri(neg)
        if n:
            out[n] = re.sub(r"\s+dan\s+", ", ", isi.strip()) if isi else None
    return out


def jenis_amaran(x):
    """('ribut petir'|'waspada'|'buruk'|'bahaya', tajuk pendek, tahap teks)."""
    tajuk = str((x.get("warning_issue") or {}).get("title_bm") or "").strip()
    kepala = str(x.get("heading_bm") or "").upper()
    if "RIBUT PETIR" in kepala or "ribut petir" in tajuk.lower():
        return "ribut petir", tajuk, ""
    for t in ("BAHAYA", "BURUK", "WASPADA"):
        if t in kepala:
            return t.lower(), tajuk, t.capitalize()
    return "waspada", tajuk, ""


def _masa(v):
    v = str(v or "").strip()
    if not v or v == "None":
        return None
    return dt.datetime.fromisoformat(v)  # MET memberi waktu Malaysia


def _jam(d):
    j = d.hour % 12 or 12
    w = "pagi" if d.hour < 12 else ("tengah hari" if d.hour < 14 else ("petang" if d.hour < 19 else "malam"))
    if d.hour == 23 and d.minute == 59:
        return "11.59 malam"
    return f"{j}.{d.minute:02d} {w}"


def _tarikh(d):
    return f"{HARI[d.weekday()]} {d.day} {BULAN[d.month - 1]}"


# ----------------------------------------------------------------------------- data MET semasa
def amaran_darat(rows, kini):
    """Amaran darat MET (bukan laut) yang belum tamat pada `kini` (datetime waktu Malaysia, tanpa zon).
    Bagi tajuk yang sama, hanya keluaran terbaru disimpan. Disusun ikut masa dikeluarkan."""
    terbaru = {}
    for x in rows or []:
        wi = x.get("warning_issue") or {}
        tajuk = str(wi.get("title_bm") or x.get("heading_bm") or "").strip()
        tl = (tajuk + " " + str(x.get("heading_bm") or "")).lower()
        if "laut" in tl or not any(j in tl for j in MET_JENIS) or not tafsir_kawasan(x.get("text_bm")):
            continue
        try:
            tamat, keluar = _masa(x.get("valid_to")), _masa(wi.get("issued"))
        except ValueError:
            continue
        if tamat and tamat < kini:
            continue
        k = tajuk.lower()
        if k not in terbaru or (keluar and (_masa((terbaru[k].get("warning_issue") or {}).get("issued")) or keluar) <= keluar):
            terbaru[k] = x
    return sorted(terbaru.values(), key=lambda x: (str(x.get("valid_from") or ""),
                                                   str((x.get("warning_issue") or {}).get("issued") or "")))


def kunci_amaran(x):
    """Kunci kandungan amaran: tajuk, tempoh dan kawasan. Keluaran semula tanpa perubahan kandungan
    mendapat kunci yang sama."""
    kaw = tafsir_kawasan(x.get("text_bm"))
    tajuk = str((x.get("warning_issue") or {}).get("title_bm") or x.get("heading_bm") or "").strip().lower()
    bah = ";".join(f"{n}:{','.join(sorted(d)) if d else '*'}" for n, d in sorted(kaw.items()))
    return f"{tajuk}|{str(x.get('heading_bm') or '').strip().lower()}|{x.get('valid_from')}|{x.get('valid_to')}|{bah}"


def ramalan_negeri(rows, tarikh):
    """Baris ramalan negeri ([negeri, ringkasan, bila, min, maks]) bagi satu tarikh (date) dari API MET."""
    out, ada = [], set()
    for x in rows or []:
        lo = x.get("location") or {}
        lid = str(lo.get("location_id") or "")
        if not lid.startswith("St") or str(x.get("date") or "")[:10] != tarikh.isoformat():
            continue
        n = _negeri(str(lo.get("location_name") or ""))
        if not n or n in ada:
            continue
        ada.add(n)
        out.append([n, str(x.get("summary_forecast") or ""), str(x.get("summary_when") or ""),
                    x.get("min_temp"), x.get("max_temp")])
    return out


def ringkas_kawasan(x):
    """Satu baris teks kawasan untuk kapsyen: negeri, dan daerah Selangor jika disebut."""
    papar = teks_papar(x.get("text_bm"))
    susunan = sorted(papar, key=lambda n: (n in BORNEO, (SEMENANJUNG + BORNEO).index(n)))
    return susunan, papar


def teks_tempoh(x):
    mula, tamat = _masa(x.get("valid_from")), _masa(x.get("valid_to"))
    if not (mula and tamat):
        return ""
    if mula.date() == tamat.date():
        return f"{_tarikh(tamat)}, {_jam(mula)} hingga {_jam(tamat)}"
    if tamat.hour == 23 and tamat.minute == 59 and mula.hour == 0:
        return f"{_tarikh(mula)} hingga {_tarikh(tamat)}"
    return f"{_tarikh(mula)} {_jam(mula)} hingga {_tarikh(tamat)} {_jam(tamat)}"


def kecil(img):
    """Kurangkan saiz fail (palet 256 warna) tanpa beza yang ketara pada kad."""
    try:
        return img.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    except Exception:
        return img


def png(img):
    import io
    b = io.BytesIO()
    kecil(img).save(b, "PNG", optimize=True)
    return b.getvalue()


# ----------------------------------------------------------------------------- lukis peta
class Peta:
    def __init__(self):
        if not sedia():
            raise RuntimeError("Pillow tiada")
        self.daerah = _muat("malaysia.district.min.geojson")
        self.negeri = _muat("malaysia.state.min.geojson")
        self.jiran = _muat("jiran.geojson")
        nama_negeri = {"WP K Lumpur": "W.P. Kuala Lumpur", "WP Putrajaya": "W.P. Putrajaya",
                       "WP Labuan": "W.P. Labuan"}
        for f in self.negeri:
            p = f["properties"]
            p["nama"] = nama_negeri.get(p["name"], p["name"])
        self.indeks = {}
        for f in self.daerah:
            p = f["properties"]
            self.indeks[(p["state_name"], p["name"].lower())] = f

    def cari_daerah(self, negeri, nama):
        k = nama.strip().lower()
        k = DAERAH_ALIAS.get(k, k)
        f = self.indeks.get((negeri, k))
        if f is None:  # cuba tanpa 'hulu'/'ulu'
            k2 = re.sub(r"^(hulu|ulu)\s+", "", k)
            for (n, d), g in self.indeks.items():
                if n == negeri and re.sub(r"^(hulu|ulu)\s+", "", d) == k2:
                    return g
        return f

    def susun(self, kawasan_utama):
        """Pilih paparan: senarai panel (nama, kotak). kawasan_utama = set negeri terlibat."""
        s = any(n in SEMENANJUNG for n in kawasan_utama)
        b = any(n in BORNEO for n in kawasan_utama)
        if s and not b:
            return ["semenanjung"]
        if b and not s:
            return ["borneo"]
        return ["semenanjung", "borneo"]

    def lukis(self, img, kotak_px, panel, warna_daerah, warna_negeri, label_negeri, fokus=None):
        """Lukis panel peta ke img dalam kotak_px (x0, y0, x1, y1).
        warna_daerah: {(negeri, nama_fail): rgb}; warna_negeri: {negeri: rgb} (seluruh negeri).
        fokus: set negeri; daerah negeri lain dilukis kelabu supaya negeri dipilih menonjol."""
        X0, Y0, X1, Y1 = kotak_px
        kanvas = Image.new("RGB", (int(round(X1 - X0)), int(round(Y1 - Y0))), LAUT)
        if isinstance(getattr(self, "rekod", None), list):  # untuk kawasan tekan pada laman
            self.rekod.append((panel, (int(round(X0)), int(round(Y0)), kanvas.width, kanvas.height)))
        d = ImageDraw.Draw(kanvas)
        x0, y0, x1, y1 = 0, 0, kanvas.width, kanvas.height
        lon0, lon1, lat0, lat1 = KOTAK[panel]
        sx = (x1 - x0) / (lon1 - lon0)
        sy = (y1 - y0) / (lat1 - lat0)

        def P(lon, lat):
            return (x0 + (lon - lon0) * sx, y1 - (lat - lat0) * sy)

        for f in self.jiran:
            for poly in _poligon(f["geometry"]):
                for i, gel in enumerate(poly):
                    pts = [P(a, b) for a, b in gel]
                    if len(pts) > 2 and i == 0:
                        d.polygon(pts, fill=JIRAN, outline=JIRAN_GARIS, width=SKALA)
        for f in self.daerah:
            p = f["properties"]
            w = warna_daerah.get((p["state_name"], p["name"])) or warna_negeri.get(p["state_name"]) or DARAT
            luar = fokus is not None and p["state_name"] not in fokus
            if luar:
                w = LUAR_FOKUS
            for poly in _poligon(f["geometry"]):
                pts = [P(a, b) for a, b in poly[0]]
                if len(pts) > 2:
                    d.polygon(pts, fill=w, outline=JIRAN_GARIS if luar else (255, 255, 255), width=SKALA)
        for f in self.negeri:
            for poly in _poligon(f["geometry"]):
                pts = [P(a, b) for a, b in poly[0]]
                if len(pts) > 2:
                    d.line(pts + [pts[0]], fill=GARIS_NEGERI, width=2 * SKALA, joint="curve")
        # label negeri (pusat kotak sempadan poligon terbesar)
        fon = _fon(FON_SEPARA, getattr(self, "saiz_label", 15))
        for f in self.negeri:
            n = f["properties"]["nama"]
            if n not in label_negeri:
                continue
            terbesar = max(_poligon(f["geometry"]), key=lambda pl: len(pl[0]))
            xs = [a for a, _ in terbesar[0]]
            ys = [b for _, b in terbesar[0]]
            cx, cy = P(sum(xs) / len(xs), sum(ys) / len(ys))
            if not (x0 < cx < x1 and y0 < cy < y1):
                continue
            t = label_negeri[n]
            d.text((cx, cy), t, font=fon, fill=LABEL_NEGERI, anchor="mm", stroke_width=SKALA + 1,
                   stroke_fill=(255, 255, 255))
        d.rectangle((0, 0, x1 - 1, y1 - 1), outline=KELABU_MUDA, width=SKALA)
        img.paste(kanvas, (int(round(X0)), int(round(Y0))))

    def lukis_selangor(self, img, kotak_px, warna_daerah, warna_negeri, saiz=20):
        """Peta dekat Selangor dengan nama setiap daerah (dan KL). Daerah terlibat bertulisan tebal."""
        wd = {k: v for k, v in warna_daerah.items() if k[0] in ZON_SELANGOR}
        # jika MET menyebut daerah Selangor, daerah lain dibiar putih supaya jelas mana yang terlibat
        wn = {k: v for k, v in warna_negeri.items()
              if k in ZON_SELANGOR and not (k == "Selangor" and any(a[0] == "Selangor" for a in wd))}
        self.lukis(img, kotak_px, "selangor", wd, wn, {})
        X0, Y0, X1, Y1 = kotak_px
        X0r, Y0r = int(round(X0)), int(round(Y0))
        lw, lh = int(round(X1 - X0)), int(round(Y1 - Y0))
        lon0, lon1, lat0, lat1 = KOTAK["selangor"]
        sx, sy = lw / (lon1 - lon0), lh / (lat1 - lat0)
        d = ImageDraw.Draw(img)
        ft, fs = _fon(FON_TEBAL, saiz), _fon(FON_SEPARA, saiz)
        for f in self.daerah:
            p = f["properties"]
            if p["state_name"] not in ("Selangor", "W.P. Kuala Lumpur"):
                continue
            nama = "KL" if p["state_name"] == "W.P. Kuala Lumpur" else PAPAR_DAERAH.get(p["name"], p["name"])
            pl = max(_poligon(f["geometry"]), key=lambda q: len(q[0]))[0]
            gx, gy = GESER_LABEL.get("W.P. Kuala Lumpur" if nama == "KL" else p["name"], (0, 0))
            lon = sum(a for a, _ in pl) / len(pl) + gx
            lat = sum(b for _, b in pl) / len(pl) + gy
            cx, cy = X0r + (lon - lon0) * sx, Y0r + lh - (lat - lat0) * sy
            kena = (p["state_name"], p["name"]) in wd or p["state_name"] in wn
            d.text((cx, cy), nama, font=ft if kena else fs, fill=DAKWAT if kena else KELABU, anchor="mm",
                   stroke_width=SKALA + 2, stroke_fill=(255, 255, 255))


def kena_selangor(kawasan):
    return any(n in ZON_SELANGOR for n in kawasan)


def _susun_tegak(panels, x0, y0, lebar, tinggi, jurang=8):
    """Panel bertindan dari atas ke bawah, skala sama, muat dalam lebar x tinggi."""
    lw = max(KOTAK[p][1] - KOTAK[p][0] for p in panels)
    th = sum(KOTAK[p][3] - KOTAK[p][2] for p in panels)
    s = min(lebar / lw, (tinggi - jurang * SKALA * (len(panels) - 1)) / th)
    out, y = [], y0
    for p in panels:
        w, h = (KOTAK[p][1] - KOTAK[p][0]) * s, (KOTAK[p][3] - KOTAK[p][2]) * s
        out.append((p, (x0 + (lebar - w) / 2, y, x0 + (lebar + w) / 2, y + h)))
        y += h + jurang * SKALA
    return out, y - jurang * SKALA - y0


def peta_fokus(peta, kaw_semua, warna_daerah, warna_negeri, label, lebar_px, saiz_daerah=20, latar=LATAR_PUTIH,
               tinggi_maks=None):
    """Selangor besar di kiri (nama daerah), gambaran seluruh kawasan amaran di kanan.
    lebar_px dalam piksel SKALA. Pulangkan imej (piksel SKALA)."""
    lo0, lo1, la0, la1 = KOTAK["selangor"]
    kiri = int(lebar_px * 0.56)
    if tinggi_maks:
        kiri = min(kiri, int(tinggi_maks * (lo1 - lo0) / (la1 - la0)))
    tinggi = int(kiri * (la1 - la0) / (lo1 - lo0))
    img = Image.new("RGB", (lebar_px, tinggi), latar)
    peta.lukis_selangor(img, (0, 0, kiri, tinggi), warna_daerah, warna_negeri, saiz_daerah)
    jurang = 18 * SKALA
    x0, lk = kiri + jurang, lebar_px - kiri - jurang
    kapsyen = 34 * SKALA
    letak, th = _susun_tegak(peta.susun(kaw_semua), x0, 0, lk, tinggi - kapsyen)
    lama = getattr(peta, "saiz_label", 15)
    peta.saiz_label = 11
    label2 = {n: t for n, t in label.items() if not n.startswith("W.P.")}
    try:
        for p, k in letak:
            peta.lukis(img, k, p, warna_daerah, warna_negeri, label2)
    finally:
        peta.saiz_label = lama
    d = ImageDraw.Draw(img)
    for p, (a, b, c, e) in letak:  # tandakan kawasan peta dekat pada gambaran kecil
        if p != "semenanjung":
            continue
        q0, q1, r0, r1 = KOTAK[p]
        P = lambda lo, la: (a + (lo - q0) * (c - a) / (q1 - q0), e - (la - r0) * (e - b) / (r1 - r0))
        (u0, v0), (u1, v1) = P(lo0, la1), P(lo1, la0)
        d.rectangle((u0, v0, u1, v1), outline=DAKWAT, width=2 * SKALA)
    kx = min(k[0] for _, k in letak)
    d.text((kx, th + 10 * SKALA), "Seluruh kawasan amaran (kotak: Selangor)", font=_fon(FON_BIASA, 14), fill=KELABU)
    return img


def teks_selangor_lain(x):
    """(teks kawasan Selangor seperti MET, atau "seluruh negeri"; senarai negeri lain), untuk senarai laman."""
    papar = teks_papar(x.get("text_bm"))
    sel = None
    if "Selangor" in papar:
        sel = papar["Selangor"] or "seluruh negeri"
    lain = [NAMA_PAPAR.get(n, n) for n in sorted(papar, key=lambda n: (SEMENANJUNG + BORNEO).index(n))
            if n != "Selangor"]
    return sel, ", ".join(lain)


def _susun_panel(panels, x0, y0, lebar, tinggi_maks, jurang=14):
    """Kira kotak piksel setiap panel supaya skala sama dan muat lebar."""
    # dalam paparan gabungan, Semenanjung dibesarkan supaya daerahnya mudah dibaca
    besar = {p: (BESAR_SEMENANJUNG if (p == "semenanjung" and len(panels) > 1) else 1.0) for p in panels}
    lebar_darjah = sum((KOTAK[p][1] - KOTAK[p][0]) * besar[p] for p in panels)
    tinggi_darjah = max((KOTAK[p][3] - KOTAK[p][2]) * besar[p] for p in panels)
    s = min((lebar - jurang * SKALA * (len(panels) - 1)) / lebar_darjah, tinggi_maks / tinggi_darjah)
    jumlah = lebar_darjah * s + jurang * SKALA * (len(panels) - 1)
    x = x0 + (lebar - jumlah) / 2
    out = []
    for p in panels:
        w = (KOTAK[p][1] - KOTAK[p][0]) * s * besar[p]
        h = (KOTAK[p][3] - KOTAK[p][2]) * s * besar[p]
        yy = y0 + (tinggi_darjah * s - h) / 2
        out.append((p, (x, yy, x + w, yy + h)))
        x += w + jurang * SKALA
    return out, tinggi_darjah * s


def _balut(d, teks, fon, lebar):
    baris, cur = [], ""
    for w in teks.split(" "):
        cuba = (cur + " " + w).strip()
        if d.textlength(cuba, font=fon) <= lebar:
            cur = cuba
        else:
            if cur:
                baris.append(cur)
            cur = w
    if cur:
        baris.append(cur)
    return baris


def _kepala(d, sub_kanan):
    m = 48 * SKALA
    d.rectangle((0, 0, W * SKALA, 88 * SKALA), fill=NAVY)
    d.rectangle((m, 30 * SKALA, m + 8 * SKALA, 58 * SKALA), fill=KUNING)
    d.text((m + 22 * SKALA, 44 * SKALA), "MEDIA SELANGOR", font=_fon(FON_TEBAL, 26), fill=PUTIH, anchor="lm")
    d.text((W * SKALA - m, 44 * SKALA), sub_kanan, font=_fon(FON_SEPARA, 18), fill=(190, 205, 228), anchor="rm")


def _kaki(d, teks):
    m = 48 * SKALA
    d.line((m, (H - 74) * SKALA, W * SKALA - m, (H - 74) * SKALA), fill=KELABU_MUDA, width=2 * SKALA)
    d.text((m, (H - 44) * SKALA), teks, font=_fon(FON_BIASA, 18), fill=KELABU, anchor="lm")


def kad_amaran(peta, x, contoh=False):
    jenis, tajuk, tahap = jenis_amaran(x)
    warna = WARNA_AMARAN[jenis]
    kaw = tafsir_kawasan(x.get("text_bm"))
    papar = teks_papar(x.get("text_bm"))
    mula, tamat, keluar = _masa(x.get("valid_from")), _masa(x.get("valid_to")), _masa(
        (x.get("warning_issue") or {}).get("issued"))
    warna_daerah, warna_negeri, tak_jumpa = {}, {}, []
    tint = tuple(int(c + (255 - c) * 0.72) for c in warna)
    for n, ds in kaw.items():
        if ds is None:
            warna_negeri[n] = warna
            continue
        warna_negeri[n] = tint
        for nm in ds:
            f = peta.cari_daerah(n, nm)
            if f is None:
                tak_jumpa.append(f"{n}: {nm}")
            else:
                warna_daerah[(n, f["properties"]["name"])] = warna
    panels = peta.susun(set(kaw))
    label = {n: SINGKAT.get(NAMA_PAPAR.get(n, n), NAMA_PAPAR.get(n, n)) for n in kaw
             if n not in ("W.P. Putrajaya",)}

    img = Image.new("RGB", (W * SKALA, H * SKALA), LATAR)
    d = ImageDraw.Draw(img)
    _kepala(d, "MAKLUMAT CUACA")
    m = 48 * SKALA
    y = 118 * SKALA
    d.text((m, y), tajuk.upper(), font=_fon(FON_TEBAL, 50), fill=DAKWAT)
    y += 70 * SKALA
    pil = (tahap.upper() if tahap else "AMARAN") + ("" if not contoh else " · CONTOH")
    pw = d.textlength(pil, font=_fon(FON_TEBAL, 20)) + 36 * SKALA
    d.rounded_rectangle((m, y, m + pw, y + 40 * SKALA), radius=8 * SKALA, fill=warna)
    d.text((m + pw / 2, y + 20 * SKALA), pil, font=_fon(FON_TEBAL, 20),
           fill=DAKWAT if jenis == "waspada" else PUTIH, anchor="mm")
    if mula and tamat:
        sah = teks_tempoh(x)
        d.text((m + pw + 18 * SKALA, y + 20 * SKALA), sah, font=_fon(FON_SEPARA, 24), fill=DAKWAT, anchor="lm")
    y += 64 * SKALA

    lebar = (W - 96) * SKALA
    if kena_selangor(kaw):
        fk = peta_fokus(peta, set(kaw), warna_daerah, warna_negeri, label, lebar, saiz_daerah=17, latar=LATAR,
                        tinggi_maks=(640 if len(kaw) <= 4 else 470) * SKALA)
        img.paste(fk, (m, y))
        tinggi = fk.height
    else:
        tinggi_maks = (660 if len(panels) == 1 else 430) * SKALA
        letak, tinggi = _susun_panel(panels, m, y, lebar, tinggi_maks)
        for p, kotak in letak:
            peta.lukis(img, kotak, p, warna_daerah, warna_negeri, label)
    y += tinggi + 22 * SKALA
    # petunjuk
    d.rectangle((m, y + 4 * SKALA, m + 26 * SKALA, y + 26 * SKALA), fill=warna)
    d.text((m + 36 * SKALA, y + 15 * SKALA), "Daerah terlibat", font=_fon(FON_BIASA, 19), fill=KELABU, anchor="lm")
    x2 = m + 36 * SKALA + d.textlength("Daerah terlibat", font=_fon(FON_BIASA, 19)) + 34 * SKALA
    d.rectangle((x2, y + 4 * SKALA, x2 + 26 * SKALA, y + 26 * SKALA), fill=tint)
    d.text((x2 + 36 * SKALA, y + 15 * SKALA), "Bahagian lain negeri sama", font=_fon(FON_BIASA, 19),
           fill=KELABU, anchor="lm")
    y += 50 * SKALA
    d.text((m, y), "KAWASAN TERLIBAT", font=_fon(FON_TEBAL, 18), fill=KELABU)
    y += 34 * SKALA
    # senarai negeri: nama tebal, daerah biasa; kecilkan fon jika tidak muat
    susunan = sorted(kaw, key=lambda n: (n not in ZON_SELANGOR, n in BORNEO, (SEMENANJUNG + BORNEO).index(n)))
    had_y = (H - 92) * SKALA
    for saiz in (24, 22, 20, 18, 17, 16):
        ft, fb = _fon(FON_TEBAL, saiz), _fon(FON_BIASA, saiz)
        tinggi_baris = int(saiz * 1.42) * SKALA
        baris = []
        for n in susunan:
            nama = NAMA_PAPAR.get(n, n)
            teks = papar.get(n) or ("seluruh wilayah" if n.startswith("W.P.") else "seluruh negeri")
            lw = d.textlength(nama + "  ", font=ft)
            bb = _balut(d, teks, fb, lebar - lw)
            baris.append((nama, lw, bb))
        jumlah = sum(len(b[2]) for b in baris) * tinggi_baris + len(baris) * 6 * SKALA
        if y + jumlah <= had_y:
            break
    for nama, lw, bb in baris:
        d.text((m, y), nama, font=ft, fill=DAKWAT)
        for j, t in enumerate(bb):
            d.text((m + lw, y + j * tinggi_baris), t, font=fb, fill=DAKWAT)
        y += len(bb) * tinggi_baris + 6 * SKALA
    sumber = "Sumber: MetMalaysia" + (f", dikeluarkan {_jam(keluar)}, {_tarikh(keluar)}" if keluar else "")
    _kaki(d, sumber)
    return img.resize((W, H), Image.LANCZOS), tak_jumpa


# ----------------------------------------------------------------------------- peta ringkas (laman)
KEUTAMAAN = {"waspada": 0, "ribut petir": 1, "buruk": 2, "bahaya": 3}


def _hex(rgb):
    return "#%02x%02x%02x" % tuple(rgb)


def _peta_sahaja(peta, panels, warna_daerah, warna_negeri, label, lebar=1000, tinggi_maks=520):
    """Peta tanpa kepala, senarai atau kaki: hanya panel peta, untuk dimuatkan dalam laman."""
    img = Image.new("RGB", (lebar * SKALA, (tinggi_maks + 4) * SKALA), LAUT)
    letak, tinggi = _susun_panel(panels, 0, 0, lebar * SKALA, tinggi_maks * SKALA, jurang=6)
    lama = getattr(peta, "saiz_label", 15)
    peta.saiz_label = 18
    # Wilayah Persekutuan terlalu kecil pada peta laman; namanya disenarai dalam petunjuk
    label = {n: t for n, t in label.items() if not n.startswith("W.P.")}
    try:
        for p, kotak in letak:
            peta.lukis(img, kotak, p, warna_daerah, warna_negeri, label)
    finally:
        peta.saiz_label = lama
    x0 = int(min(k[0] for _, k in letak))
    x1 = int(max(k[2] for _, k in letak))
    peta.anjak = x0
    img = img.crop((x0, 0, x1, int(tinggi)))
    return img.resize((img.width // SKALA, img.height // SKALA), Image.LANCZOS)


def peta_ringkas_amaran(peta, rows):
    """Satu peta bagi semua amaran darat aktif. Pulangkan (img, petunjuk) dengan
    petunjuk = [{"warna", "tajuk", "tempoh"}] mengikut susunan rows."""
    warna_daerah, warna_negeri, tint_negeri, kaw_semua, petunjuk = {}, {}, {}, set(), []
    pangkat = {}

    def letak(k, kamus, warna, jenis):
        if k not in kamus or KEUTAMAAN[jenis] > pangkat.get((id(kamus), k), -1):
            kamus[k] = warna
            pangkat[(id(kamus), k)] = KEUTAMAAN[jenis]

    for x in rows:
        jenis, tajuk, tahap = jenis_amaran(x)
        warna = WARNA_AMARAN[jenis]
        tint = tuple(int(c + (255 - c) * 0.72) for c in warna)
        kaw = tafsir_kawasan(x.get("text_bm"))
        kaw_semua |= set(kaw)
        for n, ds in kaw.items():
            if ds is None:
                letak(n, warna_negeri, warna, jenis)
                continue
            letak(n, tint_negeri, tint, jenis)
            for nm in ds:
                f = peta.cari_daerah(n, nm)
                if f is not None:
                    letak((n, f["properties"]["name"]), warna_daerah, warna, jenis)
        sel, lain = teks_selangor_lain(x)
        petunjuk.append({"warna": _hex(warna), "tajuk": tajuk + (f" ({tahap})" if tahap else ""),
                         "tempoh": teks_tempoh(x), "selangor": sel, "lain": lain})
    penuh = set(warna_negeri)
    for n, w in tint_negeri.items():
        warna_negeri.setdefault(n, w)
    label = {n: SINGKAT.get(NAMA_PAPAR.get(n, n), NAMA_PAPAR.get(n, n)) for n in kaw_semua
             if n not in ("W.P. Putrajaya",)}
    peta.rekod, peta.anjak = [], 0
    try:
        if kena_selangor(kaw_semua):
            img = peta_fokus(peta, kaw_semua, warna_daerah, warna_negeri, label, 1000 * SKALA, saiz_daerah=22)
            img = img.resize((img.width // SKALA, img.height // SKALA), Image.LANCZOS)
        else:
            img = _peta_sahaja(peta, peta.susun(kaw_semua), warna_daerah, warna_negeri, label)
        peta.zoom_amaran = {"klik": kawasan_klik(peta, peta.rekod, peta.anjak, img.size),
                            "warna_daerah": warna_daerah, "warna_negeri": warna_negeri, "penuh": penuh,
                            "rows": rows}
    finally:
        peta.rekod = None
    return img, petunjuk


def peta_ringkas_ramalan(peta, baris):
    """Peta ramalan negeri tanpa senarai. Pulangkan (img, petunjuk [{"warna", "tajuk", "negeri"}])."""
    warna_negeri, label, kelas = {}, {}, {}
    for nm, ringkas, bila, tmin, tmaks in baris:
        n = _negeri(nm)
        if not n:
            continue
        k = _kelas_ramalan(ringkas)
        kelas.setdefault(k, []).append(NAMA_PAPAR.get(n, n))
        warna_negeri[n] = WARNA_RAMALAN[k][1]
        if n not in ("W.P. Putrajaya", "W.P. Kuala Lumpur"):
            label[n] = SINGKAT.get(NAMA_PAPAR.get(n, n), NAMA_PAPAR.get(n, n))
    basah = {_negeri(b[0]) for b in baris if _kelas_ramalan(b[1]) > 0} - {None}
    peta.rekod, peta.anjak = [], 0
    try:
        img = _peta_sahaja(peta, peta.susun(basah or set(warna_negeri)), {}, warna_negeri, label)
        peta.zoom_ramalan = {"klik": kawasan_klik(peta, peta.rekod, peta.anjak, img.size),
                             "warna_negeri": warna_negeri, "baris": baris}
    finally:
        peta.rekod = None
    petunjuk = [{"warna": _hex(WARNA_RAMALAN[k][1]), "tajuk": WARNA_RAMALAN[k][2], "negeri": ", ".join(kelas[k])}
                for k in sorted(kelas, reverse=True)]
    return img, petunjuk


def _kelas_ramalan(teks):
    t = (teks or "").lower()
    if "ribut petir" in t:
        return 3 if "kebanyakan" in t else 2
    if "hujan" in t and "tiada" not in t:
        return 1
    return 0


# ----------------------------------------------------------------------------- zoom negeri (laman)
# Pada laman, pengunjung boleh menekan negeri pada peta MET. Paparan zoom ke negeri itu dengan nama
# setiap daerah dan butiran amaran atau ramalan MET. Gambar zoom dijana sekali setiap kemas kini.
SASARAN = {"W.P. Kuala Lumpur": "Selangor", "W.P. Putrajaya": "Selangor", "W.P. Labuan": "Sabah"}
KUMPULAN = {"Selangor": ("Selangor", "W.P. Kuala Lumpur", "W.P. Putrajaya"), "Sabah": ("Sabah", "W.P. Labuan")}
NAMA_PENUH_DAERAH = {"W.P. Kuala Lumpur": "Kuala Lumpur", "W.P. Putrajaya": "Putrajaya", "W.P. Labuan": "Labuan"}
# nama daerah ramalan MET -> nama dalam fail sempadan (huruf kecil)
DAERAH_RAMALAN = {"larut, matang dan selama": "larut dan matang", "tanah tinggi cameron": "cameron highlands",
                  "kuala lumpur": "w.p. kuala lumpur", "putrajaya": "w.p. putrajaya", "labuan": "w.p. labuan",
                  "meradong": "maradong", "kota setar": "kota setar"}


def slug(n):
    return re.sub(r"[^a-z0-9]+", "-", n.lower()).strip("-")


def _klip(pts, x0, y0, x1, y1):
    """Potong poligon ke dalam segi empat (Sutherland-Hodgman)."""
    def potong(ps, dalam, silang):
        out = []
        for i, c in enumerate(ps):
            a = ps[i - 1]
            if dalam(c):
                if not dalam(a):
                    out.append(silang(a, c))
                out.append(c)
            elif dalam(a):
                out.append(silang(a, c))
        return out

    def sx(xv):
        return lambda a, c: (xv, a[1] + (c[1] - a[1]) * (xv - a[0]) / ((c[0] - a[0]) or 1e-9))

    def sy(yv):
        return lambda a, c: (a[0] + (c[0] - a[0]) * (yv - a[1]) / ((c[1] - a[1]) or 1e-9), yv)

    for dalam, silang in ((lambda q: q[0] >= x0, sx(x0)), (lambda q: q[0] <= x1, sx(x1)),
                          (lambda q: q[1] >= y0, sy(y0)), (lambda q: q[1] <= y1, sy(y1))):
        pts = potong(pts, dalam, silang)
        if not pts:
            break
    return pts


def _luas(pts):
    return abs(sum(pts[i - 1][0] * p[1] - p[0] * pts[i - 1][1] for i, p in enumerate(pts))) / 2


def kawasan_klik(peta, rekod, anjak, saiz):
    """Sempadan negeri dalam piksel gambar akhir laman: {negeri sasaran: "M x y L ... Z ..."}."""
    out = {}
    for panel, (px, py, w, h) in rekod or []:
        lon0, lon1, lat0, lat1 = KOTAK[panel]
        sx, sy = w / (lon1 - lon0), h / (lat1 - lat0)
        for f in peta.negeri:
            n = f["properties"]["nama"]
            sasar = SASARAN.get(n, n)
            for poly in _poligon(f["geometry"]):
                pts = [(px + (a - lon0) * sx, py + h - (b - lat0) * sy) for a, b in poly[0]]
                pts = _klip(pts, px, py, px + w, py + h)
                if len(pts) < 3:
                    continue
                pts = [((x - anjak) / SKALA, y / SKALA) for x, y in pts]
                if _luas(pts) < 6:  # pulau kecil: tidak perlu kawasan tekan
                    continue
                ringkas, akhir = [], None
                for q in pts:
                    if akhir is None or abs(q[0] - akhir[0]) + abs(q[1] - akhir[1]) >= 2.5:
                        ringkas.append(q)
                        akhir = q
                if len(ringkas) < 3:
                    continue
                out.setdefault(sasar, []).append(
                    "M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in ringkas) + "Z")
    return {n: "".join(v) for n, v in out.items()}


def _dalam(x, y, pl):
    c = False
    for i, (ax, ay) in enumerate(pl):
        bx, by = pl[i - 1]
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / ((by - ay) or 1e-12) + ax:
            c = not c
    return c


def titik_label(f):
    """Titik di dalam daerah untuk nama: pusat poligon terbesar, atau tengah garis lintang terlebar."""
    pl = max(_poligon(f["geometry"]), key=lambda q: _luas(q[0]))[0]
    a = cx = cy = 0.0
    for i, (x1, y1) in enumerate(pl):
        x0, y0 = pl[i - 1]
        k = x0 * y1 - x1 * y0
        a += k
        cx += (x0 + x1) * k
        cy += (y0 + y1) * k
    if abs(a) > 1e-12:
        cx, cy = cx / (3 * a), cy / (3 * a)
    else:
        cx, cy = sum(p[0] for p in pl) / len(pl), sum(p[1] for p in pl) / len(pl)
    if _dalam(cx, cy, pl):
        return cx, cy
    xs = []
    for i, (ax, ay) in enumerate(pl):
        bx, by = pl[i - 1]
        if (ay > cy) != (by > cy):
            xs.append(ax + (bx - ax) * (cy - ay) / (by - ay))
    xs.sort()
    seg = max(((xs[i], xs[i + 1]) for i in range(0, len(xs) - 1, 2)), key=lambda s2: s2[1] - s2[0], default=None)
    return ((seg[0] + seg[1]) / 2, cy) if seg else (cx, cy)


def kotak_negeri(peta, sasar, lebar_px=900, tinggi_min=560, tinggi_maks=900):
    """Kotak lon/lat negeri (dengan WP dalam kumpulannya) dan saiz gambar dalam piksel paparan."""
    kump = KUMPULAN.get(sasar, (sasar,))
    xs, ys = [], []
    for f in peta.negeri:
        if f["properties"]["nama"] not in kump:
            continue
        for poly in _poligon(f["geometry"]):
            if _luas(poly[0]) < 0.002 and f["properties"]["nama"] == sasar:  # abaikan pulau kecil jauh
                continue
            xs += [a for a, _ in poly[0]]
            ys += [b for _, b in poly[0]]
    lon0, lon1, lat0, lat1 = min(xs), max(xs), min(ys), max(ys)
    m = max(lon1 - lon0, lat1 - lat0) * 0.06
    lon0, lon1, lat0, lat1 = lon0 - m, lon1 + m, lat0 - m, lat1 + m
    tinggi = lebar_px * (lat1 - lat0) / (lon1 - lon0)
    if tinggi > tinggi_maks:  # negeri tinggi (Perak): lebarkan kotak
        t = (lat1 - lat0) * lebar_px / tinggi_maks - (lon1 - lon0)
        lon0, lon1, tinggi = lon0 - t / 2, lon1 + t / 2, tinggi_maks
    elif tinggi < tinggi_min:  # negeri lebar: tinggikan kotak
        t = (lon1 - lon0) * tinggi_min / lebar_px - (lat1 - lat0)
        lat0, lat1, tinggi = lat0 - t / 2, lat1 + t / 2, tinggi_min
    return (lon0, lon1, lat0, lat1), (lebar_px, int(round(tinggi)))


def peta_negeri(peta, sasar, warna_daerah, warna_negeri, tebal, lebar_px=900):
    """Peta zoom satu negeri dengan nama setiap daerah. tebal: set (negeri, daerah) yang disebut MET."""
    kump = KUMPULAN.get(sasar, (sasar,))
    kotak, (w, h) = kotak_negeri(peta, sasar, lebar_px)
    KOTAK["_zoom"] = kotak
    img = Image.new("RGB", (w * SKALA, h * SKALA), LAUT)
    jiran = {}
    lon0, lon1, lat0, lat1 = kotak
    for f in peta.negeri:  # nama negeri jiran yang kelihatan, kecil dan kelabu
        n = f["properties"]["nama"]
        if n in kump or n.startswith("W.P."):
            continue
        jiran[n] = SINGKAT.get(n, n)
    lama = getattr(peta, "saiz_label", 15)
    peta.saiz_label = 14
    try:
        wd = {k: v for k, v in warna_daerah.items() if k[0] in kump}
        wn = {k: v for k, v in warna_negeri.items() if k in kump}
        peta.lukis(img, (0, 0, w * SKALA, h * SKALA), "_zoom", wd, wn, jiran, fokus=set(kump))
    finally:
        peta.saiz_label = lama
        KOTAK.pop("_zoom", None)
    d = ImageDraw.Draw(img)
    sx, sy = w * SKALA / (lon1 - lon0), h * SKALA / (lat1 - lat0)
    calon = []
    for f in peta.daerah:
        p = f["properties"]
        if p["state_name"] not in kump:
            continue
        nama = NAMA_PENUH_DAERAH.get(p["state_name"]) or PAPAR_DAERAH.get(p["name"], p["name"])
        lon, lat = titik_label(f)
        calon.append(((p["state_name"], p["name"]) in tebal, nama, lon, lat, _luas(
            max(_poligon(f["geometry"]), key=lambda q: _luas(q[0]))[0])))
    n_daerah = len(calon)
    saiz = 19 if n_daerah <= 12 else (16 if n_daerah <= 28 else 14)
    ft, fs = _fon(FON_TEBAL, saiz), _fon(FON_SEPARA, saiz)
    diguna = []
    # daerah terlibat dan daerah besar dilabel dahulu supaya tidak dihimpit
    for kena, nama, lon, lat, _ in sorted(calon, key=lambda c: (not c[0], -c[4])):
        fon = ft if kena else fs
        x, y = (lon - lon0) * sx, h * SKALA - (lat - lat0) * sy
        tw = d.textlength(nama, font=fon) + 6 * SKALA
        th = (saiz + 6) * SKALA
        x = min(max(x, tw / 2 + 4 * SKALA), w * SKALA - tw / 2 - 4 * SKALA)  # jangan terpotong di tepi
        for dx, dy in ((0, 0), (0, -th), (0, th), (0, -1.8 * th), (0, 1.8 * th)):
            r = (x + dx - tw / 2, y + dy - th / 2, x + dx + tw / 2, y + dy + th / 2)
            if not any(r[0] < q[2] and q[0] < r[2] and r[1] < q[3] and q[1] < r[3] for q in diguna):
                break
        else:
            if not kena:  # tiada ruang: daerah tidak terlibat tidak dilabel (nama ada dalam senarai laman)
                continue
        diguna.append(r)
        d.text(((r[0] + r[2]) / 2, (r[1] + r[3]) / 2), nama, font=fon, fill=DAKWAT if kena else KELABU,
               anchor="mm", stroke_width=SKALA + 2, stroke_fill=(255, 255, 255))
    return img.resize((w, h), Image.LANCZOS)


def zoom_amaran(peta, folder, awalan="amaran"):
    """Gambar zoom dan butiran bagi setiap negeri yang boleh ditekan pada peta amaran.
    Pulangkan {"klik": {negeri: path}, "negeri": {negeri: {"fail","lebar","tinggi","butiran"}}}."""
    z = getattr(peta, "zoom_amaran", None)
    if not z:
        return {}
    wd, wn, penuh = z["warna_daerah"], z["warna_negeri"], z["penuh"]
    tebal = set(wd) | {(f["properties"]["state_name"], f["properties"]["name"]) for f in peta.daerah
                       if f["properties"]["state_name"] in penuh}
    butiran = {}
    for x in z["rows"]:
        jenis, tajuk, tahap = jenis_amaran(x)
        papar = teks_papar(x.get("text_bm"))
        for n, teks in papar.items():
            sasar = SASARAN.get(n, n)
            butiran.setdefault(sasar, []).append({
                "warna": _hex(WARNA_AMARAN[jenis]), "tajuk": tajuk + (f" ({tahap})" if tahap else ""),
                "tempoh": teks_tempoh(x), "negeri": NAMA_PAPAR.get(n, n),
                "kawasan": teks or ("seluruh kawasan" if n.startswith("W.P.") else "seluruh negeri")})
    out = {"klik": z["klik"], "negeri": {}}
    for sasar in z["klik"]:
        try:
            img = peta_negeri(peta, sasar, wd, wn, tebal)
        except Exception:
            continue
        fail = f"{awalan}-{slug(sasar)}.png"
        kecil(img).save(os.path.join(folder, fail), optimize=True)
        # gabung baris amaran yang sama (negeri dan WP dalam kumpulan yang sama)
        gab = {}
        for b in butiran.get(sasar, []):
            k = (b["tajuk"], b["tempoh"])
            gab.setdefault(k, {"warna": b["warna"], "tajuk": b["tajuk"], "tempoh": b["tempoh"], "kawasan": []})
            gab[k]["kawasan"].append([b["negeri"], b["kawasan"]])
        out["negeri"][sasar] = {"nama": NAMA_PAPAR.get(sasar, sasar), "fail": fail, "lebar": img.width,
                                "tinggi": img.height, "butiran": list(gab.values())}
    return out


def padan_ramalan_daerah(peta, daerah):
    """Ramalan daerah MET [[nama, ringkas, bila, min, maks]] -> {(negeri, nama_fail): baris}."""
    indeks = {}
    for f in peta.daerah:
        p = f["properties"]
        for k in {p["name"].lower(), p["state_name"].lower() if p["state_name"] in NAMA_PENUH_DAERAH else None} - {None}:
            indeks.setdefault(k, []).append((p["state_name"], p["name"]))
    out = {}
    for b in daerah or []:
        k = re.sub(r"\s+", " ", str(b[0]).strip().lower())
        k = DAERAH_RAMALAN.get(k, DAERAH_ALIAS.get(k, k))
        cal = indeks.get(k) or indeks.get(re.sub(r"^(hulu|ulu)\s+", "ulu ", k)) or []
        if len(cal) == 1 and cal[0] not in out:
            out[cal[0]] = b
    return out


def zoom_ramalan(peta, folder, daerah=None, awalan="ramalan"):
    """Seperti zoom_amaran bagi peta ramalan. daerah: ramalan daerah MET (jika ada) untuk warna dan jadual."""
    z = getattr(peta, "zoom_ramalan", None)
    if not z:
        return {}
    negeri = {}
    for b in z["baris"]:
        n = _negeri(b[0])
        if n:
            negeri[n] = b
    padan = padan_ramalan_daerah(peta, daerah)
    wd = {k: WARNA_RAMALAN[_kelas_ramalan(b[1])][1] for k, b in padan.items()}
    out = {"klik": z["klik"], "negeri": {}}
    for sasar in z["klik"]:
        kump = KUMPULAN.get(sasar, (sasar,))
        try:
            img = peta_negeri(peta, sasar, wd, z["warna_negeri"], set())
        except Exception:
            continue
        fail = f"{awalan}-{slug(sasar)}.png"
        kecil(img).save(os.path.join(folder, fail), optimize=True)
        jadual = []
        for f in peta.daerah:
            p = f["properties"]
            if p["state_name"] not in kump:
                continue
            b = padan.get((p["state_name"], p["name"]))
            if b:
                nama = NAMA_PENUH_DAERAH.get(p["state_name"]) or PAPAR_DAERAH.get(p["name"], p["name"])
                jadual.append([nama, _kelas_ramalan(b[1]), b[1], b[2], b[3], b[4]])
        jadual.sort(key=lambda r: (-r[1], r[0]))
        nb = negeri.get(sasar)
        out["negeri"][sasar] = {
            "nama": NAMA_PAPAR.get(sasar, sasar), "fail": fail, "lebar": img.width, "tinggi": img.height,
            "negeri": ([nb[1], nb[2], nb[3], nb[4], _hex(WARNA_RAMALAN[_kelas_ramalan(nb[1])][1])] if nb else None),
            "daerah": [[r[0], _hex(WARNA_RAMALAN[r[1]][1]), r[2], r[3], r[4], r[5]] for r in jadual]}
    return out


def kad_ramalan(peta, baris, tarikh, contoh=False):
    """baris: [[negeri, ringkasan, bila, min, maks], ...]"""
    warna_negeri, label, data = {}, {}, {}
    for nm, ringkas, bila, tmin, tmaks in baris:
        n = _negeri(nm)
        if not n:
            continue
        k = _kelas_ramalan(ringkas)
        data[n] = (k, ringkas, bila, tmin, tmaks)
        warna_negeri[n] = WARNA_RAMALAN[k][1]
        if n not in ("W.P. Putrajaya", "W.P. Kuala Lumpur"):
            label[n] = SINGKAT.get(NAMA_PAPAR.get(n, n), NAMA_PAPAR.get(n, n))
    basah = {n for n, v in data.items() if v[0] > 0}
    panels = peta.susun(basah or set(data))

    img = Image.new("RGB", (W * SKALA, H * SKALA), LATAR)
    d = ImageDraw.Draw(img)
    _kepala(d, "RAMALAN CUACA")
    m = 48 * SKALA
    y = 118 * SKALA
    d.text((m, y), "RAMALAN CUACA", font=_fon(FON_TEBAL, 50), fill=DAKWAT)
    y += 70 * SKALA
    t = f"{_tarikh(tarikh)} {tarikh.year}" + ("  ·  CONTOH" if contoh else "")
    d.text((m, y + 18 * SKALA), t, font=_fon(FON_SEPARA, 26), fill=DAKWAT, anchor="lm")
    y += 62 * SKALA
    lebar = (W - 96) * SKALA
    tinggi_maks = (660 if len(panels) == 1 else 430) * SKALA
    letak, tinggi = _susun_panel(panels, m, y, lebar, tinggi_maks)
    for p, kotak in letak:
        peta.lukis(img, kotak, p, {}, warna_negeri, label)
    y += tinggi + 22 * SKALA
    # petunjuk (hanya kelas yang ada)
    x = m
    fp = _fon(FON_BIASA, 18)
    for k, (_, w, nama) in enumerate(WARNA_RAMALAN):
        if not any(v[0] == k for v in data.values()):
            continue
        lw = d.textlength(nama, font=fp)
        if x + 36 * SKALA + lw > m + lebar:
            x = m
            y += 34 * SKALA
        d.rectangle((x, y + 4 * SKALA, x + 26 * SKALA, y + 26 * SKALA), fill=w, outline=GARIS_NEGERI, width=SKALA)
        d.text((x + 36 * SKALA, y + 15 * SKALA), nama, font=fp, fill=KELABU, anchor="lm")
        x += 36 * SKALA + lw + 30 * SKALA
    y += 50 * SKALA
    # jadual ringkas: negeri yang ada hujan/ribut petir, kumpul ikut ramalan + waktu
    d.text((m, y), "RINGKASAN NEGERI", font=_fon(FON_TEBAL, 18), fill=KELABU)
    y += 34 * SKALA
    kump = {}
    for n in SEMENANJUNG + BORNEO:
        if n not in data:
            continue
        k, ringkas, bila, _, _ = data[n]
        kump.setdefault((k, ringkas, bila), []).append(NAMA_PAPAR.get(n, n))
    had_y = (H - 92) * SKALA
    item = sorted(kump.items(), key=lambda kv: (-kv[0][0], kv[0][1], kv[0][2]))
    for saiz in (22, 20, 19, 18, 17, 16):
        ft, fb = _fon(FON_TEBAL, saiz), _fon(FON_BIASA, saiz)
        tb = int(saiz * 1.42) * SKALA
        blok = []
        for (k, ringkas, bila), negeri in item:
            ringkas = ringkas[:1].upper() + ringkas[1:].lower()
            kepala = ringkas + (f" ({bila.lower()})" if bila and k > 0 else "")
            bb = _balut(d, ", ".join(negeri), fb, lebar - 34 * SKALA)
            blok.append((k, kepala, bb))
        jumlah = sum((1 + len(b[2])) * tb + 10 * SKALA for b in blok)
        if y + jumlah <= had_y:
            break
    for k, kepala, bb in blok:
        d.rectangle((m, y + 5 * SKALA, m + 20 * SKALA, y + 25 * SKALA), fill=WARNA_RAMALAN[k][1],
                    outline=GARIS_NEGERI, width=SKALA)
        d.text((m + 34 * SKALA, y), kepala, font=ft, fill=DAKWAT)
        for j, t in enumerate(bb):
            d.text((m + 34 * SKALA, y + (j + 1) * tb), t, font=fb, fill=KELABU)
        y += (1 + len(bb)) * tb + 10 * SKALA
    _kaki(d, "Sumber: Ramalan negeri MetMalaysia")
    return img.resize((W, H), Image.LANCZOS)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--amaran")
    ap.add_argument("--ramalan")
    ap.add_argument("--tarikh-ramalan")
    ap.add_argument("--keluar", default=".")
    ap.add_argument("--contoh", action="store_true")
    a = ap.parse_args()
    os.makedirs(a.keluar, exist_ok=True)
    peta = Peta()
    if a.amaran:
        with open(a.amaran, encoding="utf-8") as f:
            rows = json.load(f)
        for i, x in enumerate(rows):
            img, tj = kad_amaran(peta, x, a.contoh)
            p = os.path.join(a.keluar, f"amaran-{i + 1}.png")
            img.save(p, optimize=True)
            print(p, "tidak dijumpai:", tj or "-")
            print("  kawasan:", tafsir_kawasan(x.get("text_bm")))
    if a.ramalan:
        with open(a.ramalan, encoding="utf-8") as f:
            rows = json.load(f)
        t = dt.date.fromisoformat(a.tarikh_ramalan) if a.tarikh_ramalan else dt.date.today()
        img = kad_ramalan(peta, rows, t, a.contoh)
        p = os.path.join(a.keluar, "ramalan.png")
        img.save(p, optimize=True)
        print(p)


if __name__ == "__main__":
    main()
