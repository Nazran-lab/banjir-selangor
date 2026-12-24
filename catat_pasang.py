#!/usr/bin/env python3
"""Catat beza waktu antara puncak air pasang Klang dan puncak paras air setiap stesen JPS Selangor di daerah pantai.

Rakaman sahaja: tidak mengubah amaran, laman atau menghantar apa-apa. Berhenti sendiri selepas 28 Dis 2026 12 tengah hari.
Sumber paras: data.json laman Pantau Banjir Selangor (salinan JPS Selangor, kunci "sejarah" 24 jam).
"""
import argparse, datetime as dt, json, os, statistics, sys, urllib.request

MY = dt.timezone(dt.timedelta(hours=8))
TAMAT = dt.datetime(2026, 12, 28, 12, 0, tzinfo=MY)
DAERAH = {"klang", "kuala selangor", "sabak bernam", "kuala langat", "sepang"}

# Waktu air pasang tinggi Pelabuhan Klang (waktu Malaysia).
# phn = grafik JPBD Klang (MetMalaysia + PHN), atlas = tidesatlas.com Pelabuhan Klang (tolok TICON-4), dibaca 24 Dis.
PASANG = [
    ("2026-12-23T17:33", 4.6, None, None, ""),
    ("2026-12-24T05:50", 5.0, "2026-12-24T05:38", 4.97, ""),
    ("2026-12-24T18:24", 4.9, "2026-12-24T18:23", 4.81, ""),
    ("2026-12-25T06:38", 5.1, "2026-12-25T06:31", 5.02, ""),
    ("2026-12-25T19:13", 5.0, "2026-12-25T19:10", 5.01, ""),
    ("2026-12-26T07:23", 5.0, "2026-12-26T07:20", 4.99, ""),
    ("2026-12-26T19:13", 5.0, "2026-12-26T19:55", 5.11, "waktu grafik 19:13 mungkin salah salin (sama dengan 25 Dis)"),
    ("2026-12-27T08:07", 4.9, "2026-12-27T08:04", 4.88, ""),
    ("2026-12-27T20:45", 5.0, "2026-12-27T20:39", 5.11, ""),
]
SEBELUM, SELEPAS = dt.timedelta(minutes=120), dt.timedelta(minutes=240)
MUARA = ["BKLG0005L", "BKLG0030L"]  # stesen kuala Sungai Klang, untuk banding sumber waktu


def t(s):
    x = dt.datetime.fromisoformat(s)
    return x if x.tzinfo else x.replace(tzinfo=MY)


def jam(x):
    return x.astimezone(MY).strftime("%d/%m %H:%M")


def puncak(siri, T, akhir_data):
    """Cari puncak dalam tetingkap [T-2j, T+4j]. Pulang dict atau None."""
    w = [(m, p) for m, p in siri if T - SEBELUM <= m <= T + SELEPAS]
    if len(w) < 3:
        return {"status": "data kurang"}
    i = max(range(len(w)), key=lambda k: w[k][1])
    if i == len(w) - 1:
        if akhir_data < T + SELEPAS:
            return {"status": "belum lengkap", "terakhir": w[i][0], "paras": w[i][1]}
        return {"status": "tiada puncak jelas"}
    if i == 0:
        return {"status": "tiada puncak jelas"}
    (t0, p0), (t1, p1), (t2, p2) = w[i - 1], w[i], w[i + 1]
    # Anggar waktu puncak sebenar dengan parabola melalui 3 bacaan (jarak bacaan 45-75 min).
    x0, x2 = (t0 - t1).total_seconds() / 60, (t2 - t1).total_seconds() / 60
    a_num = (p0 - p1) / x0 - (p2 - p1) / x2
    a = a_num / (x0 - x2) if x0 != x2 else 0
    b = (p0 - p1) / x0 - a * x0 if x0 else 0
    anggar = t1
    if a < 0:
        v = -b / (2 * a)
        v = max(x0, min(x2, v))
        anggar = t1 + dt.timedelta(minutes=v)
    sebelum = [p for m, p in siri if T - dt.timedelta(hours=9) <= m <= t1]
    naik = round(p1 - min(sebelum), 3) if sebelum else None
    return {"status": "ok", "bacaan_puncak": t1, "anggar_puncak": anggar, "paras": p1, "naik": naik}


