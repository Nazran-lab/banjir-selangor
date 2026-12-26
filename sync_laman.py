#!/usr/bin/env python3
"""Permintaan segar laman daripada SIAR; data rasmi hanya dijana oleh laman_banjir.

Payload ialah permintaan semakan (kod, masa, aras), bukan data untuk diterbitkan.
Tiada rangkaian di sini: keputusan menggunakan fail snapshot yang dibaca oleh workflow.
"""
import argparse
import datetime as dt
import json
import math
import re
from pathlib import Path

from laman_banjir import ARAS, BACAAN_LAMA_JAM, bacaan_semasa

EVENT_TYPE = "verified-river-level"
MAX_OBS = 20
UTZ = dt.timezone.utc
KOD_SAH = re.compile(r"[A-Za-z0-9_.-]{1,40}\Z")
LAYAK = {"amaran", "bahaya"}


def masa_sah(value):
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        t = dt.datetime.fromisoformat(value)
        return t if t.utcoffset() is not None else None
    except (TypeError, ValueError, OverflowError):
        return None


def rekod_permintaan(event, now):
    """Sahihkan, hadkan dan gabungkan permintaan sama; tiada tuntutan paras meter."""
    if not isinstance(event, dict) or event.get("action") != EVENT_TYPE:
        raise ValueError("jenis peristiwa tidak sah")
    payload = event.get("client_payload")
    rows = payload.get("observations") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_OBS:
        raise ValueError("bilangan permintaan tidak sah")
    latest = {}
    for r in rows:
        if not isinstance(r, dict) or set(r) != {"kod", "masa", "aras"}:
            raise ValueError("medan permintaan tidak sah")
        kod, aras, t = r["kod"], r["aras"], masa_sah(r["masa"])
        if not isinstance(kod, str) or not KOD_SAH.fullmatch(kod):
            raise ValueError("kod stesen tidak sah")
        if not isinstance(aras, str) or aras not in LAYAK or t is None:
            raise ValueError("aras atau masa cerapan tidak sah")
        if not dt.timedelta(0) <= now - t <= dt.timedelta(hours=BACAAN_LAMA_JAM):
            raise ValueError("masa cerapan masa hadapan atau lapuk")
        kunci = (t, ARAS.index(aras))
        if kod not in latest or kunci > latest[kod][0]:
            latest[kod] = (kunci, {"kod": kod, "masa": t.isoformat(), "aras": aras})
    return [latest[k][1] for k in sorted(latest)]


def snapshot(path):
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else None
    except (OSError, ValueError, TypeError):
        return None


def baris_kod(snap, kod):
    """Kod tepat mesti merujuk satu sensor unik, bukan ID mentah atau padanan nama."""
    rows = snap.get("sungai")
    if not isinstance(rows, list):
        return None
    return [r for r in rows if isinstance(r, dict) and r.get("kod") == kod]


def angka_sah(v):
    return type(v) is int or (type(v) is float and math.isfinite(v))


def ident(r):
    return (r.get("kod"), r.get("id"), r.get("daerah"), r.get("nama_asal") or r.get("nama"))


def dipenuhi(req, snap, now):
    """Mesti benar-benar cerapan sah pada snapshot; masa bina tidak membuktikan cerapan."""
    if not isinstance(snap, dict):
        return False, "snapshot tidak tersedia"
    raw = baris_kod(snap, req["kod"])
    if raw is None or len(raw) != 1:
        return False, "kod tiada atau tidak unik"
    raw = raw[0]
    build = masa_sah(snap.get("dikemas_kini"))
    meta = snap.get("pemantauan_stesen")
    if not isinstance(meta, dict) or build is None or build > now or masa_sah(meta.get("masa_semakan")) != build:
        return False, "masa bina atau inventori aktif tidak sah"
    rows = meta.get("aktif")
    if not isinstance(rows, list):
        return False, "inventori aktif tidak tersedia"
    rows = [x for x in rows if isinstance(x, dict) and x.get("kod") == req["kod"]]
    if (len(rows) != 1 or ident(rows[0]) != ident(raw)
            or not raw.get("daerah") or not (raw.get("nama_asal") or raw.get("nama"))):
        return False, "stesen belum mempunyai bacaan sah"
    a = rows[0]
    t = masa_sah(raw.get("masa"))
    # Lindungi daripada data lama/beku/masa hadapan, metadata bercanggah dan
    # statistik sah yang hanya berasaskan cap masa bina.
    if (t is None or raw.get("aras") not in ARAS or not angka_sah(raw.get("paras"))
            or not angka_sah(a.get("paras")) or a.get("paras") != raw.get("paras") or a.get("aras") != raw.get("aras")
            or masa_sah(a.get("masa")) != t
            or not bacaan_semasa(raw, build.isoformat())
            or not bacaan_semasa(raw, now.isoformat())):
        return False, "bacaan semasa tidak sah atau bercanggah"
    target = masa_sah(req["masa"])
    if t > target:
        # Cerapan rasmi yang lebih baharu menggantikan cerapan terdahulu.
        return True, f"cerapan lebih baharu {t.isoformat()} ({raw['aras']})"
    if t == target and ARAS.index(raw["aras"]) >= ARAS.index(req["aras"]):
        return True, f"cerapan yang diminta sudah sah {t.isoformat()} ({raw['aras']})"
    return False, f"cerapan belum sepadan {t.isoformat()} ({raw['aras']})"


