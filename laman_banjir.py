#!/usr/bin/env python3
"""Laman awam pemantauan banjir Selangor (GitHub Pages).

Membaca data terbuka rasmi, tanpa sebarang token:
  - Paras air sungai: JPS Selangor (infobanjirjps.selangor.gov.my), semua stesen, dengan masa bacaan
    dan paras waspada, amaran dan bahaya rasmi setiap stesen.
  - Hujan sejam lalu: JPS Malaysia (publicinfobanjir.water.gov.my), stesen hujan Selangor.
  - Amaran cuaca dan ramalan hari ini: MetMalaysia melalui data terbuka data.gov.my (api.data.gov.my).
    Peta Malaysia bagi amaran darat semasa dan ramalan negeri dijana oleh peta_met.py (perlukan Pillow;
    tanpa Pillow laman tetap dijana tanpa peta).
  - PPS: JKM InfoBencana (jika boleh dibaca; pelayan JKM biasanya tidak menjawab dari GitHub).

Tulis index.html dan data.json ke folder keluaran (lalai _site).
  python3 laman_banjir.py --keluar _site
  python3 laman_banjir.py --contoh contoh.json --keluar _site   (pratonton dari data simpanan)
"""
import argparse
import datetime as dt
import html
import json
import math
import os
import re
import socket
import sys
import urllib.parse
import urllib.request

try:
    import peta_met
except Exception:  # laman tetap dijana tanpa peta
    peta_met = None

MYT = dt.timezone(dt.timedelta(hours=8))
UA = "Mozilla/5.0 (pemantauan-banjir-selangor; laman awam)"
JPS_HOST = "infobanjirjps.selangor.gov.my"
JPS_API = "https://" + JPS_HOST + "/JPSAPI/api"
PIB_HOST = "publicinfobanjir.water.gov.my"
PIB = "https://" + PIB_HOST
PIB_JSON_WL = PIB + "/wp-content/themes/enlighten/data/latestreadingstrendabc.json"
MET_HOST = "api.data.gov.my"
MET_API = "https://" + MET_HOST + "/weather"
JKM_HOST = "infobencanajkmv2.jkm.gov.my"

ARAS = ["normal", "waspada", "amaran", "bahaya"]
LABEL = {"normal": "Normal", "waspada": "Waspada", "amaran": "Amaran", "bahaya": "Bahaya", None: "Luar talian"}
HARI = ["Isnin", "Selasa", "Rabu", "Khamis", "Jumaat", "Sabtu", "Ahad"]
BULAN = ["Januari", "Februari", "Mac", "April", "Mei", "Jun", "Julai", "Ogos", "September", "Oktober",
         "November", "Disember"]
DAERAH_SELANGOR = ("Gombak", "Hulu Langat", "Hulu Selangor", "Klang", "Kuala Langat", "Kuala Selangor",
                   "Petaling", "Sabak Bernam", "Sepang")
MET_JENIS = ("ribut petir", "hujan lebat", "hujan berterusan", "cuaca buruk")
HUJAN_LEBAT_MM = 31
SIREN_LABEL = {"-1": "Status tidak diketahui", "0": "Normal", "1": "Amaran", "2": "Bahaya"}  # ikut peta JPS Selangor (map2.js)
BACAAN_LAMA_JAM = 3


def log(m):
    print(m, file=sys.stderr)


# ------------------------------------------------------------------ rangkaian
_ip_baik = {}
# Pelayan yang sudah tidak menjawab dalam larian ini. Panggilan seterusnya ke pelayan
# yang sama terus dilangkau supaya larian tidak tersekat berminit-minit menunggu
# (lapisan peta kemudian guna sandaran kemas kini sebelumnya).
_mati = set()


def _pilih_ip(host, port=443, had=6):
    """Pelayan JPS ada dua alamat; satu kadang-kadang tidak menjawab. Utamakan yang menjawab."""
    if host in _ip_baik:
        return _ip_baik[host]
    try:
        ips = sorted({x[4][0] for x in socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)})
    except OSError:
        ips = []
    baik = []
    for ip in ips:
        try:
            socket.create_connection((ip, port), timeout=had).close()
            baik.append(ip)
        except OSError:
            pass
    _ip_baik[host] = baik
    return baik


class _Utamakan:
    def __init__(self, host):
        self.host, self.asal = host, None

    def __enter__(self):
        baik = _pilih_ip(self.host)
        if baik:
            self.asal = asal = socket.getaddrinfo
            host = self.host

            def gai(h, *a, **k):
                r = asal(h, *a, **k)
                return sorted(r, key=lambda x: 0 if x[4][0] in baik else 1) if h == host else r
            socket.getaddrinfo = gai
        return self

    def __exit__(self, *e):
        if self.asal:
            socket.getaddrinfo = self.asal


def _ambil(url, host, timeout=30, referer=None, jenis="json"):
    if host in _mati:
        raise urllib.error.URLError("pelayan tidak menjawab dalam larian ini; dilangkau")
    h = {"User-Agent": UA, "Accept": "application/json, text/plain, */*" if jenis == "json" else "text/html,*/*"}
    if referer:
        h["Referer"] = referer
    with _Utamakan(host):
        with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=timeout) as r:
            teks = r.read().decode("utf-8", "replace")
    return json.loads(teks) if jenis == "json" else teks