def baca(sumber):
    if sumber.startswith("http"):
        with urllib.request.urlopen(sumber, timeout=60) as r:
            return json.load(r)
    with open(sumber) as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="https://nazran-lab.github.io/banjir-selangor/data.json")
    ap.add_argument("--folder", default="catatan_pasang")
    ap.add_argument("--kini", default=None)
    a = ap.parse_args()
    kini = t(a.kini) if a.kini else dt.datetime.now(MY)
    if kini > TAMAT:
        print("Tempoh rakaman tamat (28 Dis 2026). Tiada apa dibuat. Workflow ini boleh dipadam.")
        return
    d = baca(a.data)
    os.makedirs(a.folder, exist_ok=True)
    fail = os.path.join(a.folder, "rekod.json")
    try:
        rekod = json.load(open(fail))
    except (OSError, ValueError):
        rekod = {"nota": "Rakaman sahaja. Sumber paras: JPS Selangor melalui data.json Pantau Banjir. Waktu Malaysia.", "pasang": {}}
    stesen = {}
    for s in d.get("sungai") or []:
        if (s.get("daerah") or "").strip().lower() in DAERAH:
            k = s.get("kod") or f"{s.get('daerah')}|{s.get('nama')}"
            stesen[k] = s
    sej = d.get("sejarah") or {}
    for T_s, h_phn, A_s, h_atlas, nota in PASANG:
        T = t(T_s)
        A = t(A_s) if A_s else None
        if T > kini:
            continue
        kunci_T = T_s
        sedia = rekod["pasang"].setdefault(kunci_T, {"phn": T_s, "tinggi_phn": h_phn, "atlas": A_s, "tinggi_atlas": h_atlas, "nota": nota, "stesen": {}})
        for k, s in stesen.items():
            siri = []
            for m, p in sej.get(k) or []:
                try:
                    siri.append((t(m), float(p)))
                except (TypeError, ValueError):
                    pass
            siri.sort()
            if not siri:
                continue
            if siri[0][0] > T - SEBELUM:
                continue  # tetingkap tidak penuh dalam data 24 jam ini
            r = puncak(siri, T, siri[-1][0])
            if r is None:
                continue
            lama = sedia["stesen"].get(k)
            if lama and lama.get("status") == "ok" and r["status"] != "ok":
                continue  # jangan tulis ganti rekod lengkap
            masuk = {"nama": s.get("nama"), "daerah": s.get("daerah"), "sungai": s.get("sungai"), "status": r["status"]}
            if r["status"] == "ok":
                ap_ = r["anggar_puncak"]
                masuk.update({
                    "bacaan_puncak": r["bacaan_puncak"].isoformat(timespec="minutes"),
                    "anggar_puncak": ap_.isoformat(timespec="minutes"),
                    "paras_puncak": r["paras"], "naik": r["naik"],
                    "lewat_phn_min": round((ap_ - T).total_seconds() / 60),
                    "lewat_atlas_min": round((ap_ - A).total_seconds() / 60) if A else None,
                })
            elif r["status"] == "belum lengkap":
                masuk.update({"bacaan_terakhir": r["terakhir"].isoformat(timespec="minutes"), "paras_terakhir": r["paras"]})
            sedia["stesen"][k] = masuk
    rekod["data_jps_dikemas_kini"] = d.get("dikemas_kini")
    rekod["dijana"] = kini.isoformat(timespec="minutes")
    with open(fail, "w") as f:
        json.dump(rekod, f, ensure_ascii=False, indent=1, sort_keys=True)
    with open(os.path.join(a.folder, "ringkasan.md"), "w") as f:
        f.write(ringkasan(rekod, kini))
    print(ringkasan(rekod, kini))