def keputusan(reqs, snap, now):
    """Tolak identiti kabur jika inventori boleh dibaca; satu bina untuk baki permintaan."""
    diterima, tertinggal, ditolak = [], [], []
    for req in reqs:
        rows = baris_kod(snap, req["kod"]) if isinstance(snap, dict) else None
        if rows is not None and len(rows) != 1:
            ditolak.append((req, "kod tiada atau tidak unik"))
            continue
        diterima.append(req)
        sah, sebab = dipenuhi(req, snap, now)
        if not sah:
            tertinggal.append((req, sebab))
    return diterima, tertinggal, ditolak


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=("gate", "verify"))
    p.add_argument("--snapshot", required=True)
    p.add_argument("--request", required=True)
    p.add_argument("--event")
    p.add_argument("--output")
    p.add_argument("--stage", default="public", choices=("generated", "public"))
    a = p.parse_args(argv)
    now = dt.datetime.now(UTZ)
    snap = snapshot(a.snapshot)
    if a.mode == "gate":
        if not a.event or not a.output:
            p.error("gate memerlukan --event dan --output")
        try:
            reqs = rekod_permintaan(snapshot(a.event), now)
        except ValueError as exc:
            print(f"::warning::SIAR_SYNC ditolak: {exc}")
            reqs = []
        diterima, tertinggal, ditolak = keputusan(reqs, snap, now)
        for req, sebab in ditolak:
            print(f"::warning::SIAR_SYNC ditolak {req['kod']}: {sebab}")
        if diterima and (snap is None or not isinstance(snap.get("sungai"), list)):
            print("::warning::SIAR_SYNC inventori lama tidak boleh dibaca; jana satu snapshot rasmi baharu.")
        for req, sebab in tertinggal:
            print(f"SIAR_SYNC perlu bina {req['kod']} {req['masa']}: {sebab}")
        langkau = "tidak" if tertinggal else "ya"
        # Simpan hanya permintaan yang masih memerlukan bina, bukan payload mentah.
        Path(a.request).write_text(json.dumps([r for r, _ in tertinggal]), encoding="utf-8")
        with open(a.output, "a", encoding="utf-8") as f:
            f.write(f"langkau={langkau}\n")
        print(f"SIAR_SYNC langkau={langkau}; diterima={len(diterima)}; perlu_bina={len(tertinggal)}; ditolak={len(ditolak)}")
        return 0

    # Semak fail permintaan normal yang dihasilkan gate, bukan payload terus.
    # Semakan boleh berlaku selepas cerapan asal berumur >3 jam; hanya cerapan
    # rasmi yang masih segar pada waktu semakan atau lebih baharu diterima.
    try:
        reqs = json.loads(Path(a.request).read_text(encoding="utf-8"))
        if not isinstance(reqs, list) or not 1 <= len(reqs) <= MAX_OBS:
            raise ValueError("tiada permintaan yang perlu disahkan")
        for r in reqs:
            if (not isinstance(r, dict) or set(r) != {"kod", "masa", "aras"}
                    or not isinstance(r["kod"], str) or not KOD_SAH.fullmatch(r["kod"])
                    or not isinstance(r["aras"], str) or r["aras"] not in LAYAK
                    or masa_sah(r["masa"]) is None):
                raise ValueError("fail permintaan tidak sah")
    except (OSError, ValueError):
        print(f"::warning::SIAR_SYNC {a.stage}: fail permintaan tidak boleh dibaca")
        return 2
    gagal = 0
    for req in reqs:
        sah, sebab = dipenuhi(req, snap, now)
        print(f"{'' if sah else '::warning::'}SIAR_SYNC {a.stage} {'disahkan' if sah else 'belum disahkan'} {req['kod']} {req['masa']}: {sebab}")
        gagal += not sah
    return 2 if gagal else 0


if __name__ == "__main__":
    raise SystemExit(main())