def _jadual(teks, graf=False):
    out = []
    for tr in re.split(r"</?tr\b[^>]*>", teks, flags=re.I):
        sel = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)
        if sel:
            baris = [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", c))).strip() for c in sel]
            if graf:
                # ID numerik PIB daripada pautan graf rasmi; bukan ID sensor JPS Selangor.
                ids = re.findall(r"/wl-graph/\?stationid=(\d+)(?=[&'\"\s>])", html.unescape(sel[7]), re.I) if len(sel) > 7 else []
                baris.append(ids[0] if len(ids) == 1 else None)
            out.append(baris)
    return out


def _nombor(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f <= -999 else f


def _masa(s):
    s = str(s or "").strip()
    for f in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return dt.datetime.strptime(s, f).replace(tzinfo=MYT)
        except ValueError:
            continue
    try:
        d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=MYT)
    except ValueError:
        return None


def _iso(d):
    return d.astimezone(MYT).isoformat(timespec="minutes") if d else None


# ------------------------------------------------------------------ nama
SINGKATAN = [(r"\bSG\.?\s*", "Sungai "), (r"\bKG\.?\s*", "Kampung "), (r"\bTMN\.?\s*", "Taman "),
             (r"\bJLN\.?\s*", "Jalan "), (r"\bBKT\.?\s*", "Bukit "), (r"\bBDR\.?\s*", "Bandar "),
             (r"\bJAM\.\s*", "Jambatan ")]


def nama_stesen(n):
    n = (n or "").strip().upper()
    n = re.sub(r"\s*\((?=[^)]*\d)[A-Z0-9/\-]{1,6}\)", "", n)
    for corak, ganti in SINGKATAN:
        n = re.sub(corak, ganti, n)
    n = re.sub(r"\s+", " ", n).strip()
    kecil = {"Dan", "Di", "Ke"}
    out = []
    for w in n.title().split(" "):
        if 2 <= len(w) <= 4 and w.isalpha() and not any(c in "aeiouAEIOU" for c in w):
            w = w.upper()
        out.append(w.lower() if w in kecil and out else w)
    return " ".join(out)


def _sungai(s):
    for k, v in s.items():
        kk = str(k).lower().replace("_", "")
        if kk.startswith("river") and isinstance(v, str) and v.strip():
            v = re.sub(r"\s+", " ", v).strip().title()
            v = re.sub(r"^Sg\.?\s", "Sungai ", v)
            return v if v.lower().startswith("sungai") else "Sungai " + v
    return ""


def _kod(s):
    """Kod stesen JPS (cth. BHSL0030L) jika data menyediakannya; jika tiada, ID stesen. Kod palsu yang semuanya
    sifar (cth. 0000000WL) tidak dipaparkan."""
    k = _kod_mentah(s)
    if k and not re.sub(r"[^0-9A-Z]", "", k.upper()).rstrip("WLRF").strip("0"):
        v = s.get("stationId") or s.get("id")
        k = str(v).strip() if v not in (None, "") and str(v).strip().strip("0") else ""
    return k


def _kod_mentah(s):
    for k in ("stationCode", "stationNo", "station_code", "stationcode", "code", "stationRef"):
        v = s.get(k)
        if v not in (None, "") and str(v).strip():
            return str(v).strip()
    for k, v in s.items():
        kk = str(k).lower()
        if "code" in kk and "district" not in kk and "state" not in kk and isinstance(v, (str, int)) and str(v).strip():
            return str(v).strip()
    v = s.get("stationId") or s.get("id")
    return str(v).strip() if v not in (None, "") else ""


def _koordinat(s):
    """Latitud dan longitud stesen jika data JPS menyediakannya (dalam lingkungan Selangor)."""
    y = x = None
    for k, v in s.items():
        kk = str(k).lower()
        if kk in ("latitude", "lat", "stationlatitude", "station_latitude"):
            y = _nombor(v)
        elif kk in ("longitude", "lng", "lon", "long", "stationlongitude", "station_longitude"):
            x = _nombor(v)
    if y is not None and x is not None and 2.4 <= y <= 4.2 and 100.5 <= x <= 102.2:
        return y, x
    return None, None


def _lokasi(s, daerah=True):
    bah = [s.get("sungai")]
    if s.get("kod"):
        bah.append("kod " + s["kod"])
    if daerah:
        bah.append(s.get("daerah"))
    return " · ".join(x for x in bah if x)


def kelas(st):
    if str(st.get("stationStatus", 1)) in ("0", "False", "false"):
        return None
    wl = _nombor(st.get("waterLevel"))
    if wl is None:
        return None
    try:
        k = int(st.get("waterlevelStatus"))
        if k in (0, 1, 2, 3):
            return ARAS[k]
        if k < 0:
            return "normal"
    except (TypeError, ValueError):
        pass
    for nama, k in (("bahaya", "wlth_danger"), ("amaran", "wlth_warning"), ("waspada", "wlth_alert")):
        t = _nombor(st.get(k))
        if t is not None and t > 0 and wl >= t:
            return nama
    return "normal"


# ------------------------------------------------------------------ bacaan
def baca_sungai():
    ring = _ambil(JPS_API + "/StationRiverLevels/GetWLStationSummary", JPS_HOST, 40)
    if isinstance(ring, dict):
        ring = next((v for v in ring.values() if isinstance(v, list)), [])
    out, gagal = [], []
    for d in ring or []:
        try:
            r = _ambil(JPS_API + f"/StationRiverLevels/GetWLAllStationData/{d.get('districtId')}", JPS_HOST, 40)
        except Exception as e:
            log(f"Sungai: daerah {d.get('district')} gagal ({type(e).__name__})")
            gagal.append(str(d.get("district") or "").title())
            continue
        for s in (r.get("stations") if isinstance(r, dict) else r) or []:
            m = _masa(s.get("lastUpdate"))
            out.append({"nama": nama_stesen(s.get("stationName")), "nama_asal": s.get("stationName"),
                        "daerah": str(s.get("districtName") or d.get("district") or "").strip().title(),
                        "sungai": _sungai(s), "kod": _kod(s), "id": str(s.get("stationId") or s.get("id") or ""), "lat": _koordinat(s)[0], "lon": _koordinat(s)[1], "paras": _nombor(s.get("waterLevel")), "aras": kelas(s),
                        "normal": _nombor(s.get("wlth_normal")), "waspada": _nombor(s.get("wlth_alert")),
                        "amaran": _nombor(s.get("wlth_warning")), "bahaya": _nombor(s.get("wlth_danger")),
                        "masa": _iso(m)})
    if not out:
        raise RuntimeError("tiada stesen dibaca dari JPS Selangor")
    log(f"Sungai: {len(out)} stesen JPS Selangor")
    return out, gagal


# ---- padanan stesen publicinfobanjir -> stesen JPS Selangor (sumber ganti)
_SINGKAT = ((r"\bSG\b\.?", "SUNGAI"), (r"\bKG\b\.?", "KAMPUNG"), (r"\bJAM\b\.?", "JAMBATAN"), (r"\bBKT\b\.?", "BUKIT"),
            (r"\bTMN\b\.?", "TAMAN"), (r"\bJLN\b\.?", "JALAN"), (r"\bBDR\b\.?", "BANDAR"), (r"\bP\s*/\s*A\b", "PINTU AIR"),
            (r"\bK\s*/\s*A\b", "KUNCI AIR"), (r"\bD\s*/\s*S\b", "DS"), (r"\bTG\b\.?", "TANJUNG"), (r"\bTANJONG\b", "TANJUNG"))


def _token_nama(n):
    """Token teras nama stesen: tanpa (F2), tanpa awalan 'Sg. X di', singkatan dipanjangkan."""
    n = (n or "").upper().replace(",", " ")
    n = re.sub(r"\(F2\)", " ", n)
    n = re.sub(r"\(([^)]*)\)", r" \1 ", n)
    for c, g in _SINGKAT:
        n = re.sub(c, g, n)
    n = re.sub(r"[^A-Z0-9 ]", " ", n.replace(".", " "))
    t = n.split()
    if "DI" in t:                      # 'SUNGAI BERNAM DI JAMBATAN SKC' -> 'JAMBATAN SKC'
        t = t[len(t) - t[::-1].index("DI"):]
    return frozenset(x for x in t if x not in ("DI", "DAN"))


def _skor(a, b):
    if not a or not b or {x for x in a if x.isdigit()} != {x for x in b if x.isdigit()}:
        return 0
    if a == b:
        return 3
    kecil, besar = (a, b) if len(a) <= len(b) else (b, a)
    if kecil <= besar and (len(kecil) >= 2 or len(next(iter(kecil))) >= 6):
        return 2
    return 0


def adalah_f2(nama):
    return bool(re.search(r"\(F2\)", nama or "", re.I))


def padan_pib(pib, rujukan):
    """pib: senarai {id, nama, daerah}; rujukan: senarai {id, nama, daerah} stesen JPS Selangor.
    Pulangkan {indeks rujukan: indeks pib}. Stesen (F2) hanya dipadankan dengan stesen (F2), stesen lama dengan
    stesen lama. Stesen lama dipadankan ikut ID stesen dahulu; selainnya ikut nama (unik sahaja)."""
    out, guna = {}, set()
    ikut_id = {}
    for j, r in enumerate(rujukan):
        if not adalah_f2(r.get("nama")) and r.get("id"):
            ikut_id.setdefault(str(r["id"]).strip().upper(), []).append(j)
    tok_r = [_token_nama(r.get("nama")) for r in rujukan]
    for i, p in enumerate(pib):
        f2 = adalah_f2(p.get("nama"))
        pid = str(p.get("id") or "").strip().upper()
        if not f2 and pid and len(ikut_id.get(pid, [])) == 1:
            j = ikut_id[pid][0]
            if j not in out:
                out[j] = i
            continue
        tp = _token_nama(p.get("nama"))
        calon = [(s, j) for j, r in enumerate(rujukan)
                 if adalah_f2(r.get("nama")) == f2 and (s := _skor(tp, tok_r[j]))]
        if not calon:
            continue
        top = max(s for s, _ in calon)
        calon = [j for s, j in calon if s == top]
        if len(calon) > 1:
            d = (p.get("daerah") or "").strip().lower()
            calon = [j for j in calon if (rujukan[j].get("daerah") or "").strip().lower() == d]
        if len(calon) == 1 and calon[0] not in out:
            out[calon[0]] = i
    return out


def baca_pib_sungai():
    """Paras air sungai Selangor dari publicinfobanjir (JPS Malaysia). Dibaca setiap kemas kini dan dibandingkan
    dengan JPS Selangor stesen demi stesen (gabung_sumber)."""
    url = PIB + "/aras-air/data-paras-air/aras-air-data/?state=SEL&district=ALL&station=ALL&lang=en"
    rows = _jadual(_ambil(url, PIB_HOST, 40, PIB + "/aras-air/data-paras-air/?state=SEL&type=NEGERI&lang=en", jenis="html"), graf=True)
    out = []
    for sel in rows:
        # No, ID, nama, daerah, lembangan, sub lembangan, kemaskini, paras, normal, waspada, amaran, bahaya
        if len(sel) < 13:
            continue
        wl, normal = _nombor(sel[7]), _nombor(sel[8])
        if wl is None or (normal is not None and normal >= 5 and wl < normal * 0.5) or not paras_munasabah(wl, normal):
            continue
        out.append({"id": sel[1].strip(), "nama": sel[2], "daerah": sel[3], "paras": wl, "masa": _iso(_masa(sel[6])),
                    "waspada": _nombor(sel[9]), "amaran": _nombor(sel[10]), "bahaya": _nombor(sel[11]),
                    "normal": normal, "graf_id": sel[12]})
    if not out:
        raise RuntimeError("tiada stesen dalam jadual publicinfobanjir")
    return out


def rujukan_jps(lama):
    """Senarai stesen JPS Selangor dari bacaan terakhir yang berjaya (nama, daerah, paras amaran, dalam talian)."""
    if not isinstance(lama, dict):
        return []
    if lama.get("rujukan_jps"):
        return lama["rujukan_jps"]
    return [{k: s.get(k) for k in ("nama", "nama_asal", "daerah", "sungai", "kod", "id", "lat", "lon",
                                   "normal", "waspada", "amaran", "bahaya")} | {"dalam_talian": s.get("aras") is not None}
            for s in lama.get("sungai") or []]


def paras_munasabah(wl, normal=None):
    """Bacaan yang mustahil (cth. 0.00 m bagi stesen yang paras normalnya 45 m, atau jauh melebihi julat) ditolak."""
    if wl is None:
        return False
    if wl < -5 or wl > 400:
        return False
    if normal is not None and normal >= 2 and wl <= 0.05:
        return False
    return True


ISI_MINIT = 60   # bacaan terakhir JPS Selangor diguna semula jika tidak lebih lama daripada ini


SEGAR_LUAR_JAM = 2      # stesen yang JPS Selangor tunjuk luar talian: bacaan JPS Malaysia diterima jika tidak lebih lama
BEZA_SUMBER_M = 1.5     # bacaan lebih baharu dari sumber lain ditolak jika berbeza sebanyak ini dalam tempoh BEZA_SUMBER_JAM
BEZA_SUMBER_JAM = 1.5


def _ruj(s):
    return {k: s.get(k) for k in ("nama", "nama_asal", "daerah", "sungai", "kod", "id", "lat", "lon",
                                  "normal", "waspada", "amaran", "bahaya")}


def _median(v):
    v = sorted(v)
    return round(v[len(v) // 2]) if v else None


def pib_f2_sandaran_sah(p, r, pib, stesen, bila, mp):
    """Hanya ketika JPS Selangor tidak dapat dibaca: F2 dipadankan tepat,
    unik, daerah sama, tiga ambang rasmi sepadan dan masa cerapan sah.
    Tidak menukar ambang JPS Selangor atau mencampur sensor F2 dengan sensor lama."""
    if not mp or not dt.timedelta(0) <= bila - mp <= dt.timedelta(hours=SEGAR_LUAR_JAM):
        return False
    def identiti(x):
        n = x.get("nama_asal") or x.get("nama")
        return (adalah_f2(n), _token_nama(n), str(x.get("daerah") or "").strip().casefold())
    k = identiti(r)
    if not k[0] or not k[1] or not k[2] or identiti(p) != k:
        return False
    if sum(identiti(x[0]) == k for x in stesen) != 1 or sum(identiti(x) == k for x in pib) != 1:
        return False
    ambang = [r.get(x) for x in ("waspada", "amaran", "bahaya")]
    sumber = [p.get(x) for x in ("waspada", "amaran", "bahaya")]
    if any(v is None for v in ambang + sumber):
        return False
    if not (0 < ambang[0] < ambang[1] < ambang[2] and 0 < sumber[0] < sumber[1] < sumber[2]):
        return False
    return all(abs(a-b) <= 0.005 for a,b in zip(ambang, sumber))



# Saluran JSON peta rasmi PIB, ditemui melalui kajian repo awam. Jangan guna proksi pihak ketiga.
# JSON tidak mengandungi tiga ambang rasmi; medan 'o' bukan ambang bahaya.
PIB_PADANAN_JAM = 3
PIB_SEMAK_MINIT = 60
PIB_STATUS = {"Normal": "normal", "Alert": "waspada", "Warning": "amaran", "Danger": "bahaya"}
PIB_AMBANG = ("waspada", "amaran", "bahaya")


def _pib_ident(x):
    n = x.get("nama_asal") or x.get("nama")
    return (adalah_f2(n), _token_nama(n), str(x.get("daerah") or "").strip().casefold())


def _pib_segar(m, bila, jam=SEGAR_LUAR_JAM):
    return m is not None and dt.timedelta(0) <= bila - m <= dt.timedelta(hours=jam)


def _pib_nombor(v):
    v = _nombor(v)
    return v if v is not None and math.isfinite(v) else None


def _pib_sahkan_ruj(p, stesen):
    """Padanan F2 ketat (satu sahaja), daerah sama dan ambang JPS sepadan."""
    k = _pib_ident(p)
    if not all(k):
        return None
    r = [x[0] for x in stesen if _pib_ident(x[0]) == k]
    if len(r) != 1:
        return None
    a = [_pib_nombor(r[0].get(x)) for x in PIB_AMBANG]
    b = [_pib_nombor(p.get(x)) for x in PIB_AMBANG]
    if None in a+b or not (0 < a[0] < a[1] < a[2] and 0 < b[0] < b[1] < b[2]):
        return None
    if any(abs(x-y) > .005 for x,y in zip(a,b)):
        return None
    return r[0]


def _pib_ref_kunci(r):
    return [str(r.get("kod") or ""), str(r.get("id") or ""), str(r.get("nama_asal") or r.get("nama") or ""),
            str(r.get("daerah") or "")]


def baca_pib_json():
    data = _ambil(PIB_JSON_WL, PIB_HOST, 25)
    if not isinstance(data, list) or not data:
        raise ValueError("format JSON peta PIB tidak sah")
    return data


def _pib_indeks_json(raw, bila):
    """Satu ID dan satu identiti sahaja; status rasmi sah, masa segar, nilai terhingga.
    Raw rows ralat, kosong, lama dan masa hadapan tidak dianggap bacaan semasa."""
    if not isinstance(raw, list):
        return {}
    semua, nama = {}, {}
    for x in raw:
        if not isinstance(x, dict):
            continue
        idg = str(x.get("a") or "").strip()
        if not re.fullmatch(r"\d+", idg):
            continue
        semua.setdefault(idg, []).append(x)
        if str(x.get("f") or "").strip().upper() != "SELANGOR":
            continue
        if "WL" not in str(x.get("i") or "").upper().replace(" ","").split(","):
            continue
        p = {"nama": str(x.get("b") or ""), "daerah": str(x.get("e") or "")}
        nama.setdefault(_pib_ident(p), []).append(idg)
    out = {}
    for idg, xs in semua.items():
        if len(xs) != 1:
            continue
        x = xs[0]
        p = {"nama": str(x.get("b") or ""), "daerah": str(x.get("e") or "")}
        k = _pib_ident(p)
        if not k[1] or not k[2] or nama.get(k) != [idg] or str(x.get("f") or "").strip().upper() != "SELANGOR":
            continue
        if "WL" not in str(x.get("i") or "").upper().replace(" ","").split(","):
            continue
        m, wl = _masa(x.get("q")), _pib_nombor(x.get("m"))
        status = PIB_STATUS.get(str(x.get("n") or ""))
        if not status or not _pib_segar(m,bila) or not paras_munasabah(wl):
            continue
        out[idg] = dict(p, graf_id=idg, paras=wl, masa=_iso(m), status=status)
    return out


def _pib_json_lengkap(raw, js):
    """Tidak langkau HTML jika liputan JSON belum pasti: stesen baru, ralat,
    data lapuk, bukan F2 atau format rosak yang tidak dapat disahkan."""
    if not isinstance(raw,list) or not raw:
        return False
    for x in raw:
        if not isinstance(x,dict) or not isinstance(x.get("f"),str):
            return False
        if x["f"].strip().upper() != "SELANGOR":
            continue
        if not isinstance(x.get("i"),str) or not x["i"].strip():
            return False
        if "WL" in x["i"].upper().replace(" ","").split(",") and str(x.get("a") or "").strip() not in js:
            return False
    return True


def _pib_padanan_lama(lama, stesen, bila):
    """Cache lintas endpoint hanya boleh digunakan jika disahkan dalam 3 jam,
    identiti rujukan kekal dan tiga ambang masih sama; tiada rekaan ID."""
    cache = (lama.get("pib_padanan_json") if isinstance(lama,dict) else {}) or {}
    out = {}
    if not isinstance(cache, dict) or not isinstance(cache.get("stesen"), list):
        return {}, cache
    for p in cache["stesen"]:
        if not isinstance(p, dict):
            continue
        idg = str(p.get("graf_id") or "")
        m = _masa(p.get("disahkan"))
        r = _pib_sahkan_ruj(p, stesen)
        if (re.fullmatch(r"\d+", idg) and _pib_segar(m,bila,PIB_PADANAN_JAM) and r and
                p.get("ruj") == _pib_ref_kunci(r) and p.get("nama_json") and
                _pib_nombor(p.get("paras_sah")) is not None and _masa(p.get("masa_sah")) is not None and
                _masa(p["masa_sah"]) <= m):
            out.setdefault(idg, []).append(p)
    return {k:v[0] for k,v in out.items() if len(v)==1 and
            sum(_pib_ident(v[0]) == _pib_ident(p) for ps in out.values() for p in ps)==1}, cache


def _pib_json_calon(p, j, bila):
    # Cache menyimpan nama JSON yang disahkan (nama HTML kadang-kadang ada awalan sungai).
    if p.get("nama_json") is not None and " ".join(str(j.get("nama") or "").casefold().split()) != p["nama_json"]:
        return None
    masa_sah = _masa(p.get("masa_sah"))
    masa_j = _masa(j.get("masa"))
    paras_sah = _pib_nombor(p.get("paras_sah"))
    if masa_sah and (not masa_j or masa_j < masa_sah or (masa_j == masa_sah and
                     (paras_sah is None or abs(j["paras"]-paras_sah) > .005))):
        return None
    # Tiga ambang dan normal datang dari HTML yang telah disahkan, bukan JSON.
    if _pib_ident(p) != _pib_ident(j) or not _pib_segar(_masa(j.get("masa")),bila):
        return None
    wl = _pib_nombor(j.get("paras"))
    normal = _pib_nombor(p.get("normal"))
    if not paras_munasabah(wl,normal) or (normal is not None and normal >= 5 and wl < normal * .5):
        return None
    st = {"waterLevel": wl, "wlth_alert": p.get("waspada"), "wlth_warning": p.get("amaran"),
          "wlth_danger": p.get("bahaya")}
    if kelas(st) != j.get("status"):
        return None
    semak = {k:p.get(k) for k in ("id","nama","daerah","normal","waspada","amaran","bahaya","graf_id")}
    return dict(semak, paras=wl, masa=j["masa"], laluan="json")


def _pib_pilih_json(html_rows, js, cache, stesen, bila):
    """Sahkan crosswalk melalui pautan graf, F2/daerah, nilai+masa+status,
    kemudian benarkan JSON hanya bagi ID dipercayai yang tiada dalam HTML.
    HTML sah tidak diganti walaupun JSON lebih baharu/bercanggah."""
    pad = dict(cache)
    graf = {}
    for p in html_rows:
        if p.get("graf_id"):
            graf.setdefault(p["graf_id"], []).append(p)
    disahkan = 0
    for idg, ps in graf.items():
        # Kekalkan cache sah jika JSON gagal atau masa cerapan berlainan; jangan
        # panjangkan hayatnya. Percanggahan identiti/ambang/cerapan sama masa membatalkan ID.
        if len(ps) != 1:
            pad.pop(idg,None)
            continue
        p = ps[0]
        r = _pib_sahkan_ruj(p,stesen)
        old = pad.get(idg)
        if not r or sum(_pib_ident(p)==_pib_ident(x) for x in html_rows)!=1:
            pad.pop(idg,None)
            continue
        if old and (_pib_ident(old)!=_pib_ident(p) or old.get("ruj")!=_pib_ref_kunci(r)
                    or any(abs(old[k]-p[k])>.005 for k in PIB_AMBANG)):
            pad.pop(idg,None)
        if idg not in js:
            continue
        j = _pib_json_calon(p,js[idg],bila)
        if not j:
            pad.pop(idg,None)
            continue
        if _masa(p.get("masa")) != _masa(j["masa"]):
            continue
        if abs(p["paras"]-j["paras"]) > .005:
            pad.pop(idg,None)
            continue
        pad[idg] = {k:p.get(k) for k in ("id","nama","daerah","normal","waspada","amaran","bahaya","graf_id")} | {
            "disahkan":_iso(bila),"ruj":_pib_ref_kunci(r), "masa_sah":j["masa"], "paras_sah":j["paras"],
            "nama_json":" ".join(js[idg]["nama"].casefold().split())}
        disahkan += 1
    # HTML records may announce an ID change; retire the former graph ID
    # rather than silently adding it on the next outage.
    pad = {idg:p for idg,p in pad.items() if not any(_pib_ident(p)==_pib_ident(h) and
            h.get("graf_id") and h["graf_id"]!=idg for h in html_rows)}
    # Drop ambiguous cached identities, including duplicate physical IDs.
    pad = {idg:p for idg,p in pad.items() if sum(_pib_ident(p)==_pib_ident(x) for x in pad.values())==1}
    tambahan = []
    for idg,p in pad.items():
        if idg not in js or idg in graf or any(_pib_ident(p)==_pib_ident(h) for h in html_rows):
            continue
        c = _pib_json_calon(p,js[idg],bila)
        if c:
            tambahan.append(c)
    return tambahan, pad, disahkan


def baca_pib_sumber(lama, stesen, bila, jps_ok):
    """Tiada pengumpul berasingan. JSON hanya semasa kegagalan menyeluruh
    JPS Selangor, bootstrap/semakan semula terbatas sekali sejam, atau jika
    HTML gagal. Jika semua liputan telah disahkan, JSON diutamakan sehingga
    semakan/jurang/percanggahan memerlukan HTML. Satu permintaan/endpoint
    maksimum satu kitaran; sumber/ambang dan penapisan sedia ada kekal."""
    try:
        cache, metadata = _pib_padanan_lama(lama,stesen,bila)
    except Exception as e:
        log(f"PIB cache tidak sah ({type(e).__name__}); cuba HTML")
        cache,metadata = {},{}
    metadata = metadata if isinstance(metadata,dict) else {}
    semak = _masa(metadata.get("masa_semakan"))
    segar = _pib_segar(semak,bila,PIB_SEMAK_MINIT/60)
    cubaan_lalu = _masa(metadata.get("masa_cubaan"))
    baru_cuba = _pib_segar(cubaan_lalu,bila,PIB_SEMAK_MINIT/60)
    js, html_rows, cubaan_json, liputan_lengkap = {}, [], False, False

    def baca_json():
        nonlocal cubaan_json,liputan_lengkap
        cubaan_json = True
        try:
            raw = baca_pib_json()
            indeks = _pib_indeks_json(raw,bila)
            liputan_lengkap = _pib_json_lengkap(raw,indeks)
            return indeks
        except Exception as e:
            log(f"PIB JSON: tidak dapat dibaca ({type(e).__name__})")
            return {}

    if not jps_ok and cache and metadata.get("lengkap") is True and segar:
        js = baca_json()
        try:
            calon, _, _ = _pib_pilih_json([],js,cache,stesen,bila)
        except Exception as e:
            log(f"PIB JSON: padanan gagal ({type(e).__name__}); cuba HTML")
            calon=[]
        if liputan_lengkap and len(calon)==len(cache) and len(js)==len(cache):
            return calon, {"masa_semakan":metadata["masa_semakan"],"masa_cubaan":_iso(bila),"lengkap":True,"stesen":list(cache.values())}, {
                "laluan":"json","calon_json":len(calon),"padanan_disahkan":len(cache)}

    try:
        html_rows = baca_pib_sungai()
    except Exception as e:
        log(f"Sumber JPS Malaysia HTML: tidak dapat dibaca ({type(e).__name__})")

    # Healthy primary: HTML only. During outage, bootstrap if official graph IDs exist,
    # refresh hourly, and attempt JSON fallback if HTML fails with verified cache.
    perlu = (not jps_ok and ((not html_rows and bool(cache)) or
             (any(p.get("graf_id") for p in html_rows) and not segar and not baru_cuba)))
    if perlu and not cubaan_json:
        js = baca_json()
    tambah, pad, disahkan = [], cache, 0
    if js or html_rows:
        try:
            tambah, pad, disahkan = _pib_pilih_json(html_rows,js,cache,stesen,bila)
        except Exception as e:
            log(f"PIB JSON: padanan gagal ({type(e).__name__}); kekalkan HTML")
            tambah,pad,disahkan = [],{},0
    # Never extend validation age on a JSON-only read or failed bootstrap.
    if html_rows and js:
        semak = bila
    lengkap = bool(liputan_lengkap and html_rows and js and disahkan==len(html_rows)==len(js))
    if not html_rows:
        lengkap = metadata.get("lengkap") is True and bool(pad)
    m = {"masa_semakan":_iso(semak),"masa_cubaan":_iso(bila if cubaan_json else cubaan_lalu),
         "lengkap":lengkap,"stesen":list(pad.values())}
    return html_rows+tambah,m,{"laluan":"html+json" if html_rows and tambah else "html" if html_rows else "json" if tambah else "tiada",
                              "calon_json":len(tambah),"padanan_disahkan":len(pad)}


def gabung_sumber(data, lama, bila):
    """Penilaian sumber (permintaan Cloud 26 Dis 2026: "kau nilai sendiri data dari jps mana yang paling konsisten
    dan paparkan data yang paling rajin"). JPS Selangor dan portal banjir JPS Malaysia membawa telemetri stesen yang
    sama; bezanya hanya kelewatan setiap portal. Setiap kemas kini membaca kedua-duanya, dan bagi setiap stesen
    bacaan yang paling baharu dipaparkan (sama masa: JPS Selangor). Paras waspada, amaran dan bahaya sentiasa dari
    JPS Selangor. Sumber dan masa bacaan sebenar setiap stesen dikekalkan. Calon bacaan:
      1. bacaan JPS Selangor kemas kini ini;
      2. bacaan terakhir (kemas kini sebelumnya) dalam ISI_MINIT minit, bagi daerah atau stesen yang tiada bacaan kini;
      3. bacaan JPS Malaysia yang dipadankan (ID stesen dahulu, kemudian nama). Stesen yang JPS Selangor tunjuk luar
         talian hanya diisi jika bacaan JPS Malaysia dalam SEGAR_LUAR_JAM jam dan bukan stesen (F2).
    Bacaan lebih baharu yang berbeza lebih BEZA_SUMBER_M m daripada bacaan sumber lain dalam BEZA_SUMBER_JAM jam
    dianggap padanan salah dan ditolak."""
    gagal = {d.strip().lower() for d in data.get("sungai_gagal_daerah") or [] if d}
    jps_ok = bool(data["sungai"])
    stesen = []                          # [asas stesen, dalam_talian, bacaan JPS kini atau None, dibaca kini]
    ada = set()
    for x in data["sungai"]:
        stesen.append([x, x.get("aras") is not None, x if x.get("paras") is not None and x.get("aras") is not None else None, True])
        ada.add(_kunci(x))
    for r in rujukan_jps(lama):
        d = (r.get("daerah") or "").strip().lower()
        if (not jps_ok or d in gagal) and _kunci(r) not in ada:
            stesen.append([_ruj(r), bool(r.get("dalam_talian")), None, False])
            ada.add(_kunci(r))
    if not stesen:
        raise RuntimeError("tiada rujukan stesen JPS Selangor")
    lama_ikut = {}
    if isinstance(lama, dict):
        for x in lama.get("sungai") or []:
            m = _masa(x.get("masa"))
            if x.get("paras") is not None and x.get("aras") is not None and m and bila - m <= dt.timedelta(minutes=ISI_MINIT):
                lama_ikut[_kunci(x)] = x
    try:
        pib, data["pib_padanan_json"], data["pib_laluan"] = baca_pib_sumber(lama, stesen, bila, jps_ok)
        log(f"PIB laluan: {data['pib_laluan']}")
    except Exception as e:
        pib = []
        log(f"Sumber JPS Malaysia: tidak dapat dibaca dalam kemas kini ini ({type(e).__name__}: {e})")
    pad = padan_pib([{"id": p["id"], "nama": p["nama"], "daerah": p["daerah"]} for p in pib],
                    [{"id": r.get("id"), "nama": r.get("nama_asal") or r.get("nama"), "daerah": r.get("daerah")}
                     for r, _, _, _ in stesen]) if pib else {}
    kira = {"jps": 0, "pib": 0, "lama": 0}
    banding = {"jps_baharu": 0, "pib_baharu": 0, "sama": 0, "ditolak": 0}
    umur = {"jps": [], "pib": []}
    out = []
    for j, (r, hidup, kini, dibaca) in enumerate(stesen):
        calon = []
        if kini:
            calon.append((_masa(kini["masa"]), 2, dict(kini, sumber="jps")))
        elif not dibaca and _kunci(r) in lama_ikut:
            x = lama_ikut[_kunci(r)]
            calon.append((_masa(x["masa"]), 1, dict(x, sumber=x.get("sumber") or "jps")))
        p = pib[pad[j]] if j in pad else None
        mp = _masa(p["masa"]) if p else None
        if p and mp:
            umur["pib"].append((bila - mp).total_seconds() / 60)
            luar_ok = (not adalah_f2(r.get("nama_asal") or r.get("nama"))
                       and bila - mp <= dt.timedelta(hours=SEGAR_LUAR_JAM))
            f2_sandaran = (not dibaca and not jps_ok and not hidup
                            and pib_f2_sandaran_sah(p, r, pib, stesen, bila, mp))
            if hidup or luar_ok or f2_sandaran:
                st = {"waterLevel": p["paras"], "wlth_alert": r.get("waspada"), "wlth_warning": r.get("amaran"),
                      "wlth_danger": r.get("bahaya")}
                calon.append((mp, 0, dict(r, paras=p["paras"], aras=kelas(st), masa=p["masa"], sumber="pib")))
        if kini and _masa(kini["masa"]):
            umur["jps"].append((bila - _masa(kini["masa"])).total_seconds() / 60)
        calon = [c for c in calon if c[0]]
        if len(calon) == 2:
            (m1, _, a1), (m2, _, a2) = calon
            if abs((m1 - m2).total_seconds()) <= BEZA_SUMBER_JAM * 3600 and abs(a1["paras"] - a2["paras"]) > BEZA_SUMBER_M:
                # padanan atau bacaan meragukan: kekalkan bacaan JPS Selangor
                calon = [c for c in calon if c[1] > 0]
                banding["ditolak"] += 1
            elif kini:
                banding["sama" if m1 == m2 else "jps_baharu" if m1 > m2 else "pib_baharu"] += 1
        if calon:
            c = max(calon, key=lambda c: (c[0], c[1]))
            s = c[2]
            kira[{2: "jps", 1: "lama", 0: "pib"}[c[1]]] += 1
        else:
            s = dict(r, paras=None, aras=None, masa=None, sumber=None)
        out.append(s)
    data["sungai"] = out
    data["rujukan_jps"] = [dict(_ruj(r), dalam_talian=h) for r, h, _, _ in stesen]
    data["sumber_segar"] = {"stesen_jps": kira["jps"], "stesen_jps_malaysia": kira["pib"], "stesen_bacaan_lalu": kira["lama"],
                            "umur_median_jps_minit": _median(umur["jps"]), "umur_median_jps_malaysia_minit": _median(umur["pib"]),
                            "jps_lebih_baharu": banding["jps_baharu"], "jps_malaysia_lebih_baharu": banding["pib_baharu"],
                            "sama": banding["sama"], "ditolak_beza": banding["ditolak"]}
    isi = [d for d in data.get("sungai_gagal_daerah") or []
           if any(x.get("paras") is not None and (x.get("daerah") or "").strip().lower() == d.strip().lower() for x in out)]
    if isi:
        data["sungai_diisi"] = {"daerah": isi}
    data["sungai_gagal_daerah"] = [d for d in data.get("sungai_gagal_daerah") or [] if d not in isi]
    sg = data["sumber_segar"]
    log(f"Penilaian sumber: dipapar {sg['stesen_jps']} bacaan JPS Selangor, {sg['stesen_jps_malaysia']} JPS Malaysia, "
        f"{sg['stesen_bacaan_lalu']} bacaan lalu; umur median JPS Selangor {sg['umur_median_jps_minit']} min, "
        f"JPS Malaysia {sg['umur_median_jps_malaysia_minit']} min; stesen sama: JPS Selangor lebih baharu "
        f"{sg['jps_lebih_baharu']}, JPS Malaysia lebih baharu {sg['jps_malaysia_lebih_baharu']}, sama {sg['sama']}, "
        f"ditolak {sg['ditolak_beza']}")
    if not any(x.get("paras") is not None for x in out):
        raise RuntimeError("tiada bacaan paras air dari mana-mana sumber")


def sandaran_peta(peta, lama, bila, sungai):
    """Jika lapisan peta JPS Selangor gagal dibaca, guna lapisan dari kemas kini sebelumnya: kedudukan stesen tidak
    berubah; siren hanya jika kemas kini sebelumnya dalam ISI_MINIT minit (status siren boleh berubah)."""
    if not isinstance(lama, dict):
        return
    m = _masa(lama.get("dikemas_kini"))
    baru = bool(m) and bila - m <= dt.timedelta(minutes=ISI_MINIT + 15)
    if peta["hujan"] is None and lama.get("hujan_peta"):
        peta["hujan"] = [{"nama": h.get("nama") or "", "kod": h.get("kod") or "", "idp": h.get("idp") or "",
                          "lat": h["lat"], "lon": h["lon"], "sejam": None, "hari_ini": None, "masa": None}
                         for h in lama["hujan_peta"] if h.get("lat") is not None]
        log(f"Sandaran peta: {len(peta['hujan'])} kedudukan stesen hujan dari kemas kini sebelumnya")
    if peta["siren"] is None and baru and lama.get("siren"):
        peta["siren"] = lama["siren"]
        peta["siren_lama"] = True
        log(f"Sandaran peta: {len(peta['siren'])} siren dari kemas kini sebelumnya")
    if not peta["koordinat"]:
        ikut = {_kunci(x): (x["lat"], x["lon"]) for x in lama.get("sungai") or [] if x.get("lat") is not None}
        n = 0
        for x in sungai:
            if x.get("lat") is None and _kunci(x) in ikut:
                x["lat"], x["lon"] = ikut[_kunci(x)]
                n += 1
        log(f"Sandaran peta: {n} kedudukan stesen paras air dari kemas kini sebelumnya")


def buang_mustahil(data):
    """Bacaan paras air yang mustahil dibuang walaupun dari sumber rasmi (permintaan Cloud 24 Dis 2026);
    stesen itu dipaparkan luar talian."""
    data["dibuang"] = []
    for x in data.get("sungai") or []:
        if x.get("paras") is not None and not paras_munasabah(x["paras"], x.get("normal")):
            data["dibuang"].append(f"{x.get('nama')} ({x.get('daerah')}): {x['paras']:.2f} m")
            x.update(paras=None, aras=None)
    if data["dibuang"]:
        log("Bacaan mustahil dibuang: " + "; ".join(data["dibuang"]))


# --- semakan nilai (permintaan Cloud 26 Dis 2026: "kau selaku ketua jabatan di Jabatan Pengairan dan Saliran Malaysia,
# kau semak balik value yang tidak sepatutnya ada dalam laman web kita"). Ditetapkan Claude sebagai pengarah JPS:
#  1. Bacaan paras air lebih lama daripada BACAAN_LAMA_JAM jam bukan keadaan semasa: tiada status, stesen luar talian.
#  2. Paras rasmi 0 atau kurang bukan paras sebenar; paras amaran yang tidak lebih rendah daripada paras bahaya
#     (atau waspada yang tidak lebih rendah daripada amaran) diabaikan; paras normal yang melebihi paras waspada
#     diabaikan. Jika paras normal lebih 10 m di bawah paras waspada, datum paras rasmi tidak sepadan dan stesen
#     tidak dinilai.
#  3. Bacaan lebih 5 m melepasi paras bahaya, atau lebih 6 m di bawah paras normal, ialah padanan stesen atau
#     datum yang salah (banjir terbesar Selangor tidak melepasi paras bahaya sebanyak itu), dan dibuang.
#  4. Stesen yang JPS letakkan pada kedudukan stesen lain yang nombor namanya berbeza (cth Batu 9 pada kedudukan
#     Batu 20) dipindah ke kedudukan sensor kembarnya.
DATUM_BEZA_M = 10
LEBIH_BAHAYA_M = 5
BAWAH_NORMAL_M = 6


def semak_nilai(data):
    bila = _masa(data.get("dikemas_kini"))
    sg = data.get("sungai") or []
    lama = ambang = 0
    for x in sg:
        if x.get("paras") is not None and bila and _masa(x.get("masa")) and \
                bila - _masa(x["masa"]) > dt.timedelta(hours=BACAAN_LAMA_JAM):
            x.update(paras=None, aras=None)
            lama += 1
        asal = tuple(x.get(k) for k in ("normal", "waspada", "amaran", "bahaya"))
        for k in ("waspada", "amaran", "bahaya"):
            if x.get(k) is not None and x[k] <= 0:
                x[k] = None
        if x.get("amaran") is not None and x.get("bahaya") is not None and x["amaran"] >= x["bahaya"]:
            x["amaran"] = None
        atas = x.get("amaran") if x.get("amaran") is not None else x.get("bahaya")
        if x.get("waspada") is not None and atas is not None and x["waspada"] >= atas:
            x["waspada"] = None
        had = [x[k] for k in ("waspada", "amaran", "bahaya") if x.get(k) is not None]
        if x.get("normal") is not None and had and x["normal"] >= had[0]:
            x["normal"] = None
        if x.get("normal") is not None and had and had[0] - x["normal"] > DATUM_BEZA_M:
            x.update(waspada=None, amaran=None, bahaya=None)
            had = []
        if asal != tuple(x.get(k) for k in ("normal", "waspada", "amaran", "bahaya")):
            ambang += 1
            if x.get("paras") is not None:
                st = {"waterLevel": x["paras"], "wlth_alert": x.get("waspada"), "wlth_warning": x.get("amaran"),
                      "wlth_danger": x.get("bahaya")}
                x["aras"] = kelas(st) if had else None
                if not had:
                    x["paras"] = None
        p = x.get("paras")
        if p is not None and ((x.get("bahaya") is not None and p > x["bahaya"] + LEBIH_BAHAYA_M) or
                              (x.get("normal") is not None and x["normal"] >= 2 and p < x["normal"] - BAWAH_NORMAL_M)):
            data.setdefault("dibuang", []).append(f"{x.get('nama')} ({x.get('daerah')}): {p:.2f} m")
            x.update(paras=None, aras=None)
    pindah = 0
    for g in kumpulan_kembar(sg):
        for i in g:
            a = sg[i]
            if a.get("lat") is None:
                continue
            tindih = [b for b in sg if b is not a and b.get("lat") is not None and _jarak_km(a, b) <= 0.03
                      and _nombor_bercanggah(_tok_lok(a), _tok_lok(b))]
            kembar = [sg[j] for j in g if j != i and sg[j].get("lat") is not None and _jarak_km(a, sg[j]) > 0.3]
            if tindih and kembar:
                a["lat"], a["lon"] = kembar[0]["lat"], kembar[0]["lon"]
                pindah += 1
    data["semakan_nilai"] = {"bacaan_lama": lama, "ambang_dibetulkan": ambang, "kedudukan_dipindah": pindah}
    log(f"Semakan nilai: {lama} bacaan lebih {BACAAN_LAMA_JAM} jam diketepikan, paras rasmi {ambang} stesen "
        f"dibetulkan, {pindah} kedudukan stesen dipindah")


# --- bacaan beku (permintaan Cloud 25 Dis 2026, "Ya, buang"): bacaan yang tidak berubah langsung selama BEKU_JAM
# jam (contoh sensor Jambatan Sempadan Sabak Bernam kekal 2.80 m sejak 18 Dis) dipaparkan luar talian. Stesen itu
# kembali sendiri sebaik bacaannya berubah. Rekod disimpan dalam data.json ("beku"); banjir.py (repo autosiar)
# guna rekod yang sama sebagai titik mula dan memaklumkan Cloud secara peribadi.
# Tempoh ditetapkan Claude atas permintaan Cloud (25 Dis 2026, "Jadi kau kena decide"): stesen dalam 20 km dari
# pantai (dipengaruhi pasang surut, satu kitaran ~12 j 25 min) 12 jam; stesen pedalaman 24 jam, atau 6 jam jika hujan
# >= 30 mm turun dalam 10 km sepanjang tempoh bacaannya tidak berubah.
BEKU_JAM = 24
BEKU_JAM_PANTAI = 12
BEKU_JAM_HUJAN = 6
BEKU_HUJAN_MM = 30
BEKU_PANTAI_KM = 20
BEKU_HUJAN_KM = 10
# garis pantai Selangor (anggaran), utara ke selatan
PANTAI = [(3.84, 100.84), (3.75, 100.92), (3.67, 100.96), (3.58, 101.02), (3.50, 101.08), (3.43, 101.15),
          (3.34, 101.24), (3.27, 101.28), (3.21, 101.30), (3.13, 101.32), (3.05, 101.35), (3.00, 101.38),
          (2.93, 101.31), (2.85, 101.36), (2.75, 101.43), (2.66, 101.56), (2.60, 101.69), (2.60, 101.75)]


def _jarak_pantai(x):
    if x.get("lat") is None or x.get("lon") is None:
        return None
    best = None
    for (y1, x1), (y2, x2) in zip(PANTAI, PANTAI[1:]):
        for i in range(21):
            f = i / 20
            d = _jarak_km(x, {"lat": y1 + (y2 - y1) * f, "lon": x1 + (x2 - x1) * f})
            best = d if best is None or d < best else best
    return best


def _hujan_dekat(x, hujan):
    if x.get("lat") is None or x.get("lon") is None:
        return 0.0
    v = [float(h["hari_ini"]) for h in hujan if h.get("hari_ini") is not None and h.get("lat") is not None
         and h.get("lon") is not None and _jarak_km(x, h) <= BEKU_HUJAN_KM]
    return max(v, default=0.0)


def _jam_beku(x, r):
    d = _jarak_pantai(x)
    if d is not None and d <= BEKU_PANTAI_KM:
        return BEKU_JAM_PANTAI
    hj = r.get("hj") or {}
    if sum(float(v) for v in hj.values()) - float(r.get("h0") or 0) >= BEKU_HUJAN_MM:
        return BEKU_JAM_HUJAN
    return BEKU_JAM


def tanda_beku(data, lama):
    kini = dt.datetime.fromisoformat(data["dikemas_kini"])
    lama = lama if isinstance(lama, dict) else {}
    rek = {k: v for k, v in (lama.get("beku") or {}).items() if isinstance(v, dict)}
    sej = lama.get("sejarah") or {}
    hidup = [x for x in data.get("sungai") or [] if x.get("paras") is not None]
    hujan = data.get("hujan_peta") or []
    beku = []
    for x in hidup:
        k, p = _kunci(x), round(x["paras"], 2)
        r = rek.get(k)
        if r and r.get("p") is not None and abs(float(r["p"]) - p) < 0.005:
            sejak = r.get("sejak")
        elif r:
            sejak = x.get("masa") or data["dikemas_kini"]
        else:
            # stesen baharu dalam rekod: mula dari sejarah 24 jam jika bacaannya sama sepanjang tempoh itu
            sejak = x.get("masa") or data["dikemas_kini"]
            for m, v in reversed(sej.get(k) or []):
                if abs(float(v) - p) >= 0.005:
                    break
                sejak = m
        try:
            t = dt.datetime.fromisoformat(sejak)
        except (TypeError, ValueError):
            t, sejak = kini, data["dikemas_kini"]
        # hujan berhampiran sepanjang tempoh bacaan tidak berubah: maksimum "hari ini" bagi setiap tarikh, tolak
        # hujan yang sudah turun sebelum tempoh itu bermula
        hari, mm = kini.date().isoformat(), _hujan_dekat(x, hujan)
        if r and r.get("p") is not None and abs(float(r["p"]) - p) < 0.005 and isinstance(r.get("hj"), dict):
            hj, h0 = dict(r["hj"]), r.get("h0") or 0
        else:
            hj, h0 = {}, (mm if t.date() == kini.date() else 0)
        hj[hari] = max(float(hj.get(hari) or 0), mm)
        rek[k] = {"p": p, "sejak": sejak, "id": x.get("id") or "", "l": data["dikemas_kini"], "hj": hj, "h0": h0}
        jam = _jam_beku(x, rek[k])
        rek[k]["jam"] = jam
        if kini - t >= dt.timedelta(hours=jam):
            beku.append(x)
    for k in list(rek):
        try:
            if kini - dt.datetime.fromisoformat(rek[k].get("l") or "") > dt.timedelta(days=7):
                del rek[k]
        except (TypeError, ValueError):
            del rek[k]
    data["beku"] = rek
    if len(beku) > 0.4 * max(len(hidup), 1):
        log(f"Bacaan beku: {len(beku)} daripada {len(hidup)} tidak berubah; terlalu banyak, tidak ditapis")
        return
    for x in beku:
        rek[_kunci(x)]["t"] = True
        x.update(paras=None, aras=None)
    if beku:
        log("Bacaan beku dipaparkan luar talian: " + "; ".join(f"{x.get('nama')} ({x.get('daerah')}) {rek[_kunci(x)]['p']:.2f} m" for x in beku))


# --- tahan lonjakan tanpa sokongan (permintaan Cloud 25 Dis 2026, "Buat 1 dan 2"). Contoh: Batu Tiga BPTL0012L
# naik dari 4.19 ke 7.28 m dalam sejam tanpa hujan di hulu dan stesen jiran tidak berubah, iaitu ralat sensor.
# Bacaan yang naik TAHAN_M m (stesen dalam 20 km dari pantai TAHAN_M_PANTAI m, kerana pasang surut boleh naik hingga
# ~1 m sejam) dalam TAHAN_JAM jam hingga ke paras waspada atau lebih, tanpa hujan (>= 10 mm sejam, >= 30 mm hari ini,
# atau >= 10 mm baharu sejak kemas kini lalu) dalam TAHAN_KM km dan tanpa stesen lain dalam TAHAN_KM km yang naik
# >= TAHAN_JIRAN_M m, dipaparkan luar talian dan direkod dalam data.json ("tahan"). Bacaan berikutnya yang masih tinggi
# (tidak turun lebih TAHAN_SAH_M m) mengesahkannya. Jika data hujan tidak dapat dibaca, bacaan tidak ditahan.
# banjir.py (repo autosiar) guna rekod ini dan peraturan yang sama untuk amaran, kad dan kapsyen.
TAHAN_M = 1.0
TAHAN_M_PANTAI = 2.0
TAHAN_JAM = 1.5
TAHAN_KM = 15
TAHAN_JIRAN_M = 0.3
TAHAN_SAH_M = 0.5


def _titik_hujan(h):
    return (round(float(h["lat"]), 4), round(float(h["lon"]), 4), h.get("kod") or "")


def tanda_lonjak(data, lama):
    lama = lama if isinstance(lama, dict) else {}
    sej = lama.get("sejarah") or {}
    rek = {k: v for k, v in (lama.get("tahan") or {}).items() if isinstance(v, dict)}
    hujan = [h for h in data.get("hujan_peta") or [] if h.get("lat") is not None and h.get("lon") is not None]
    ada_hujan = any(h.get("sejam") is not None or h.get("hari_ini") is not None for h in hujan)
    hujan_lama = {_titik_hujan(h): h.get("hari_ini") for h in lama.get("hujan_peta") or []
                  if h.get("lat") is not None and h.get("lon") is not None}
    hidup = [x for x in data.get("sungai") or [] if x.get("paras") is not None and x.get("masa")]
    naik = {}
    for x in hidup:
        v = sej.get(_kunci(x)) or []
        try:
            t, (m0, p0) = dt.datetime.fromisoformat(x["masa"]), v[-1]
            t0 = dt.datetime.fromisoformat(m0)
        except (IndexError, TypeError, ValueError):
            continue
        if t > t0:
            naik[_kunci(x)] = (x["paras"] - float(p0), (t - t0).total_seconds() / 3600, float(p0), m0)

    def sokong_hujan(x):
        for h in hujan:
            if _jarak_km(x, h) > TAHAN_KM:
                continue
            hi, hl = h.get("hari_ini"), hujan_lama.get(_titik_hujan(h))
            if (h.get("sejam") or 0) >= 10 or (hi or 0) >= 30 or (hi is not None and hl is not None and hi - hl >= 10):
                return True
        return False

    def sokong_jiran(x):
        for y in hidup:
            n = naik.get(_kunci(y))
            if y is x or not n or n[1] > 3 or n[0] < TAHAN_JIRAN_M or y.get("lat") is None:
                continue
            if _jarak_km(x, y) <= TAHAN_KM:
                return True
        return False

    baru, ditahan = {}, []
    for x in hidup:
        k = _kunci(x)
        r = rek.get(k)
        if r and r.get("m") == x["masa"]:
            baru[k] = r
            ditahan.append(x)
            continue
        if r and x["paras"] >= float(r["p"]) - TAHAN_SAH_M:
            log(f"Lonjakan {x.get('nama')} ({x.get('daerah')}) disahkan oleh bacaan berikutnya ({x['paras']:.2f} m)")
            continue
        n = naik.get(k)
        if r or not n or n[1] > TAHAN_JAM or x.get("aras") not in ("waspada", "amaran", "bahaya") or x.get("lat") is None:
            continue
        d = _jarak_pantai(x)
        if n[0] < (TAHAN_M_PANTAI if d is not None and d <= BEKU_PANTAI_KM else TAHAN_M):
            continue
        if not ada_hujan or sokong_jiran(x) or sokong_hujan(x):
            continue
        baru[k] = {"p": round(x["paras"], 2), "m": x["masa"], "asas": round(n[2], 2), "asas_m": n[3],
                   "id": x.get("id") or "", "nama": x.get("nama"), "daerah": x.get("daerah")}
        ditahan.append(x)
    if len(ditahan) > max(3, 0.2 * max(len(hidup), 1)):
        log(f"Lonjakan: {len(ditahan)} serentak; terlalu banyak untuk ralat sensor, tidak ditahan")
        data["tahan"] = {}
        return
    data["tahan"] = baru
    for x in ditahan:
        x.update(paras=None, aras=None)
    if ditahan:
        log("Lonjakan tanpa sokongan dipaparkan luar talian: " + "; ".join(
            f"{v['nama']} ({v['daerah']}) {v['asas']:.2f} ke {v['p']:.2f} m" for v in baru.values()))


# Jangkaan biasa (25 Dis 2026): 197 stesen paras air, ~245 baris hujan, 320 stesen hujan dan ~169 siren pada peta.
JANGKA = {"sungai": 170, "hujan": 200, "hujan_peta": 280, "siren": 120}
UMUR_BACAAN_MINIT = 90
LONJAK_M = 3.0


def semak_data(data, lama):
    """Semakan kewarasan setiap kemas kini. Pulangkan senarai {k: kunci, t: teks}; banjir.py (repo autosiar) membaca
    senarai ini dari data.json dan menghantarnya ke chat Telegram peribadi Cloud sahaja."""
    out = []
    tambah = lambda k, t: out.append({"k": k, "t": t})
    kini = dt.datetime.fromisoformat(data["dikemas_kini"])
    sungai = data.get("sungai") or []
    hidup = [x for x in sungai if x.get("paras") is not None]
    if data.get("sumber_sungai") == "ganti":
        tambah("sungai:ganti", f"JPS Selangor tidak dapat dibaca; paras air diambil dari JPS Malaysia ({len(hidup)} stesen).")
    isi = data.get("sungai_diisi") or {}
    if isi.get("daerah"):
        tambah("sungai:diisi", f"Daerah {', '.join(isi['daerah'])} gagal dibaca dari JPS Selangor; diisi dengan "
               "bacaan terakhir atau bacaan JPS Malaysia.")
    if data.get("sungai_gagal_daerah"):
        tambah("sungai:tiada", f"Tiada data paras air bagi daerah {', '.join(data['sungai_gagal_daerah'])}.")
    if len(sungai) < JANGKA["sungai"]:
        tambah("sungai:kurang", f"Hanya {len(sungai)} stesen paras air dibaca (biasanya kira-kira 197).")
    umur = sorted((kini - dt.datetime.fromisoformat(x["masa"])).total_seconds() / 60 for x in hidup if x.get("masa"))
    if umur and umur[len(umur) // 2] > UMUR_BACAAN_MINIT:
        tambah("sungai:lama", f"Kebanyakan bacaan paras air sudah lama (separuh lebih daripada {int(umur[len(umur) // 2])} minit).")
    elif (data.get("semakan_nilai") or {}).get("bacaan_lama", 0) >= 20:
        tambah("sungai:lama", f"{data['semakan_nilai']['bacaan_lama']} bacaan paras air lebih {BACAAN_LAMA_JAM} jam "
               "diketepikan dari laman (tiada bacaan terkini).")
    if data.get("dibuang"):
        tambah("sungai:mustahil", "Bacaan mustahil dibuang dari laman: " + "; ".join(data["dibuang"][:4]) + ".")
    salah = []
    for x in hidup:
        w, m, b = x.get("waspada"), x.get("amaran"), x.get("bahaya")
        if all(v is not None and v > 0 for v in (w, m, b)) and not (w <= m <= b):
            salah.append(f"{x['nama']} ({w:.2f}/{m:.2f}/{b:.2f} m)")
    if salah:
        tambah("sungai:ambang", "Paras waspada/amaran/bahaya JPS tidak tersusun: " + "; ".join(salah[:4]) + ".")
    sej = data.get("sejarah") or {}
    lonjak = []
    for x in hidup:
        v = sej.get(_kunci(x)) or []
        if len(v) >= 2:
            (m1, p1), (m2, p2) = v[-2], v[-1]
            try:
                jam = (dt.datetime.fromisoformat(m2) - dt.datetime.fromisoformat(m1)).total_seconds() / 3600
            except ValueError:
                continue
            if 0 < jam <= 1.5 and abs(p2 - p1) >= LONJAK_M:
                lonjak.append(f"{x['nama']} {p1:.2f} ke {p2:.2f} m")
    if data.get("tahan"):
        tambah("sungai:tahan", "Lonjakan tanpa hujan atau stesen jiran yang menyokong, ditahan sehingga bacaan berikutnya: " +
               "; ".join(f"{v.get('nama')} ({v.get('daerah')}) {v.get('asas', 0):.2f} ke {v.get('p', 0):.2f} m"
                         for v in list(data["tahan"].values())[:4]) + ".")
    if lonjak:
        tambah("sungai:lonjak", "Perubahan paras yang luar biasa (3 m atau lebih dalam sejam), sila semak: " + "; ".join(lonjak[:4]) + ".")
    hujan = data.get("hujan")
    if not hujan:
        tambah("hujan:tiada", "Jadual hujan JPS tidak dapat dibaca.")
    elif len(hujan) < JANGKA["hujan"] * 0.6:
        tambah("hujan:kurang", f"Hanya {len(hujan)} stesen hujan dibaca.")
    else:
        besar = [f"{h['nama']} {h['sejam']:.1f} mm" for h in hujan if (h.get("sejam") or 0) > 120]
        if besar:
            tambah("hujan:besar", "Bacaan hujan sejam yang luar biasa tinggi, sila semak: " + "; ".join(besar[:4]) + ".")
    if not data.get("hujan_peta"):
        tambah("peta:hujan", "Kedudukan stesen hujan pada peta tidak dapat dibaca.")
    if data.get("siren") is None:
        tambah("peta:siren", "Lapisan siren JPS Selangor tidak dapat dibaca; siren tidak dipaparkan pada peta.")
    elif data.get("siren_lama"):
        tambah("peta:siren_lama", "Lapisan siren JPS Selangor gagal dibaca; peta guna status siren kemas kini sebelumnya.")
    met = data.get("met") or {}
    if not met.get("amaran_ok"):
        tambah("met:amaran", "Amaran cuaca MetMalaysia tidak dapat dibaca.")
    return out


def baca_hujan(bila):
    url = PIB + "/wp-content/themes/shapely/agency/searchresultrainfall.php?state=SEL&district=ALL&station=ALL&lang=en"
    rows = _jadual(_ambil(url, PIB_HOST, 40, PIB + "/hujan/data-hujan/?state=SEL&lang=en", jenis="html"))
    out = []
    for r in rows:
        if len(r) < 13:
            continue
        m, mm, hari = _masa(r[4]), _nombor(r[12]), _nombor(r[11])
        if m is None or mm is None or mm < 0:
            continue
        # jumlah "hari ini" pada bacaan dari hari sebelumnya, atau tepat 12 tengah malam, ialah jumlah semalam
        ml = m.astimezone(bila.tzinfo) if bila.tzinfo else m
        if ml.date() != bila.date() or (ml.hour == 0 and ml.minute == 0):
            hari = None
        lama = bila - m > dt.timedelta(hours=2)
        out.append({"nama": nama_stesen(r[2]), "kod": str(r[1]).strip(), "daerah": r[3].strip().title(), "masa": _iso(m),
                    "sejam": None if lama else mm, "hari_ini": hari, "lama": lama})
    if not out:
        raise RuntimeError("tiada bacaan hujan")
    log(f"Hujan: {len(out)} stesen")
    return out


def _senarai(d):
    if isinstance(d, dict):
        d = next((v for v in d.values() if isinstance(v, list)), [])
    return [r for r in (d or []) if isinstance(r, dict)]


def _nama_peta(r):
    for k in ("stationName", "name", "station_name", "sirenName", "locationName", "location"):
        v = r.get(k)
        if isinstance(v, str) and v.strip():
            return nama_stesen(v)
    return ""


def _id_peta(r):
    v = r.get("stationId") or r.get("id") or r.get("sirenId")
    return str(v).strip() if v not in (None, "") else ""


def _masa_peta(r):
    for k in ("lastUpdate", "lastUpdated", "dateTime", "datetime", "updatedAt", "lastUpdateDate"):
        if r.get(k):
            return _iso(_masa(r.get(k)))
    return None


def _kod_digit(v):
    return re.sub(r"\D", "", str(v or ""))


def _kod_penuh(v):
    return re.sub(r"[^0-9A-Z]", "", str(v or "").upper())


def _int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def baca_peta():
    """Koordinat stesen daripada lapisan peta JPS Selangor (paras air, hujan dan siren)."""
    out = {"koordinat": {}, "hujan": None, "siren": None}
    try:
        for r in _senarai(_ambil(JPS_API + "/StationRiverLevels", JPS_HOST, 150)):
            y, x = _koordinat(r)
            if y is not None:
                # station_Id pada peta ialah ID stesen yang sama dengan data paras air (cth 3214401, 0220341WL, BSBM0004)
                if _kod_penuh(r.get("station_Id")):
                    out["koordinat"]["s:" + _kod_penuh(r.get("station_Id"))] = (y, x)
                if _nama_peta(r):
                    out["koordinat"]["n:" + _nama_peta(r).lower() + "|" + str(r.get("districtName") or "").strip().lower()] = (y, x)
        log(f"Peta paras air: {len(out['koordinat'])} kunci koordinat")
    except Exception as e:
        log(f"Peta paras air gagal ({type(e).__name__})")
    try:
        h = []
        for r in _senarai(_ambil(JPS_API + "/StationRainfalls", JPS_HOST, 150)):
            y, x = _koordinat(r)
            if y is None:
                continue
            h.append({"nama": _nama_peta(r), "kod": _kod_digit(r.get("station_Id")), "idp": str(r.get("station_Id") or "").strip(),
                      "lat": y, "lon": x,
                      "sejam": None, "hari_ini": None, "masa": None})
        out["hujan"] = h
        log(f"Peta hujan: {len(h)} stesen")
    except Exception as e:
        log(f"Peta hujan gagal ({type(e).__name__})")
    try:
        sr = []
        for r in _senarai(_ambil(JPS_API + "/StationSirens", JPS_HOST, 150)):
            y, x = _koordinat(r)
            if y is None:
                continue
            if _int(r.get("stationStatus")) not in (1, 3):  # peta JPS hanya tunjuk siren dalam talian atau sedang diuji
                continue
            sr.append({"nama": _nama_peta(r), "id": _id_peta(r), "lat": y, "lon": x, "status": _int(r.get("status")),
                       "masa": _masa_peta(r)})
        out["siren"] = sr
        log(f"Peta siren: {len(sr)} siren")
    except Exception as e:
        log(f"Peta siren gagal ({type(e).__name__})")
    return out


def baca_met(bila):
    out = {"amaran_ok": False, "amaran": [], "ramalan": []}
    try:
        r = _ambil(MET_API + "/warning?limit=50", MET_HOST, 25)
        rows = r if isinstance(r, list) else (r or {}).get("data") or []
        out["amaran_ok"] = True
        if peta_met:
            try:
                out["peta_amaran"] = peta_met.amaran_darat(rows, bila.astimezone(MYT).replace(tzinfo=None))
            except Exception as e:
                log(f"MET peta amaran gagal ({type(e).__name__})")
        for x in rows:
            wi = x.get("warning_issue") or {}
            tajuk = str(wi.get("title_bm") or x.get("heading_bm") or "").strip()
            tl = (tajuk + " " + str(x.get("heading_bm") or "")).lower()
            teks = str(x.get("text_bm") or "")
            if "laut" in tl or not any(j in tl for j in MET_JENIS) or "selangor" not in teks.lower():
                continue
            mula, akhir = _masa(x.get("valid_from")), _masa(x.get("valid_to"))
            if akhir and akhir < bila:
                continue
            out["amaran"].append({"tajuk": tajuk, "tahap": str(x.get("heading_bm") or "").strip(),
                                  "teks": teks.strip(), "mula": _iso(mula), "tamat": _iso(akhir),
                                  "keluar": _iso(_masa(wi.get("issued")))})
    except Exception as e:
        log(f"MET amaran gagal ({type(e).__name__})")
    hari = bila.astimezone(MYT).date().isoformat()
    for nama in DAERAH_SELANGOR:
        try:
            r = _ambil(MET_API + f"/forecast?contains={urllib.parse.quote(nama)}@location__location_name&limit=20",
                       MET_HOST, 20)
        except Exception as e:
            log(f"MET ramalan {nama} gagal ({type(e).__name__})")
            continue
        for x in (r if isinstance(r, list) else (r or {}).get("data") or []):
            lo = x.get("location") or {}
            if str(x.get("date") or "")[:10] != hari or str(lo.get("location_name") or "").lower() != nama.lower():
                continue
            out["ramalan"].append({"daerah": nama, "ringkas": str(x.get("summary_forecast") or ""),
                                   "bila": str(x.get("summary_when") or ""),
                                   "pagi": x.get("morning_forecast"), "petang": x.get("afternoon_forecast"),
                                   "malam": x.get("night_forecast"),
                                   "min": x.get("min_temp"), "maks": x.get("max_temp")})
            break
    if peta_met:
        # ramalan negeri: hari ini hingga 6 petang, selepas itu esok
        t = bila.astimezone(MYT)
        tarikh = (t + dt.timedelta(days=1)).date() if t.hour >= 18 else t.date()
        try:
            r = _ambil(MET_API + f"/forecast?contains=St@location__location_id&date_start={tarikh}@date"
                       f"&date_end={tarikh}@date&limit=50", MET_HOST, 20)
            baris = peta_met.ramalan_negeri(r if isinstance(r, list) else (r or {}).get("data") or [], tarikh)
            if baris:
                out["peta_ramalan"] = {"tarikh": tarikh.isoformat(), "baris": baris}
        except Exception as e:
            log(f"MET ramalan negeri gagal ({type(e).__name__})")
        if out.get("peta_ramalan"):
            # ramalan setiap daerah: untuk paparan zoom negeri (tekan negeri pada peta ramalan)
            try:
                r = _ambil(MET_API + f"/forecast?contains=Ds@location__location_id&date_start={tarikh}@date"
                           f"&date_end={tarikh}@date&limit=500", MET_HOST, 25)
                daerah = []
                for x in (r if isinstance(r, list) else (r or {}).get("data") or []):
                    lo = x.get("location") or {}
                    if str(x.get("date") or "")[:10] != tarikh.isoformat() or not lo.get("location_name"):
                        continue
                    daerah.append([str(lo["location_name"]), str(x.get("summary_forecast") or ""),
                                   str(x.get("summary_when") or ""), x.get("min_temp"), x.get("max_temp")])
                out["peta_ramalan"]["daerah"] = daerah
            except Exception as e:
                log(f"MET ramalan daerah gagal ({type(e).__name__})")
    log(f"MET: {len(out['amaran'])} amaran, {len(out['ramalan'])} ramalan daerah, "
        f"{len(out.get('peta_amaran') or [])} amaran darat Malaysia untuk peta")
    return out


def jana_peta_met(met, keluar):
    """Lukis peta ringkas MET ke keluar/peta-met/: satu peta bagi semua amaran darat aktif dan satu peta
    ramalan negeri. Pulangkan {"amaran": {...}, "ramalan": {...}} untuk laman (kosong jika tiada)."""
    if not peta_met or not met or not (met.get("peta_amaran") or met.get("peta_ramalan")):
        return {}
    try:
        peta = peta_met.Peta()
    except Exception as e:
        log(f"Peta MET tidak dijana ({type(e).__name__}: {str(e)[:80]})")
        return {}
    folder = os.path.join(keluar, "peta-met")
    os.makedirs(folder, exist_ok=True)
    out = {}
    rows = met.get("peta_amaran") or []
    if rows:
        try:
            img, petunjuk = peta_met.peta_ringkas_amaran(peta, rows)
            peta_met.kecil(img).save(os.path.join(folder, "amaran.png"), optimize=True)
            out["amaran"] = {"fail": "amaran.png", "lebar": img.width, "tinggi": img.height, "petunjuk": petunjuk}
        except Exception as e:
            log(f"Peta amaran gagal ({type(e).__name__}: {str(e)[:80]})")
        if out.get("amaran"):
            try:
                out["amaran"]["zoom"] = peta_met.zoom_amaran(peta, folder)
            except Exception as e:
                log(f"Zoom negeri amaran gagal ({type(e).__name__}: {str(e)[:80]})")
    r = met.get("peta_ramalan")
    if r:
        try:
            tarikh = dt.date.fromisoformat(r["tarikh"])
            img, petunjuk = peta_met.peta_ringkas_ramalan(peta, r["baris"])
            peta_met.kecil(img).save(os.path.join(folder, "ramalan.png"), optimize=True)
            out["ramalan"] = {"fail": "ramalan.png", "lebar": img.width, "tinggi": img.height, "petunjuk": petunjuk,
                              "tarikh": peta_met._tarikh(dt.datetime.combine(tarikh, dt.time(0)))}
        except Exception as e:
            log(f"Peta ramalan gagal ({type(e).__name__}: {str(e)[:80]})")
        if out.get("ramalan"):
            try:
                out["ramalan"]["zoom"] = peta_met.zoom_ramalan(peta, folder, r.get("daerah"))
            except Exception as e:
                log(f"Zoom negeri ramalan gagal ({type(e).__name__}: {str(e)[:80]})")
    log(f"Peta MET: {len(out)} peta dijana")
    return out


def baca_pps(bila):
    from jkm_pps import collect
    return collect(_ambil, dt.datetime.now(MYT), log)


def kumpul(lama=None):
    bila = dt.datetime.now(MYT)
    data = {"dikemas_kini": _iso(bila), "sungai": [], "sungai_gagal_daerah": [], "sungai_ralat": None,
            "hujan": None, "met": None, "pps": None}
    try:
        data["sungai"], data["sungai_gagal_daerah"] = baca_sungai()
    except Exception as e:
        data["sungai_ralat"] = type(e).__name__
        log(f"Sungai: JPS Selangor gagal ({type(e).__name__})")
        if isinstance(e, (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError)):
            _mati.add(JPS_HOST)
            log("JPS Selangor tidak menjawab: lapisan peta JPS Selangor dilangkau dalam larian ini, guna sandaran")
    data["sumber_sungai"] = "jps" if data["sungai"] else "ganti"
    try:
        gabung_sumber(data, lama, bila)
        if data["sumber_sungai"] == "ganti":
            data["sungai_ralat_jps"], data["sungai_ralat"] = data["sungai_ralat"], None
    except Exception as e:
        log(f"Penilaian sumber: ralat ({type(e).__name__}: {e})")
        if data["sumber_sungai"] == "ganti":
            data["sungai"], data["sumber_sungai"] = [], None
    peta = baca_peta()
    try:
        sandaran_peta(peta, lama, bila, data["sungai"])
    except Exception as e:
        log(f"Sandaran peta: ralat ({type(e).__name__}: {e})")
    for s in data["sungai"]:
        if s.get("lat") is None:
            # padan dengan ID stesen penuh dahulu; nama hanya diterima dalam daerah yang sama
            k = (peta["koordinat"].get("s:" + _kod_penuh(s.get("id")))
                 or peta["koordinat"].get("s:" + _kod_penuh(s.get("kod")))
                 or peta["koordinat"].get("n:" + nama_stesen(s.get("nama_asal") or s["nama"]).lower() + "|" + str(s.get("daerah") or "").strip().lower()))
            if k:
                s["lat"], s["lon"] = k
    tiada = [s["kod"] or s["nama"] for s in data["sungai"] if s.get("lat") is None]
    log(f"Paras air tanpa koordinat peta: {len(tiada)}" + (f" ({', '.join(tiada[:8])})" if tiada else ""))
    data["hujan_peta"], data["siren"] = peta["hujan"], peta["siren"]
    if peta.get("siren_lama"):
        data["siren_lama"] = True
    try:
        data["hujan"] = baca_hujan(bila)
    except Exception as e:
        log(f"Hujan gagal ({type(e).__name__})")
    if data["hujan"]:
        try:
            data["hujan"] = satukan_nama_hujan(data["hujan"], data.get("hujan_peta"))
        except Exception as e:
            log(f"Satukan nama hujan gagal ({type(e).__name__}: {e})")
    # nilai hujan daripada jadual hujan JPS (publicinfobanjir), dipadankan dengan kedudukan stesen pada peta
    if data["hujan_peta"] and data["hujan"]:
        ikut_kod = {}
        for h in data["hujan"]:
            for k in h.get("_kod_semua") or [h.get("kod")]:
                if _kod_digit(k):
                    ikut_kod[_kod_digit(k)] = h
        ikut_nama = {_kunci_nama_hujan(h["nama"]): h for h in data["hujan"]}
        indeks = {id(h): k for k, h in enumerate(data["hujan"])}
        padan = 0
        for t in data["hujan_peta"]:
            h = ikut_kod.get(t["kod"]) or ikut_nama.get(_kunci_nama_hujan(t["nama"]))
            if h:
                t.update(sejam=h["sejam"], hari_ini=h["hari_ini"], masa=h["masa"], _i=indeks[id(h)])
                kod_lain = {_kod_digit(k) for k in h.get("lain_kod") or []} | {
                    _kod_digit(x.get("kod")) for x in h.get("lain2") or []}
                if not h.get("kod") and t.get("idp") and not h.get("idp") and _kod_digit(t["idp"]) not in kod_lain:
                    h["idp"] = t["idp"]
                padan += 1
        log(f"Hujan dipadankan dengan peta: {padan}/{len(data['hujan_peta'])}")
        for h in data["hujan"]:
            h.pop("_kod_semua", None)
            if h.get("lain_kod"):
                h["lain_kod"] = [k for k in h["lain_kod"] if k != kod_hujan(h)]
        for t in data["hujan_peta"]:
            if t.get("_i") is not None:
                t["kodp"] = kod_hujan(data["hujan"][t["_i"]])
    try:
        gabung_hujan(data)
    except Exception as e:
        log(f"Gabung stesen hujan gagal ({type(e).__name__}: {e})")
        for t in data.get("hujan_peta") or []:
            t.pop("_i", None)
    data["met"] = baca_met(bila)
    data["pps"], data["pps_info"] = baca_pps(bila)
    from jkm_pps import collect_national
    data["pps_nasional"], data["pps_nasional_info"] = collect_national(_ambil, dt.datetime.now(MYT), log)
    return data


# ------------------------------------------------------------------ paparan
def _jam(iso):
    if not iso:
        return "-"
    d = dt.datetime.fromisoformat(iso).astimezone(MYT)
    bah = "pagi" if d.hour < 12 else "tengah hari" if d.hour < 14 else "petang" if d.hour < 19 else "malam"
    return f"{d.hour % 12 or 12}.{d.minute:02d} {bah}"


def _tarikh(iso):
    d = dt.datetime.fromisoformat(iso).astimezone(MYT)
    return f"{HARI[d.weekday()]}, {d.day} {BULAN[d.month - 1]} {d.year}"


def _masa_penuh(iso, rujukan):
    if not iso:
        return "-"
    d, r = dt.datetime.fromisoformat(iso), dt.datetime.fromisoformat(rujukan)
    return _jam(iso) if d.date() == r.date() else f"{_jam(iso)}, {d.day} {BULAN[d.month - 1][:3]}"


def _mm(v):
    return "-" if v is None else f"{v:.1f}"


def _m(v):
    return "-" if v is None else f"{v:.2f} m"


e = html.escape


def _kunci(s):
    return s.get("kod") or f"{s.get('daerah')}|{s.get('nama')}"


def gabung_sejarah(data, lama):
    """Simpan bacaan 24 jam lalu setiap stesen (dari data.json kemas kini sebelumnya) untuk trend dan graf."""
    kini = dt.datetime.fromisoformat(data["dikemas_kini"])
    sej = {}
    if isinstance(lama, dict):
        for k, v in (lama.get("sejarah") or {}).items():
            if isinstance(v, list):
                sej[k] = [x for x in v if isinstance(x, list) and len(x) == 2]
        for s in lama.get("sungai") or []:
            if s.get("masa") and s.get("paras") is not None:
                sej.setdefault(_kunci(s), []).append([s["masa"], s["paras"]])
    for s in data.get("sungai") or []:
        if s.get("masa") and s.get("paras") is not None:
            sej.setdefault(_kunci(s), []).append([s["masa"], s["paras"]])
    out = {}
    for k, v in sej.items():
        ikut = {}
        for m, p in v:
            try:
                t = dt.datetime.fromisoformat(m)
            except (TypeError, ValueError):
                continue
            if kini - t <= dt.timedelta(hours=24) and isinstance(p, (int, float)):
                ikut[t.isoformat(timespec="minutes")] = p
        if ikut:
            out[k] = sorted(ikut.items())[-100:]
    data["sejarah"] = {k: [list(x) for x in v] for k, v in out.items()}


# --- stesen berkembar (permintaan Cloud 25 Dis 2026): sesetengah lokasi ada dua sensor JPS
# (contoh Bukit Changgang BKLT0001L dan BKLT0001). Satu lokasi dikira sekali; bacaan setiap sensor kekal dipaparkan.
_UMUM_LOK = frozenset(("KAMPUNG SUNGAI PEKAN TAMAN JALAN PINTU AIR KUNCI JAMBATAN HULU ULU HILIR LANGAT KLANG "
                       "KAJANG RAWANG AMPANG SEMENYIH KUALA SELANGOR MELAYU BARU BUKIT BATU TELUK PARIT JPS KDR "
                       "SRI SERI BANDAR DS").split())
_ANGKA_LOK = {"SATU": "1", "DUA": "2", "TIGA": "3", "EMPAT": "4", "LIMA": "5", "ENAM": "6", "TUJUH": "7",
              "LAPAN": "8", "SEMBILAN": "9", "SEPULUH": "10"}
_PANGKAT = {"bahaya": 4, "amaran": 3, "waspada": 2, "normal": 1}


def _tok_lok(s):
    n = (s.get("nama_asal") or s.get("nama") or "").upper()
    n = re.sub(r"(?<![A-Z])(?:[A-Z]\.){2,}[A-Z]?(?![A-Z])", lambda m: m.group(0).replace(".", ""), n)  # S.K.C -> SKC
    return frozenset(_ANGKA_LOK.get(x, x) for x in _token_nama(n))


def _kata_lok(s):
    """Semua perkataan nama (tertib asal, singkatan dipanjangkan) dan nama sungai selepas 'SUNGAI'."""
    n = (s.get("nama_asal") or s.get("nama") or "").upper().replace(",", " ")
    n = re.sub(r"\(F2\)", " ", n)
    for c, g in _SINGKAT:
        n = re.sub(c, g, n)
    t = re.sub(r"[^A-Z0-9 ]", " ", n.replace(".", " ")).split()
    sg = frozenset(t[k + 1] for k in range(len(t) - 1) if t[k] == "SUNGAI" and t[k + 1] not in ("DI", "DAN"))
    return frozenset(t), sg


def _sungai_lain(a, b):
    """Benar jika satu nama menyebut sungai (Sungai X) yang tiada langsung dalam nama satu lagi,
    contoh 'Sungai Kajang, Tg. Karang' berbanding 'P/A Pekan Tg. Karang' (dua tempat berasingan)."""
    (ta, sa), (tb, sb) = a, b
    return bool((sa - tb) or (sb - ta))


def _jarak_km(a, b):
    import math
    p1, p2 = math.radians(a["lat"]), math.radians(b["lat"])
    dp, dl = p2 - p1, math.radians(b["lon"] - a["lon"])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


# Daftar pengecualian yang telah disahkan; diterbitkan dalam data.json sedia ada
# supaya pengguna hiliran (autosiar) menggunakan rujukan yang sama.
LOKASI_BERASINGAN = [
    {"stesen": [
        {"kod": "BSPG0003L", "nama": "JENDERAM HILIR", "daerah": "Sepang"},
        {"kod": "BSPG0027L", "nama": "JENDERAM HULU", "daerah": "Sepang"},
     ], "sumber": "https://publicinfobanjir.water.gov.my/aras-air/data-paras-air/?state=SEL"},
    {"stesen": [
        {"kod": "BHLT0014", "nama": "EMPANGAN SEMENYIH D/S (F2)", "daerah": "Hulu Langat"},
        {"kod": "BHLT0061", "nama": "EMPANGAN LANGAT D/S (F2)", "daerah": "Hulu Langat"},
     ], "sumber": "https://www.luas.gov.my/ms/maklumat-sumber-air/profil-empangan"},
]


def _lokasi_dilarang(sungai):
    """Pasangan indeks yang tidak boleh mempunyai wakil lokasi sama, termasuk melalui perantara."""
    def padan(x, r):
        return (x.get("daerah") or "").casefold() == r["daerah"].casefold() and (
            (x.get("kod") or "").upper() == r["kod"] or
            _token_nama(x.get("nama_asal") or x.get("nama")) == _token_nama(r["nama"]))
    return [(i,j) for b in LOKASI_BERASINGAN for i,x in enumerate(sungai)
            for j,y in enumerate(sungai) if i != j and padan(x,b["stesen"][0]) and padan(y,b["stesen"][1])]


def kumpulan_kembar(sungai):
    """Senarai indeks stesen bagi setiap lokasi. Sensor sama lokasi jika dalam daerah yang sama, nombor dalam nama sama, dan
    (a) dalam 30 m, atau (b) dalam 300 m dan berkongsi nama teras, atau (c) nama teras sama dalam 20 km dan tiada
    nama sungai yang hanya disebut di satu pihak;
    stesen tanpa koordinat dipadankan dengan stesen yang nama terasnya sama (jika hanya satu calon)."""
    n = len(sungai)
    induk = list(range(n))
    def akar(i):
        while induk[i] != i:
            induk[i] = induk[induk[i]]
            i = induk[i]
        return i
    dilarang = _lokasi_dilarang(sungai)
    def satu(i, j):
        ai, aj = akar(i), akar(j)
        if ai == aj or any({akar(x), akar(y)} == {ai, aj} for x, y in dilarang):
            return
        induk[ai] = aj
    tok = [_tok_lok(s) for s in sungai]
    nom = [frozenset(x for x in t if any(c.isdigit() for c in x)) for t in tok]
    ter = [t - _UMUM_LOK for t in tok]
    kata = [_kata_lok(s) for s in sungai]
    ada = [s.get("lat") is not None and s.get("lon") is not None for s in sungai]
    boleh = lambda i, j: sungai[i].get("daerah") == sungai[j].get("daerah") and nom[i] == nom[j]
    for i in range(n):
        for j in range(i + 1, n):
            if not (ada[i] and ada[j] and boleh(i, j)):
                continue
            d = _jarak_km(sungai[i], sungai[j])
            if d <= 0.03 or (d <= 0.3 and ter[i] & ter[j]) or (ter[i] and ter[i] == ter[j] and d <= 20
                                                                and not _sungai_lain(kata[i], kata[j])):
                satu(i, j)
    for i in range(n):
        if ada[i] or not ter[i]:
            continue
        calon = []
        for j in range(n):
            if j == i or not boleh(i, j) or not ter[j]:
                continue
            if ter[i] == ter[j] and not _sungai_lain(kata[i], kata[j]):
                calon.append((2 if ada[j] else 1, j))
        if calon:
            calon.sort(reverse=True)
            if len(calon) == 1 or calon[0][0] > calon[1][0] or akar(calon[0][1]) == akar(calon[1][1]):
                satu(i, calon[0][1])
    kump = {}
    for i in range(n):
        kump.setdefault(akar(i), []).append(i)
    return list(kump.values())


def kumpul_lokasi(sungai, kini=None):
    """Satu rekod bagi setiap lokasi. Jika masa rujukan diberi, dahulukan sensor dengan bacaan semasa,
    kemudian status tertinggi (sama status: JPS Selangor dahulu, kemudian paling hampir paras bahaya).
    Sensor lain yang dalam talian disimpan dalam 'kembar' untuk dipaparkan."""
    def kunci(s):
        baki = 99 if s.get("paras") is None or s.get("bahaya") is None else s["bahaya"] - s["paras"]
        return (0 if kini is None or bacaan_semasa(s, kini) else 1,
                -_PANGKAT.get(s.get("aras"), 0), adalah_f2(s.get("nama_asal")), baki, s.get("nama") or "")
    out = []
    for ids in kumpulan_kembar(sungai):
        ahli = sorted((sungai[i] for i in ids), key=kunci)
        w = dict(ahli[0])
        w["kembar"] = [{k: x.get(k) for k in ("nama", "kod", "paras", "aras", "bahaya", "masa")}
                       for x in ahli[1:] if x.get("aras") and x.get("paras") is not None]
        w["sensor"] = len(ahli)
        out.append(w)
    return out



# ---- stesen hujan bertindan (permintaan Cloud 25 Dis 2026): dua penyukat di lokasi yang sama dikira sekali,
# bacaan tertinggi dipaparkan dan nama stesen yang satu lagi disebut.
def _tok_hujan(t):
    return _tok_lok({"nama": t.get("nama") or ""})


def _nom_lok(tok):
    return frozenset(x for x in tok if any(c.isdigit() for c in x))


def _nombor_bercanggah(a, b):
    """Benar jika kedua-dua nama ada nombor dan nombornya berbeza (cth Batu 9 dan Batu 20)."""
    na, nb = _nom_lok(a), _nom_lok(b)
    return bool(na and nb and na != nb)


def _ada_lok(t):
    return t.get("lat") is not None and t.get("lon") is not None


def betulkan_titik_hujan(titik):
    """JPS ada kalanya meletakkan stesen hujan pada kedudukan stesen lain yang nombor namanya berbeza (cth Batu 9,
    Hulu Langat diletakkan di Batu 20). Jika ada rekod lain dengan nama yang sama di kedudukan yang tidak bercanggah,
    kedudukan rekod itu diguna. Pulangkan nama stesen yang dibetulkan."""
    n = len(titik)
    tok = [_tok_hujan(t) for t in titik]
    ada = [_ada_lok(t) for t in titik]
    salah = [any(j != i and ada[j] and _nombor_bercanggah(tok[i], tok[j]) and _jarak_km(titik[i], titik[j]) <= 0.03
                 for j in range(n)) if ada[i] else False for i in range(n)]
    betul = []
    for i in range(n):
        if not salah[i]:
            continue
        calon = [j for j in range(n) if j != i and ada[j] and not salah[j] and tok[j] == tok[i]
                 and _jarak_km(titik[i], titik[j]) > 0.5]
        if len(calon) == 1:
            titik[i]["lat"], titik[i]["lon"] = titik[calon[0]]["lat"], titik[calon[0]]["lon"]
            betul.append(titik[i].get("nama") or "")
    return betul


def kumpulan_hujan(titik):
    """Senarai indeks stesen hujan bagi setiap lokasi. Sama lokasi jika nombor dalam nama tidak bercanggah dan
    (a) dalam 30 m, atau (b) dalam 500 m dan berkongsi nama teras."""
    n = len(titik)
    induk = list(range(n))
    def akar(i):
        while induk[i] != i:
            induk[i] = induk[induk[i]]
            i = induk[i]
        return i
    tok = [_tok_hujan(t) for t in titik]
    # nama teras: token nama serta semua perkataan asal (supaya 'Sungai Kembong di Pulau Indah' masih menyebut Kembong)
    ter = [(t | _kata_lok({"nama": x.get("nama") or ""})[0]) - _UMUM_LOK - {"DI", "DAN"} for t, x in zip(tok, titik)]
    ada = [_ada_lok(t) for t in titik]
    for i in range(n):
        for j in range(i + 1, n):
            if not (ada[i] and ada[j]) or _nombor_bercanggah(tok[i], tok[j]):
                continue
            d = _jarak_km(titik[i], titik[j])
            if d <= 0.03 or (d <= 0.5 and ter[i] & ter[j]):
                induk[akar(i)] = akar(j)
    kump = {}
    for i in range(n):
        kump.setdefault(akar(i), []).append(i)
    return list(kump.values())


def _nama_beza(a, b):
    return re.sub(r"[^a-z0-9]", "", (a or "").lower()) != re.sub(r"[^a-z0-9]", "", (b or "").lower())


def _kunci_hujan(t):
    """Bacaan tertinggi dahulu: ada bacaan sejam, nilai sejam, kemudian jumlah hari ini."""
    return (t.get("sejam") is not None, t.get("sejam") or 0, t.get("hari_ini") if t.get("hari_ini") is not None else -1)


def _kod_sah(k):
    k = str(k or "").strip()
    return k if k and _kod_digit(k).strip("0") else ""


def kod_hujan(h):
    """Kod stesen hujan untuk paparan: kod dalam jadual JPS, atau ID stesen pada peta JPS jika jadual tiada kod."""
    return h.get("kod") or h.get("idp") or ""


def _kunci_nama_hujan(n):
    n = re.sub(r"\bemp\.", "empangan", (n or "").lower())
    return re.sub(r"[^a-z0-9]", "", n)


def satukan_nama_hujan(baris, peta=None):
    """Jadual hujan JPS menyenaraikan sesetengah lokasi lebih daripada sekali (nama sama, daerah sama) dengan kod
    stesen berbeza: dua penyukat di lokasi yang sama, atau stesen yang sama dilaporkan dua kali. Satu baris dikekalkan
    (bacaan tertinggi); kod penyukat lain disimpan dalam 'lain_kod'. Kod yang dipakai oleh stesen bernama lain tidak
    dipaparkan kerana tidak boleh dipastikan.
    Penyukat bernama sama tetapi pada peta JPS berada di lokasi berlainan (lebih 500 m) tidak disatukan; setiap satu
    kekal sebagai baris sendiri dengan kodnya (permintaan Cloud 25 Dis 2026: bacaan dua penyukat tidak dijumlahkan)."""
    nm = lambda h: _kunci_nama_hujan(h.get("nama"))
    kedudukan = {}
    for t in peta or []:
        if t.get("lat") is None or t.get("lon") is None:
            continue
        for k in (t.get("kod"), t.get("idp")):
            if _kod_digit(k).strip("0"):
                kedudukan.setdefault(_kod_digit(k), (t["lat"], t["lon"]))
    for h in baris:
        h["kod"] = _kod_sah(h.get("kod"))
    nama_kod = {}
    for h in baris:
        if h["kod"]:
            nama_kod.setdefault(h["kod"], set()).add(nm(h))
    ragu = {k for k, v in nama_kod.items() if len(v) > 1}
    for h in baris:
        if h["kod"] in ragu:
            h["kod"] = ""
    if ragu:
        log("Hujan: kod dipakai oleh lebih daripada satu nama, tidak dipaparkan: " + ", ".join(sorted(ragu)))
    dae = lambda h: (h.get("daerah") or "").lower()
    penuh = {(nm(h), dae(h)) for h in baris}
    # "Batu 12, Hulu Langat" dan "Batu 12" dalam daerah yang sama ialah lokasi yang sama
    kunci = {}
    for h in baris:
        k = (nm(h), dae(h))
        if "," in (h.get("nama") or ""):
            asas = (_kunci_nama_hujan(h["nama"].split(",")[0]), dae(h))
            if asas[0] and asas in penuh and asas != k:
                k = asas
        kunci[id(h)] = k
    kump = {}
    for h in baris:
        kump.setdefault(kunci[id(h)], []).append(h)
    pisah = 0
    for k, ahli in list(kump.items()):
        if len(ahli) < 2:
            continue
        ahli_s = sorted(ahli, key=_kunci_hujan, reverse=True)
        lokasi = []  # [(lat, lon), [ahli]]
        tanpa = []
        for h in ahli_s:
            pos = kedudukan.get(_kod_digit(h["kod"])) if h["kod"] else None
            if pos is None:
                tanpa.append(h)
                continue
            for l in lokasi:
                if _jarak_km({"lat": pos[0], "lon": pos[1]}, {"lat": l[0][0], "lon": l[0][1]}) <= 0.5:
                    l[1].append(h)
                    break
            else:
                lokasi.append([pos, [h]])
        if len(lokasi) < 2:
            continue
        # baris tanpa kedudukan disertakan dengan lokasi yang bacaannya tertinggi
        lokasi[0][1].extend(tanpa)
        for n, (_, kumpul_l) in enumerate(lokasi):
            for h in kumpul_l:
                kunci[id(h)] = k + (n,)
        pisah += len(lokasi) - 1
    if pisah:
        log(f"Hujan: {pisah} penyukat bernama sama di lokasi lain dikekalkan berasingan")
    kump = {}
    for h in baris:
        kump.setdefault(kunci[id(h)], []).append(h)
    out, satu = [], 0
    for h in baris:
        ahli = kump[kunci[id(h)]]
        if len(ahli) == 1:
            out.append(h)
            continue
        if h is not ahli[0]:
            continue
        ahli = sorted(ahli, key=_kunci_hujan, reverse=True)
        w = ahli[0]
        if not w["kod"]:
            # baris tanpa kod yang bacaannya sama dengan baris berkod ialah stesen yang sama
            sama = [x for x in ahli[1:] if x["kod"] and x.get("sejam") == w.get("sejam") and x.get("hari_ini") == w.get("hari_ini")]
            if sama:
                w["kod"] = sama[0]["kod"]
        semua = []
        for x in ahli:
            if x["kod"] and x["kod"] not in semua:
                semua.append(x["kod"])
        w["_kod_semua"] = semua
        nama_lain = [x for x in ahli[1:] if _nama_beza(x.get("nama"), w.get("nama"))]
        kod_nama_lain = {x["kod"] for x in nama_lain if x["kod"]}
        w["lain_kod"] = [k for k in semua if k != w["kod"] and k not in kod_nama_lain]
        w["lain2"] = []
        for x in nama_lain:
            if all(_nama_beza(x.get("nama"), y["nama"]) for y in w["lain2"]):
                w["lain2"].append({"nama": x["nama"], "kod": x["kod"]})
        if not w["lain2"]:
            w.pop("lain2")
        else:
            w["lain"] = [y["nama"] for y in w["lain2"]]
        out.append(w)
        satu += len(ahli) - 1
    if satu:
        log(f"Hujan: {satu} baris berulang (nama dan daerah sama) disatukan")
    return out


def _kedua_hujan(h):
    """Stesen lain di lokasi yang sama, untuk paparan: nama (jika berbeza) dan kod."""
    out = [("kod " + k) for k in h.get("lain_kod") or [] if k != kod_hujan(h)]
    for x in h.get("lain2") or []:
        out.append(x["nama"] + (" (kod " + x["kod"] + ")" if x.get("kod") else ""))
    return out


def gabung_hujan(data):
    """Satu rekod bagi setiap lokasi stesen hujan, pada peta (hujan_peta) dan dalam senarai hujan (hujan).
    Rekod yang mewakili lokasi ialah yang bacaannya tertinggi; nama stesen lain di lokasi itu disimpan dalam 'lain'."""
    tp = data.get("hujan_peta") or []
    if not tp:
        return
    betul = betulkan_titik_hujan(tp)
    if betul:
        log("Hujan: kedudukan dibetulkan untuk " + ", ".join(betul))
    baris = data.get("hujan") or []
    buang, peta = set(), []
    for ids in kumpulan_hujan(tp):
        ahli = sorted((tp[i] for i in ids), key=_kunci_hujan, reverse=True)
        w = dict(ahli[0])
        lain = []
        for x in ahli[1:]:
            if _nama_beza(x.get("nama"), w.get("nama")) and all(_nama_beza(x.get("nama"), y) for y in lain):
                lain.append(x.get("nama"))
        w["lain"], w["sensor"] = lain, len(ahli)
        peta.append(w)
        rid = sorted({t["_i"] for t in ahli if t.get("_i") is not None}, key=lambda k: _kunci_hujan(baris[k]), reverse=True)
        if len(rid) > 1:
            wakil = baris[rid[0]]
            lain2 = list(wakil.get("lain2") or [])
            for k in rid[1:]:
                for x in [{"nama": baris[k]["nama"], "kod": kod_hujan(baris[k])}] + (baris[k].get("lain2") or []):
                    if _nama_beza(x["nama"], wakil["nama"]) and all(_nama_beza(x["nama"], y["nama"]) for y in lain2):
                        lain2.append(x)
            wakil["lain2"] = lain2
            wakil["lain"] = [y["nama"] for y in lain2]
            wakil["lain_kod"] = list(dict.fromkeys((wakil.get("lain_kod") or []) + [
                k for r in rid[1:] if not _nama_beza(baris[r]["nama"], wakil["nama"])
                for k in [kod_hujan(baris[r])] + (baris[r].get("lain_kod") or []) if k and k != kod_hujan(wakil)]))
            wakil["sensor"] = len(rid)
            buang.update(rid[1:])
    for t in peta:
        t.pop("_i", None)
    data["hujan_peta"] = peta
    if baris:
        data["hujan"] = [h for k, h in enumerate(baris) if k not in buang]
    log(f"Hujan: {len(tp)} stesen pada peta menjadi {len(peta)} lokasi; {len(buang)} baris senarai hujan digabung")


def _ayat_kembar(s, kini):
    """Baris ringkas bacaan sensor lain di lokasi yang sama."""
    return [f"{_m(k['paras'])} ({LABEL[k['aras']]}) · kod {k['kod']} · pukul {_masa_penuh(k['masa'], kini)}"
            for k in s.get("kembar") or []]


def _trend(s, sej):
    """Perubahan paras berbanding bacaan kira-kira sejam sebelum bacaan terkini."""
    v = sej.get(_kunci(s)) or []
    if len(v) < 2 or not s.get("masa") or s.get("paras") is None:
        return None
    akhir = dt.datetime.fromisoformat(s["masa"])
    calon = [(dt.datetime.fromisoformat(m), p) for m, p in v if dt.datetime.fromisoformat(m) <= akhir - dt.timedelta(minutes=45)]
    if not calon:
        return None
    t, p = calon[-1]
    jam = (akhir - t).total_seconds() / 3600
    if jam > 3:
        return None
    return s["paras"] - p, jam


def _graf(s, sej):
    v = [(dt.datetime.fromisoformat(m), p) for m, p in (sej.get(_kunci(s)) or [])]
    if len(v) < 3:
        return ""
    t0, t1 = v[0][0], v[-1][0]
    if (t1 - t0) < dt.timedelta(hours=1):
        return ""
    had = [(k, s[k]) for k in ("waspada", "amaran", "bahaya") if s.get(k) is not None]
    nilai = [p for _, p in v] + [h for _, h in had]
    lo, hi = min(nilai), max(nilai)
    pad = max(0.1, (hi - lo) * 0.12)
    lo, hi = lo - pad, hi + pad
    W, H = 300, 90
    x = lambda t: (t - t0).total_seconds() / max(1, (t1 - t0).total_seconds()) * W
    y = lambda p: H - (p - lo) / (hi - lo) * H
    garis = "".join(f'<line x1="0" x2="{W}" y1="{y(h):.1f}" y2="{y(h):.1f}" class="g-{k}"/>' for k, h in had)
    # Jangan sambungkan garis merentasi jurang cerapan yang lebih panjang
    # daripada had bacaan semasa sistem. Kekalkan titik terasing sebagai cerapan.
    segmen = [[]]
    for t, p in v:
        if segmen[-1] and t - segmen[-1][-1][0] > dt.timedelta(hours=BACAAN_LAMA_JAM):
            segmen.append([])
        segmen[-1].append((t, p))
    bentuk = []
    for bahagian in segmen:
        if len(bahagian) == 1:
            t, p = bahagian[0]
            bentuk.append(f'<circle cx="{x(t):.1f}" cy="{y(p):.1f}" r="2.5" fill="var(--ink)"/>')
        else:
            titik = " ".join(f"{x(t):.1f},{y(p):.1f}" for t, p in bahagian)
            bentuk.append(f'<polyline points="{titik}"/>')
    jam = round((t1 - t0).total_seconds() / 3600)
    nota_jurang = f'Jurang bacaan melebihi {BACAAN_LAMA_JAM} jam; garisan diputuskan.' if len(segmen) > 1 else ""
    label = f'Paras air dalam {jam} jam yang lalu' + (f'; {nota_jurang}' if nota_jurang else "")
    jurang = f'<span class="graf-jurang">{nota_jurang}</span>' if nota_jurang else ""
    return (f'<figure class="graf"><svg viewBox="0 0 {W} {H}" preserveAspectRatio="none" role="img" '
            f'aria-label="{label}">{garis}{"".join(bentuk)}</svg>'
            f'<figcaption><span>{jam} jam yang lalu</span><span>Pukul {e(_jam(s["masa"]))}</span>{jurang}</figcaption></figure>')


def _tolok(s):
    """Bar mendatar: zon normal, waspada, amaran, bahaya dengan penanda paras semasa."""
    had = [(k, s[k]) for k in ("waspada", "amaran", "bahaya") if s.get(k) is not None]
    if s.get("paras") is None or not had:
        return ""
    nilai = [h for _, h in had] + [s["paras"]] + ([s["normal"]] if s.get("normal") is not None else [])
    lo, hi = min(nilai), max(nilai)
    pad = max(0.25, (hi - lo) * 0.18)
    lo, hi = lo - pad, hi + pad
    pc = lambda v: max(0.0, min(100.0, (v - lo) / (hi - lo) * 100))
    # zon di antara dua paras mengambil status paras bawahnya; di bawah paras pertama: normal jika paras pertama ialah waspada
    zon, mula = [], 0.0
    bawah = "normal" if had[0][0] == "waspada" else "tiada"
    for k, h in had:
        zon.append(f'<i class="z-{bawah}" style="left:{mula:.1f}%;width:{pc(h) - mula:.1f}%"></i>')
        mula, bawah = pc(h), k
    zon.append(f'<i class="z-{bawah}" style="left:{mula:.1f}%;width:{100 - mula:.1f}%"></i>')
    tanda = "".join(f'<b style="left:{pc(h):.1f}%"></b>' for k, h in had)
    # label paras dalam satu baris di bawah jalur supaya tidak bertindih di skrin kecil
    label = "".join(f'<li><span class="titik {k}" aria-hidden="true"></span>{LABEL[k]} <strong>{h:.2f}</strong></li>' for k, h in had)
    return (f'<div class="tolok" role="img" aria-label="Paras {s["paras"]:.2f} m berbanding dengan paras rasmi">'
            f'{"".join(zon)}{tanda}<em style="left:{pc(s["paras"]):.1f}%"></em></div>'
            f'<ul class="tolok-label" aria-label="Paras rasmi (m)">{label}</ul>')


def _kad_stesen(s, kini, sej):
    aras = s["aras"] or "luar"
    jarak = ""
    if s["paras"] is not None and s.get("bahaya"):
        beza = round(s["bahaya"] - s["paras"], 2)
        jarak = (f"<strong>{beza:.2f} m</strong> di bawah paras bahaya" if beza > 0
                 else "<strong>Tepat</strong> pada paras bahaya" if beza == 0
                 else f"<strong>{-beza:.2f} m</strong> melepasi paras bahaya")
    tr = _trend(s, sej)
    trend = ""
    if tr:
        d, j = tr
        arah = "naik" if d > 0.02 else "turun" if d < -0.02 else "stabil"
        teks = {"naik": f"Naik {d:.2f} m", "turun": f"Turun {-d:.2f} m", "stabil": "Stabil"}[arah]
        trend = f'<p class="trend {arah}">{teks} sejak pukul {_jam((dt.datetime.fromisoformat(s["masa"]) - dt.timedelta(hours=j)).isoformat())}</p>'
    return f"""<article class="stesen {aras}">
  <header><span class="label">{LABEL[s['aras']]}</span><span class="paras">{_m(s['paras'])}</span></header>
  <div class="stesen-fakta"><h3>{e(s['nama'])}</h3>
  <p class="lokasi">{e(_lokasi(s))}</p></div>
  <div class="stesen-ukur">{_tolok(s)}
  {f'<p class="jarak">{jarak}</p>' if jarak else ''}
  {trend}</div>
  {_graf(s, sej)}
  {''.join('<p class="kembar">Sensor kedua di lokasi ini: ' + e(x) + '</p>' for x in _ayat_kembar(s, kini))}
  <p class="masa">Bacaan pada pukul {e(_masa_penuh(s['masa'], kini))}{', JPS Malaysia' if s.get('sumber') == 'pib' else ''}</p>
</article>"""


def _ikon(teks):
    t = (teks or "").lower()
    if "petir" in t:
        return "ribut"
    if "tiada hujan" in t:
        return "cerah"
    if "hujan" in t:
        return "hujan"
    if "jerebu" in t or "berawan" in t:
        return "awan"
    return "cerah" if t else "awan"


IKON_SVG = """<svg width="0" height="0" style="position:absolute" aria-hidden="true">
<symbol id="i-awan" viewBox="0 0 48 48"><path class="awan" d="M14 36h22a8 8 0 0 0 0-16 11 11 0 0 0-21-2 9 9 0 0 0-1 18z"/></symbol>
<symbol id="i-cerah" viewBox="0 0 48 48"><circle class="matahari" cx="24" cy="24" r="9"/><g class="sinar"><path d="M24 6v6M24 36v6M6 24h6M36 24h6M11 11l4 4M33 33l4 4M37 11l-4 4M15 33l-4 4"/></g></symbol>
<symbol id="i-hujan" viewBox="0 0 48 48"><path class="awan" d="M14 30h22a8 8 0 0 0 0-16 11 11 0 0 0-21-2 9 9 0 0 0-1 18z"/><g class="titis"><path d="M17 34l-2 6M25 34l-2 6M33 34l-2 6"/></g></symbol>
<symbol id="i-ribut" viewBox="0 0 48 48"><path class="awan gelap" d="M14 28h22a8 8 0 0 0 0-16 11 11 0 0 0-21-2 9 9 0 0 0-1 18z"/><path class="kilat" d="M25 26l-6 10h5l-3 9 9-12h-5l3-7z"/></symbol>
</svg>"""

PANDUAN = [
    ("waspada", "Waspada", "Paras air sungai sedang meningkat. Banjir belum dijangka berlaku, tetapi ikuti perkembangan terkini.",
     ["Pantau laman ini dan saluran berita rasmi.",
      "Sediakan beg kecemasan yang berisi dokumen penting, ubat-ubatan, lampu suluh dan pengecas telefon.",
      "Alihkan barang berharga dan kenderaan ke tempat yang lebih tinggi."]),
    ("amaran", "Amaran", "Banjir mungkin berlaku di kawasan rendah yang berhampiran dengan sungai.",
     ["Bersedia untuk berpindah pada bila-bila masa.", "Jauhi tebing sungai, longkang dan parit.",
      "Jangan meredah air banjir, sama ada dengan berjalan kaki atau dengan memandu kenderaan."]),
    ("bahaya", "Bahaya", "Banjir sedang berlaku atau hampir berlaku. Utamakan keselamatan nyawa.",
     ["Berpindah segera ke PPS yang dibuka apabila diarahkan.",
      "Matikan suis utama elektrik dan tutup injap gas sebelum keluar, jika keadaan selamat.",
      "Hubungi 999 jika anda atau orang lain berada dalam bahaya."]),
]


def _bil(n):
    """Nombor satu hingga sepuluh ditulis dengan perkataan dalam ayat."""
    return ["sifar", "satu", "dua", "tiga", "empat", "lima", "enam", "tujuh", "lapan", "sembilan", "sepuluh"][n] if 0 <= n <= 10 else str(n)


def _slug(t):
    return re.sub(r"[^a-z0-9]+", "-", (t or "").lower()).strip("-") or "lain"


# ------------------------------------------------------------------ air pasang besar
# Permintaan Cloud (21 Dis 2026; waktu setiap daerah 24 Dis 2026). Waktu dan ketinggian diisi secara manual dalam
# air_pasang.json: jadual rasmi PHN dan MetMalaysia (Klang, Kuala Langat), ramalan model (Sepang, Sabak Bernam), dan
# anggaran daripada bacaan JPS Selangor (Kuala Selangor). Ketinggian dipapar untuk data rasmi dan untuk daerah yang
# ditanda 'papar_tinggi' (Sepang, 24 Dis 2026). Laman ini tidak meramal pasang surut sendiri.
def baca_air_pasang(hari, awal=14):
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "air_pasang.json"), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    hasil = []
    for t in data.get("tempoh") or []:
        try:
            mula = dt.date.fromisoformat(t["mula"])
            tamat = dt.date.fromisoformat(t.get("tamat") or t["mula"])
        except (KeyError, TypeError, ValueError):
            continue
        if mula - dt.timedelta(days=awal) <= hari <= tamat:
            hasil.append(dict(t, _mula=mula, _tamat=tamat))
    return sorted(hasil, key=lambda t: t["_mula"])


def _julat_tarikh(mula, tamat):
    if mula == tamat:
        return f"{mula.day} {BULAN[mula.month - 1]}"
    if (mula.year, mula.month) == (tamat.year, tamat.month):
        return f"{mula.day} hingga {tamat.day} {BULAN[tamat.month - 1]}"
    return f"{mula.day} {BULAN[mula.month - 1]} hingga {tamat.day} {BULAN[tamat.month - 1]}"


def _gabung(xs):
    xs = [x for x in xs if x]
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " dan " + xs[-1] if xs else ""


PASANG_SUSUN = ["Klang", "Kuala Langat", "Sepang", "Kuala Selangor", "Sabak Bernam"]


def puncak_pasang(t, d):
    """Senarai puncak air pasang daerah `d` dalam tempoh `t`: dict mula, hingga (julat anggaran atau None),
    tinggi (m atau None), nota. Daerah 'ikut' mengambil waktu daerah lain ditambah beza_min."""
    info = (t.get("daerah") or {}).get(d) or {}
    asas = info
    beza = [0, 0]
    if info.get("ikut"):
        asas = (t.get("daerah") or {}).get(info["ikut"]) or {}
        beza = list(info.get("beza_min") or [0, 0]) + [0, 0]
    hasil = []
    for p in asas.get("puncak") or []:
        try:
            w = dt.datetime.fromisoformat(p[0]).replace(tzinfo=MYT)
        except (TypeError, ValueError, IndexError):
            continue
        b0, b1 = int(beza[0]), int(beza[1])
        hasil.append({"mula": w + dt.timedelta(minutes=b0),
                      "hingga": (w + dt.timedelta(minutes=b1)) if b1 != b0 else None,
                      "tinggi": (round(float(p[1]) + 1e-9, 1) if len(p) > 1 and p[1] is not None and b0 == b1 == 0 else None),
                      "nota": (p[2] if len(p) > 2 else "")})
    return hasil


def _kumpulan_pasang(t):
    """Daerah yang berkongsi waktu dan ketinggian yang sama dipapar bersama (cth. Klang dan Kuala Langat)."""
    daerah = t.get("daerah") or {}
    urut = [d for d in PASANG_SUSUN if d in daerah] + [d for d in daerah if d not in PASANG_SUSUN]
    kump = []
    for d in urut:
        info = daerah[d]
        if info.get("ikut") and list(info.get("beza_min") or [0, 0])[:2] in ([0, 0], [0]):
            for k in kump:
                if info["ikut"] in k:
                    k.append(d)
                    break
            else:
                kump.append([d])
        else:
            kump.append([d])
    return kump


def _papar_tinggi(daerah, d):
    """Ketinggian daerah ini boleh dipapar: data rasmi, atau ramalan yang ditanda 'papar_tinggi'."""
    info = daerah.get(d) or {}
    asas = daerah.get(info["ikut"], {}) if info.get("ikut") else info
    return (info.get("jenis") or asas.get("jenis")) == "rasmi" or bool(info.get("papar_tinggi") or asas.get("papar_tinggi"))


def _hari_pasang(p, hari):
    d = p["mula"].date()
    return " hari ini" if d == hari else (" esok" if d == hari + dt.timedelta(days=1) else f", {d.day} {BULAN[d.month - 1]}")


def _masa_pasang(p):
    m = p["mula"].strftime("%H:%M")
    return f"{m} hingga {p['hingga'].strftime('%H:%M')}" if p["hingga"] else m


# Penanda air pasang pada peta (permintaan Cloud, 24 Dis 2026): satu penanda di pantai setiap daerah,
# waktu sama seperti kotak air pasang. Kedudukan ialah pantai daerah, bukan lokasi tolok.
PASANG_PETA = {
    "Sabak Bernam": (3.676, 100.955),
    "Kuala Selangor": (3.338, 101.238),
    "Klang": (3.000, 101.388),
    "Kuala Langat": (2.752, 101.440),
    "Sepang": (2.628, 101.694),
}


def pasang_peta(hari, kini):
    """Data penanda air pasang untuk peta: daerah, kedudukan, sumber ringkas dan puncak yang belum berlalu."""
    out = []
    for t in baca_air_pasang(hari):
        daerah = t.get("daerah") or {}
        urut = [d for d in PASANG_SUSUN if d in daerah] + [d for d in daerah if d not in PASANG_SUSUN]
        for d in urut:
            if d not in PASANG_PETA:
                continue
            info = daerah[d]
            asas = daerah.get(info["ikut"], {}) if info.get("ikut") else info
            jenis = info.get("jenis") or asas.get("jenis") or ""
            stesen = asas.get("stesen") or d
            if jenis == "rasmi":
                sumber = f"Jadual {asas.get('sumber_ringkas') or asas.get('sumber') or 'rasmi'}, {stesen}"
            elif jenis == "model":
                sumber = f"Ramalan pasang surut, {stesen}"
            else:
                sumber = f"Dikira daripada waktu {stesen} dan corak paras air JPS Selangor di pantai {d}"
            pp = []
            for q in puncak_pasang(t, d):
                if (q["hingga"] or q["mula"]) < kini - dt.timedelta(hours=1):
                    continue
                w = q["mula"] + (q["hingga"] - q["mula"]) / 2 if q["hingga"] else q["mula"]
                pp.append([w.isoformat(timespec="minutes"), q["mula"].isoformat(timespec="minutes"),
                           q["hingga"].isoformat(timespec="minutes") if q["hingga"] else None,
                           q["tinggi"] if _papar_tinggi(daerah, d) else None])
            if pp:
                y, x = PASANG_PETA[d]
                out.append({"d": d, "y": y, "x": x, "sb": sumber, "p": pp})
    return out


def _ramalan_puncak(pp, kini):
    """Pisahkan waktu ramalan yang berdekatan daripada puncak masa hadapan."""
    pp = sorted(pp, key=lambda p: p["mula"])
    jam = dt.timedelta(hours=1)
    hampir = [p for p in pp if p["mula"] - jam <= kini <= (p["hingga"] or p["mula"]) + jam]
    depan = [p for p in pp if p["mula"] > kini]
    return (hampir[0] if hampir else None, depan[0] if depan else None)


def air_pasang_html(hari, kini=None):
    """Kotak air pasang besar dan satu ayat untuk tajuk utama. Kosong jika tiada tempoh dalam 14 hari."""
    tempoh = baca_air_pasang(hari)
    if not tempoh:
        return "", ""
    kini = kini or dt.datetime.combine(hari, dt.time(0), MYT)
    kotak, ayat = [], []
    for t in tempoh:
        julat = _julat_tarikh(t["_mula"], t["_tamat"])
        berlaku = t["_mula"] <= hari
        judul = (f"Tempoh ramalan air pasang besar hingga {_julat_tarikh(t['_tamat'], t['_tamat'])}" if berlaku
                 else f"Air pasang besar dijangka {julat}")
        daerah = t.get("daerah") or {}
        if not daerah:
            # format lama: ketinggian ikut daerah dan satu ayat waktu puncak
            tinggi = t.get("tinggi") or {}
            baris = "".join(f"<li><b>{e(d)}</b>: {e(h) if h else 'ketinggian tidak dinyatakan'}</li>" for d, h in tinggi.items())
            ayat.append(f"{judul} di {_gabung(list(tinggi))}")
            kotak.append(f"""<div class="pasang"><h3>{e(judul)}</h3>
      {f'<ul>{baris}</ul>' if baris else ''}
      {f'<p><b>Waktu puncak:</b> {e(t["puncak"])}.</p>' if t.get("puncak") else ''}
      <p class="kecil">Sumber: {e(t.get("sumber") or "sumber rasmi")}.</p></div>""")
            continue
        kump = _kumpulan_pasang(t)
        # Kekalkan keutamaan daerah sedia ada (Pelabuhan Klang jika tersedia).
        # Waktu ramalan terdahulu tidak boleh disebut sebagai "seterusnya".
        seterus, sekitar = [], []
        for k in kump:
            hampir, depan = _ramalan_puncak(puncak_pasang(t, k[0]), kini)
            if hampir and hampir["mula"] <= kini:
                sekitar.append((k, daerah[k[0]], hampir))
            if depan:
                seterus.append((k, daerah[k[0]], depan))
        ramalan_sekitar = ""
        if sekitar:
            k, info, p = sekitar[0]
            st = info.get("stesen") or _gabung(k)
            ramalan_sekitar = f"Dalam lingkungan waktu puncak ramalan di {st}: {_masa_pasang(p)}{_hari_pasang(p, hari)}."
        if seterus:
            k, info, p = seterus[0]
            st = info.get("stesen") or _gabung(k)
            ayat.append(f"{judul}. " + (ramalan_sekitar + " " if ramalan_sekitar else "")
                        + f"Puncak ramalan seterusnya di {st} pada {_masa_pasang(p)}{_hari_pasang(p, hari)}"
                        + (f", {p['tinggi']:.1f} m" if p["tinggi"] is not None and _papar_tinggi(daerah, k[0]) else ""))
        else:
            ayat.append(f"{judul} di {_gabung([d for k in kump for d in k])}"
                        + (". " + ramalan_sekitar if ramalan_sekitar else ""))
        # jadual padat: hari ini dan seterusnya sahaja; waktu dikira (ikut) dipapar sebagai waktu tengah julat
        PENDEK = {"Kuala Langat": "K. Langat", "Kuala Selangor": "K. Selangor", "Sabak Bernam": "S. Bernam"}
        kepala = "".join(f"<th scope='col'>{e(' & '.join(PENDEK.get(d, d) for d in k))}</th>"
                         for k in kump)
        tarikh = sorted({p["mula"].date() for k in kump for p in puncak_pasang(t, k[0]) if p["mula"].date() >= hari})
        baris, ada_nota, tinggi_semua = [], [], {}
        for tk in tarikh:
            sel = []
            for k in kump:
                info = daerah[k[0]]
                item = []
                for p in puncak_pasang(t, k[0]):
                    if p["mula"].date() != tk:
                        continue
                    w = p["mula"] + (p["hingga"] - p["mula"]) / 2 if p["hingga"] else p["mula"]
                    teks = w.strftime("%H:%M")
                    if p["tinggi"] is not None and _papar_tinggi(daerah, k[0]):
                        tinggi_semua.setdefault(_gabung(k), []).append(p["tinggi"])
                    if p["nota"] or any(q["nota"] and q["mula"].date() == tk and abs((q["mula"] - p["mula"]).total_seconds()) < 7200
                                        for q in puncak_pasang(t, info.get("ikut") or k[0]) if info.get("ikut")):
                        teks += "*"
                        ada_nota.append(p)
                    lepas = (p["hingga"] or p["mula"]) < kini
                    seterusnya = any(s[0] == k and s[2]["mula"] == p["mula"] for s in seterus)
                    kelas = " class='lepas'" if lepas else (" class='kini'" if seterusnya else "")
                    item.append(f"<span{kelas}>{e(teks)}</span>")
                sel.append(f"<td>{'<br>'.join(item) or '-'}</td>")
            label_t = "Hari ini" if tk == hari else ("Esok" if tk == hari + dt.timedelta(days=1) else f"{HARI[tk.weekday()]} {tk.day}")
            baris.append(f"<tr{' class=hariini' if tk == hari else ''}><th scope='row'>{e(label_t)}</th>{''.join(sel)}</tr>")
        # satu baris ringkas: puncak seterusnya dan julat ketinggian rasmi
        ringkas = f"<p>{e(ramalan_sekitar)}</p>" if ramalan_sekitar else ""
        if seterus:
            k, info, p = seterus[0]
            ringkas += (f"<p><b>Puncak ramalan seterusnya:</b> {e(_masa_pasang(p))}{e(_hari_pasang(p, hari))} di {e(info.get('stesen') or _gabung(k))}"
                       + (f", {p['tinggi']:.1f} m" if p["tinggi"] is not None and _papar_tinggi(daerah, k[0]) else "") + ".")
            if tinggi_semua:
                bah = []
                for nama, hs in tinggi_semua.items():
                    lo, hi = min(hs), max(hs)
                    bah.append(f"{nama} {lo:.1f}" + (f" hingga {hi:.1f}" if hi != lo else "") + " m")
                ringkas += (" Ketinggian puncak hingga " + e(_julat_tarikh(t["_tamat"], t["_tamat"])) + ": "
                            + e("; ".join(bah)) + ".")
            ringkas += "</p>"
        # nota ringkas di bawah jadual, butiran sumber dilipat
        petunjuk = []
        nota_bintang = []
        for k in kump:
            if daerah[k[0]].get("ikut"):
                continue
            for p in puncak_pasang(t, k[0]):
                if p["nota"] and p["mula"].date() >= hari:
                    pendek = p["nota"].rstrip(".")
                    nota_bintang.append(f"* {p['mula'].day} {BULAN[p['mula'].month - 1][:3]} {p['mula'].strftime('%H:%M')}: {pendek}")
        nota = []
        for k in kump:
            for d in k:
                info = daerah[d]
                if info.get("ikut"):
                    nota.append(f"<li><b>{e(d)}:</b> {e(info.get('nota') or 'ikut waktu ' + info['ikut'])}</li>")
                else:
                    x = f"<li><b>{e(d)}:</b> stesen {e(info.get('stesen') or d)}, {e(info.get('sumber') or 'JPS Selangor')}"
                    x += f". {e(info['rujukan'][0].upper() + info['rujukan'][1:].rstrip('.'))}" if info.get("rujukan") else ""
                    x += f". {e(info['nota'].rstrip('.'))}" if info.get("nota") else ""
                    nota.append(x + ".</li>")
                    for q in puncak_pasang(t, d):
                        if q["nota"]:
                            nota.append(f"<li>* {q['mula'].day} {e(BULAN[q['mula'].month - 1])}, {e(q['mula'].strftime('%H:%M'))}: {e(q['nota'])}</li>")
        kotak.append(f"""<div class="pasang"><h3>{e(judul)}</h3>
      <p>Kawasan rendah berhampiran pantai lebih mudah banjir jika hujan lebat turun ketika air pasang memuncak.</p>
      {ringkas}
      <div class='jadual'><table class='pasang-jadual'><caption class='sr'>Waktu puncak air pasang besar mengikut daerah, waktu Malaysia</caption>
      <thead><tr><th scope='col'>Hari</th>{kepala}</tr></thead><tbody>{''.join(baris)}</tbody></table></div>
      <p class="kecil">{''.join(e(x) + '.<br>' for x in petunjuk + nota_bintang)}Ketinggian ialah paras laut, bukan paras sungai JPS.</p>
      <details class="pasang-sumber"><summary>Sumber setiap daerah</summary><ul class="kecil">{''.join(nota)}</ul></details></div>""")
    html_ = f"""<section class="band alt" id="pasang">
  <div class="lebar">
    <h2 class="bahagian">Air pasang besar</h2>
    <p class="intro">Ramalan waktu puncak air pasang mengikut daerah, waktu Malaysia.</p>
    {''.join(kotak)}
  </div>
</section>"""
    return html_, ". ".join(ayat)



def _met_zoom(k, x, zm, v, alt, pt):
    """Peta MET yang boleh ditekan: tekan negeri, paparan zoom ke negeri itu dengan nama daerah dan butiran."""
    e = html.escape
    laluan = "".join(
        f"<path d='{d}' data-n='{e(n)}' tabindex='0' role='button' aria-label='Lihat butiran {e(zm['negeri'][n]['nama'])}'>"
        f"<title>{e(zm['negeri'][n]['nama'])}</title></path>"
        for n, d in zm["klik"].items() if n in zm["negeri"])
    peta = (f"<div class='metz-peta'><svg viewBox='0 0 {x['lebar']} {x['tinggi']}' role='group' aria-label='{e(alt)}'>"
            f"<image href='peta-met/{x['fail']}?v={v}' width='{x['lebar']}' height='{x['tinggi']}'/>"
            f"<g class='metz-k'>{laluan}</g></svg>"
            "<p class='metz-tip' hidden>Tekan mana-mana negeri pada peta untuk melihat butiran mengikut daerah.</p>"
            f"<ul>{pt}</ul></div>")
    bah = []
    for n, z in sorted(zm["negeri"].items(), key=lambda kv: kv[1]["nama"]):
        if k == "amaran":
            if z["butiran"]:
                isi = "".join(
                    f"<li><i style='background:{e(b['warna'])}'></i><strong>{e(b['tajuk'])}</strong> "
                    f"<span>{e(b['tempoh'] or '')}</span>"
                    + "".join(f"<br><b>{e(nm)}:</b> {e(kw)}" for nm, kw in b["kawasan"]) + "</li>"
                    for b in z["butiran"])
                isi = (f"<ul>{isi}</ul><p class='kecil'>Daerah bertulisan tebal pada peta ialah daerah yang "
                       "disebut dalam amaran MetMalaysia.</p>")
            else:
                isi = f"<p class='tenang'>Tiada amaran cuaca MetMalaysia yang aktif bagi {e(z['nama'])}.</p>"
        else:
            ng = z.get("negeri")
            isi = ""
            if ng:
                suhu = f", {ng[2]}–{ng[3]}°C" if ng[2] is not None and ng[3] is not None else ""
                isi += (f"<p><i class='kt' style='background:{e(ng[4])}'></i><strong>Ramalan negeri:</strong> "
                        f"{e(ng[0])}{' (' + e(ng[1].lower()) + ')' if ng[1] else ''}{e(suhu)}</p>")
            if z.get("daerah"):
                baris = "".join(
                    f"<tr><th scope='row'><i class='kt' style='background:{e(r[1])}'></i>{e(r[0])}</th>"
                    f"<td>{e(r[2])}</td><td>{e(r[3])}</td>"
                    f"<td class='n'>{e(f'{r[4]}–{r[5]}°C' if r[4] is not None and r[5] is not None else '')}</td></tr>"
                    for r in z["daerah"])
                isi += ("<div class='jadual'><table class='stack metz-j'><thead><tr><th>Daerah</th><th>Ramalan</th>"
                        f"<th>Waktu</th><th>Suhu</th></tr></thead><tbody>{baris}</tbody></table></div>")
        bah.append(f"<div class='metz-n' data-n='{e(n)}' hidden><h3>{e(z['nama'])}</h3>"
                   f"<a href='peta-met/{e(z['fail'])}?v={v}' target='_blank' rel='noopener'>"
                   f"<img data-src='peta-met/{e(z['fail'])}?v={v}' width='{z['lebar']}' height='{z['tinggi']}' "
                   f"alt='Peta {e(z['nama'])} dengan nama daerah'></a>{isi}</div>")
    zoom = ("<div class='metz-zoom' hidden><button type='button' class='metz-balik'>&larr; Kembali ke peta penuh</button>"
            + "".join(bah) + "</div>")
    return f"<div class='metz'>{peta}{zoom}</div>"


def bacaan_semasa(s, kini):
    """Bacaan berstatus sah dalam had umur sedia ada sistem (bukan piawaian rasmi JPS)."""
    t = _masa(s.get("masa"))
    bila = _masa(kini)
    return (s.get("paras") is not None and s.get("aras") in ARAS and
            t is not None and bila is not None and
            dt.timedelta(0) <= bila - t <= dt.timedelta(hours=BACAAN_LAMA_JAM))



def pantau_stesen(data, lama):
    """Dua peranan pemantauan bagi satu cerapan: pemulihan dan bacaan aktif.

    Jalankan selepas semua tapisan, tanpa membaca sumber sekali lagi atau
    menukar bacaan. Status di sini mengikut tapisan laman, bukan pengesahan
    keadaan fizikal alat oleh JPS.
    """
    import collections

    def ident(s):
        # ID mentah boleh dikongsi oleh dua stesen (mis. Batu 9 / Batu 20).
        # Nama penuh (termasuk F2) dan daerah dikekalkan bersama kod.
        def norm(v):
            return " ".join(str(v or "").casefold().split())
        d = norm(s.get("daerah"))
        n = norm(s.get("nama_asal") or s.get("nama"))
        if not d or not n:
            return None
        return (norm(s.get("kod")), d, n)

    def indeks(baris):
        kira = collections.Counter(ident(s) for s in baris)
        return ({ident(s): s for s in baris if ident(s) is not None and kira[ident(s)] == 1},
                [s for s in baris if ident(s) is None or kira[ident(s)] > 1])

    def rekod(s):
        return {k: s.get(k) for k in ("kod", "id", "nama", "nama_asal", "daerah",
                                      "paras", "aras", "masa", "sumber")}

    kini = data.get("dikemas_kini")
    sungai = data.get("sungai") or []
    lama = lama if isinstance(lama, dict) else {}
    dahulu, _ = indeks(lama.get("sungai") or [])
    sekarang, kabur = indeks(sungai)
    aktif, tanpa, pulih, baru_tiada, berubah, hilang, ditemui_semula = [], [], [], [], [], [], []
    belum_ditemui, _ = indeks((lama.get("pemantauan_stesen") or {}).get("tidak_ditemui") or [])
    for k, s in sekarang.items():
        r = rekod(s)
        sah = bacaan_semasa(s, kini)
        if not sah:
            # Jangan beri nilai lama/tidak sah kepada pengguna sebagai bacaan semasa.
            r.update(paras=None, aras=None)
        (aktif if sah else tanpa).append(r)
        old = dahulu.get(k)
        pernah_hilang = belum_ditemui.get(k)
        if old is None and pernah_hilang is not None and sah and _masa(lama.get("dikemas_kini")) is not None:
            t, t_lama = _masa(s.get("masa")), _masa(pernah_hilang.get("masa"))
            if t is not None and (t_lama is None or t > t_lama):
                ditemui_semula.append(r | {"masa_sebelum": pernah_hilang.get("masa")})
        if old is None or _masa(lama.get("dikemas_kini")) is None:
            continue
        dahulu_sah = bacaan_semasa(old, lama.get("dikemas_kini"))
        if sah and not dahulu_sah:
            t, t_lama = _masa(s.get("masa")), _masa(old.get("masa"))
            if t is not None and (t_lama is None or t > t_lama):
                pulih.append(r | {"masa_sebelum": old.get("masa")})
        elif dahulu_sah and not sah:
            baru_tiada.append(r | {"masa_sebelum": old.get("masa")})
        elif sah and dahulu_sah and old.get("aras") != s.get("aras"):
            berubah.append(r | {"aras_sebelum": old.get("aras")})
    # Kekalkan rekod stesen yang hilang dalam senarai pantauan (bukan
    # daftar sensor atau jumlah lokasi awam), walaupun hilang beberapa kitaran.
    tunggu = {k: s for k, s in dahulu.items()}
    for k, s in belum_ditemui.items():
        tunggu.setdefault(k, s)
    for k, s in tunggu.items():
        if k not in sekarang and not any(ident(x) == k for x in kabur):
            hilang.append(rekod(s) | {"paras": None, "aras": None})

    # Bilangan lokasi awam berasingan daripada bilangan sensor fizikal.
    lokasi = kumpul_lokasi(sungai, kini)
    lokasi_aktif = sum(bacaan_semasa(x, kini) for x in lokasi)
    data["pemantauan_stesen"] = {
        "masa_semakan": kini,
        "rujukan_sebelum": lama.get("dikemas_kini"),
        "aktif": aktif,
        "tanpa_bacaan": tanpa,
        "identiti_tidak_pasti": [rekod(s) | {"paras": None, "aras": None} for s in kabur],
        "pulih": pulih,
        "baru_tiada": baru_tiada,
        "berubah_status": berubah,
        "tidak_ditemui": hilang,
        "ditemui_semula": ditemui_semula,
        "jumlah_sensor": len(sungai),
        "jumlah_lokasi": len(lokasi),
        "lokasi_aktif": lokasi_aktif,
        "lokasi_tanpa_bacaan": len(lokasi) - lokasi_aktif,
    }
    log(f"Pemantauan stesen: {len(aktif)} sensor aktif, {len(tanpa)} tanpa bacaan sah, "
        f"{len(kabur)} identiti tidak pasti; {len(pulih)} pulih, {len(baru_tiada)} baru tiada bacaan, "
        f"{len(hilang)} tidak ditemui, {len(ditemui_semula)} ditemui semula; "
        f"{lokasi_aktif}/{len(lokasi)} lokasi aktif.")


def jana_html(data, contoh=None):
    kini = data["dikemas_kini"]
    sungai = kumpul_lokasi(data["sungai"], kini=kini)  # satu rekod bagi setiap lokasi (sensor berkembar dikira sekali)
    sej = data.get("sejarah") or {}
    # Tajuk utama merujuk hanya kepada bacaan dengan masa pemerhatian semasa.
    # Lokasi yang luar talian, lapuk atau tanpa masa tidak membuktikan paras normal.
    semasa_sungai = [s for s in sungai if bacaan_semasa(s, kini)]
    kira = {k: sum(1 for s in semasa_sungai if s["aras"] == k) for k in ARAS}
    tanpa_semasa = len(sungai) - len(semasa_sungai)
    # Rekod paparan sahaja: jangan gambarkan bacaan tanpa masa sah sebagai status semasa
    # dalam jadual/peta. Rekod asal data.json tidak diubah di sini.
    for s in sungai:
        if not bacaan_semasa(s, kini):
            s.update(paras=None, aras=None)
        s["kembar"] = [k for k in s.get("kembar", []) if bacaan_semasa(k, kini)]
    # paling teruk dahulu; dalam status sama, yang paling hampir paras bahaya dahulu
    naik = sorted([s for s in semasa_sungai if s["aras"] in ("waspada", "amaran", "bahaya")],
                  key=lambda s: (-ARAS.index(s["aras"]), (s.get("bahaya") or 99) - (s["paras"] or 0), s["nama"]))
    met = data.get("met") or {}
    amaran_met = met.get("amaran") or []
    tahap = next((k for k in ("bahaya", "amaran", "waspada") if kira[k]),
                 "normal" if semasa_sungai else "luar")
    daerah_gagal = data.get("sungai_gagal_daerah") or []
    kelas_hero = "luar" if tahap == "normal" and (tanpa_semasa or daerah_gagal) else tahap

    # --- tajuk utama: dapatan berdasarkan bacaan, bukan jaminan seluruh negeri
    atas = [s for s in naik if s["aras"] == tahap]
    if tahap == "luar":
        tajuk = "Bacaan semasa belum mencukupi"
        pil = "Data semasa tidak mencukupi"
    elif tahap == "normal":
        tajuk = f"{len(semasa_sungai)} lokasi pemantauan sungai mencatat paras normal"
        pil = "Liputan bacaan terhad" if tanpa_semasa or daerah_gagal else "Bacaan stesen semasa"
    elif len(atas) == 1:
        s = atas[0]
        tajuk = f"{s['nama']} pada paras {LABEL[tahap].lower()}"
    else:
        tajuk = f"{_bil(len(atas)).capitalize()} stesen sungai pada paras {LABEL[tahap].lower()}"
    if tahap in ("waspada", "amaran", "bahaya"):
        pil = "Paras " + LABEL[tahap]
    lain = []
    for k in ("amaran", "waspada"):
        if tahap in ARAS and k != tahap and ARAS.index(k) < ARAS.index(tahap) and kira[k]:
            lain.append(f"{_bil(kira[k]).capitalize()} stesen lain pada paras {LABEL[k].lower()}")
    if tahap != "normal" and len(atas) == 1 and atas[0].get("sungai"):
        lain.insert(0, f"{atas[0]['sungai']}, {atas[0]['daerah']}")
    if amaran_met:
        lain.append(f"MetMalaysia mengeluarkan {_bil(len(amaran_met))} amaran cuaca bagi Selangor")
    elif met.get("amaran_ok"):
        lain.append("Tiada amaran cuaca MetMalaysia yang aktif")
    _kini_myt = dt.datetime.fromisoformat(kini).astimezone(MYT)
    pasang_html, pasang_ayat = air_pasang_html(_kini_myt.date(), _kini_myt)
    if pasang_ayat:
        lain.append(pasang_ayat)
    if sungai:
        lain.append(f"{len(semasa_sungai)} daripada {len(sungai)} lokasi dalam rekod mempunyai bacaan sah "
                    f"tidak melebihi {BACAAN_LAMA_JAM} jam; {tanpa_semasa} lokasi tanpa bacaan semasa yang sah")
    else:
        lain.append("Tiada lokasi mempunyai bacaan semasa yang sah")
    if daerah_gagal:
        lain.append("Data tidak lengkap bagi daerah " + ", ".join(daerah_gagal))
    sub = ". ".join(lain) + "."
    utama = atas[0] if atas else None

    # --- skala kiraan
    # hanya tahap yang melebihi paras normal (permintaan Cloud: tanpa Normal dan Luar talian)
    jumlah = max(1, kira["bahaya"] + kira["amaran"] + kira["waspada"])
    skala = "".join(
        f'<li class="{k}"><span>{LABEL[k]}</span><b>{kira[k]}</b>'
        f'<i style="width:{max(2, kira[k] / jumlah * 100) if kira[k] else 0:.1f}%"></i></li>'
        for k in ("bahaya", "amaran", "waspada"))

    # --- daerah
    ikut_daerah = {}
    for s in sungai:
        ikut_daerah.setdefault(s["daerah"] or "Lain-lain", []).append(s)

    # --- peta stesen dan semakan kawasan (koordinat daripada lapisan peta JPS Selangor)
    def _r(v):
        return None if v is None else round(v, 2)
    titik = [{"n": s["nama"], "k": s.get("kod") or "", "s": s.get("sungai") or "", "a": s["aras"] or "luar",
              "p": _r(s["paras"]), "b": _r(s.get("bahaya")), "t": s.get("masa"), "y": round(s["lat"], 5), "x": round(s["lon"], 5),
              **({"k2": [[k["kod"], _r(k["paras"]), k["aras"], k.get("masa")] for k in s["kembar"]]} if s.get("kembar") else {})}
             for s in sungai if s.get("lat") is not None and s.get("lon") is not None]
    hujan_titik = [{"n": h["nama"], "h": h["sejam"], "i": h["hari_ini"], "t": h.get("masa"), **({"k": h["kodp"]} if h.get("kodp") else {}),
                    "y": round(h["lat"], 5), "x": round(h["lon"], 5),
                    **({"l": h["lain"]} if h.get("lain") else {}), **({"d2": 1} if (h.get("sensor") or 1) > 1 else {})}
                   for h in (data.get("hujan_peta") or []) if h.get("sejam") is not None or h.get("hari_ini") is not None]
    siren_titik = [{"n": r["nama"], "s": r["status"], "t": r.get("masa"), "y": round(r["lat"], 5), "x": round(r["lon"], 5)}
                   for r in (data.get("siren") or [])]
    pasang_titik = pasang_peta(_kini_myt.date(), _kini_myt)
    peta_html, peta_js = "", ""
    if titik:
        sumber_siren = ""
        peta_html = f"""<section class="band" id="kawasan">
  <div class="lebar">
    <h2 class="bahagian">Peta dan semakan kawasan anda</h2>
    <p class="intro">Peta stesen paras air, hujan dan siren JPS Selangor{", serta waktu puncak air pasang besar di pantai" if pasang_titik else ""}. Tekan butang di bawah untuk melihat bacaan stesen yang berhampiran dengan lokasi anda.
    Lokasi anda hanya digunakan dalam pelayar ini dan tidak disimpan atau dihantar ke mana-mana. Anda juga boleh menekan mana-mana tempat pada peta untuk memilih lokasi.{sumber_siren}</p>
    <div class="kawasan-alat">
      <button type="button" class="butang" id="kawasan-btn">Semak kawasan saya</button>
      <label for="kawasan-jejari">Jarak semakan</label>
      <select id="kawasan-jejari"><option value="5">5 km</option><option value="10" selected>10 km</option><option value="20">20 km</option></select>
    </div>
    <div id="kawasan-hasil" class="kawasan-hasil" tabindex="-1" aria-live="polite" hidden></div>
    <div id="peta" role="region" aria-label="Peta stesen paras air, hujan dan siren Selangor"></div>
    <ul class="petunjuk" aria-label="Petunjuk peta">
      <li class="kump">Paras air:</li><li><span class="ik lg">{ikon_air(WARNA_STATUS["bahaya"])}</span>Bahaya</li><li><span class="ik lg">{ikon_air(WARNA_STATUS["amaran"], gelap=True)}</span>Amaran</li><li><span class="ik lg">{ikon_air(WARNA_STATUS["waspada"], gelap=True)}</span>Waspada</li>
      <li><span class="ik lg">{ikon_air(WARNA_STATUS["normal"])}</span>Normal</li><li><span class="ik lg">{ikon_air(WARNA_STATUS["luar"])}</span>Tiada bacaan semasa</li>
      <li class="pisah"><span class="ik lg">{ikon_hujan(1)}{ikon_hujan(3)}</span>Hujan (sejam lalu / hari ini): lebih banyak titis, lebih lebat dalam sejam lalu; awan tanpa titis bermaksud jumlah hari ini positif (sejam lalu 0 mm atau tiada bacaan).</li>{'<li><span class="ik lg">' + ikon_siren(WARNA_STATUS["amaran"], True) + ikon_siren(WARNA_STATUS["bahaya"], True) + '</span>Siren (jingga: Amaran, merah: Bahaya)</li>' if siren_titik else ''}{'<li><span class="pin-pasang lg"><svg viewBox="0 0 20 12" aria-hidden="true"><path d="M1 8c3-4 5-4 8 0s5 4 9 0M1 4c3-4 5-4 8 0s5 4 9 0"/></svg></span>Air pasang besar (waktu puncak ramalan)</li>' if pasang_titik else ''}
    </ul>
  </div>
</section>"""
        peta_data = {"sungai": titik, "hujan": hujan_titik, "siren": siren_titik, "sirenLabel": SIREN_LABEL, "pasang": pasang_titik}
        peta_js = ("<script src='https://unpkg.com/leaflet@1.9.4/dist/leaflet.js'></script><script>window.__PETA="
                   + json.dumps(peta_data, ensure_ascii=False).replace("</", "<\\/") + ";</script><script>" + PETA_JS + "</script>")

    # --- amaran dan ramalan MET
    if amaran_met:
        met_amaran = "".join(
            f"<article class='met-amaran'><h3>{e(a['tajuk'])}</h3>"
            f"<p class='kecil'>Berkuat kuasa{' dari pukul ' + e(_masa_penuh(a['mula'], kini)) if a.get('mula') else ''}"
            f"{' hingga pukul ' + e(_masa_penuh(a['tamat'], kini)) if a.get('tamat') else ''}</p>"
            f"{('<p>' + e(a['teks'][:500]) + '</p>') if a.get('teks') else ''}</article>" for a in amaran_met)
    elif met.get("amaran_ok"):
        met_amaran = "<p class='tenang'>Tiada amaran cuaca MetMalaysia yang aktif bagi Selangor.</p>"
    else:
        met_amaran = "<p class='kecil'>Amaran MetMalaysia tidak dapat diperoleh semasa kemas kini ini.</p>"
    kad_peta = met.get("peta") or {}
    if isinstance(kad_peta, dict) and kad_peta:
        v = urllib.parse.quote(str(kini)[:16])
        tab, panel = [], []
        for k, nama in (("amaran", "Amaran aktif"), ("ramalan", "Ramalan")):
            x = kad_peta.get(k)
            if not x:
                continue
            if k == "amaran":
                def _kaw(p):
                    if p.get("selangor"):
                        return (f"<br><b>Selangor:</b> {e(p['selangor'])}"
                                + (f"<br><span>Juga di: {e(p['lain'])}</span>" if p.get("lain") else ""))
                    return f"<br><span>Kawasan: {e(p['lain'])}</span>" if p.get("lain") else ""
                pt = "".join(f"<li><i style='background:{e(p['warna'])}'></i><strong>{e(p['tajuk'])}</strong> "
                             f"<span>{e(p.get('tempoh') or '')}</span>{_kaw(p)}</li>" for p in x["petunjuk"])
                alt = "Peta amaran cuaca MetMalaysia: " + "; ".join(p["tajuk"] for p in x["petunjuk"])
            else:
                nama = "Ramalan " + x["tarikh"]
                pt = "".join(f"<li><i style='background:{e(p['warna'])}'></i><strong>{e(p['tajuk'])}:</strong> "
                             f"<span>{e(p['negeri'])}</span></li>" for p in x["petunjuk"])
                alt = "Peta ramalan cuaca negeri MetMalaysia, " + x["tarikh"]
            pilih = " checked" if not tab else ""
            tab.append(f"<input type='radio' name='metp' id='metp-{k}'{pilih}><label for='metp-{k}'>{e(nama)}</label>")
            zm = x.get("zoom") or {}
            if zm.get("klik") and zm.get("negeri"):
                panel.append(f"<div class='metp-{k}'>{_met_zoom(k, x, zm, v, alt, pt)}</div>")
            else:
                panel.append(f"<div class='metp-{k}'><a href='peta-met/{x['fail']}?v={v}' target='_blank' rel='noopener'>"
                             f"<img src='peta-met/{x['fail']}?v={v}' width='{x['lebar']}' height='{x['tinggi']}' "
                             f"loading='lazy' alt='{e(alt)}'></a><ul>{pt}</ul></div>")
        met_peta = (f"<div class='met-peta'>{''.join(tab)}{''.join(panel)}</div>") if tab else ""
    else:
        met_peta = ""
    ramalan = met.get("ramalan") or []
    if ramalan:
        def sel(v):
            return f'<svg class="ikon"><use href="#i-{_ikon(v)}"/></svg>' if v else ""
        ada_bahagian = any(r.get("pagi") or r.get("petang") or r.get("malam") for r in ramalan)
        baris = []
        for r in ramalan:
            suhu = f"{r['min']}–{r['maks']}°C" if r.get("min") is not None and r.get("maks") is not None else ""
            if ada_bahagian:
                bah = "".join(f"<td>{sel(r.get(b))}<span>{e(r.get(b) or '-')}</span></td>" for b in ("pagi", "petang", "malam"))
            else:
                bah = f"<td>{sel(r['ringkas'])}<span>{e(r['ringkas'] or '-')}</span></td><td>{e(r.get('bila') or '')}</td>"
            baris.append(f"<tr><th scope='row'>{e(r['daerah'])}</th>{bah}<td class='n'>{e(suhu)}</td></tr>")
        kepala = ("<th>Pagi</th><th>Petang</th><th>Malam</th>" if ada_bahagian else "<th>Ramalan</th><th>Waktu</th>")
        met_ramalan = (f"<div class='jadual'><table class='stack ramalan'><thead><tr><th>Daerah</th>{kepala}<th>Suhu</th></tr></thead>"
                       f"<tbody>{''.join(baris)}</tbody></table></div>"
                       "<p class='kecil'>Ramalan ialah jangkaan untuk hari ini, bukan hujan yang sedang turun.</p>")
    else:
        met_ramalan = "<p class='kecil'>Ramalan MetMalaysia tidak dapat diperoleh semasa kemas kini ini.</p>"

    # --- hujan
    hujan = data.get("hujan")
    if data.get("hujan_nota"):
        hujan_html = f"<p class='tenang'>{e(data['hujan_nota'])}</p>"
    elif hujan is None:
        hujan_html = "<p class='kecil'>Data hujan tidak dapat diperoleh semasa kemas kini ini.</p>"
    else:
        semasa = [h for h in hujan if h["sejam"] is not None]
        ada = sorted([h for h in semasa if h["sejam"] > 0], key=lambda h: -h["sejam"])
        lebat = [h for h in ada if h["sejam"] >= HUJAN_LEBAT_MM]
        if ada:
            puncak = max(HUJAN_LEBAT_MM * 1.25, ada[0]["sejam"])
            bar = "".join(
                f"<li class='{'lebat' if h['sejam'] >= HUJAN_LEBAT_MM else ''}'><span class='nm'>{e(h['nama'])}"
                f"<small>{e(h['daerah'])}{' · kod ' + e(kod_hujan(h)) if kod_hujan(h) else ''}{''.join(' · stesen kedua: ' + e(x) for x in _kedua_hujan(h))}</small></span><span class='br'><i style='width:{h['sejam'] / puncak * 100:.1f}%'></i></span>"
                f"<b>{h['sejam']:.1f} mm</b></li>" for h in ada[:15])
            hujan_html = (f"<p class='ringkas'><strong>{len(ada)}</strong> daripada {len(semasa)} stesen mencatatkan hujan dalam sejam yang lalu"
                          f"{'; <strong>' + str(len(lebat)) + '</strong> stesen mencatatkan hujan lebat (31 mm atau lebih)' if lebat else ''}.</p>"
                          f"<ol class='hujan' style='--had:{HUJAN_LEBAT_MM / puncak * 100:.1f}%'>{bar}</ol>"
                          f"<p class='kecil'>Garis putus-putus menandakan 31 mm sejam, iaitu had hujan lebat."
                          f"{' Senarai ini menunjukkan 15 stesen dengan bacaan tertinggi.' if len(ada) > 15 else ''}</p>")
        elif semasa:
            hujan_html = f"<p class='tenang'>Tiada hujan dicatatkan dalam sejam yang lalu di {len(semasa)} stesen dengan bacaan semasa.</p>"
        else:
            hujan_html = "<p class='kecil'>Tiada bacaan hujan semasa yang sah. Keadaan hujan tidak dapat ditentukan.</p>"

    # --- PPS: data JKM tidak tersedia bukan 0 PPS; semak masa sumber.
    from jkm_pps import render as render_jkm, render_national
    pps_html = "<h3>Selangor – PPS dalam rekod JKM</h3>" + render_jkm(data.get("pps"), data.get("pps_info"), kini, data.get("pps_nasional"), data.get("pps_nasional_info"))
    pps_html += render_national(data.get("pps_nasional"), data.get("pps_nasional_info"), kini)

    # --- stesen mengikut daerah (permintaan Cloud 24 Dis 2026: satukan Semua stesen, Stesen pada paras normal
    # dan Status mengikut daerah). Satu bahagian lipat bagi setiap daerah; daerah terjejas disusun dahulu; semua daerah tertutup sehingga ditekan.
    TAHAP3 = ("bahaya", "amaran", "waspada")
    def _baki(s):
        return (s.get("bahaya") or 99) - (s["paras"] or 0)
    def _n(v):
        return "–" if v is None else f"{v:.2f}"
    def _jarak(s):
        if s["paras"] is None or s.get("bahaya") is None:
            return "–"
        b = round(s["bahaya"] - s["paras"], 2)
        if b > 0:
            return f"<span aria-label='{b:.2f} meter di bawah paras bahaya'><span class='arah bawah' aria-hidden='true'>▼</span> {b:.2f}</span>"
        if b == 0:
            return "<span aria-label='pada paras bahaya'>= 0.00</span>"
        return f"<span aria-label='{-b:.2f} meter melepasi paras bahaya'><span class='arah atas' aria-hidden='true'>▲</span> {-b:.2f}</span>"
    def _rasmi(s):
        w, a, b = s.get("waspada"), s.get("amaran"), s.get("bahaya")
        if w is None and a is None and b is None:
            return "–"
        return (f"<span aria-label='waspada {_n(w)}, amaran {_n(a)}, bahaya {_n(b)} meter'>"
                f"{_n(w)} · {_n(a)} · <b>{_n(b)}</b></span>")
    def _baris(s):
        return (f"<tr class='r-{s['aras']}'><th scope='row'><strong>{e(s['nama'])}</strong>"
                f"{('<span class=kecil>' + e(_lokasi(s, False)) + '</span>') if _lokasi(s, False) else ''}"
                f"{''.join('<span class=\'kecil kembar\'>Sensor kedua: ' + e(x) + '</span>' for x in _ayat_kembar(s, kini))}</th>"
                f"<td><span class='titik {s['aras']}'></span>{LABEL[s['aras']]}</td>"
                f"<td class='n paras'>{_n(s['paras'])}</td><td class='n rasmi'>{_rasmi(s)}</td>"
                f"<td class='n'>{_jarak(s)}</td><td class='n'>{e(_masa_penuh(s['masa'], kini))}"
                f"{'<span class=kecil>JPS Malaysia</span>' if s.get('sumber') == 'pib' else ''}</td></tr>")
    KEPALA = ("<colgroup><col class='c-st'><col class='c-ss'><col class='c-n'><col class='c-r'><col class='c-j'><col class='c-ms'></colgroup><thead><tr>"
              "<th scope='col'><span class='h1'>Stesen</span></th><th scope='col'><span class='h1'>Status</span></th>"
              "<th scope='col' class='n'><span class='h1'>Paras air</span> <span class='u'>(m)</span></th>"
              "<th scope='col' class='n'><span class='h1'>Paras rasmi</span> <span class='u'>waspada · amaran · bahaya (m)</span></th>"
              "<th scope='col' class='n'><span class='h1'>Jarak ke bahaya</span> <span class='u'>(m)</span></th>"
              "<th scope='col' class='n'><span class='h1'>Masa bacaan</span></th></tr></thead>")
    def _tahap_d(ss):
        return next((k for k in TAHAP3 if any(x["aras"] == k for x in ss)), "normal" if ss else "luar")
    def _susun_d(d):
        ss = [x for x in ikut_daerah.get(d, []) if x["aras"]]
        naik_d = [x for x in ss if x["aras"] in TAHAP3]
        return (tuple(-sum(1 for x in naik_d if x["aras"] == k) for k in TAHAP3)
                + (min((_baki(x) for x in naik_d), default=99), d))
    semua_d = sorted(set(DAERAH_SELANGOR) | set(ikut_daerah), key=_susun_d)
    lipat, ringkas_naik, ringkas_normal, tiada = [], {k: [] for k in TAHAP3}, [], []
    for d in semua_d:
        semua_st = ikut_daerah.get(d, [])
        ss = sorted((x for x in semua_st if x["aras"]),
                    key=lambda x: (-ARAS.index(x["aras"]), _baki(x), x["nama"]))
        luar = len(semua_st) - len(ss)
        if not ss:
            tiada.append(d)
            continue
        t = _tahap_d(ss)
        (ringkas_naik[t] if t in TAHAP3 else ringkas_normal).append(d)
        kira_d = [f"{sum(1 for x in ss if x['aras'] == k)} {LABEL[k].lower()}" for k in ARAS[::-1]
                  if any(x["aras"] == k for x in ss)]
        dekat = ""
        if t in TAHAP3:
            x = ss[0]
            j = round(_baki(x), 2)
            dekat = (f"<span class='nd-dekat'>{e(x['nama'])}: "
                     + (f"{j:.2f} m di bawah paras bahaya" if j > 0 else
                        "pada paras bahaya" if j == 0 else f"{-j:.2f} m melepasi paras bahaya") + "</span>")
        lipat.append(
            f"<details class='nd {t}' id='d-{_slug(d)}'><summary>"
            f"<span class='nd-tahap {t}'>{LABEL[t]}</span><span class='nd-nama'>{e(d)}</span>"
            f"<span class='kecil'>{len(ss)} lokasi dengan bacaan semasa: {', '.join(kira_d)}"
            f"{'; ' + str(luar) + ' tanpa bacaan semasa' if luar else ''}</span>{dekat}</summary>"
            f"<div class='jadual'><table class='stack semua'><caption class='sr'>Stesen paras air JPS Selangor di daerah {e(d)}</caption>"
            + KEPALA + "<tbody>" + "".join(_baris(x) for x in ss) + "</tbody></table></div></details>")
    bhg = []
    for k in TAHAP3:
        if ringkas_naik[k]:
            bhg.append(f"<span class='titik {k}'></span><b>{LABEL[k]}:</b> {e(', '.join(ringkas_naik[k]))}")
    if ringkas_normal:
        bhg.append(f"<span class='titik normal'></span><b>Normal (bacaan sah sahaja):</b> {e(', '.join(ringkas_normal))}")
    if tiada:
        kosong = "Tiada dalam data contoh" if contoh else "Tiada data"
        bhg.append(f"<span class='titik'></span><b>{kosong}:</b> {e(', '.join(tiada))}")
    daerah_html = (("<ul class='d-ringkas' aria-label='Status tertinggi setiap daerah'>"
                    + "".join(f"<li>{x}</li>" for x in bhg) + "</ul>") if bhg else "") + "".join(lipat)

    ralat = ""
    # Nota sumber tidak menyatakan kelemahan laman (permintaan Cloud 24 Dis 2026); masa bacaan setiap stesen kekal.
    if any(s.get("sumber") == "pib" for s in data.get("sungai") or []):
        ralat = ("<p class='nota-sumber'>Bagi setiap stesen, laman ini memaparkan bacaan paras air yang paling baharu "
                 "antara portal JPS Selangor dan portal banjir JPS Malaysia, dinilai dengan paras waspada, amaran dan "
                 "bahaya JPS Selangor. Masa bacaan setiap stesen ditunjukkan.</p>")

    kad = "".join(_kad_stesen(s, kini, sej) for s in naik) or (
        "<p class='tenang'>Tiada bacaan semasa yang sah untuk menilai paras sungai.</p>" if not semasa_sungai else
        "<p class='tenang'>Tiada bacaan melebihi paras normal dalam kalangan lokasi dengan data semasa.</p>")
    pengesahan = []
    for s in data.get("sungai") or []:
        k = _kunci(s)
        if bacaan_semasa(s, kini):
            continue
        beku = (data.get("beku") or {}).get(k) or {}
        tahan = (data.get("tahan") or {}).get(k) or {}
        p = tahan.get("p") if tahan else beku.get("p") if beku.get("t") else None
        if p is not None and s.get("amaran") is not None and p >= s["amaran"]:
            masa = tahan.get("m") or s.get("masa")
            masa_teks = ("pada " + e(_masa_penuh(masa, kini)) if _masa(masa) is not None
                         else "(masa cerapan tidak tersedia)")
            pengesahan.append(f"<li><strong>{e(s['nama'])}</strong> ({e(s.get('daerah') or '')}): "
                               f"rekod terdahulu {_m(p)} {masa_teks}; "
                               f"{'lonjakan meragukan' if tahan else 'bacaan tidak berubah'}. "
                               "Bukan bacaan semasa atau amaran aktif.</li>")
    nota_pengesahan = ("<aside class='nota-sumber'><h3>Data dalam pengesahan</h3>"
                       "<p>Rekod ini melepasi ambang Amaran tetapi belum boleh digunakan sebagai cerapan semasa. "
                       "Rujuk JPS untuk pengesahan.</p><ul>" + "".join(pengesahan) + "</ul></aside>"
                       if pengesahan else "")
    panduan = "".join(
        f"<article class='panduan {k}{' kini' if k == tahap else ''}'><h3><span class='titik {k}'></span>{t}</h3><p>{e(m)}</p>"
        f"<ul>{''.join('<li>' + e(x) + '</li>' for x in senarai)}</ul></article>" for k, t, m, senarai in PANDUAN)
    contoh_html = f"<p class='contoh'>{e(contoh)}</p>" if contoh else ""
    nota_sumber = (" dan <a href=\"https://publicinfobanjir.water.gov.my/?lang=en\">JPS Malaysia (publicinfobanjir)</a>, "
                   "bacaan paling baharu bagi setiap stesen" if any(x.get("sumber") == "pib" for x in data.get("sungai") or []) else "")
    teks_putih = tahap in ("bahaya", "normal")

    return f"""<!DOCTYPE html>
<html lang="ms">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<noscript><meta http-equiv="refresh" content="300"></noscript>
<title>Pantau Banjir Selangor</title>
<meta name="claude:search" content="Laman pemantauan banjir Selangor dalam bahasa Melayu, gaya laman amaran banjir kerajaan UK dan AS. Jalur status berwarna di atas, kad stesen, senarai stesen mengikut daerah dengan tolok paras air berbanding dengan paras waspada, amaran dan bahaya rasmi, amaran dan ramalan MetMalaysia, hujan dalam sejam yang lalu, PPS dan panduan tindakan.">
<meta name="description" content="Paras air sungai, hujan, amaran MetMalaysia dan PPS di Selangor, dikemas kini setiap 30 minit daripada sumber rasmi.">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Public+Sans:wght@400;600;800&display=swap" rel="stylesheet">
{'<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">' if titik else ''}
<style>
:root{{color-scheme:light dark;--bg:light-dark(#fff,#111314);--alt:light-dark(#f3f2f1,#1b1e20);--ink:light-dark(#0b0c0c,#eef0f1);
--lembut:light-dark(#505a5f,#a9b2b7);--garis:light-dark(#b1b4b6,#3a4044);--biru:light-dark(#1d70b8,#7cb7ec);
--bahaya:#d4351c;--amaran:#f47738;--waspada:#ffdd00;--normal:#00703c;--luar:#8a9499;
--t-merah:light-dark(#d4351c,#ff7b6b);--t-hijau:light-dark(#00703c,#5fd08f);--kotak:light-dark(#0b0c0c,#3a4044)}}
:root[data-theme=light]{{color-scheme:light}}:root[data-theme=dark]{{color-scheme:dark}}
*{{box-sizing:border-box;min-width:0}}
body{{margin:0;background:var(--bg);color:var(--ink);font:17px/1.5 "Public Sans",system-ui,"Segoe UI",Arial,sans-serif;overflow-x:clip}}
a{{color:var(--biru)}}a:focus-visible,summary:focus-visible{{outline:3px solid #ffdd00;outline-offset:2px;background:#ffdd00;color:#0b0c0c}}
.band{{padding-block:clamp(24px,4vw,56px);padding-left:max(5vw,16px);padding-right:max(5vw,16px)}}
.lebar{{max-width:1240px;margin:0 auto}}
.top{{background:light-dark(#0b0c0c,#050606);color:#fff;padding:14px max(5vw,16px) 0}}
.top .lebar{{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px 24px;padding-bottom:12px;border-bottom:8px solid var(--biru)}}
.jenama{{display:flex;align-items:center;gap:10px;font-weight:800;font-size:22px;color:#fff;text-decoration:none}}
.jenama svg{{flex:none;width:34px;height:34px}}.top p{{margin:0;color:#d5dadc;font-size:15px}}.top p b{{color:#fff}}
nav.scroll{{display:flex;gap:4px 22px;overflow-x:auto;max-width:1240px;margin:0 auto;padding:10px 0 12px;font-size:15px}}
nav.scroll a{{flex:none;color:#fff;text-decoration:none;font-weight:600;padding:4px 0}}nav.scroll a:hover{{text-decoration:underline}}
.hero{{background:var(--h);color:var(--ht)}}
.hero.bahaya{{--h:var(--bahaya);--ht:#fff}}.hero.amaran{{--h:var(--amaran);--ht:#0b0c0c}}.hero.waspada{{--h:var(--waspada);--ht:#0b0c0c}}.hero.normal{{--h:var(--normal);--ht:#fff}}.hero.luar{{--h:#505a5f;--ht:#fff}}
.hero .lebar{{display:grid;grid-template-columns:minmax(0,1.25fr) minmax(0,1fr);gap:clamp(20px,4vw,56px);align-items:start}}
.pil{{display:inline-block;background:#0b0c0c;color:#fff;font-weight:800;padding:4px 12px;font-size:15px}}
.hero h1{{overflow-wrap:break-word;font-size:clamp(30px,5vw,52px);line-height:1.05;margin:14px 0 12px;font-weight:800;letter-spacing:-.01em}}
.hero .sub{{font-size:clamp(18px,2vw,21px);margin:0 0 18px;max-width:38em}}
.kecemasan{{display:flex;gap:14px;align-items:center;width:fit-content;max-width:100%;background:#0b0c0c;color:#fff;padding:12px 16px;margin:0;font-weight:600;line-height:1.35}}
.kecemasan b{{flex:none;font-size:30px;line-height:1;padding-right:14px;border-right:2px solid #ffffff55}}
.utama{{background:var(--bg);color:var(--ink);padding:18px 20px;border:4px solid #0b0c0c}}
.utama .paras-besar{{font-size:clamp(44px,7vw,72px);font-weight:800;line-height:1}}
.utama h2{{margin:6px 0 2px;font-size:20px}}.utama .tolok{{margin-inline:0}}.utama p{{margin:4px 0}}
.skala{{list-style:none;margin:14px 0 0;padding:14px 20px;display:grid;gap:6px;background:var(--bg);color:var(--ink);border:4px solid #0b0c0c}}
.skala li{{display:grid;grid-template-columns:8.5em 2.5em minmax(0,1fr);align-items:center;gap:10px;font-weight:600}}
.skala b{{text-align:right;font-size:20px}}.skala i{{display:block;height:14px;background:currentColor;min-width:0}}
.skala .bahaya i{{color:var(--bahaya)}}.skala .amaran i{{color:var(--amaran)}}.skala .waspada i{{color:var(--waspada)}}.skala .normal i{{color:var(--normal)}}.skala .luar i{{color:var(--luar)}}
.contoh{{background:#1d70b8;color:#fff;margin:0;padding:12px max(5vw,16px);font-weight:600}}
.ralat,.basi{{background:#fff7bf;color:#0b0c0c;border-left:10px solid #0b0c0c;padding:12px 16px;margin:0 0 16px;font-weight:600}}
.nota-sumber{{color:inherit;opacity:.85;font-size:.95em;margin:0 0 16px}}
section.alt{{background:var(--alt)}}
h2.bahagian{{font-size:clamp(26px,3vw,36px);line-height:1.1;margin:0 0 6px;font-weight:800}}
.intro{{margin:0 0 22px;color:var(--lembut);max-width:46em}}
#peta{{height:min(62vh,520px);margin-bottom:18px;border:1px solid var(--garis)}}
.butang{{display:inline-block;background:#00703c;color:#fff;border:0;box-shadow:0 2px 0 #002d18;padding:10px 18px;font:inherit;font-weight:700;cursor:pointer;text-decoration:none;min-height:44px}}
.butang:hover{{background:#005a30}}.butang:disabled{{opacity:.7;cursor:progress}}.butang:focus-visible{{outline:3px solid #ffdd00;outline-offset:0;box-shadow:0 -2px #ffdd00,0 4px #0b0c0c}}
.butang.putih{{background:#fff;color:#0b0c0c;box-shadow:0 2px 0 #0b0c0c}}.butang.putih:hover{{background:#f3f2f1}}
.ke-kawasan{{margin:0 0 14px}}
.kawasan-alat{{display:flex;flex-wrap:wrap;align-items:center;gap:10px 14px;margin:0 0 16px}}
.kawasan-alat label{{font-weight:600}}.kawasan-alat select{{font:inherit;padding:8px 10px;min-height:44px;background:var(--bg);color:var(--ink);border:2px solid var(--ink)}}
.kawasan-hasil{{margin:0 0 18px;padding:16px 18px;border:2px solid var(--garis);background:var(--bg);outline:none}}
.kawasan-hasil .kawasan-kotak{{border-left:10px solid var(--k,var(--normal));padding:2px 0 2px 14px;margin-bottom:14px}}
.kawasan-hasil.bahaya{{--k:var(--bahaya)}}.kawasan-hasil.amaran{{--k:var(--amaran)}}.kawasan-hasil.waspada{{--k:var(--waspada)}}.kawasan-hasil.normal{{--k:var(--normal)}}.kawasan-hasil.luar{{--k:var(--luar)}}
.kawasan-hasil h3{{margin:0 0 6px;font-size:clamp(19px,2.2vw,24px);line-height:1.25}}.kawasan-hasil p{{margin:4px 0}}
.kawasan-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,260px),1fr));gap:12px 24px}}
.kawasan-senarai h4{{margin:0 0 6px;font-size:17px}}.kawasan-senarai ul{{list-style:none;margin:0;padding:0}}
.kawasan-senarai li{{padding:6px 0;border-top:1px solid var(--garis);overflow-wrap:anywhere}}.kawasan-senarai li .kecil{{display:block;margin-left:20px}}
.kawasan-hasil .penafian{{margin-top:12px}}
.petunjuk{{list-style:none;display:flex;flex-wrap:wrap;gap:6px 18px;margin:-8px 0 0;padding:0;font-size:15px}}.petunjuk li{{display:flex;align-items:center}}
.ik{{background:none;border:0}}.ik .ik-svg{{display:block;overflow:visible;filter:drop-shadow(0 1px 1px rgba(0,0,0,.4))}}
.ik.lg{{display:inline-flex;gap:2px;flex:0 0 auto;margin:0 8px 0 0;vertical-align:middle}}.ik.lg .ik-svg{{filter:none}}
.petunjuk li.kump{{font-weight:700}}.petunjuk li.pisah{{margin-left:6px}}
.leaflet-control-layers label .ik{{display:inline-flex;vertical-align:-4px;margin:0 4px 0 2px}}.leaflet-control-layers label .ik .ik-svg{{filter:none}}
.pin-pasang{{display:flex;align-items:center;gap:4px;width:auto!important;height:auto!important;white-space:nowrap;background:#fff;color:#003078;border:2px solid #1d70b8;border-radius:12px;padding:1px 7px 1px 5px;font-weight:700;font-size:12px;line-height:18px;box-shadow:0 1px 3px rgba(0,0,0,.35);cursor:pointer}}
.pin-pasang svg{{width:16px;height:10px;flex:none;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round}}
.pin-pasang.kini{{background:#1d70b8;color:#fff;border-color:#003078;animation:pasang-denyut 1.6s ease-in-out infinite}}
@keyframes pasang-denyut{{0%,100%{{box-shadow:0 0 0 0 rgba(29,112,184,.6)}}50%{{box-shadow:0 0 0 7px rgba(29,112,184,0)}}}}
@media(prefers-reduced-motion:reduce){{.pin-pasang.kini{{animation:none}}}}
.pin-pasang.lg{{display:inline-flex;flex:0 0 auto;padding:2px 5px;margin:0 8px 0 0;box-shadow:none;cursor:default}}
.popup .pasang-senarai{{margin:6px 0 4px;padding:0;list-style:none;font-variant-numeric:tabular-nums}}.popup .pasang-senarai li{{padding:2px 0;border-top:1px solid #ddd}}
.popup .kecil{{font-size:12px;color:#505a5f;margin-top:4px}}.popup a{{display:inline-block;margin-top:4px}}
.pin-saya{{background:#1d70b8;border:3px solid #fff;border-radius:50%;box-shadow:0 0 0 2px #1d70b8}}
.leaflet-container .popup strong{{display:block;margin-bottom:2px}}.leaflet-container{{font:inherit;font-size:14px}}
.leaflet-control-layers{{color:#0b0c0c}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,300px),1fr));gap:14px}}
.stesen{{background:var(--bg);border:1px solid var(--garis);display:flex;flex-direction:column}}
.stesen header{{display:flex;justify-content:space-between;align-items:center;padding:10px 14px;background:var(--luar);color:#0b0c0c}}
.stesen.bahaya header{{background:var(--bahaya);color:#fff}}.stesen.amaran header{{background:var(--amaran)}}.stesen.waspada header{{background:var(--waspada)}}
.stesen .label{{font-weight:800;text-transform:uppercase;font-size:15px}}.stesen .paras{{flex:none;font-weight:800;font-size:26px}}
.stesen h3{{margin:12px 14px 0;font-size:20px;line-height:1.2}}.stesen p{{margin:4px 14px}}
.lokasi{{color:var(--lembut);font-size:15px}}.kembar{{font-size:15px;color:var(--lembut);border-left:3px solid var(--garis,#b1b4b6);padding-left:8px}}span.kembar{{display:block;border:0;padding:0}}.jarak{{font-size:16px}}
.masa{{color:var(--lembut);font-size:14px;margin-top:auto!important;padding:10px 0 14px}}
.trend{{font-weight:600}}.trend.naik{{color:var(--t-merah)}}.trend.turun{{color:var(--t-hijau)}}
.trend.naik::before{{content:"▲ "}}.trend.turun::before{{content:"▼ "}}
.tolok{{position:relative;height:22px;margin:18px 14px 10px}}
.tolok-label{{list-style:none;display:flex;flex-wrap:wrap;gap:4px 14px;margin:0 14px 12px;padding:0;font-size:13px;color:var(--lembut)}}.utama .tolok-label{{margin-inline:0}}
.tolok-label li{{display:flex;align-items:center;gap:5px;white-space:nowrap}}.tolok-label strong{{color:var(--ink)}}
.tolok-label .titik{{width:10px;height:10px;margin:0;border-radius:2px}}
.tolok i{{position:absolute;top:0;bottom:0}}.tolok .z-tiada{{background:light-dark(#dee0e2,#2c3235)}}.tolok .z-normal{{background:light-dark(#00703c33,#00703c66)}}.tolok .z-waspada{{background:#ffdd0099}}.tolok .z-amaran{{background:#f4773899}}.tolok .z-bahaya{{background:#d4351c99}}
.tolok b{{position:absolute;top:-3px;bottom:-3px;width:2px;background:var(--ink);transform:translateX(-1px)}}
.tolok em{{position:absolute;top:-7px;width:0;height:0;border:8px solid transparent;border-top:11px solid var(--ink);transform:translateX(-8px)}}
.tolok em::after{{content:"";position:absolute;left:-1.5px;top:9px;width:3px;height:22px;background:var(--ink)}}
.graf{{margin:8px 14px 0}}.graf svg{{width:100%;height:80px;display:block;background:var(--alt)}}
.graf polyline{{fill:none;stroke:var(--ink);stroke-width:2.5;vector-effect:non-scaling-stroke}}
.graf line{{stroke-width:1.5;stroke-dasharray:5 4;vector-effect:non-scaling-stroke}}.graf .g-waspada{{stroke:light-dark(#b39b00,#ffdd00)}}.graf .g-amaran{{stroke:var(--amaran)}}.graf .g-bahaya{{stroke:var(--bahaya)}}
.graf figcaption{{display:flex;justify-content:space-between;font-size:13px;color:var(--lembut)}}
.graf figcaption:has(.graf-jurang){{flex-wrap:wrap}}.graf-jurang{{flex:0 0 100%}}
.dua{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr));gap:clamp(20px,4vw,48px)}}
h3.kecil-tajuk{{font-size:20px;margin:0 0 10px}}
.pasang{{border-left:10px solid #1d70b8;background:var(--bg);padding:12px 16px;margin-bottom:12px}}.pasang h3{{margin:0 0 6px}}.pasang ul{{margin:8px 0;padding-left:20px}}.pasang p{{margin:6px 0}}
.pasang-jadual{{font-variant-numeric:tabular-nums;margin:8px 0;font-size:15px}}.pasang-jadual th,.pasang-jadual td{{padding:6px 8px 6px 0;vertical-align:top;text-align:left;white-space:nowrap}}.pasang-jadual thead th{{font-size:13px;color:var(--lembut);font-weight:600;white-space:normal}}.pasang-sumber summary{{cursor:pointer;color:var(--lembut);font-size:15px}}.pasang-jadual .lepas{{color:var(--lembut)}}.pasang-jadual .kini{{font-weight:800}}.pasang-jadual tr.hariini th{{font-weight:800}}.pasang ul.kecil{{font-size:14px}}
.met-peta{{margin:0 0 16px}}.met-peta input{{position:absolute;opacity:0}}.met-peta label{{display:inline-block;padding:6px 12px;margin:0 6px 8px 0;border:2px solid var(--ink);font-weight:700;font-size:15px;cursor:pointer}}.met-peta input:checked+label{{background:var(--ink);color:var(--bg)}}.met-peta input:focus-visible+label{{outline:3px solid #fd0}}.met-peta>div{{display:none}}#metp-amaran:checked~.metp-amaran,#metp-ramalan:checked~.metp-ramalan{{display:block}}.met-peta a{{display:block;border:1px solid var(--garis);max-width:100%}}.met-peta img{{display:block;width:100%;height:auto;max-height:360px;object-fit:contain;background:#d6e8f5}}.met-peta ul{{list-style:none;margin:8px 0 0;padding:0;font-size:14px;line-height:1.4}}.met-peta li{{margin:3px 0}}.met-peta li i{{display:inline-block;width:12px;height:12px;margin-right:6px;vertical-align:-1px;border:1px solid var(--garis)}}.met-peta li span{{color:var(--lembut)}}{METZ_CSS}
.met-amaran{{border-left:10px solid var(--amaran);background:var(--bg);padding:12px 16px;margin-bottom:12px}}.met-amaran h3{{margin:0 0 4px}}
.tenang{{border-left:10px solid var(--normal);background:var(--bg);padding:12px 16px;margin:0 0 14px;font-weight:600}}
.jadual{{overflow-x:auto}}table{{border-collapse:collapse;width:100%;font-size:16px}}
th,td{{text-align:left;padding:10px 8px;border-bottom:1px solid var(--garis);vertical-align:top}}thead th{{font-weight:800}}
td.n{{text-align:right;white-space:nowrap}}
.sr{{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}}
table.semua{{table-layout:fixed;min-width:760px;background:var(--bg);font-variant-numeric:tabular-nums}}
.semua .c-st{{width:28%}}.semua .c-ss{{width:11%}}.semua .c-n{{width:10%}}.semua .c-r{{width:21%}}.semua .c-j{{width:14%}}.semua .c-ms{{width:16%}}.semua td.rasmi{{white-space:nowrap}}.semua thead th .u{{white-space:normal}}.semua thead th .h1{{display:block;white-space:nowrap}}.semua thead th .u{{display:block;font-weight:400;color:var(--lembut);margin-top:2px}}
.semua thead th{{position:sticky;top:0;background:var(--bg);font-size:14px;line-height:1.25;vertical-align:top;border-bottom:2px solid var(--ink)}}
.semua th.n{{text-align:right}}.semua tbody th{{font-weight:400}}.semua tbody th strong{{display:block}}.semua tbody th .kecil{{display:block}}
.semua td,.semua tbody th{{padding:10px 10px}}.semua td.paras{{font-weight:800}}.arah{{font-size:.85em;margin-right:2px}}.arah.bawah{{color:var(--t-hijau)}}.arah.atas{{color:var(--t-merah);font-weight:800}}
.semua tr.kump th{{background:var(--alt);padding:12px 10px;border-top:2px solid var(--ink);display:table-cell}}
.semua tr.kump th span:first-child{{font-weight:800;font-size:18px;margin-right:12px}}
.semua tr.r-waspada th[scope=row]{{box-shadow:inset 6px 0 var(--waspada)}}.semua tr.r-amaran th[scope=row]{{box-shadow:inset 6px 0 var(--amaran)}}.semua tr.r-bahaya th[scope=row]{{box-shadow:inset 6px 0 var(--bahaya)}}
.semua tbody th[scope=row]{{padding-left:16px}}
.nd-tajuk{{font-size:24px;margin:40px 0 6px}}
details.nd{{border-top:2px solid var(--ink);background:var(--bg);border-left:8px solid var(--luar)}}details.nd.normal{{border-left-color:var(--normal)}}details.nd.waspada{{border-left-color:var(--waspada)}}details.nd.amaran{{border-left-color:var(--amaran)}}details.nd.bahaya{{border-left-color:var(--bahaya)}}.nd-tahap{{font-size:13px;font-weight:800;text-transform:uppercase;letter-spacing:.02em;padding:2px 8px;background:var(--luar);color:#fff}}.nd-tahap.normal{{background:var(--normal)}}.nd-tahap.waspada{{background:var(--waspada);color:#0b0c0c}}.nd-tahap.amaran{{background:var(--amaran);color:#0b0c0c}}.nd-tahap.bahaya{{background:var(--bahaya)}}.nd-dekat{{flex-basis:100%;font-size:15px;font-weight:400}}.d-ringkas{{list-style:none;margin:0 0 18px;padding:0;display:grid;gap:4px;font-size:16px}}.d-ringkas .titik{{margin-right:6px}}details.nd:last-of-type{{border-bottom:2px solid var(--ink)}}
details.nd summary{{cursor:pointer;list-style:none;display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 12px;padding:14px 44px 14px 12px;position:relative;background:var(--alt)}}
details.nd summary::-webkit-details-marker{{display:none}}
details.nd summary::after{{content:"";position:absolute;right:16px;top:50%;width:10px;height:10px;border-right:3px solid var(--ink);border-bottom:3px solid var(--ink);transform:translateY(-70%) rotate(45deg);transition:transform .15s}}
details.nd[open] summary::after{{transform:translateY(-20%) rotate(-135deg)}}
details.nd .nd-nama{{font-weight:800;font-size:18px}}details.nd summary .kecil{{color:var(--lembut)}}
details.nd .jadual{{margin:0}}details.nd table.semua{{margin:0}}
.ramalan td{{min-width:7em}}.ramalan td span{{display:block;font-size:15px}}
.ikon{{width:34px;height:34px;display:block}}
.awan{{fill:light-dark(#c9d2d8,#7d8a93)}}.awan.gelap{{fill:light-dark(#6b7780,#58646c)}}.matahari{{fill:#ffbf47}}
.sinar path,.titis path{{stroke-width:3;stroke-linecap:round}}.sinar path{{stroke:#ffbf47}}.titis path{{stroke:var(--biru)}}.kilat{{fill:#ffdd00;stroke:#0b0c0c;stroke-width:1}}
.ringkas{{font-size:19px;margin:0 0 12px}}
ol.hujan{{list-style:none;margin:0;padding:0;display:grid;gap:8px}}
ol.hujan li{{display:grid;grid-template-columns:minmax(0,11em) minmax(0,1fr) 5.5em;gap:10px;align-items:center}}
ol.hujan .nm{{font-weight:600;font-size:15px;line-height:1.2}}ol.hujan small{{display:block;color:var(--lembut);font-weight:400}}
ol.hujan .br{{position:relative;height:18px;background:var(--alt)}}ol.hujan .br i{{position:absolute;inset:0 auto 0 0;background:var(--biru)}}
ol.hujan .br::after{{content:"";position:absolute;top:-4px;bottom:-4px;left:var(--had);border-left:2px dashed var(--bahaya)}}
ol.hujan li.lebat .br i{{background:var(--bahaya)}}ol.hujan b{{text-align:right}}
.angka{{display:flex;flex-wrap:wrap;gap:12px 36px;margin-bottom:14px}}.angka div{{flex:none}}.angka b{{display:block;font-size:44px;line-height:1;font-weight:800}}
.panduan-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,280px),1fr));gap:14px}}
.panduan{{background:var(--bg);border:1px solid var(--garis);border-top:10px solid var(--luar);padding:14px 18px}}
.panduan.waspada{{border-top-color:var(--waspada)}}.panduan.amaran{{border-top-color:var(--amaran)}}.panduan.bahaya{{border-top-color:var(--bahaya)}}
.panduan.kini{{outline:4px solid var(--ink)}}.panduan h3{{margin:0 0 6px;font-size:22px}}.panduan ul{{padding-left:20px;margin:8px 0 0}}.panduan li{{margin-bottom:6px}}
.titik{{display:inline-block;width:12px;height:12px;border-radius:50%;margin-right:8px;background:var(--luar);border:1px solid light-dark(#0b0c0c55,#ffffff55);vertical-align:baseline}}
.titik.normal{{background:var(--normal)}}.titik.waspada{{background:var(--waspada)}}.titik.amaran{{background:var(--amaran)}}.titik.bahaya{{background:var(--bahaya)}}
details{{border-top:1px solid var(--garis)}}details:last-of-type{{border-bottom:1px solid var(--garis)}}
summary{{cursor:pointer;padding:14px 0;display:flex;justify-content:space-between;gap:12px;font-weight:800;font-size:19px;min-height:44px}}
summary .kecil{{flex:none;font-weight:400;text-align:right}}
.kecil{{color:var(--lembut);font-size:15px}}
footer{{background:light-dark(#0b0c0c,#050606);color:#d5dadc;font-size:15px;border-top:1px solid var(--garis)}}footer a{{color:#fff}}footer p{{max-width:60em;margin:0 0 10px}}
@media(max-width:860px){{.hero .lebar{{grid-template-columns:minmax(0,1fr)}}}}
@media(max-width:600px){{body{{font-size:16px}}table{{font-size:15px}}ol.hujan li{{grid-template-columns:minmax(0,1fr) 5em}}ol.hujan .br{{grid-column:1/-1;grid-row:2}}
.stack thead{{display:none}}.stack tr{{display:grid;padding-block:10px;border-bottom:1px solid var(--garis)}}.stack th,.stack td{{display:flow-root;border:0;padding:3px 0;padding-inline-start:7em;text-align:start}}
.stack td::before,.stack th[scope=row]::before{{content:attr(data-l);float:inline-start;width:6.5em;margin-inline-start:-7em;color:var(--lembut);font-weight:400}}.stack td:empty{{display:none}}
table.semua{{min-width:0;table-layout:auto}}.semua colgroup{{display:none}}.semua tr.kump{{display:block;padding:0}}.semua tr.kump th{{display:block;padding:12px 10px}}.semua tr.kump th span{{display:block}}.semua tbody th[scope=row]{{padding:3px 0 3px 12px;font-size:17px}}.semua tbody th[scope=row]::before{{content:none}}.semua td{{padding:3px 0 3px calc(10em + 12px)}}.semua td::before{{width:9.5em;margin-inline-start:-10em}}.semua td.n{{text-align:start;white-space:normal}}.semua td::before{{white-space:normal;line-height:1.3}}.ramalan td span{{display:inline}}.kecemasan b{{font-size:26px}}.stesen .paras{{font-size:22px}}.utama{{padding:14px 16px}}.skala{{padding:12px 14px}}.skala li{{grid-template-columns:7.5em 2em minmax(0,1fr)}}.top p{{font-size:14px}}.ramalan .ikon{{display:inline-block;width:24px;height:24px;vertical-align:middle;margin-right:6px}}}}
.tema{{flex:none;background:transparent;color:#fff;border:2px solid #ffffff99;padding:6px 12px;font:inherit;font-size:14px;font-weight:600;cursor:pointer;min-height:36px}}.tema:hover{{border-color:#fff}}.tema:focus-visible{{outline:3px solid #ffdd00;outline-offset:2px}}
:root[data-theme=dark] .leaflet-tile{{filter:invert(1) hue-rotate(180deg) brightness(.9)}}@media(prefers-color-scheme:dark){{:root:not([data-theme=light]) .leaflet-tile{{filter:invert(1) hue-rotate(180deg) brightness(.9)}}}}
@media(prefers-reduced-motion:reduce){{*{{scroll-behavior:auto}}}}
/* Kemasan visual sahaja. Warna kategori, kandungan, urutan seksyen dan interaksi asal kekal. */
:root {{
  --permukaan:light-dark(#f7f9fb,#171e25);
  --sempadan:light-dark(#d4dde4,#3a4651);
  --bayang:0 2px 8px light-dark(#142d4310,#00000024);
  --jejari:10px;
}}
body {{font-size:17px;line-height:1.58}}
.band {{padding-block:clamp(28px,3.4vw,48px)}}
section.band:not(.hero) {{border-bottom:1px solid var(--sempadan)}}
section.alt {{background:var(--permukaan)}}
.top, footer {{background:light-dark(#132b3b,#0c1720)}}
.top .lebar {{gap:10px 24px;padding-bottom:14px;border-bottom-width:3px}}
.jenama {{letter-spacing:-.025em;line-height:1.16}}
.top p {{font-size:14px;line-height:1.45}}
nav.scroll {{gap:8px 20px;padding:10px 0;scrollbar-width:thin}}
nav.scroll a {{font-size:14px;padding:7px 0}}
.tema {{border-width:1px;border-radius:6px;min-height:40px}}
/* Warna asal kekal pada jalur kategori, lencana, tolok dan kad. Latar lembut mengurangkan silau. */
.hero {{--a:var(--luar);--p:#f2f4f6;--pd:#202a31;background:light-dark(var(--p),var(--pd));color:var(--ink);border-top:6px solid var(--a)}}
.hero.bahaya {{--a:var(--bahaya);--p:#fff2ef;--pd:#30201f}}
.hero.amaran {{--a:var(--amaran);--p:#fff4ec;--pd:#31251e}}
.hero.waspada {{--a:var(--waspada);--p:#fff9df;--pd:#2b2919}}
.hero.normal {{--a:var(--normal);--p:#eff8f3;--pd:#132a21}}
.hero.luar {{--a:var(--luar);--p:#f2f4f6;--pd:#202a31}}
.hero .lebar {{gap:clamp(24px,3.5vw,46px)}}
.pil {{background:var(--a);color:#101820;border-radius:5px;padding:6px 12px;letter-spacing:.025em;font-size:14px}}
.hero.bahaya .pil,.hero.normal .pil {{color:#fff}}
.hero.luar .pil {{background:#475866;color:#fff}}
.hero h1 {{font-size:clamp(30px,3.8vw,46px);line-height:1.13;letter-spacing:-.025em;margin:12px 0 14px}}
.hero .sub {{font-size:clamp(16px,1.65vw,19px);line-height:1.6;margin-bottom:16px}}
.hero .nota-sumber {{color:var(--lembut);opacity:1;font-size:14px;line-height:1.55;margin-bottom:14px}}
.hero .nota-sumber a {{font-weight:600}}
.ralat,.basi {{border-radius:6px;border-left-width:5px}}
.kecemasan {{background:#132b3b;border-radius:8px;padding:12px 16px;box-shadow:var(--bayang)}}
.kecemasan b {{font-variant-numeric:tabular-nums}}
.butang {{border-radius:6px;box-shadow:none}}
.butang.putih {{background:var(--bg);color:var(--ink);border:1px solid var(--ink);box-shadow:none}}
.butang.putih:hover {{background:var(--permukaan)}}
.utama,.skala {{border:1px solid var(--sempadan);border-radius:var(--jejari);box-shadow:var(--bayang)}}
.utama {{padding:22px 24px}}
.utama .paras-besar {{font-size:clamp(44px,5.6vw,64px);font-variant-numeric:tabular-nums;letter-spacing:-.035em}}
.utama h2 {{font-size:21px;line-height:1.3}}
.skala {{padding:14px 20px;gap:8px}}
.skala b {{font-variant-numeric:tabular-nums}}
.skala i {{height:10px;border-radius:3px}}
h2.bahagian {{font-size:clamp(25px,2.8vw,34px);line-height:1.22;letter-spacing:-.025em;margin-bottom:8px}}
.intro {{max-width:54em;font-size:16px;line-height:1.55;margin-bottom:20px}}
.grid,.panduan-grid {{gap:18px}}
.stesen,.panduan {{border-color:var(--sempadan);border-radius:var(--jejari);box-shadow:var(--bayang)}}
.stesen header {{padding:11px 16px;border-radius:9px 9px 0 0}}
.stesen .label {{font-size:14px;letter-spacing:.04em}}
.stesen .paras {{font-variant-numeric:tabular-nums;letter-spacing:-.025em}}
.stesen h3 {{margin:14px 16px 0;line-height:1.3}}
.stesen p {{margin-inline:16px}}
.stesen .masa {{padding-top:12px;border-top:1px solid var(--sempadan);margin-top:auto!important}}
.stesen .graf {{margin:9px 16px 0}}
.graf svg {{border-radius:5px}}
.graf figcaption {{gap:6px;line-height:1.3}}
.tolok-label {{row-gap:6px}}
aside.nota-sumber {{opacity:1;padding:18px 20px;border:1px solid var(--sempadan);border-left:5px solid var(--luar);border-radius:var(--jejari);background:var(--permukaan);margin:22px 0 0}}
aside.nota-sumber h3 {{margin:0 0 7px;font-size:19px;line-height:1.3}}
aside.nota-sumber p {{margin:0 0 12px;color:var(--lembut)}}
aside.nota-sumber ul {{list-style:none;margin:0;padding:0}}
aside.nota-sumber li {{padding:10px 0;border-top:1px solid var(--sempadan);overflow-wrap:anywhere}}
aside.nota-sumber li:first-child {{border-top:0;padding-top:3px}}
aside.nota-sumber li:last-child {{padding-bottom:0}}
.pasang,.met-amaran,.tenang {{border-radius:8px;border-left-width:6px;padding:16px 18px;box-shadow:var(--bayang)}}
.pasang-jadual thead th {{background:var(--permukaan)}}
#peta {{border-radius:var(--jejari);border-color:var(--sempadan);overflow:hidden}}
.kawasan-hasil {{border-radius:var(--jejari);border-width:1px;box-shadow:var(--bayang)}}
.kawasan-alat select {{border:1px solid var(--garis);border-radius:6px}}
.petunjuk {{gap:9px 18px;font-size:14px;margin-top:0}}
.met-peta label {{border-radius:6px;padding:8px 12px;border-width:1px}}
.met-peta a {{border-radius:8px;overflow:hidden}}
.jadual {{border-radius:8px}}
table {{font-variant-numeric:tabular-nums}}
th,td {{border-bottom-color:var(--sempadan)}}
thead th {{background:var(--permukaan)}}
details.nd {{border:1px solid var(--sempadan);border-left:5px solid var(--luar);border-radius:8px;margin:0 0 9px;box-shadow:var(--bayang)}}
details.nd:last-of-type {{border-bottom:1px solid var(--sempadan)}}
details.nd summary {{padding:13px 40px 13px 14px;background:var(--bg);border-radius:8px;align-items:center;gap:6px 10px}}
details.nd summary .kecil {{flex:1 1 15rem;text-align:left;white-space:normal;overflow-wrap:anywhere}}
.nd-tahap {{border-radius:4px;font-size:12px;padding:4px 8px}}
.nd-dekat {{color:var(--lembut);line-height:1.4}}
.d-ringkas {{padding:14px 16px;border:1px solid var(--sempadan);border-radius:8px;background:var(--bg);gap:8px}}
ol.hujan .br {{border-radius:4px}}
ol.hujan .br i {{border-radius:4px}}
.panduan {{padding:16px 18px;border-top-width:7px}}
.panduan.kini {{outline-width:2px;outline-offset:2px}}
footer {{font-size:14px;line-height:1.6}}
@media(max-width:600px) {{
  body {{font-size:16px}}
  .band {{padding-inline:16px;padding-block:28px}}
  .top {{padding-inline:16px}}
  .top .lebar {{gap:8px 12px}}
  .jenama {{font-size:20px;min-width:0}}
  .jenama svg {{width:29px;height:29px}}
  .top p {{font-size:13px;line-height:1.45}}
  nav.scroll {{gap:15px;padding-block:7px}}
  nav.scroll a {{min-height:38px}}
  .hero h1 {{font-size:32px}}
  .hero .sub {{font-size:16px}}
  .hero .nota-sumber {{font-size:14px}}
  .utama {{padding:17px 16px}}
  .skala {{padding:14px 16px}}
  .skala li {{grid-template-columns:minmax(0,6.7em) 2em minmax(0,1fr);gap:8px}}
  .stesen header {{padding:10px 14px}}
  .grid,.panduan-grid {{gap:14px}}
  aside.nota-sumber {{padding:15px 14px}}
  .petunjuk {{gap:8px 12px}}
  details.nd summary {{align-items:baseline;padding:12px 36px 12px 12px}}
  details.nd summary .kecil {{flex-basis:100%;font-size:14px}}
  .semua td {{padding-inline-start:8.2em;white-space:normal;overflow-wrap:anywhere}}
  .semua td::before {{width:7.7em;margin-inline-start:-8.2em}}
  .pasang-jadual {{width:100%;font-size:13px}}
  .pasang-jadual th,.pasang-jadual td {{padding:5px 5px 5px 0}}
}}
/* Audit kemasan setiap seksyen: susunan, sumber, warna status dan fungsi tidak diubah. */
nav.scroll a:focus-visible,.jenama:focus-visible,footer a:focus-visible {{color:#0b0c0c;background:#ffdd00}}
.tema {{min-height:44px}}
.kawasan-alat select:focus-visible {{outline:3px solid #ffdd00;outline-offset:2px}}
.pasang-sumber summary {{padding:10px 0;min-height:44px}}
.pasang-jadual {{background:var(--bg);border-bottom:1px solid var(--sempadan)}}
.pasang-jadual th,.pasang-jadual td {{padding:9px 10px;line-height:1.45}}
.pasang-jadual thead th {{font-size:14px}}
.grid:has(>.stesen:nth-child(2):last-child) {{grid-template-columns:repeat(auto-fit,minmax(min(100%,380px),1fr))}}
.stesen header {{gap:8px;flex-wrap:wrap}}
.stesen .masa {{padding-bottom:16px}}
.graf figcaption span {{min-width:0;overflow-wrap:anywhere}}
.nd-tahap:not(.normal):not(.bahaya):not(.waspada):not(.amaran) {{color:#101820}}
details.nd[open] summary {{border-bottom:1px solid var(--sempadan);border-radius:7px 7px 0 0}}
.semua thead th {{background:var(--permukaan);border-bottom:1px solid var(--garis)}}
.semua tbody tr:not(.kump):nth-child(even) {{background:var(--permukaan)}}
.semua tbody th strong {{overflow-wrap:anywhere}}
#peta .leaflet-control-layers-expanded {{padding:10px 12px;border-radius:8px}}
#peta .leaflet-control-layers label {{line-height:1.45;padding:4px 0}}
#peta .leaflet-control-zoom a {{width:36px;height:36px;line-height:36px}}
#peta .leaflet-popup-content a {{color:#1d70b8}}
.petunjuk {{padding:12px 14px;background:var(--permukaan);border:1px solid var(--sempadan);border-radius:8px}}
.metz svg,.metz-n img {{border-radius:8px}}
.met-peta li {{padding:4px 0;line-height:1.45}}
.met-peta label,.metz-balik {{min-height:44px;border-radius:6px}}
.metz-balik {{border-width:1px}}
#cuaca .ramalan {{background:var(--bg);font-size:14px;line-height:1.35}}
#cuaca .jadual:has(>.ramalan) {{border:1px solid var(--sempadan);border-radius:8px}}
.ramalan th,.ramalan td {{padding:9px 7px}}
.ramalan td {{min-width:0;overflow-wrap:break-word}}
.ramalan td span {{font-size:14px;line-height:1.35}}
.ramalan tbody th {{font-weight:600}}
.ramalan tbody tr:nth-child(even) {{background:var(--permukaan)}}
.ramalan .ikon {{width:27px;height:27px;margin-bottom:3px}}
ol.hujan {{padding:12px 14px;background:var(--bg);border:1px solid var(--sempadan);border-radius:8px;gap:0}}
ol.hujan li {{padding:10px 0;border-bottom:1px solid var(--sempadan)}}
ol.hujan li:last-child {{border-bottom:none}}
ol.hujan small {{line-height:1.4;overflow-wrap:anywhere}}
ol.hujan b {{font-variant-numeric:tabular-nums;font-size:15px}}
#pps>.lebar>p:not(.intro):not(.kecil) {{background:var(--permukaan);border:1px solid var(--sempadan);border-left:5px solid var(--luar);border-radius:8px;padding:16px 18px;margin:18px 0 0}}
/* PPS presentation only: compact sources, clearer headings and responsive state cards. */
#pps>.lebar>p.kecil {{margin:10px 0 24px;padding:0 2px;font-size:14px;line-height:1.55;overflow-wrap:anywhere}}
#pps>.lebar>h3 {{margin:22px 0 10px;font-size:clamp(19px,2.2vw,23px);line-height:1.35}}
#jkm-bacaan .angka {{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,160px),1fr));gap:10px;margin:12px 0 16px}}
#jkm-bacaan .angka>div {{min-width:0;padding:12px 14px;border:1px solid var(--sempadan);border-radius:8px;background:var(--bg);overflow-wrap:anywhere}}
#jkm-bacaan .angka b {{font-size:clamp(26px,3vw,38px);line-height:1.2;font-variant-numeric:tabular-nums}}
#jkm-bacaan .angka span {{display:block;font-size:14px;line-height:1.4}}
#jkm-nasional>p {{margin:0 0 12px;padding:12px 16px;border:1px solid var(--sempadan);border-left:4px solid var(--luar);border-radius:8px;background:var(--permukaan)}}
#jkm-nasional .pps-snapshot {{border-left-color:var(--biru)}}
#jkm-nasional .pps-overview strong {{display:block;font-size:clamp(19px,2.2vw,24px);line-height:1.3}}

#jkm-nasional :is(.pps-overview,.pps-snapshot)>span {{display:block;margin-top:4px;font-size:15px;line-height:1.45}}
#jkm-nasional details {{border:1px solid var(--sempadan);border-radius:8px;margin:0 0 10px;background:var(--bg);box-shadow:var(--bayang);min-width:0}}
#jkm-nasional details>summary {{display:block;position:relative;padding:14px 38px 14px 14px;line-height:1.5;white-space:normal;overflow-wrap:anywhere;min-height:44px;border-radius:8px}}
#jkm-nasional details>summary::-webkit-details-marker {{display:none}}
#jkm-nasional details>summary::after {{content:"";position:absolute;right:16px;top:22px;width:9px;height:9px;border-right:2px solid var(--ink);border-bottom:2px solid var(--ink);transform:rotate(45deg)}}
#jkm-nasional details[open]>summary {{border-bottom:1px solid var(--sempadan);border-radius:8px 8px 0 0}}
#jkm-nasional details[open]>summary::after {{transform:rotate(-135deg)}}
#jkm-nasional details .jadual {{margin:0;max-width:100%}}
.pps-state-name {{display:block;font-size:19px;font-weight:800;line-height:1.3;margin-bottom:9px}}
.pps-state-metrics {{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;max-width:560px}}
.pps-stat {{display:block;min-width:0;padding:8px 10px;border:1px solid var(--sempadan);border-radius:6px;background:var(--permukaan);overflow-wrap:anywhere}}
.pps-stat b {{display:block;font-size:clamp(15px,2.1vw,20px);line-height:1.25;font-variant-numeric:tabular-nums}}
.pps-stat>span {{display:block;font-size:13px;font-weight:400;line-height:1.35;margin-top:3px}}
/* PPS editorial hierarchy: one overview, readable state disclosures, no box-in-box decoration.
   Reference: ONS dashboard/typography guidance, GOV.UK summary list, USWDS cards. */
#jkm-nasional .pps-snapshot {{background:none;border:0;padding:0 2px;margin:0 0 12px;font-size:14px;line-height:1.5;color:var(--lembut)}}
#jkm-nasional .pps-snapshot strong {{font-weight:600}}
#jkm-bacaan>p {{padding:14px 16px;margin:12px 0;border:1px solid var(--sempadan);border-left:4px solid var(--biru);border-radius:8px;background:var(--permukaan)}}
#jkm-nasional .pps-national-overview {{padding:clamp(16px,2.4vw,28px);margin:0 0 22px;border:1px solid var(--sempadan);border-top:4px solid var(--biru);border-radius:10px;background:var(--permukaan)}}
.pps-national-overview h4 {{margin:0 0 3px;font-size:clamp(19px,2vw,24px);line-height:1.3}}
.pps-national-overview p {{margin:0 0 16px;font-size:14px;color:var(--lembut);line-height:1.4}}
#jkm-nasional .pps-total-grid {{max-width:none;margin:0;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}}
#jkm-nasional .pps-total-grid .pps-stat {{padding:8px 0;border:0;border-radius:0;border-bottom:3px solid var(--sempadan);background:none}}
#jkm-nasional .pps-total-grid .pps-stat b {{font-size:clamp(24px,4vw,42px);line-height:1.12}}
#jkm-nasional .pps-total-grid .pps-stat>span {{font-size:clamp(13px,1.6vw,16px);font-weight:600}}
/* Optional interactive PPS filtering; exact source totals stay visible. */
#jkm-nasional [hidden] {{display:none!important}}
#jkm-nasional .pps-filter {{margin:0 0 16px;padding:14px 0 10px;border-bottom:1px solid var(--sempadan)}}
#jkm-nasional .pps-filter-controls {{display:grid;grid-template-columns:minmax(145px,.75fr) minmax(0,1.25fr) auto;align-items:end;gap:12px}}
#jkm-nasional .pps-filter label {{display:block;min-width:0;font-weight:650;font-size:14px;color:var(--ink)}}
#jkm-nasional .pps-filter :is(select,input,button) {{width:100%;box-sizing:border-box;min-height:44px;margin:5px 0 0;padding:9px 12px;border:1px solid var(--sempadan);border-radius:6px;font:inherit;color:var(--ink);background:var(--bg)}}
#jkm-nasional .pps-filter button {{cursor:pointer;font-weight:650;background:var(--permukaan);white-space:nowrap}}
#jkm-nasional .pps-filter :is(select,input,button):focus-visible {{outline:3px solid var(--biru);outline-offset:2px}}
#jkm-nasional .pps-filter #pps-filter-status {{font-size:14px;line-height:1.45;color:var(--lembut);margin:9px 0 0}}
@media(max-width:600px) {{
 #jkm-nasional .pps-filter-controls {{grid-template-columns:minmax(0,1fr);gap:8px}}
 #jkm-nasional .pps-filter button {{width:auto;justify-self:start}}
 #jkm-nasional .pps-filter input {{font-size:16px}}
}}
#jkm-nasional details {{box-shadow:none;margin-bottom:9px}}
#jkm-nasional details>summary {{display:grid;grid-template-columns:minmax(130px,.8fr) minmax(0,2fr);gap:12px;align-items:center;padding:15px 38px 15px 16px}}
#jkm-nasional details>summary::after {{top:50%;transform:translateY(-65%) rotate(45deg)}}
#jkm-nasional details[open]>summary::after {{transform:translateY(-25%) rotate(-135deg)}}
#jkm-nasional details .pps-state-name {{margin:0;font-size:18px;overflow-wrap:anywhere}}
#jkm-nasional details .pps-state-metrics {{max-width:none;gap:12px}}
#jkm-nasional details .pps-stat {{padding:2px 0 2px 12px;border:0;border-left:1px solid var(--sempadan);border-radius:0;background:none}}
#jkm-nasional details .pps-stat b {{font-size:clamp(17px,2vw,22px)}}
#jkm-nasional details .pps-stat>span {{font-size:13px}}
@media(max-width:600px) {{
 #jkm-nasional details>summary {{grid-template-columns:minmax(0,1fr);gap:6px;padding:14px 34px 14px 12px}}
 #jkm-nasional details>summary::after {{top:20px;transform:rotate(45deg)}}
 #jkm-nasional details[open]>summary::after {{transform:rotate(-135deg)}}
 #jkm-nasional details .pps-state-metrics {{gap:7px}}
 #jkm-nasional details .pps-stat {{padding:2px 0 2px 7px}}
 #jkm-nasional .pps-total-grid {{gap:8px}}
}}
@media(max-width:360px) {{
 #jkm-nasional details>summary {{padding:12px 30px 12px 12px}}
 #jkm-nasional details>summary::after {{right:10px;top:18px}}
 .pps-state-metrics {{gap:5px}}
 .pps-stat {{padding:7px 5px}}
 .pps-stat>span {{font-size:12px}}
}}

.panduan p {{margin:10px 0 14px}}
.panduan li {{margin-bottom:8px}}
footer p:last-child {{margin-bottom:0}}
@media(max-width:760px) {{
  .dua {{grid-template-columns:minmax(0,1fr)}}
  #peta {{height:clamp(320px,52vh,460px)}}
}}
@media(max-width:600px) {{
  .top .lebar {{align-items:center}}
  .jenama {{overflow-wrap:anywhere}}
  nav.scroll a {{min-height:44px}}
  .pasang {{padding-inline:12px}}
  .pasang-jadual {{table-layout:fixed;font-size:13px}}
  .pasang-jadual th,.pasang-jadual td {{padding:6px 3px;white-space:normal;overflow-wrap:anywhere;text-align:center}}
  .pasang-jadual thead th {{font-size:12px;line-height:1.25}}
  .pasang-jadual :is(th,td):first-child {{text-align:left}}
  .kawasan-alat {{gap:10px}}
  .kawasan-alat .butang {{flex-basis:100%}}
  .kawasan-alat select {{flex:1}}
  .petunjuk {{padding:10px 12px}}
  #peta .leaflet-control-layers-expanded {{padding:6px 8px;font-size:12px}}
  #peta .leaflet-control-layers label {{padding:3px 0}}
  .ramalan th,.ramalan td {{padding:5px 10px 5px 7.5em}}
  .ramalan td::before,.ramalan th[scope=row]::before {{margin-inline-start:-6.9em;width:6em}}
  .ramalan td span {{font-size:14px}}
  .ramalan .ikon {{width:24px;height:24px;margin-bottom:0}}
  ol.hujan {{padding:8px 12px}}
  ol.hujan li {{gap:8px}}
  .panduan.kini {{outline-offset:1px}}
  #pps>.lebar>p:not(.intro):not(.kecil) {{padding:13px 14px}}
}}
@media(max-width:360px) {{
  .hero h1 {{font-size:29px}}
  .kecemasan {{gap:9px;padding:11px 12px}}
  .kecemasan b {{padding-right:9px}}
  .semua td {{padding-inline-start:7.4em;padding-inline-end:5px;font-size:14px}}
  .semua td::before {{width:6.9em;margin-inline-start:-7.4em;font-size:14px}}
  .pasang-jadual th,.pasang-jadual td {{font-size:12px;padding-inline:2px}}
}}
/* Ruang dalaman seragam, terutama jadual bertindan pada telefon. */
@media(max-width:600px) {{
  :root {{--ruang-sisi:16px;--lebar-label:7.7em;--celah-label:.6em}}
  .band,.top {{padding-inline:var(--ruang-sisi)}}
  .stack tr {{padding:14px var(--ruang-sisi);width:100%;box-sizing:border-box}}
  .stack td,.stack th[scope=row] {{
    padding:5px 0 5px calc(var(--lebar-label) + var(--celah-label));
    white-space:normal;overflow-wrap:break-word;line-height:1.45;text-align:start;
  }}
  .stack td::before,.stack th[scope=row]::before {{
    width:var(--lebar-label);margin-inline-start:calc(0px - var(--lebar-label) - var(--celah-label));
    padding-inline-end:var(--celah-label);line-height:1.45;box-sizing:border-box;overflow-wrap:break-word;
  }}
  .semua tbody th[scope=row] {{
    padding:0 0 9px;font-size:17px;line-height:1.4;box-shadow:none;
  }}
  .semua tbody th[scope=row]::before {{content:none}}
  .semua td,.semua td.n,.semua td.rasmi {{
    padding:5px 0 5px calc(var(--lebar-label) + var(--celah-label));
    text-align:start;white-space:normal;overflow-wrap:break-word;
  }}
  .semua tr.kump {{padding:0}}
  .semua tr.kump th {{padding:12px var(--ruang-sisi)}}
  .semua tr.r-waspada {{box-shadow:inset 4px 0 var(--waspada)}}
  .semua tr.r-amaran {{box-shadow:inset 4px 0 var(--amaran)}}
  .semua tr.r-bahaya {{box-shadow:inset 4px 0 var(--bahaya)}}
  .semua tr.r-waspada th[scope=row],.semua tr.r-amaran th[scope=row],.semua tr.r-bahaya th[scope=row] {{box-shadow:none}}
  details.nd summary {{padding-inline-start:var(--ruang-sisi)}}
  .pasang,.stesen header,.panduan,.kawasan-hasil,ol.hujan,.petunjuk,#pps>.lebar>p:not(.intro):not(.kecil) {{padding-inline:var(--ruang-sisi)}}
  .pasang-jadual .kini {{overflow-wrap:normal}}
  .ramalan td span {{overflow-wrap:break-word}}
}}
@media(max-width:360px) {{
  :root{{--ruang-sisi:14px;--lebar-label:6.9em;--celah-label:.55em}}
  .stack td,.stack th[scope=row],.semua td {{font-size:14px}}
  .semua tbody th[scope=row] {{font-size:16px}}
}}
/* Wajah baharu 27 Dis: rupa sahaja. Data, warna status, susunan seksyen dan fungsi tidak berubah. */
:root {{--w-laut:#0b2a44;--w-laut2:#0f4c70;--w-aksen:#2aa8d8;--jejari:14px;
  --bayang:0 1px 2px light-dark(#0b2a4414,#00000066),0 6px 20px light-dark(#0b2a4412,#00000055);
  --bayang-naik:0 2px 4px light-dark(#0b2a441a,#00000077),0 14px 32px light-dark(#0b2a441c,#00000066)}}
.top {{background:linear-gradient(118deg,#0b2a44 0%,#0f4c70 58%,#12719a 100%);position:relative;overflow:hidden}}
.top::after {{content:"";position:absolute;inset:auto 0 0 0;height:54px;pointer-events:none;opacity:.13;
  background:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 600 54'%3E%3Cpath d='M0 30c50-16 100-16 150 0s100 16 150 0 100-16 150 0 100 16 150 0v24H0z' fill='%23fff'/%3E%3Cpath d='M0 40c50-12 100-12 150 0s100 12 150 0 100-12 150 0 100 12 150 0v14H0z' fill='%23fff'/%3E%3C/svg%3E") repeat-x left bottom/600px 54px}}
.top>* {{position:relative;z-index:1}}
.top .lebar {{border-bottom:1px solid #ffffff2e;padding-bottom:14px}}
.jenama {{font-size:23px;gap:12px}}
.jenama svg {{width:42px;height:42px;padding:5px;border-radius:50%;background:#ffffff1f;box-shadow:inset 0 0 0 1px #ffffff33}}
.top p {{position:relative;background:#ffffff14;border:1px solid #ffffff26;border-radius:18px;padding:6px 14px 6px 30px;color:#e3edf3}}
.top p::before {{content:"";position:absolute;left:12px;top:50%;width:9px;height:9px;margin-top:-4.5px;border-radius:50%;background:#4ade80;box-shadow:0 0 0 0 #4ade80aa;animation:w-denyut 2.2s ease-out infinite}}
@keyframes w-denyut {{0%{{box-shadow:0 0 0 0 #4ade80aa}}70%,100%{{box-shadow:0 0 0 8px #4ade8000}}}}
.tema {{border:1px solid #ffffff4d;border-radius:999px;background:#ffffff14;padding:6px 16px}}
.tema:hover {{background:#ffffff26;border-color:#fff}}
nav.scroll {{gap:8px;padding:12px 0 14px;scrollbar-width:none}}
nav.scroll::-webkit-scrollbar {{display:none}}
nav.scroll a {{display:flex;align-items:center;min-height:40px;padding:6px 14px;border-radius:999px;background:#ffffff12;border:1px solid #ffffff24;line-height:1.3;transition:background .15s,border-color .15s}}
nav.scroll a:hover {{text-decoration:none;background:#ffffff2b;border-color:#ffffff66}}
.hero {{border-top:0;background:radial-gradient(ellipse 70% 90% at 92% -10%,color-mix(in srgb,var(--a) 34%,transparent),transparent 62%),linear-gradient(180deg,light-dark(var(--p),var(--pd)) 0%,light-dark(#fff,#111314) 100%)}}
.hero h1 {{letter-spacing:-.03em}}
.pil {{display:inline-flex;align-items:center;gap:8px;border-radius:999px;padding:6px 14px 6px 12px;box-shadow:0 2px 8px color-mix(in srgb,var(--a) 40%,transparent)}}
.pil::before {{content:"";width:8px;height:8px;border-radius:50%;background:currentColor;opacity:.85}}
.hero.bahaya .pil::before,.hero.amaran .pil::before {{animation:w-kelip 1.4s ease-in-out infinite}}
@keyframes w-kelip {{50%{{opacity:.25}}}}
.utama {{border-radius:18px;border-top:5px solid var(--a);box-shadow:var(--bayang-naik)}}
.utama .paras-besar {{letter-spacing:-.04em}}
.skala {{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,92px),1fr));gap:10px;padding:0;margin-top:12px;background:none;border:0;box-shadow:none}}
.skala li {{display:flex;flex-direction:column;align-items:stretch;gap:2px;padding:12px 14px 14px;background:var(--bg);border:1px solid var(--sempadan);border-top:4px solid var(--s,var(--luar));border-radius:12px;box-shadow:var(--bayang)}}
.skala .bahaya {{--s:var(--bahaya)}}.skala .amaran {{--s:var(--amaran)}}.skala .waspada {{--s:var(--waspada)}}.skala .normal {{--s:var(--normal)}}
.skala span {{font-size:13px;font-weight:700;text-transform:uppercase;letter-spacing:.05em;color:var(--lembut)}}
.skala b {{text-align:left;font-size:32px;line-height:1.05;letter-spacing:-.03em}}
.skala i {{height:6px;margin-top:8px;border-radius:999px}}
.kecemasan {{background:linear-gradient(135deg,#8f1d14,#c0281b);border-radius:14px;padding:12px 18px 12px 12px;box-shadow:0 6px 18px #c0281b40}}
.kecemasan b {{background:#fff;color:#b3261e;border:0;border-radius:10px;padding:6px 10px;font-size:26px}}
.butang {{border-radius:10px}}
.butang.putih {{border-radius:999px;padding-inline:20px;border-color:var(--sempadan);box-shadow:var(--bayang)}}
section.alt {{background:linear-gradient(180deg,var(--permukaan),light-dark(#eef3f7,#141b22))}}
h2.bahagian::before {{content:"";display:block;width:46px;height:5px;margin-bottom:12px;border-radius:999px;background:linear-gradient(90deg,#1d70b8,var(--w-aksen))}}
.stesen,.panduan,.pasang,.met-amaran,.tenang,.kawasan-hasil,aside.nota-sumber,details.nd,.d-ringkas,ol.hujan,.petunjuk,#peta,#cuaca .jadual:has(>.ramalan) {{border-radius:var(--jejari)}}
.stesen {{overflow:hidden;transition:transform .18s,box-shadow .18s}}
.stesen:hover {{transform:translateY(-2px);box-shadow:var(--bayang-naik)}}
.stesen header {{border-radius:0;padding-block:12px}}
.stesen.bahaya header {{background:linear-gradient(135deg,#d4351c,#a9230f)}}
.stesen.amaran header {{background:linear-gradient(135deg,#f6893f,#ec6a25)}}
.stesen.waspada header {{background:linear-gradient(135deg,#ffe033,#ffcc00)}}
.stesen .paras {{font-size:28px}}
.stesen .label {{display:inline-flex;align-items:center;gap:7px}}
.stesen .label::before {{content:"";width:8px;height:8px;border-radius:50%;background:currentColor}}
.graf svg {{border-radius:8px}}
.panduan {{border-top-width:6px;transition:box-shadow .18s}}
.panduan:hover {{box-shadow:var(--bayang-naik)}}
details.nd summary {{border-radius:13px}}
details.nd[open] summary {{border-radius:13px 13px 0 0}}
.nd-tahap {{border-radius:999px;padding:4px 10px}}
#peta {{box-shadow:var(--bayang)}}
.met-peta label {{border-radius:999px;padding-inline:16px}}
footer {{background:linear-gradient(118deg,#12719a 0%,#0f4c70 42%,#0b2a44 100%);color:#d6e3ea}}
@media(prefers-reduced-motion:reduce) {{.top p::before,.pil::before {{animation:none}}.stesen,.panduan {{transition:none}}.stesen:hover {{transform:none}}}}
@media(max-width:600px) {{
  .top .lebar {{gap:10px 12px}}
  .jenama {{flex:1 1 auto;font-size:19px;gap:10px}}
  .jenama svg {{width:36px;height:36px;padding:4px}}
  .tema {{order:2;padding:6px 12px;font-size:13px}}
  .top p {{order:3;flex-basis:100%;border-radius:12px;font-size:12.5px;padding:6px 12px 6px 28px}}
  .top p::before {{left:11px}}
  nav.scroll {{padding:10px 0 12px;-webkit-mask-image:linear-gradient(90deg,#000 88%,transparent);mask-image:linear-gradient(90deg,#000 88%,transparent)}}
  nav.scroll a {{font-size:13.5px;padding:6px 13px;min-height:44px}}
  .skala {{gap:8px}}.skala li {{padding:10px 10px 12px}}.skala b {{font-size:26px}}.skala span {{font-size:11.5px}}
  .kecemasan b {{font-size:22px;padding:5px 8px}}
}}
/* PPS: neutral listed-only status; navy hierarchy and visible state totals. */
#pps>.lebar>h3 {{display:flex;align-items:center;gap:12px;margin:24px 0 12px}}
#pps>.lebar>h3:first-of-type {{margin-top:18px}}
#pps #jkm-bacaan>p.pps-list-absence {{margin:0;padding:16px 18px;border:1px solid light-dark(#cbd9e9,#426080);border-radius:12px;background:light-dark(#e9f0f8,#192c43);box-shadow:none;color:var(--ink)}}
#pps #jkm-bacaan>p.pps-list-absence strong {{font-size:clamp(16px,2vw,19px);line-height:1.45}}
#pps>.lebar>p:not(.intro):not(.kecil),#pps #jkm-bacaan>p,#pps #jkm-bacaan .angka>div {{border-radius:var(--jejari)}}
#pps>.lebar>p.kecil {{color:var(--lembut);margin:10px 2px 6px}}
#pps #jkm-nasional .pps-snapshot {{display:block;border:0;background:none;padding:0 2px;margin:0 0 12px;font-size:14px;line-height:1.5}}
#pps #jkm-nasional .pps-national-overview {{border:0;border-radius:12px;padding:clamp(16px,2.6vw,28px);color:#fff;background:#0b3d7a;box-shadow:none}}
#pps #jkm-nasional .pps-national-overview h4 {{color:#ffe600;font-size:clamp(15px,1.7vw,20px);line-height:1.4}}
#pps #jkm-nasional .pps-national-overview p {{color:#ddeaf9;margin:4px 0 15px}}
#pps #jkm-nasional .pps-total-grid {{gap:0}}
#pps #jkm-nasional .pps-total-grid .pps-stat {{padding:7px clamp(5px,1.2vw,14px);border:0;border-radius:0;background:none;box-shadow:none}}
#pps #jkm-nasional .pps-total-grid .pps-stat+.pps-stat {{border-left:1px solid #6584a9}}
#pps #jkm-nasional .pps-total-grid .pps-stat b {{color:#fff;font-size:clamp(24px,4.1vw,42px);letter-spacing:-.025em}}
#pps #jkm-nasional .pps-total-grid .pps-stat>span {{color:#ddeaf9;font-size:clamp(12px,1.4vw,15px);font-weight:500}}
#pps #jkm-nasional .pps-filter {{padding:0;margin-bottom:16px;border:0;background:none}}
#pps #jkm-nasional .pps-filter :is(select,input,button) {{min-height:46px;border-radius:8px}}
#pps #jkm-nasional .pps-filter button {{background:light-dark(#e9f0f8,#192c43);color:light-dark(#0b3d7a,#b9d6fb)}}
#pps #jkm-nasional details {{border:1px solid var(--sempadan);border-radius:9px;box-shadow:none}}
#pps #jkm-nasional details>summary {{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);grid-template-rows:auto auto;gap:4px 14px;padding:12px 38px 12px 14px;min-height:57px;cursor:pointer}}
#pps #jkm-nasional details>summary:focus-visible {{outline:3px solid var(--biru);outline-offset:2px}}
#pps #jkm-nasional details>summary:hover,#pps #jkm-nasional details[open]>summary {{background:light-dark(#e9f0f8,#192c43)}}
#pps #jkm-nasional details .pps-state-name {{grid-area:1/1;font-size:16px;font-weight:700;line-height:1.4;align-self:start}}
#pps #jkm-nasional details .pps-state-metrics {{display:contents}}
#pps #jkm-nasional details .pps-stat {{display:flex;align-items:baseline;flex-wrap:wrap;gap:4px 5px;border:0;padding:0;line-height:1.3;min-width:0}}
#pps #jkm-nasional details .pps-stat:nth-child(1) {{grid-area:2/1;justify-self:start;color:light-dark(#0b3d7a,#b9d6fb)}}
#pps #jkm-nasional details .pps-stat:nth-child(2) {{grid-area:2/2;justify-self:end;justify-content:flex-end;text-align:right;color:var(--lembut)}}
#pps #jkm-nasional details .pps-stat:nth-child(3) {{grid-area:1/2;justify-self:end;justify-content:flex-end;text-align:right;color:var(--ink)}}
#pps #jkm-nasional details .pps-stat b {{color:inherit;font-size:15px;line-height:1.4}}
#pps #jkm-nasional details .pps-stat>span {{font-size:12px;line-height:1.4;margin:0}}
#pps #jkm-nasional details .pps-stat:nth-child(2) b {{font-weight:500;font-size:13px}}
#pps #jkm-nasional details thead th {{background:light-dark(#e9f0f8,#192c43)}}
#pps #jkm-nasional details tbody tr:nth-child(even) td {{background:color-mix(in srgb,var(--w-aksen) 4%,transparent)}}
@media (max-width:600px) {{
 #pps #jkm-nasional .pps-filter-controls {{grid-template-columns:minmax(0,1fr) auto;gap:8px 10px}}
 #pps #jkm-nasional .pps-filter-controls label:first-child {{grid-column:1/-1}}
 #pps #jkm-nasional .pps-filter-controls button {{width:auto;justify-self:end}}
 #pps #jkm-nasional .pps-total-grid .pps-stat b {{font-size:clamp(21px,7vw,28px)}}
 #pps #jkm-nasional .pps-total-grid .pps-stat>span {{font-size:12px}}
 #pps #jkm-nasional details>summary {{padding:12px 30px 12px 12px;gap:4px 10px}}
 #pps #jkm-nasional details>summary::after {{right:12px;top:50%}}
 #pps #jkm-nasional details .pps-stat {{gap:2px 4px}}
}}
/* Neutral grouping: generic wrappers create no layout boxes below desktop. */
#cuaca .met-side,.desktop-river-group,.stesen-fakta,.stesen-ukur {{display:contents}}
/* Desktop dashboard only: preserve content, reading order and all mobile styles. */
@media screen and (min-width:1280px) {{
  #sungai .stesen h3,#sungai .stesen .lokasi {{overflow-wrap:anywhere}}
  body {{display:grid;grid-template-columns:minmax(16px,1fr) minmax(0,min(46vw,740px)) minmax(0,min(46vw,740px)) minmax(16px,1fr);grid-auto-flow:row;gap:12px;background:light-dark(#f4f6fa,#111a23)}}
  body>.top,body>.contoh,body>footer {{grid-column:1/-1}}
  body>.top .lebar,body>.top nav.scroll,body>footer .lebar {{max-width:1492px}}
  body>.band {{grid-column:2/4;min-width:0;align-self:start;padding:18px 20px;border-radius:11px}}
  body>.band:not(.hero):not(footer),.desktop-river-group>.band:not(.hero):not(footer) {{background:var(--bg);border:1px solid var(--sempadan);box-shadow:var(--bayang)}}
  body>.band>.lebar,.desktop-river-group>.band>.lebar {{max-width:none}}
  body>.band.hero {{padding:20px 24px;border-top:4px solid var(--a)}}
  body>.band.hero .lebar {{grid-template-columns:minmax(0,1.15fr) minmax(0,1fr);gap:20px}}
  body>.band.hero h1 {{font-size:clamp(30px,2.7vw,41px);margin:9px 0}}
  body>.band.hero .sub {{max-width:none;margin-bottom:10px}}
  body>.band.hero .nota-sumber {{margin-bottom:10px}}
  body>.band.hero .utama {{padding:14px 18px}}
  body>.band.hero .skala {{margin-top:9px;gap:8px}}
  body>.band.hero .skala li {{padding:8px 10px 10px}}
  body>.band h2.bahagian,.desktop-river-group>.band h2.bahagian {{font-size:clamp(23px,1.9vw,28px);line-height:1.2}}
  body>.band .intro,.desktop-river-group>.band .intro {{max-width:none;margin-bottom:12px;font-size:15px;line-height:1.5}}
  /* Explicit section areas preserve DOM order without dense backfilling.
     When details expand, all three sections use full-width sequential rows. */
  .desktop-river-group {{grid-column:2/4;align-self:start;display:grid;grid-template-columns:minmax(0,1fr);gap:12px;min-width:0}}
  .desktop-river-group>.band {{min-width:0;align-self:start;padding:18px 20px;border-radius:11px}}
  .desktop-river-group:has(>#kawasan):not(:has(>#semua details.nd[open])) {{grid-template-columns:repeat(2,minmax(0,1fr));grid-template-areas:"sungai kawasan" "semua kawasan"}}
  .desktop-river-group:has(>#kawasan):not(:has(>#semua details.nd[open]))>#sungai {{grid-area:sungai}}
  .desktop-river-group:has(>#kawasan):not(:has(>#semua details.nd[open]))>#semua {{grid-area:semua}}
  .desktop-river-group:has(>#kawasan):not(:has(>#semua details.nd[open]))>#kawasan {{grid-area:kawasan}}
  /* Multiple exceptions use a full-width band, with district/map below.
     Dense packing is not used; severity/DOM order remains unchanged. */
  .desktop-river-group:has(>#kawasan):has(>#sungai .grid>.stesen:nth-child(2)):not(:has(>#semua details.nd[open])) {{grid-template-areas:"sungai sungai" "semua kawasan"}}
  .desktop-river-group>#sungai .grid {{grid-template-columns:repeat(auto-fit,minmax(min(100%,270px),1fr));gap:12px;container-type:inline-size}}
  .desktop-river-group>#sungai .grid:has(>.stesen:nth-child(2):last-child) {{grid-template-columns:repeat(2,minmax(0,1fr))}}
  .desktop-river-group>#sungai .grid:has(>.stesen:nth-child(3):last-child) {{grid-template-columns:repeat(3,minmax(0,1fr))}}
  .desktop-river-group>#sungai .grid:has(>.stesen:nth-child(4):last-child) {{grid-template-columns:repeat(2,minmax(0,1fr))}}
  .desktop-river-group>#sungai .grid>.stesen:only-child {{width:100%;max-width:850px;justify-self:start}}
  @container (min-width:520px) {{
    .desktop-river-group>#sungai .grid>.stesen:only-child {{display:grid;grid-template-columns:minmax(0,.9fr) minmax(0,1.1fr);align-items:start;column-gap:12px}}
    .desktop-river-group>#sungai .grid>.stesen:only-child>header,.desktop-river-group>#sungai .grid>.stesen:only-child>.graf,.desktop-river-group>#sungai .grid>.stesen:only-child>.kembar,.desktop-river-group>#sungai .grid>.stesen:only-child>.masa {{grid-column:1/-1}}
    .desktop-river-group>#sungai .grid>.stesen:only-child>.stesen-fakta,.desktop-river-group>#sungai .grid>.stesen:only-child>.stesen-ukur {{display:block;min-width:0}}
    .desktop-river-group>#sungai .grid>.stesen:only-child>.stesen-ukur {{padding-top:2px}}
  }}
  .desktop-river-group>#sungai aside.nota-sumber {{margin-top:12px;padding:12px 14px}}
  .desktop-river-group>#sungai .stesen .graf svg {{height:88px}}
  .desktop-river-group>#semua details.nd summary {{padding:9px 34px 9px 12px;gap:4px 8px}}
  .desktop-river-group>#semua details.nd .jadual {{max-width:100%;overflow-x:auto}}
  .desktop-river-group>#semua .d-ringkas {{margin-bottom:10px;padding:10px 12px;font-size:14px}}
  .desktop-river-group>#kawasan #peta {{height:clamp(360px,53vh,530px);margin-bottom:10px}}
  .desktop-river-group>#kawasan .kawasan-alat {{margin-bottom:12px}}
  .desktop-river-group>#kawasan .petunjuk {{padding:9px 11px;gap:5px 10px}}
  /* The weather map/warnings and forecast are independent compact columns;
     hourly rain follows in its own full-width row, not a nearly empty column. */
  body>#cuaca .dua {{display:block}}
  body>#cuaca .dua>div:first-child {{display:grid;grid-template-columns:minmax(0,1fr);align-items:start;gap:12px 18px}}
  body>#cuaca .dua>div.met-split {{grid-template-columns:minmax(0,.9fr) minmax(0,1.1fr)}}
  body>#cuaca .dua>div:first-child>h2,body>#cuaca .dua>div:first-child>p.intro {{grid-column:1/-1;margin-bottom:0}}
  body>#cuaca .met-side {{display:block;min-width:0}}
  body>#cuaca .met-side .met-peta {{margin-bottom:10px}}
  body>#cuaca .met-side .ramalan td,body>#cuaca .met-side .ramalan th {{padding:7px 5px}}
  body>#cuaca .dua>div+div {{border-top:1px solid var(--sempadan);padding-top:14px;margin-top:16px}}
  body>#cuaca ol.hujan {{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0 18px}}
  #pps #jkm-bacaan>p.pps-list-absence {{padding:12px 14px}}
  #pps #jkm-nasional:not([hidden]) {{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px 12px}}
  #pps #jkm-nasional>p,#pps #jkm-nasional>.pps-national-overview,#pps #jkm-nasional>.pps-filter,#pps #jkm-nasional>details[open],#pps #jkm-nasional>details:only-of-type,#pps #jkm-nasional>details:last-child:nth-of-type(odd) {{grid-column:1/-1}}
  #pps #jkm-nasional>.pps-national-overview {{margin-bottom:4px;padding:16px 20px}}
  #pps #jkm-nasional>.pps-filter {{margin-bottom:2px}}
  #pps #jkm-nasional>details {{margin:0;align-self:start}}
  body>footer.band {{grid-column:1/-1;border-radius:0;padding:20px max(5vw,16px)}}
}}
</style>
<script>try{{const t=localStorage.getItem('tema');if(t==='light'||t==='dark')document.documentElement.dataset.theme=t}}catch(e){{}}</script>
<script>new MutationObserver(()=>{{for(const c of document.querySelectorAll('.stack td:not([data-l]),.stack th[scope=row]:not([data-l])')){{let i=0,p=c;while(p=p.previousElementSibling)i+=p.colSpan;c.dataset.l=c.closest('table').rows[0].cells[i]?.textContent||''}}}}).observe(document,{{childList:true,subtree:true}})</script>
</head>
<body>
{IKON_SVG}
<div class="top">
  <div class="lebar">
    <a class="jenama" href="#"><svg viewBox="0 0 40 40" aria-hidden="true"><path d="M20 3C14 12 8 18 8 25a12 12 0 0 0 24 0c0-7-6-13-12-22z" fill="#1d70b8"/><path d="M8 27c4-3 8 3 12 0s8 3 12 0v2a12 12 0 0 1-24 0z" fill="#fff"/></svg>Pantau Banjir Selangor</a>
    <p>Dikemas kini pada pukul <b>{_jam(kini)}</b>, {_tarikh(kini)}. Laman ini dikemas kini setiap 30 minit.</p>
    <button class="tema" id="tema" type="button" hidden>Mod gelap</button>
  </div>
  <nav class="scroll" aria-label="Bahagian laman">
    {'<a href="#kawasan">Semak kawasan saya</a>' if titik else ''}<a href="#sungai">Melebihi paras normal</a>{'<a href="#pasang">Air pasang besar</a>' if pasang_html else ''}<a href="#semua">Stesen mengikut daerah</a><a href="#cuaca">Cuaca dan hujan</a><a href="#pps">PPS</a><a href="#panduan">Apa yang perlu dilakukan</a>
  </nav>
</div>
{contoh_html}
<section class="band hero {kelas_hero}">
  <div class="lebar">
    <div>
      <p class="basi" id="basi" hidden>Data di laman ini tidak dikemas kini sejak lebih sejam yang lalu. Sila semak laman JPS Selangor secara terus.</p>
      {ralat}
      <span class="pil">{e(pil)}</span>
      <h1>{e(tajuk)}</h1>
      <p class="sub">{e(sub)}</p>
      <p class="nota-sumber">Bacaan stesen bukan jaminan keadaan bebas banjir. Untuk maklumat rasmi semasa,
      semak <a href="https://publicinfobanjir.water.gov.my/?lang=en" style="color:inherit;text-decoration:underline">Public InfoBanjir</a> dan patuhi arahan pihak berkuasa.</p>
      {'<p class="ke-kawasan"><a class="butang putih" href="#kawasan">Semak kawasan saya</a></p>' if titik else ''}
      <p class="kecemasan"><b>999</b><span>Dalam kecemasan atau terperangkap banjir? Hubungi 999 dan patuhi arahan pihak berkuasa.</span></p>
    </div>
    <div>
      {f'''<div class="utama"><span class="kecil">Paling hampir dengan paras bahaya</span>
        <div class="paras-besar">{_m(utama["paras"])}</div><h2>{e(utama["nama"])}</h2><p class="kecil">{e(_lokasi(utama))}</p>
        {_tolok(utama)}<p class="kecil">Bacaan pada pukul {e(_masa_penuh(utama["masa"], kini))}</p></div>''' if utama else ''}
      <ul class="skala" aria-label="Bilangan stesen mengikut status">{skala}</ul>
    </div>
  </div>
</section>

{pasang_html}

<div class="desktop-river-group">
<section class="band" id="sungai">
  <div class="lebar">
    <h2 class="bahagian">Stesen yang melebihi paras normal</h2>
    <p class="intro">Penanda segi tiga pada jalur warna menunjukkan paras air semasa berbanding dengan paras waspada, amaran dan bahaya rasmi JPS Selangor. Masa bacaan dinyatakan bagi setiap stesen.</p>
    <div class="grid">{kad}</div>
    {nota_pengesahan}
  </div>
</section>

<section class="band alt" id="semua">
  <div class="lebar">
    <span id="daerah" aria-hidden="true"></span><span id="normal" aria-hidden="true"></span>
    <h2 class="bahagian">Stesen mengikut daerah</h2>
    <p class="intro">Semua stesen paras air JPS Selangor yang dalam talian. Daerah yang mempunyai stesen melebihi paras normal disenaraikan dahulu. Tekan nama daerah untuk melihat atau menyembunyikan stesennya. Kod stesen, atau nombor ID jika JPS tiada kod, dipaparkan di bawah nama stesen. <span class="arah bawah" aria-hidden="true">▼</span> di bawah paras bahaya, <span class="arah atas" aria-hidden="true">▲</span> melepasi paras bahaya.</p>
    {daerah_html or "<p class='tenang'>Data stesen tidak dapat diperoleh semasa kemas kini ini.</p>"}
  </div>
</section>

{peta_html}
</div>

<section class="band alt" id="cuaca">
  <div class="lebar dua">
    <div{' class="met-split"' if (met_peta or amaran_met) and ramalan else ''}>
      <h2 class="bahagian">Amaran dan ramalan cuaca</h2>
      <p class="intro">Daripada MetMalaysia melalui data terbuka kerajaan.</p>
      <div class="met-side met-observasi">{met_peta}{met_amaran}</div>
      <div class="met-side met-ramalan">{met_ramalan}</div>
    </div>
    <div>
      <h2 class="bahagian">Hujan dalam sejam yang lalu</h2>
      <p class="intro">Bacaan stesen hujan JPS di Selangor.</p>
      {hujan_html}
    </div>
  </div>
</section>

<section class="band" id="pps">
  <div class="lebar">
    <h2 class="bahagian">Pusat pemindahan sementara</h2>
    {pps_html}
  </div>
</section>

<section class="band alt" id="panduan">
  <div class="lebar">
    <h2 class="bahagian">Apa yang perlu dilakukan</h2>
    <p class="intro">Panduan umum mengikut status paras air sungai. Sentiasa patuhi arahan pihak berkuasa di kawasan anda.</p>
    <div class="panduan-grid">{panduan}</div>
  </div>
</section>

<footer class="band">
  <div class="lebar">
    <p>Sumber: paras air sungai daripada <a href="https://infobanjirjps.selangor.gov.my/index.html">JPS Selangor</a>{nota_sumber};
    hujan daripada <a href="https://publicinfobanjir.water.gov.my/?lang=en">JPS Malaysia (publicinfobanjir)</a>;
    amaran dan ramalan cuaca MetMalaysia melalui <a href="https://data.gov.my/">data.gov.my</a>;
    PPS daripada <a href="https://infobencanajkmv2.jkm.gov.my/landing/">InfoBencana JKM</a>.</p>
    <p>Laman ini menyusun semula data rasmi untuk memudahkan rujukan. Jika terdapat perbezaan, rujuk laman rasmi dan patuhi arahan pihak berkuasa.
    Data mentah: <a href="data.json">data.json</a>.</p>
  </div>
</footer>
{peta_js}
<script>{{const r=document.documentElement,b=document.getElementById('tema'),m=matchMedia('(prefers-color-scheme: dark)');const gelap=()=>r.dataset.theme?r.dataset.theme==='dark':m.matches;const lab=()=>{{const g=gelap();b.textContent=g?'Mod cerah':'Mod gelap';b.setAttribute('aria-label',g?'Tukar kepada mod cerah':'Tukar kepada mod gelap')}};b.hidden=false;lab();m.addEventListener('change',lab);b.addEventListener('click',()=>{{const t=gelap()?'light':'dark';r.dataset.theme=t;try{{localStorage.setItem('tema',t)}}catch(e){{}}lab()}})}}</script>
<script>{{const K='nd-buka';let b=[];try{{b=JSON.parse(sessionStorage.getItem(K)||'[]')}}catch(e){{}}for(const id of b){{const d=document.getElementById(id);if(d)d.open=true}}const h=()=>{{const d=location.hash&&document.getElementById(location.hash.slice(1));if(d&&d.tagName==='DETAILS'){{d.open=true;d.scrollIntoView()}}}};h();addEventListener('hashchange',h);for(const d of document.querySelectorAll('details.nd'))d.addEventListener('toggle',()=>{{try{{sessionStorage.setItem(K,JSON.stringify([...document.querySelectorAll('details.nd[open]')].map(x=>x.id)))}}catch(e){{}}}})}}</script>
<script>{METZ_JS}</script>
<script>setTimeout(function r(){{if(document.querySelector('.metz-zoom:not([hidden])'))return setTimeout(r,60000);location.reload()}},300000)</script>
<script>{{if(!{"true" if contoh else "false"}){{const t=new Date("{kini}");if(Date.now()-t.getTime()>3600e3)document.getElementById("basi").hidden=false;}}}}</script>
</body>
</html>
"""


WARNA_STATUS = {"bahaya": "#d4351c", "amaran": "#f47738", "waspada": "#ffdd00", "normal": "#00703c", "luar": "#8a9499"}


def ikon_air(warna, saiz=16, gelap=False):
    """Ikon stesen paras air: petak bucu bulat dengan garis paras dan ombak."""
    f = "#0b0c0c" if gelap else "#fff"
    return (f'<svg class="ik-svg" viewBox="0 0 16 16" width="{saiz}" height="{saiz}" aria-hidden="true">'
            f'<rect x="1.2" y="1.2" width="13.6" height="13.6" rx="3.6" fill="{warna}" stroke="#0b0c0c" stroke-width="1.2"/>'
            f'<path d="M4.2 5.6h7.6" stroke="{f}" stroke-width="1.3" stroke-linecap="round" opacity=".75"/>'
            f'<path d="M3.8 9.6c1.4-1.5 2.8-1.5 4.2 0s2.8 1.5 4.2 0" fill="none" stroke="{f}" stroke-width="1.7" stroke-linecap="round"/></svg>')


def ikon_hujan(titis=2, saiz=20):
    """Ikon hujan: awan dengan titis; bilangan titis ikut kelebatan."""
    isi = {0: "#e6f1fa", 1: "#a9d3f2", 2: "#4a97d9", 3: "#1b4f93"}[titis]
    t = "".join(f'<path d="M{x} 14.6l-1 2.6" stroke="#1d5fa8" stroke-width="1.7" stroke-linecap="round"/>'
                for x in (7.4, 10.4, 13.4)[:titis])
    return (f'<svg class="ik-svg" viewBox="0 0 20 20" width="{saiz}" height="{saiz}" aria-hidden="true">'
            f'<path d="M6.2 12.6h8.1a3.2 3.2 0 0 0 .3-6.4A4.5 4.5 0 0 0 6 7.1a2.75 2.75 0 0 0 .2 5.5z" fill="{isi}" stroke="#0b3d66" stroke-width="1.3" stroke-linejoin="round"/>{t}</svg>')


def ikon_siren(warna="#9aa3a8", aktif=False, saiz=20):
    """Ikon siren: lampu amaran berkubah; ada sinar bila Amaran atau Bahaya."""
    sinar = (f'<path d="M10 1.6v2.2M4.3 3.9l1.5 1.5M15.7 3.9l-1.5 1.5" stroke="{warna}" stroke-width="1.8" stroke-linecap="round"/>'
             if aktif else "")
    return (f'<svg class="ik-svg" viewBox="0 0 20 20" width="{saiz}" height="{saiz}" aria-hidden="true">{sinar}'
            f'<path d="M5.6 15.2V11a4.4 4.4 0 0 1 8.8 0v4.2z" fill="{warna}" stroke="#0b0c0c" stroke-width="1.3" stroke-linejoin="round"/>'
            f'<path d="M8.2 10.6a1.9 1.9 0 0 1 1.8-1.6" stroke="#fff" stroke-width="1.2" stroke-linecap="round" fill="none" opacity=".8"/>'
            f'<rect x="3.6" y="15.2" width="12.8" height="3" rx="1.2" fill="#0b0c0c"/></svg>')


# Peta MET boleh ditekan (zoom ke negeri). Tiada pustaka luar.
METZ_CSS = (".metz [hidden]{display:none!important}.metz svg{display:block;width:100%;height:auto;max-height:360px;"
            "background:#d6e8f5;border:1px solid var(--garis)}.metz path{fill:transparent;stroke:none;cursor:pointer}"
            ".metz path:hover,.metz path:focus-visible{fill:rgba(11,61,122,.14);stroke:#0b3d7a;stroke-width:2px;"
            "vector-effect:non-scaling-stroke;outline:none}.metz-tip{margin:6px 0 0;font-size:14px;font-weight:700}"
            ".metz-balik{font:inherit;font-weight:700;font-size:15px;padding:6px 12px;margin:0 0 10px;border:2px solid var(--ink);"
            "background:var(--bg);color:var(--ink);cursor:pointer}.metz-balik:focus-visible{outline:3px solid #fd0}"
            ".metz-n h3{margin:0 0 8px;font-size:20px}.metz-n img{display:block;width:100%;height:auto;max-height:560px;"
            "object-fit:contain;background:#d6e8f5;border:1px solid var(--garis)}.metz-n p{margin:8px 0}"
            ".metz i.kt{display:inline-block;width:12px;height:12px;margin-right:6px;vertical-align:-1px;"
            "border:1px solid var(--garis)}.metz-j td,.metz-j th{font-size:14px}"
            "@media (prefers-reduced-motion:reduce){.metz *{transition:none!important}}")
METZ_JS = r"""(()=>{for(const z of document.querySelectorAll('.metz')){
const svg=z.querySelector('svg'),peta=z.querySelector('.metz-peta'),zoom=z.querySelector('.metz-zoom'),
balik=zoom.querySelector('.metz-balik'),vb0=svg.getAttribute('viewBox').split(' ').map(Number);
const kurang=matchMedia('(prefers-reduced-motion: reduce)').matches;let sibuk=false;
const tunjuk=n=>{for(const d of zoom.querySelectorAll('.metz-n'))d.hidden=d.dataset.n!==n;
peta.hidden=true;zoom.hidden=false;svg.setAttribute('viewBox',vb0.join(' '));sibuk=false;
z.scrollIntoView({block:'nearest'});balik.focus({preventScroll:true})};
const buka=p=>{if(sibuk)return;sibuk=true;const n=p.dataset.n;
const d=[...zoom.querySelectorAll('.metz-n')].find(x=>x.dataset.n===n),im=d&&d.querySelector('img');
if(im&&!im.src)im.src=im.dataset.src;
const b=p.getBBox(),pad=Math.max(b.width,b.height)*.12,asp=vb0[2]/vb0[3];
let t=[b.x-pad,b.y-pad,b.width+2*pad,b.height+2*pad];
if(t[2]/t[3]<asp){const w=t[3]*asp;t[0]-=(w-t[2])/2;t[2]=w}else{const h=t[2]/asp;t[1]-=(h-t[3])/2;t[3]=h}
if(kurang)return tunjuk(n);let s=null;const D=480;
const langkah=k=>{if(s===null)s=k;let u=Math.max(0,Math.min(1,(k-s)/D));u=1-Math.pow(1-u,3);
svg.setAttribute('viewBox',vb0.map((v,i)=>v+(t[i]-v)*u).join(' '));
if(u<1)requestAnimationFrame(langkah);else setTimeout(()=>tunjuk(n),120)};requestAnimationFrame(langkah)};
z.querySelector('.metz-tip').hidden=false;
for(const p of z.querySelectorAll('path[data-n]')){p.addEventListener('click',()=>buka(p));
p.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();buka(p)}})}
balik.addEventListener('click',()=>{zoom.hidden=true;peta.hidden=false;z.scrollIntoView({block:'nearest'})});
}})();"""

PETA_JS = r'''(()=>{
const D=window.__PETA;if(!D||!window.L)return;
const W={bahaya:'#d4351c',amaran:'#f47738',waspada:'#ffdd00',normal:'#00703c',luar:'#8a9499'};
const LB={bahaya:'Bahaya',amaran:'Amaran',waspada:'Waspada',normal:'Normal',luar:'Tiada bacaan semasa'};
const Z={bahaya:4,amaran:3,waspada:2,normal:1,luar:0};
const $=id=>document.getElementById(id);
const el=(t,c,x)=>{const e=document.createElement(t);if(c)e.className=c;if(x!=null)e.textContent=x;return e};
const BLN=['Januari','Februari','Mac','April','Mei','Jun','Julai','Ogos','September','Oktober','November','Disember'];
const myt=t=>new Date(t+8*3600e3);
const jam=iso=>{if(!iso)return'';const t=new Date(iso).getTime();if(isNaN(t))return'';const m=myt(t),n=myt(Date.now());const h=m.getUTCHours(),b=h<12?'pagi':h<14?'tengah hari':h<19?'petang':'malam';const sama=m.getUTCDate()===n.getUTCDate()&&m.getUTCMonth()===n.getUTCMonth()&&m.getUTCFullYear()===n.getUTCFullYear();return (h%12||12)+'.'+String(m.getUTCMinutes()).padStart(2,'0')+' '+b+(sama?'':', '+m.getUTCDate()+' '+BLN[m.getUTCMonth()])};
const mm=v=>v==null?'tiada bacaan':(Math.round(v*10)/10).toLocaleString('ms-MY')+' mm';
const km=v=>v<1?Math.round(v*1000)+' m':(Math.round(v*10)/10).toLocaleString('ms-MY')+' km';
const hujanKat=v=>v==null||v<=0?null:v<=10?'Ringan':v<=30?'Sederhana':v<=60?'Lebat':'Sangat lebat';
// Hanya dipanggil apabila tiada cerapan positif dalam senarai hujan berdekatan.
// Kekalkan nilai kosong berasingan daripada bacaan 0 mm, bagi kedua-dua tempoh.
const hujanKosong=a=>{
  const bil=k=>a.filter(o=>Number.isFinite(o[k])&&o[k]===0).length;
  const h=bil('h'),i=bil('i');
  return (h?'0 mm sejam lalu pada '+h+' lokasi dengan bacaan tersedia.':'Tiada bacaan hujan sejam lalu yang tersedia dalam lingkungan ini.')
   +' '+(i?'0 mm hari ini pada '+i+' lokasi dengan jumlah harian tersedia setakat cerapan.':'Tiada jumlah hujan harian yang tersedia dalam lingkungan ini.')
   +' Bacaan ini tidak mewakili seluruh kawasan.';
};
const sirenAktif=o=>o.s!=null&&o.s>=1;
const IKA=(c,z,g)=>{const f=g?'#0b0c0c':'#fff';return '<svg class="ik-svg" viewBox="0 0 16 16" width="'+z+'" height="'+z+'" aria-hidden="true"><rect x="1.2" y="1.2" width="13.6" height="13.6" rx="3.6" fill="'+c+'" stroke="#0b0c0c" stroke-width="1.2"/><path d="M4.2 5.6h7.6" stroke="'+f+'" stroke-width="1.3" stroke-linecap="round" opacity=".75"/><path d="M3.8 9.6c1.4-1.5 2.8-1.5 4.2 0s2.8 1.5 4.2 0" fill="none" stroke="'+f+'" stroke-width="1.7" stroke-linecap="round"/></svg>'};
const IKH=(n,z)=>{const isi=['#e6f1fa','#a9d3f2','#4a97d9','#1b4f93'][n];let t='';[7.4,10.4,13.4].slice(0,n).forEach(x=>{t+='<path d="M'+x+' 14.6l-1 2.6" stroke="#1d5fa8" stroke-width="1.7" stroke-linecap="round"/>'});return '<svg class="ik-svg" viewBox="0 0 20 20" width="'+z+'" height="'+z+'" aria-hidden="true"><path d="M6.2 12.6h8.1a3.2 3.2 0 0 0 .3-6.4A4.5 4.5 0 0 0 6 7.1a2.75 2.75 0 0 0 .2 5.5z" fill="'+isi+'" stroke="#0b3d66" stroke-width="1.3" stroke-linejoin="round"/>'+t+'</svg>'};
const IKS=(c,a,z)=>'<svg class="ik-svg" viewBox="0 0 20 20" width="'+z+'" height="'+z+'" aria-hidden="true">'+(a?'<path d="M10 1.6v2.2M4.3 3.9l1.5 1.5M15.7 3.9l-1.5 1.5" stroke="'+c+'" stroke-width="1.8" stroke-linecap="round"/>':'')+'<path d="M5.6 15.2V11a4.4 4.4 0 0 1 8.8 0v4.2z" fill="'+c+'" stroke="#0b0c0c" stroke-width="1.3" stroke-linejoin="round"/><path d="M8.2 10.6a1.9 1.9 0 0 1 1.8-1.6" stroke="#fff" stroke-width="1.2" stroke-linecap="round" fill="none" opacity=".8"/><rect x="3.6" y="15.2" width="12.8" height="3" rx="1.2" fill="#0b0c0c"/></svg>';
const ikon=(h,z)=>L.divIcon({className:'ik',html:h,iconSize:[z,z],iconAnchor:[z/2,z/2],popupAnchor:[0,-z/2]});
const m=L.map('peta',{scrollWheelZoom:false}).setView([3.2,101.45],9);
L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:17,attribution:'&copy; OpenStreetMap'}).addTo(m);
const gA=L.layerGroup().addTo(m),gH=L.layerGroup().addTo(m),gS=L.layerGroup().addTo(m);
const pop=(tajuk,baris)=>{const d=el('div','popup');d.appendChild(el('strong',null,tajuk));for(const b of baris)if(b)d.appendChild(el('div',null,b));return d};
D.sungai.slice().sort((a,b)=>Z[a.a]-Z[b.a]).forEach(o=>{
  const z=Z[o.a]>1?20:13;
  L.marker([o.y,o.x],{icon:ikon(IKA(W[o.a],z,o.a==='waspada'||o.a==='amaran'),z),title:o.n+': '+LB[o.a],zIndexOffset:Z[o.a]*100}).addTo(gA)
   .bindPopup(pop(o.n,[[o.s,o.k?'kod '+o.k:''].filter(Boolean).join(' · '),'Status: '+LB[o.a],o.p==null?'Tiada bacaan':'Paras air: '+o.p.toFixed(2)+' m'+(o.b!=null?' (paras bahaya '+o.b.toFixed(2)+' m)':''),o.t?'Bacaan pukul '+jam(o.t):''].concat((o.k2||[]).map(q=>'Sensor kedua (kod '+q[0]+'): '+(q[1]==null?'tiada bacaan':q[1].toFixed(2)+' m')+', '+LB[q[2]]+(q[3]?', pukul '+jam(q[3]):'')))))});
D.hujan.filter(o=>(o.h||0)>0||(o.i||0)>0).forEach(o=>{
  const k=hujanKat(o.h);const n=!(o.h>0)?0:o.h>30?3:o.h>10?2:1;const z=n>=2?20:17;
  L.marker([o.y,o.x],{icon:ikon(IKH(n,z),z),keyboard:false,zIndexOffset:n*50}).addTo(gH)
   .bindPopup(pop('Hujan: '+o.n,[o.k?'Kod '+o.k:'','Sejam lalu: '+mm(o.h)+(k?' ('+k.toLowerCase()+')':''),'Hari ini: '+mm(o.i),o.t?'Bacaan pukul '+jam(o.t):''].concat((o.l||[]).map(q=>'Stesen kedua di lokasi ini: '+q),o.d2&&!(o.l||[]).length?['Lokasi ini ada dua stesen hujan; bacaan tertinggi dipaparkan.']:[])))});
D.siren.forEach(o=>{
  const a=o.s>=1,z=a?22:15;
  L.marker([o.y,o.x],{icon:ikon(IKS(o.s>=2?W.bahaya:o.s===1?W.amaran:'#9aa3a8',a,z),z),keyboard:false,zIndexOffset:a?900:0}).addTo(gS)
   .bindPopup(pop('Siren: '+o.n,[D.sirenLabel[String(o.s)]||'Status tidak diketahui',o.t?'Kemas kini pukul '+jam(o.t):'']))});
// ---- air pasang besar: penanda di pantai setiap daerah, waktu puncak seterusnya
const gP=L.layerGroup().addTo(m);
const HARI=['Ahad','Isnin','Selasa','Rabu','Khamis','Jumaat','Sabtu'];
const hhmm=t=>{const d=myt(t);return String(d.getUTCHours()).padStart(2,'0')+':'+String(d.getUTCMinutes()).padStart(2,'0')};
const hariL=t=>{const a=myt(t),n=myt(Date.now());const k=Math.round((Date.UTC(a.getUTCFullYear(),a.getUTCMonth(),a.getUTCDate())-Date.UTC(n.getUTCFullYear(),n.getUTCMonth(),n.getUTCDate()))/864e5);return k===0?'hari ini':k===1?'esok':HARI[a.getUTCDay()]+' '+a.getUTCDate()};
const tempoh=ms=>{const x=Math.max(0,Math.round(ms/6e4)),j=Math.floor(x/60),n=x%60;return j?j+' jam'+(n?' '+n+' minit':''):n+' minit'};
const pPuncak=o=>{const now=Date.now();const a=o.p.map(q=>({w:Date.parse(q[0]),f:Date.parse(q[1]),h:q[2]?Date.parse(q[2]):null,t:q[3]}))
  .filter(q=>(q.h||q.f)+36e5>=now);if(!a.length)return null;const kini=a[0].f-36e5<=now;return{a,kini,n:a[0]}};
const pMasa=q=>q.h?hhmm(q.f)+' hingga '+hhmm(q.h):hhmm(q.w);
const pRingkas=(o,P)=>{const q=P.n,now=Date.now();
  return P.kini?'Dalam lingkungan waktu puncak ramalan ('+pMasa(q)+')':'Puncak ramalan seterusnya '+pMasa(q)+' '+hariL(q.w)+', dalam '+tempoh(q.f-now)+(q.t!=null?', '+q.t.toFixed(1)+' m':'')};
(D.pasang||[]).forEach(o=>{const P=pPuncak(o);if(!P)return;
  const label=P.kini?'Dekat puncak ramalan':(hariL(P.n.w)==='hari ini'?'':hariL(P.n.w)==='esok'?'esok ':HARI[myt(P.n.w).getUTCDay()].slice(0,3)+' ')+hhmm(P.n.w);
  const ic=L.divIcon({className:'pin-pasang'+(P.kini?' kini':''),html:'<svg viewBox="0 0 20 12" aria-hidden="true"><path d="M1 8c3-4 5-4 8 0s5 4 9 0M1 4c3-4 5-4 8 0s5 4 9 0"/></svg><span>'+label+'</span>',iconSize:null,iconAnchor:[12,11]});
  const d=el('div','popup');d.appendChild(el('strong',null,'Air pasang besar: '+o.d));
  d.appendChild(el('div',null,pRingkas(o,P)));
  const ul=el('ul','pasang-senarai');P.a.slice(1,5).forEach(q=>ul.appendChild(el('li',null,(hariL(q.w)[0].toUpperCase()+hariL(q.w).slice(1))+', '+pMasa(q)+(q.t!=null?' · '+q.t.toFixed(1)+' m':''))));
  if(ul.childNodes.length){d.appendChild(el('div','kecil','Puncak berikutnya:'));d.appendChild(ul)}
  d.appendChild(el('div',null,'Kawasan rendah berhampiran pantai lebih mudah banjir jika hujan lebat turun ketika air pasang memuncak.'));
  d.appendChild(el('div','kecil',o.sb+'. Waktu Malaysia.'));
  const a=el('a',null,'Jadual penuh air pasang');a.href='#pasang';d.appendChild(a);
  L.marker([o.y,o.x],{icon:ic,title:'Air pasang besar '+o.d+': '+(P.kini?'dalam lingkungan puncak ramalan':'puncak ramalan '+pMasa(P.n)+' '+hariL(P.n.w)),zIndexOffset:500}).addTo(gP).bindPopup(d,{maxWidth:260})});
const lb=(h,t)=>'<span class="ik">'+h+'</span>'+t;
const lapis={[lb(IKA(W.normal,16),'Paras air')]:gA,[lb(IKH(2,18),'Hujan (sejam lalu / hari ini)')]:gH,[lb(IKS(W.amaran,true,18),'Siren')]:gS};if(gP.getLayers().length)lapis[lb('<svg class="ik-svg" viewBox="0 0 20 12" width="18" height="11" aria-hidden="true"><path d="M1 8c3-4 5-4 8 0s5 4 9 0M1 4c3-4 5-4 8 0s5 4 9 0" fill="none" stroke="#1d70b8" stroke-width="2" stroke-linecap="round"/></svg>','Air pasang besar')]=gP;
L.control.layers(null,lapis,{collapsed:false}).addTo(m);

// ---- semak kawasan: lokasi hanya digunakan dalam pelayar ini, tidak disimpan atau dihantar
const R0=6371,rad=x=>x*Math.PI/180;
const jarak=(a,b,c,d)=>{const p=rad(c-a),q=rad(d-b);const h=Math.sin(p/2)**2+Math.cos(rad(a))*Math.cos(rad(c))*Math.sin(q/2)**2;return 2*R0*Math.asin(Math.sqrt(h))};
let saya=null,bulatan=null;
const hasil=$('kawasan-hasil'),btn=$('kawasan-btn'),jej=$('kawasan-jejari');
function papar(lat,lon,sumber){
  const R=+jej.value||10;
  if(saya)m.removeLayer(saya);if(bulatan)m.removeLayer(bulatan);
  saya=L.marker([lat,lon],{icon:L.divIcon({className:'pin-saya',iconSize:[18,18]}),title:'Lokasi anda'}).addTo(m);
  bulatan=L.circle([lat,lon],{radius:R*1000,color:'#1d70b8',weight:2,fillOpacity:.06,interactive:false}).addTo(m);
  m.fitBounds(bulatan.getBounds(),{padding:[10,10]});
  const tambah=a=>a.map(o=>Object.assign({},o,{d:jarak(lat,lon,o.y,o.x)})).sort((a,b)=>a.d-b.d);
  const S=tambah(D.sungai),H=tambah(D.hujan),SR=tambah(D.siren);
  const dlm=a=>a.filter(o=>o.d<=R);
  const sD=dlm(S),naik=sD.filter(o=>Z[o.a]>=2).sort((a,b)=>Z[b.a]-Z[a.a]||a.d-b.d);
  const hSemua=dlm(H);
  const hD=hSemua.filter(o=>(o.h||0)>0||(o.i||0)>0).sort((a,b)=>(b.h||0)-(a.h||0)||(b.i||0)-(a.i||0));
  const srD=dlm(SR).filter(sirenAktif);
  const lebat=hD.filter(o=>(o.h||0)>30);
  const tertinggi=naik.length?naik[0].a:null;
  let tahap='normal',tajuk,isi;
  if(tertinggi==='bahaya'||tertinggi==='amaran'){tahap=tertinggi;tajuk='Ada stesen pada paras '+LB[tertinggi]+' dalam lingkungan '+R+' km dari lokasi anda';
    isi='Bersedia untuk berpindah jika diarahkan. Jauhi sungai dan kawasan rendah, dan patuhi arahan pihak berkuasa.';}
  else if(tertinggi==='waspada'){tahap='waspada';tajuk='Ada stesen pada paras Waspada dalam lingkungan '+R+' km dari lokasi anda';
    isi='Pantau keadaan dan bersedia jika paras air terus naik.';}
  else if(srD.length){const sb=srD.some(o=>o.s>=2);tahap=sb?'bahaya':'amaran';tajuk='Ada siren JPS pada status '+(sb?'Bahaya':'Amaran')+' dalam lingkungan '+R+' km dari lokasi anda';isi='Semak keadaan sekeliling, bersedia untuk berpindah jika diarahkan dan patuhi arahan pihak berkuasa.';}
  else if(lebat.length){tahap='waspada';tajuk='Hujan lebat direkodkan dalam sejam yang lalu berhampiran lokasi anda';isi='Banjir kilat boleh berlaku walaupun paras sungai masih normal. Elakkan kawasan rendah.';}
  else if(sD.length){const n=sD.filter(o=>o.a==='normal').length;const tiada=sD.length-n;
    if(n){tahap=tiada?'luar':'normal';tajuk=n+' lokasi pemantauan dengan bacaan semasa mencatat paras normal dalam lingkungan '+R+' km';
      isi=tiada+' lokasi tanpa bacaan semasa yang sah. Paras normal di stesen tidak bermakna kawasan bebas banjir.';}
    else{tahap='luar';tajuk='Bacaan semasa belum mencukupi dalam lingkungan '+R+' km';isi='Semak Public InfoBanjir dan patuhi arahan pihak berkuasa.';}}
  else{tahap='luar';tajuk='Tiada stesen paras air JPS Selangor dalam lingkungan '+R+' km dari lokasi anda';isi=S.length?'Stesen paling hampir ialah '+S[0].n+', '+km(S[0].d)+' dari lokasi anda ('+LB[S[0].a]+').':'';}
  const luar=S.length&&S[0].d>40;
  hasil.replaceChildren();hasil.hidden=false;hasil.className='kawasan-hasil '+tahap;
  const k=el('div','kawasan-kotak');k.appendChild(el('h3',null,tajuk));if(isi)k.appendChild(el('p',null,isi));
  if(luar)k.appendChild(el('p',null,'Lokasi anda kelihatan berada di luar Selangor. Laman ini hanya meliputi stesen JPS Selangor.'));
  hasil.appendChild(k);
  const senarai=(t,a,f,kosong)=>{const s=el('div','kawasan-senarai');s.appendChild(el('h4',null,t));if(!a.length){s.appendChild(el('p','kecil',kosong));return s}
    const ul=el('ul');a.forEach(o=>{const li=el('li');li.appendChild(f(o));ul.appendChild(li)});s.appendChild(ul);return s};
  const g=el('div','kawasan-grid');
  const sTunjuk=(naik.length?naik:sD).slice(0,5);
  g.appendChild(senarai('Paras air sungai',sTunjuk,o=>{const f=document.createDocumentFragment();const t=el('span','titik '+o.a);f.appendChild(t);
    f.appendChild(el('strong',null,o.n));f.appendChild(el('span','kecil',' '+LB[o.a]+(o.p!=null?', '+o.p.toFixed(2)+' m':'')+' · '+km(o.d)+(o.t?' · pukul '+jam(o.t):'')));return f},
    'Tiada stesen paras air dalam lingkungan ini.'));
  g.appendChild(senarai('Hujan',hD.slice(0,5),o=>{const f=document.createDocumentFragment();f.appendChild(el('strong',null,o.n));
    f.appendChild(el('span','kecil',' '+mm(o.h)+' sejam lalu'+(hujanKat(o.h)?' ('+hujanKat(o.h).toLowerCase()+')':'')+', '+mm(o.i)+' hari ini · '+km(o.d)+(o.t?' · pukul '+jam(o.t):'')));return f},
    hujanKosong(hSemua)));
  if(D.siren.length)g.appendChild(senarai('Siren',dlm(SR).slice(0,3),o=>{const f=document.createDocumentFragment();f.appendChild(el('strong',null,o.n));
    f.appendChild(el('span','kecil',' '+(D.sirenLabel[String(o.s)]||'Status tidak diketahui')+' · '+km(o.d)));return f},'Tiada siren JPS dalam lingkungan ini.'));
  const PS=tambah((D.pasang||[]).filter(o=>pPuncak(o))).filter(o=>o.d<=25);
  if(PS.length)g.appendChild(senarai('Air pasang besar',PS.slice(0,1),o=>{const P=pPuncak(o);const f=document.createDocumentFragment();f.appendChild(el('strong',null,'Pantai '+o.d));
    f.appendChild(el('span','kecil',' '+pRingkas(o,P)+' · '+km(o.d)));return f},''));
  hasil.appendChild(g);
  hasil.appendChild(el('p','kecil penafian',(sumber==='peta'?'Lokasi dipilih pada peta. ':'')+'Semakan ini berdasarkan bacaan stesen JPS yang berhampiran dan bukan jaminan keselamatan kawasan anda. Dalam kecemasan, hubungi 999 dan patuhi arahan pihak berkuasa.'));
  hasil.focus({preventScroll:true});
}
let akhir=null;
function semak(){
  if(!navigator.geolocation){hasil.hidden=false;hasil.className='kawasan-hasil';hasil.textContent='Pelayar ini tidak menyokong pengesanan lokasi. Tekan mana-mana tempat pada peta untuk memilih lokasi anda.';return}
  btn.disabled=true;btn.textContent='Mengesan lokasi…';
  navigator.geolocation.getCurrentPosition(p=>{btn.disabled=false;btn.textContent='Semak semula';akhir=[p.coords.latitude,p.coords.longitude,'gps'];try{sessionStorage.setItem('semak','1')}catch(e){}papar(...akhir)},
    e=>{btn.disabled=false;btn.textContent='Semak kawasan saya';hasil.hidden=false;hasil.className='kawasan-hasil';
      hasil.textContent=e.code===1?'Akses lokasi tidak dibenarkan. Benarkan lokasi dalam tetapan pelayar, atau tekan mana-mana tempat pada peta untuk memilih lokasi anda.':'Lokasi tidak dapat dikesan. Cuba lagi, atau tekan mana-mana tempat pada peta untuk memilih lokasi anda.'},
    {enableHighAccuracy:true,timeout:15000,maximumAge:120000});
}
btn.addEventListener('click',semak);
jej.addEventListener('change',()=>{if(akhir)papar(...akhir)});
m.on('click',ev=>{akhir=[ev.latlng.lat,ev.latlng.lng,'peta'];papar(...akhir)});
try{if(sessionStorage.getItem('semak')==='1')semak()}catch(e){}
})();'''


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--keluar", default="_site")
    p.add_argument("--contoh", help="fail JSON data simpanan untuk pratonton")
    p.add_argument("--nota-contoh", default=None)
    p.add_argument("--sejarah", help="data.json kemas kini sebelumnya (untuk trend dan graf 24 jam)")
    a = p.parse_args()
    lama = None
    if a.sejarah and os.path.exists(a.sejarah):
        try:
            with open(a.sejarah, encoding="utf-8") as f:
                lama = json.load(f)
        except (OSError, ValueError):
            log("Data sebelumnya tidak dapat dibaca; trend bermula semula")
    if a.contoh:
        with open(a.contoh, encoding="utf-8") as f:
            data = json.load(f)
    else:
        data = kumpul(lama)
    if not data["sungai"] and data.get("sungai_ralat") and not a.contoh:
        # jangan ganti laman yang ada dengan laman kosong; laman lama kekal dengan masa kemas kininya
        log("Paras air tidak dapat dibaca; laman tidak dikemas kini")
        return 1
    try:
        tanda_beku(data, lama)
    except Exception as e:
        log(f"Bacaan beku: ralat ({type(e).__name__}: {e})")
    buang_mustahil(data)
    try:
        semak_nilai(data)
    except Exception as e:
        log(f"Semakan nilai: ralat ({type(e).__name__}: {e})")
    try:
        tanda_lonjak(data, lama)
    except Exception as e:
        log(f"Lonjakan: ralat ({type(e).__name__}: {e})")
    gabung_sejarah(data, lama)
    try:
        data["semakan"] = semak_data(data, lama)
        for x in data["semakan"]:
            log(f"Semakan data: {x['t']}")
    except Exception as e:
        log(f"Semakan data: ralat ({type(e).__name__}: {e})")
        data["semakan"] = []
    data["kembar"] = [[_kunci(data["sungai"][i]) for i in g] for g in kumpulan_kembar(data["sungai"]) if len(g) > 1]
    data["lokasi_berasingan"] = LOKASI_BERASINGAN
    try:
        pantau_stesen(data, lama)
    except Exception as e:
        log(f"Pemantauan stesen: ralat ({type(e).__name__}: {e})")
        data["pemantauan_stesen"] = {"masa_semakan": data.get("dikemas_kini"), "ralat": type(e).__name__}
    os.makedirs(a.keluar, exist_ok=True)
    if data.get("met"):
        data["met"]["peta"] = jana_peta_met(data["met"], a.keluar)
    with open(os.path.join(a.keluar, "index.html"), "w", encoding="utf-8") as f:
        f.write(jana_html(data, a.nota_contoh))
    with open(os.path.join(a.keluar, "data.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    log(f"Laman ditulis ke {a.keluar}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