def ringkasan(rekod, kini):
    L = [f"# Beza waktu air pasang Klang dan puncak paras JPS Selangor",
         f"Dijana {jam(kini)}. Data JPS Selangor dikemas kini {jam(t(rekod['data_jps_dikemas_kini']))}." if rekod.get("data_jps_dikemas_kini") else "",
         "Lewat = anggaran waktu puncak stesen tolak waktu air pasang (minit; negatif = lebih awal). Naik = beza paras dari surut sebelumnya (m).",
         "Bacaan JPS setiap 45-75 minit; waktu puncak dianggar dengan lengkung melalui 3 bacaan, jadi masih boleh tersasar sekitar 15-30 minit.", ""]
    L.append("## Setiap air pasang")
    per = {}
    for T_s in sorted(rekod["pasang"]):
        P = rekod["pasang"][T_s]
        L.append(f"### {jam(t(T_s))} (grafik {P['tinggi_phn']} m" + (f"; tidesatlas {jam(t(P['atlas']))[6:]}, {P['tinggi_atlas']} m" if P.get("atlas") else "") + ")" + (f" - {P['nota']}" if P.get("nota") else ""))
        baris = []
        for k, s in sorted(P["stesen"].items(), key=lambda x: (x[1].get("daerah") or "", x[1].get("nama") or "")):
            if s["status"] == "ok" and (s.get("naik") or 0) >= 0.3:
                per.setdefault(k, {"nama": s["nama"], "daerah": s["daerah"], "phn": [], "atlas": [], "naik": []})
                per[k]["phn"].append(s["lewat_phn_min"]); per[k]["naik"].append(s["naik"])
                if s.get("lewat_atlas_min") is not None:
                    per[k]["atlas"].append(s["lewat_atlas_min"])
                baris.append(f"- {s['nama']} ({s['daerah']}): puncak {s['paras_puncak']} m sekitar {jam(t(s['anggar_puncak']))[6:]} (bacaan {jam(t(s['bacaan_puncak']))[6:]}), lewat {s['lewat_phn_min']:+d} min, naik {s['naik']} m")
            elif s["status"] == "belum lengkap":
                baris.append(f"- {s['nama']} ({s['daerah']}): masih naik, {s['paras_terakhir']} m pada {jam(t(s['bacaan_terakhir']))[6:]} (belum lengkap)")
        L += baris or ["- Tiada stesen dengan puncak pasang jelas."]
        L.append("")
    L.append("## Ringkasan setiap stesen (air pasang lengkap sahaja)")
    for k, v in sorted(per.items(), key=lambda x: statistics.median(x[1]["phn"])):
        m = statistics.median(v["phn"])
        jenis = "ikut rapat" if abs(m) <= 30 else ("awal " if m < 0 else "lewat ") + ("30-90 min" if abs(m) <= 90 else "1.5 jam atau lebih")
        L.append(f"- {v['nama']} ({v['daerah']}): lewat biasa {m:+.0f} min ({jenis}), naik biasa {statistics.median(v['naik']):.2f} m, {len(v['phn'])} air pasang")
    semua = {k: v for P in rekod["pasang"].values() for k, v in P["stesen"].items()}
    tak = sorted({v["nama"] + " (" + (v.get("daerah") or "") + ")" for k, v in semua.items() if k not in per and v.get("status") != "belum lengkap"})
    if tak:
        L.append("- Tiada puncak pasang jelas (naik kurang 0.3 m atau tiada puncak): " + ", ".join(tak))
    L.append("")
    L.append("## Sumber waktu mana lebih sepadan (stesen kuala Sungai Klang)")
    for nama_sumber, kunci in (("Grafik JPBD/PHN", "phn"), ("tidesatlas", "atlas")):
        nilai = [x for k in MUARA if k in per for x in per[k][kunci]]
        if len(nilai) >= 3:
            L.append(f"- {nama_sumber}: purata lewat {statistics.mean(nilai):+.0f} min, sebaran {statistics.pstdev(nilai):.0f} min ({len(nilai)} titik). Sebaran lebih kecil = waktu lebih konsisten.")
        else:
            L.append(f"- {nama_sumber}: data belum cukup.")
    L.append("")
    L.append("Rakaman berhenti sendiri selepas 28 Dis 2026 12 tengah hari. Selepas itu workflow catat-pasang.yml boleh dipadam.")
    return "\n".join(x for x in L if x is not None) + "\n"


if __name__ == "__main__":
    main()
