"""Lapisan lembangan JPS Selangor; hanya konteks geografi, bukan logik amaran.

Fail GIS statik versi terkunci, WGS84, tiada panggilan rangkaian semasa bina.
Padanan titik sensor dibuat pada geometri asal; paparan peta dipisahkan mengikut ID.
"""
import collections
import datetime as dt
import gzip
import hashlib
import json
import math
from pathlib import Path

SOURCE = "https://jpsselgis.selangor.gov.my/gis/rest/services/AppHydro/Informasi_Sungai/FeatureServer/2"
STATIC = Path(__file__).resolve().parent / "gis" / "lembangan-jps-2026-12-27.geojson.gz"
META = STATIC.with_suffix(".meta.json")
BORDER_M = 20  # margin konservatif untuk lokasi pada/hampir batas sumber; bukan standard rasmi JPS.
MAX_GZIP_BYTES = 150_000  # sasaran setiap fail paparan; jangan potong geometri untuk mencapainya.
STATUSES = ("normal", "waspada", "amaran", "bahaya")
MYT = dt.timezone(dt.timedelta(hours=8))


def finite(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def coord(v):
    return isinstance(v, (list, tuple)) and len(v) >= 2 and all(finite(x) for x in v[:2]) and -180 <= v[0] <= 180 and -90 <= v[1] <= 90


def timestamp(v):
    try:
        t = dt.datetime.fromisoformat(v)
        return t.astimezone(MYT) if t.tzinfo is not None else None
    except (TypeError, ValueError, OverflowError):
        return None


def fresh(t, now):
    t, now = timestamp(t), timestamp(now)
    return bool(t and now and dt.timedelta(0) <= now-t <= dt.timedelta(hours=3))


def _bbox(rings):
    x = [p[0] for r in rings for p in r]
    y = [p[1] for r in rings for p in r]
    return min(x), min(y), max(x), max(y)


def read_features(raw):
    if not isinstance(raw, dict) or raw.get("type") != "FeatureCollection" or raw.get("crs", {}).get("properties", {}).get("name") != "EPSG:4326":
        raise ValueError("GIS mesti GeoJSON FeatureCollection EPSG:4326")
    features = raw.get("features")
    if not isinstance(features, list) or not features:
        raise ValueError("GIS tiada poligon")
    out = collections.defaultdict(list)
    names = {}
    seen = set()
    for f in features:
        if not isinstance(f, dict) or f.get("type") != "Feature":
            raise ValueError("Ciri GIS tidak sah")
        p, g = f.get("properties"), f.get("geometry")
        if not isinstance(p, dict) or not isinstance(g, dict):
            raise ValueError("Ciri GIS tidak lengkap")
        key, name = p.get("ID_BASIN"), p.get("NAME")
        if not isinstance(key, int) or isinstance(key, bool) or not (0 < key < 100000) or not isinstance(name, str) or not name.strip():
            raise ValueError("ID/nama lembangan tidak sah")
        if key in names and names[key] != name.strip():
            raise ValueError("Satu ID mempunyai dua nama")
        names[key] = name.strip()
        if g.get("type") == "Polygon":
            polygons = [g.get("coordinates")]
        elif g.get("type") == "MultiPolygon":
            polygons = g.get("coordinates")
        else:
            raise ValueError("Geometri bukan poligon")
        if not isinstance(polygons, list) or not polygons:
            raise ValueError("Poligon kosong")
        for poly in polygons:
            if not isinstance(poly, list) or not poly:
                raise ValueError("Cincin kosong")
            for r in poly:
                if not isinstance(r, list) or len(r)<4 or not all(coord(x) and len(x)==2 for x in r) or r[0] != r[-1]:
                    raise ValueError("Cincin tidak lengkap")
                area = sum(a[0]*b[1]-b[0]*a[1] for a,b in zip(r,r[1:]))
                if abs(area) < 1e-14:
                    raise ValueError("Cincin kawasan sifar")
            # JPS layer includes exact duplicate rows. Preserve source count/hash,
            # collapse only byte-equivalent parsed coordinates under the same ID.
            identity=(key,json.dumps(poly,separators=(",",":"),allow_nan=False))
            if identity not in seen:
                seen.add(identity)
                out[key].append((poly, _bbox(poly)))
    return out, names, len(features)


def read_asset(path=STATIC, meta=META):
    """Sahkan versi/hash sumber; kegagalan tidak menggantikan amaran sedia ada."""
    p, mp = Path(path), Path(meta)
    blob = gzip.decompress(p.read_bytes())
    doc = json.loads(mp.read_text(encoding="utf-8"))
    if (doc.get("source") != SOURCE or doc.get("crs")!="EPSG:4326" or
        doc.get("sha256_geojson") != hashlib.sha256(blob).hexdigest() or
        not isinstance(doc.get("retrieved_myt"), str) or not timestamp(doc["retrieved_myt"])):
        raise ValueError("Metadata/hash GIS tidak sepadan")
    if len(blob) > 20_000_000:
        raise ValueError("Saiz GIS tidak munasabah")
    raw = json.loads(blob)
    grouped, names, n = read_features(raw)
    if (doc.get("features") != n or doc.get("basins") != len(grouped) or
        ("unique_polygon_parts" in doc and doc["unique_polygon_parts"] != sum(map(len,grouped.values())))):
        raise ValueError("Kiraan GIS tidak sepadan")
    return grouped, names, doc


def point_ring(x, y, ring, border_m=BORDER_M):
    """Ray cast + jarak minimum ke ruas (WGS84, unjuran tempatan pada latitud titik).
    Pulangan 1 dalam, 0 luar, -1 pada/hampir batas; lubang diproses berasingan.
    """
    dx = 111195 * math.cos(math.radians(y)); dy = 111195
    inside = False
    for a, b in zip(ring, ring[1:]):
        ax, ay = (a[0]-x)*dx, (a[1]-y)*dy
        bx, by = (b[0]-x)*dx, (b[1]-y)*dy
        vx, vy = bx-ax, by-ay
        den = vx*vx+vy*vy
        t = max(0, min(1, -(ax*vx+ay*vy)/den)) if den else 0
        if math.hypot(ax+t*vx, ay+t*vy) <= border_m:
            return -1
        if (a[1] > y) != (b[1] > y) and x < ((b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0]):
            inside = not inside
    return int(inside)


def match(lon, lat, grouped, border_m=BORDER_M):
    if not coord((lon,lat)):
        return None, "koordinat_tiada"
    hits, boundary = set(), set()
    margin_y = border_m / 111195.0
    margin_x = margin_y / max(.01, math.cos(math.radians(lat)))
    for key, polygons in grouped.items():
        for rings, (xmin,ymin,xmax,ymax) in polygons:
            if not (xmin-margin_x <= lon <= xmax+margin_x and ymin-margin_y <= lat <= ymax+margin_y):
                continue
            r = point_ring(lon,lat,rings[0],border_m)
            if r == -1:
                boundary.add(key)
                continue
            if not r:
                continue
            holes = [point_ring(lon,lat,h,border_m) for h in rings[1:]]
            if -1 in holes:
                boundary.add(key)
            elif not any(holes):
                hits.add(key)
    if boundary:
        return None, "sempadan"
    if len(hits)>1:
        return None, "bertindih"
    if len(hits)==1:
        return next(iter(hits)), "padan"
    return None, "luar"


def _source(v):
    return {"jps":"JPS Selangor","pib":"JPS Malaysia (Public InfoBanjir)","lama":"Rekod terdahulu; sumber asal tidak dipastikan"}.get(v,"Sumber rekod tidak dinyatakan")


def river_ok(s, now, is_current):
    return finite(s.get("paras")) and bool(is_current(s,now))


def build_context(data, grouped, names, meta, group_indices, representatives, is_current, trend):
    """Satu bacaan yang sudah disahkan sistem, satu padanan tepat koordinat.
    Tidak mutasi input/ambang/pemantauan amaran. Lokasi dengan sensor berbeza basin
    dikecualikan; sensor tanpa koordinat tidak diwarisi daripada pasangan F2.
    """
    now = data["dikemas_kini"]
    river = data.get("sungai") or []
    rain = data.get("hujan_peta") or []
    basin = {str(k): {"id":k,"nama":names[k],"sungai":[],"hujan":[],
                       "sensor":0,"sensor_sah":0} for k in grouped}
    counts = collections.Counter()
    def identity(s):
        norm=lambda value: " ".join(str(value or "").casefold().split())
        d,n=norm(s.get("daerah")),norm(s.get("nama_asal") or s.get("nama"))
        return (norm(s.get("kod")),d,n) if d and n else None
    identities=collections.Counter(identity(s) for s in river)
    matches = []
    for s in river:
        ident=identity(s)
        if ident is None or identities[ident]!=1:
            bid,why=None,"identiti_tidak_pasti"
        else:
            bid, why = match(s.get("lon"),s.get("lat"),grouped)
        matches.append((bid,why))
        counts["sensor_"+why] += 1
        if bid is not None:
            entry = basin[str(bid)]
            entry["sensor"] += 1
            entry["sensor_sah"] += int(river_ok(s,now,is_current))
    for n, ids in enumerate(group_indices(river)):
        assigned = {matches[i][0] for i in ids if matches[i][0] is not None}
        # If an actual coordinate is ambiguous/outside/boundary, never infer a location.
        uncertain = any(matches[i][1] not in ("padan","koordinat_tiada") for i in ids)
        if uncertain or len(assigned)!=1:
            counts["lokasi_tidak_pasti"] += 1
            continue
        bid = next(iter(assigned))
        known = [river[i] for i in ids if matches[i][0]==bid]
        reps = representatives(known, now)
        if len(reps)!=1:
            counts["lokasi_tidak_pasti"] += 1
            continue
        s = reps[0]
        ok = river_ok(s,now,is_current)
        try:
            delta = trend(s,data.get("sejarah") or {}) if ok else None
        except (TypeError, ValueError, KeyError, OverflowError):
            delta = None
        valid_delta = bool(delta and len(delta)==2 and all(finite(v) for v in delta) and 0<delta[1]<=3)
        basin[str(bid)]["sungai"].append({"id":f"l{n}","nama":s.get("nama") or "Stesen tanpa nama",
            "kod":s.get("kod") or None,"daerah":s.get("daerah") or None,
            "lat":s.get("lat"),"lon":s.get("lon"),"aras":s.get("aras") if ok else None,
            "paras":s.get("paras") if ok else None,"masa":s.get("masa") if timestamp(s.get("masa")) else None,
            "sumber":_source(s.get("sumber")),"sensor_padan":len(known),
            "sensor_sah":sum(river_ok(x,now,is_current) for x in known),
            "trend":[round(delta[0],3),round(delta[1],3)] if valid_delta else None})
        counts["lokasi_padan"] += 1
    for n,h in enumerate(rain):
        bid,why = match(h.get("lon"),h.get("lat"),grouped);counts["hujan_"+why]+=1
        if bid is None:
            continue
        ok=fresh(h.get("masa"),now)
        hour=h.get("sejam");day=h.get("hari_ini")
        # baca_peta/sandaran_peta only supplies locations with null readings.
        # Measured rainfall values enter hujan_peta via baca_hujan (PIB).
        # Do not attribute an unmatched coordinate or missing observation to PIB.
        has_observation = bool(timestamp(h.get("masa"))) and any(finite(v) and v>=0 for v in (hour,day))
        source = ("JPS Malaysia (Public InfoBanjir)" if has_observation
                  else "Tiada bacaan; sumber cerapan tidak disahkan")
        hour=hour if ok and finite(hour) and hour>=0 else None
        day=day if ok and timestamp(h.get("masa")).date()==timestamp(now).date() and finite(day) and day>=0 else None
        basin[str(bid)]["hujan"].append({"id":f"h{n}","nama":h.get("nama") or "Titik hujan",
            "kod":h.get("kodp") or h.get("kod") or None,"lat":h.get("lat"),"lon":h.get("lon"),
            "sejam":hour,"hari_ini":day,"masa":h.get("masa") if timestamp(h.get("masa")) else None,
            "sumber":source})
    for b in basin.values():
        b["sungai"].sort(key=lambda s:(s["nama"].casefold(),s["id"]))
        b["hujan"].sort(key=lambda s:(s["nama"].casefold(),s["id"]))
        b["lokasi_sah"] = sum(s["aras"] is not None for s in b["sungai"])
        b["lokasi"] = len(b["sungai"])
        b["hujan_sah"] = sum(h["sejam"] is not None or h["hari_ini"] is not None for h in b["hujan"])
        b["hujan_lokasi"] = len(b["hujan"])
    return {"schema":1,"masa_semakan":now,"sumber_gis":meta.get("source"),"versi":meta.get("sha256_geojson"),
            "masa_ambil_gis":meta.get("retrieved_myt"),"tarikh_kemas_kini_gis":meta.get("source_updated"),
            "margin_sempadan_m":BORDER_M,"kiraan":dict(counts),"jumlah_sensor":len(river),
            "jumlah_lokasi":len(group_indices(river)),"jumlah_hujan_lokasi":len(rain),
            "lembangan":basin}


def publish_geometry(grouped, names, metadata, outdir):
    """Simpan geometri tepat setiap ID, fetch hanya yang dipilih. Jika sasaran
    saiz dilampaui, jangan potong/simplifikasi senyap; lapisan ditahan dan teks kekal.
    """
    dst = Path(outdir) / "lembangan"
    dst.mkdir(exist_ok=True, parents=True)
    info={}
    for bid, polys in grouped.items():
        geom={"type":"Feature","properties":{"ID_BASIN":bid,"NAME":names[bid]},
              "geometry":{"type":"MultiPolygon","coordinates":[rings for rings,_ in polys]}}
        content=json.dumps(geom,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()
        compressed=len(gzip.compress(content,mtime=0))
        key=str(bid)
        if compressed>MAX_GZIP_BYTES:
            info[key]={"fail":None,"gzip_bait":compressed,"sebab":"melebihi_bajet"}
            continue
        name=f"{bid}-{metadata['sha256_geojson'][:12]}.geojson"
        (dst/name).write_bytes(content)
        info[key]={"fail":f"lembangan/{name}","gzip_bait":compressed,"bait":len(content)}
    return info
