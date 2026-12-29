"""Immediate PPS publication gate; reviewed local snapshot only, no network or writes.

This does not make a different collector/transport. Ordinary direct collection
remains first. The special push (or schedule early-skip override) may publish
only when the reviewed source is strictly newer and generated data matches
that source, or contains complete newer official direct data.
"""
import argparse
import datetime as dt
import json
from pathlib import Path
import jkm_pps as jkm

MAX_PUBLIC=4_000_000
MAX_SNAPSHOT=262_144
ROW_KEYS={"id","idnegeri","negeri","daerah","nama","mukim","buka","seasonmain_id","season_id","mangsa","keluarga"}

def read_json(path,limit):
    try:
        with Path(path).open("rb") as f:raw=f.read(limit+1)
        if len(raw)>limit:return None
        def unique(pairs):
            out={}
            for k,v in pairs:
                if k in out:raise ValueError("duplicate key")
                out[k]=v
            return out
        return json.loads(raw,object_pairs_hook=unique,parse_constant=lambda x:(_ for _ in ()).throw(ValueError("invalid numeric value")))
    except (OSError,ValueError,TypeError):return None

def record(rows,info,now,*,historical=False):
    """Canonical semantic identity; historical completeness checked at source time."""
    try:
        t=jkm.as_time(info.get("masa_sumber"));n=jkm.as_time(now)
        if not t or not n or t>n:return None
        totals=jkm.national_historical_totals(rows,info,now) if historical else jkm.national_list_totals(rows,info,now)
        if totals is None or not jkm.positive_id(info.get("musim_utama")):return None
        if any(not isinstance(r,dict) or set(r)!=ROW_KEYS or not all(jkm.positive_id(r[k])==r[k] for k in ("id","idnegeri","seasonmain_id","season_id")) or any(type(r[k]) is not int or r[k]<0 for k in ("keluarga","mangsa")) for r in rows):return None
        ordered=sorted(rows,key=lambda r:(r["idnegeri"],r["season_id"],r["id"]))
        return (t,info["musim_utama"],totals,json.dumps(ordered,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False))
    except (AttributeError,KeyError,TypeError,ValueError):return None

def previous_record(path,now,historical=True):
    d=read_json(path,MAX_PUBLIC)
    if not isinstance(d,dict):return None
    built=jkm.as_time(d.get("dikemas_kini"));n=jkm.as_time(now)
    if not built or not n or built>n:return None
    return record(d.get("pps_nasional"),d.get("pps_nasional_info"),now,historical=historical)

def candidate_record(path,now):
    raw=read_json(path,MAX_SNAPSHOT)
    if not isinstance(raw,dict):return None
    pair=jkm.national_snapshot(now,{},path)
    if not pair:return None
    # Strict normalization; input cannot be repaired or partially accepted here.
    if sorted(raw.get("rows",[]),key=lambda r:r["id"])!=sorted(pair[0],key=lambda r:r["id"]):return None
    return record(*pair,now)

def relation(c,b):
    if not c or not b:return "hold"
    if c[0]>b[0]:return "new"
    if c[0]<b[0]:return "old"
    return "same" if c==b else "conflict"

def gate(previous,now,snapshot=jkm.NATIONAL_SNAPSHOT):
    """Only a strictly newer complete source can justify exceptional build."""
    return relation(candidate_record(snapshot,now),previous_record(previous,now))=="new"

def verify(previous,generated,now,snapshot=jkm.NATIONAL_SNAPSHOT):
    c=candidate_record(snapshot,now);b=previous_record(previous,now)
    g=previous_record(generated,now,historical=False)
    return relation(c,b)=="new" and relation(g,c) in ("new","same") and relation(g,b)=="new"

def main():
    p=argparse.ArgumentParser()
    p.add_argument("mode",choices=("gate","verify"))
    p.add_argument("--previous",required=True);p.add_argument("--generated")
    a=p.parse_args();now=dt.datetime.now(dt.timezone.utc)
    if a.mode=="verify" and not a.generated:p.error("--generated diperlukan")
    passed=gate(a.previous,now) if a.mode=="gate" else verify(a.previous,a.generated,now)
    print("PPS segera: semakan lulus" if passed else "PPS segera: tahan penerbitan")
    return 0 if passed else 1

if __name__=="__main__":raise SystemExit(main())
