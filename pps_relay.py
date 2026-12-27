"""PPS relay validation, preflight and receiver gate; no network/writer/credentials.

Only an authenticated, authorized AWAN/PULIH transport may supply the fixed
snapshot blob. Hashes prove integrity of the projection/evidence, not an
independent cryptographic attestation by JKM. Never import relay-branch code.
"""
import datetime as dt
import hashlib
import json
from pathlib import Path
import argparse
import re
import jkm_pps as jkm

MAX_BYTES=262144
MAX_ROWS=2000
WATERMARK="pps_relay_watermark"
BRANCH="pps-relay-data"
RELAY_FILE="relay/jkm-national.json"
HEX=re.compile(r"^[0-9a-f]{64}$")
SCOPE="Malaysia (semua bencana)"
RESPONSE={"url","final_url","http_status","raw_sha256","raw_bytes","retrieved_myt"}
ROW={"id","idnegeri","negeri","daerah","nama","mukim","buka","seasonmain_id","season_id","mangsa","keluarga"}
SNAPSHOT={"audit","landing","limitations","retrieved_myt","rows","schema","scope","source","source_status","source_time","started_myt","table"}
LANDING_META={"national_aggregate_text","overviewPPS","source_update_strings"}
AUDIT={"duplikat","jumlah_keluarga","jumlah_mangsa","jumlah_pps","masa_semakan","masa_sumber","musim_negeri","musim_utama","pautan","pps_disahkan","rekod_ditolak","schema","sebab","skop","status","sumber"}


def canonical(obj):
    return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")


def digest(obj):return hashlib.sha256(canonical(obj)).hexdigest()


def object_no_duplicates(pairs):
    out={}
    for k,v in pairs:
        if k in out:raise ValueError("duplicate key")
        out[k]=v
    return out


def read_json(path,max_bytes=MAX_BYTES):
    with Path(path).open("rb") as f:raw=f.read(max_bytes+1)
    if len(raw)>max_bytes:raise ValueError("file too large")
    return json.loads(raw,object_pairs_hook=object_no_duplicates,parse_constant=lambda _: (_ for _ in ()).throw(ValueError("non-finite number")))


def exact(obj,keys):return isinstance(obj,dict) and set(obj)==keys


def isint(v):return type(v) is int


def identifier(v):return isinstance(v,str) and len(v)<=32 and jkm.positive_id(v)==v


def public_string(v,maxlen=500):
    return isinstance(v,str) and 0<len(v)<=maxlen and not any(ord(c)<32 for c in v)


def timestamp(v):
    return jkm.as_time(v) if isinstance(v,str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?\+08:00",v) else None


def response(x,keys=RESPONSE):
    return exact(x,keys) and type(x["http_status"]) is int and x["http_status"]==200 and isinstance(x["raw_sha256"],str) and bool(HEX.fullmatch(x["raw_sha256"])) and isint(x["raw_bytes"]) and 0<x["raw_bytes"]<=4_000_000 and timestamp(x["retrieved_myt"]) is not None


def validate_envelope(envelope,now,failed_info=None):
    """Returns complete rows/meta only; never fall back to a partial envelope."""
    try:
        if not exact(envelope,{"schema","snapshot","snapshot_sha256","landing_recheck"}) or type(envelope["schema"]) is not int or envelope["schema"]!=1:return None
        s=envelope["snapshot"];r=envelope["landing_recheck"]
        if not exact(s,SNAPSHOT) or type(s["schema"]) is not int or s["schema"]!=1 or s["scope"]!=SCOPE or s["source"]!="InfoBencana JKM" or s["source_status"]!="semasa":return None
        if not isinstance(envelope["snapshot_sha256"],str) or not HEX.fullmatch(envelope["snapshot_sha256"]) or digest(s)!=envelope["snapshot_sha256"]:return None
        l,t=s["landing"],s["table"]
        if not all((response(l,RESPONSE|{"metadata"}),response(t,RESPONSE|{"raw_count"}),response(r))):return None
        if not (l["url"]==l["final_url"]==r["url"]==r["final_url"]==jkm.LANDING_NATIONAL and l["raw_sha256"]==r["raw_sha256"] and l["raw_bytes"]==r["raw_bytes"]):return None
        times=[timestamp(x) for x in (s["source_time"],s["started_myt"],l["retrieved_myt"],t["retrieved_myt"],s["retrieved_myt"],r["retrieved_myt"])]
        n=jkm.as_time(now)
        if not all(times) or not n:return None
        source,start,first,table,retrieved,after=times
        if not (start<=first and source<=first<=table==retrieved<=after<=n and after-first<=dt.timedelta(seconds=120) and jkm.is_fresh(source,n)):return None
        lm=l["metadata"];a=s["audit"];rows=s["rows"]
        if not exact(lm,LANDING_META) or not exact(a,AUDIT) or not isinstance(rows,list) or not 0<len(rows)<=MAX_ROWS or type(t["raw_count"]) is not int or t["raw_count"]!=len(rows):return None
        if not isinstance(lm["overviewPPS"],list) or len(lm["overviewPPS"])!=1 or not exact(lm["overviewPPS"][0],{"id","data-bs-a","data-bs-b","data-bs-seasonmain-id","data-bs-seasonnegeri-id"}):return None
        if not isinstance(lm["source_update_strings"],list) or not 1<=len(lm["source_update_strings"])<=16 or not all(public_string(x,100) for x in lm["source_update_strings"]) or not public_string(lm["national_aggregate_text"],500):return None
        if not isinstance(s["limitations"],list) or len(s["limitations"])>8 or not all(public_string(x,500) for x in s["limitations"]):return None
        if type(a["schema"]) is not int or a["schema"]!=1 or a["masa_sumber"]!=s["source_time"] or a["skop"]!=SCOPE or a["sumber"]!="InfoBencana JKM" or a["pautan"]!=jkm.LANDING_NATIONAL or a["status"]!="semasa" or a["sebab"] is not None or a["musim_negeri"] is not None or not identifier(a["musim_utama"]):return None
        if not timestamp(a["masa_semakan"]) or not source<=timestamp(a["masa_semakan"])<=after:return None
        if any(not isint(a[k]) for k in ("pps_disahkan","rekod_ditolak","duplikat")) or a["pps_disahkan"]!=len(rows) or a["rekod_ditolak"] or a["duplikat"]:return None
        if any(a[k] is not None for k in ("jumlah_pps","jumlah_keluarga","jumlah_mangsa")):return None
        ids=set()
        for row in rows:
            if not exact(row,ROW) or not all(identifier(row[k]) for k in ("id","idnegeri","seasonmain_id","season_id")) or not all(public_string(row[k]) for k in ("negeri","daerah","nama")) or any(row[k] is not None and not public_string(row[k],500) for k in ("buka","mukim")) or any(not isint(row[k]) or not 0<=row[k]<=10_000_000 for k in ("keluarga","mangsa")):return None
            key=(row["idnegeri"],row["season_id"],row["id"])
            if key in ids:return None
            ids.add(key)
        result=jkm.national_snapshot_payload(s,n,failed_info or {})
        if result is None:return None
        rr,info=result
        if a["musim_utama"]!=info.get("musim_utama") or jkm.national_list_totals(rr,info,n) is None:return None
        # Projection must already be normalized, not merely repairable by parser.
        if sorted(rows,key=lambda x:x["id"])!=sorted(rr,key=lambda x:x["id"]):return None
        info.update(mod_sumber="relay_github",masa_relay=after.isoformat(timespec="seconds"),sha_relay=envelope["snapshot_sha256"])
        return rr,info
    except (KeyError,ValueError,TypeError,AttributeError,OverflowError):return None


def relay_file(path,now,failed_info=None):
    try:return validate_envelope(read_json(path),now,failed_info)
    except (OSError,ValueError,TypeError):return None


def record(pair,allow_partial=False):
    if not pair:return None
    rows,info=pair;source=info.get("masa_sumber") if isinstance(info,dict) else None
    t=timestamp(source)
    if not t or info.get("skop")!=SCOPE or info.get("pautan")!=jkm.LANDING_NATIONAL:return None
    totals=jkm.national_list_totals(rows,info,t)
    if totals is None:
        return {"source":source,"fingerprint":None} if allow_partial and info.get("status") in ("semasa","separa") else None
    try:
        if not identifier(info.get("musim_utama")) or any(not exact(r,ROW) or not identifier(r["season_id"]) or not identifier(r["seasonmain_id"]) for r in rows):return None
        identity={"season":info["musim_utama"],"totals":totals,"rows":sorted(rows,key=lambda r:(r["idnegeri"],r["season_id"],r["id"]))}
        return {"source":source,"fingerprint":digest(identity)}
    except (KeyError,ValueError,TypeError):return None


def known_mark(x,now):
    if not exact(x,{"source","fingerprint"}):return None
    t=timestamp(x["source"]);f=x["fingerprint"]
    if not t or t>jkm.as_time(now) or (f is not None and (not isinstance(f,str) or not HEX.fullmatch(f))):return None
    return x


def compare(candidate,baseline):
    """new, same, old, or conflict; equal time but unknown fingerprint is HOLD."""
    if not candidate:return "conflict"
    if not baseline:return "new"
    c,b=timestamp(candidate["source"]),timestamp(baseline["source"])
    if c>b:return "new"
    if c<b:return "old"
    return "same" if candidate["fingerprint"] is not None and candidate["fingerprint"]==baseline["fingerprint"] else "conflict"


def combine(a,b):
    if not a:return b
    if not b:return a
    relation=compare(b,a)
    if relation=="new":return b
    if relation=="old" or relation=="same":return a
    # Explicit equal-time conflict preserves the time floor, refuses replacements.
    return {"source":a["source"],"fingerprint":None}


def public_baseline(previous,now):
    if not isinstance(previous,dict):return None
    build=jkm.as_time(previous.get("dikemas_kini"))
    if not build or build>jkm.as_time(now):return None
    prior=known_mark(previous.get(WATERMARK),now)
    current=known_mark(record((previous.get("pps_nasional"),previous.get("pps_nasional_info")),allow_partial=True),now)
    return combine(prior,current)


def baseline(previous,snapshot_path,now):
    """The last actual published snapshot and reviewed fixture are both floors.
    No valid previous canonical data / watermark = cannot bootstrap relay.
    """
    floor=public_baseline(previous,now)
    if not floor:return None
    try:
        static=read_json(snapshot_path)
        at=timestamp(static.get("retrieved_myt"))
        if at and at<=jkm.as_time(now):floor=combine(floor,known_mark(record(jkm.national_snapshot_payload(static,at,{})),now))
    except (OSError,ValueError,TypeError,AttributeError):pass
    return floor


def gate(relay_path,previous,snapshot_path,now):
    """Only a verified newer PPS relay can override the existing schedule skip."""
    b=baseline(previous,snapshot_path,now)
    pair=relay_file(relay_path,now)
    return bool(b and pair and compare(record(pair),b) in ("same","new") and compare(record(pair),public_baseline(previous,now))=="new")


def writer_decision(candidate,current_relay,previous,snapshot_path,now):
    """Offline application guard; the caller MUST use CAS on actual blob SHA."""
    pair=validate_envelope(candidate,now)
    floor=baseline(previous,snapshot_path,now)
    if not floor or not pair:return "hold"
    if current_relay is not None:
        try:at=timestamp(current_relay["landing_recheck"]["retrieved_myt"])
        except (TypeError,KeyError):return "hold"
        existing=validate_envelope(current_relay,at) if at and at<=jkm.as_time(now) else None
        if not existing:return "hold"
        floor=combine(floor,record(existing))
    rel=compare(record(pair),floor)
    return {"new":"accept","same":"noop"}.get(rel,"hold")


def collect(fetch,now,log,relay_path,previous,snapshot_path=jkm.NATIONAL_SNAPSHOT):
    """Direct official collector first; relay/static considered only network failure.
    Result includes a persistent high-water marker, not a new source observation.
    """
    floor=baseline(previous,snapshot_path,now)
    def fallback(info):
        if not floor:return None
        candidates=[relay_file(relay_path,now,info),jkm.national_snapshot(now,info,snapshot_path)]
        best=None
        for p in candidates:
            mark=record(p)
            if compare(mark,floor) not in ("new","same"):continue
            if best is None or compare(mark,record(best))=="new":best=p
            elif compare(mark,record(best))=="conflict":return None
        return best
    rows,info=jkm.collect_national(fetch,now,log,snapshot_path,fallback_loader=fallback)
    mark=record((rows,info),allow_partial=True)
    if mark:
        relation=compare(mark,floor)
        if relation in ("old","conflict"):
            log("PPS: rekod tidak melepasi semakan monotonic")
            rows=None;info=jkm.base_info(now);info.update(pautan=jkm.LANDING_NATIONAL,skop=SCOPE,sebab="Rekod PPS tidak dapat disahkan")
            mark=None
    watermark=combine(floor,mark)
    return rows,info,watermark


def main():
    p=argparse.ArgumentParser();p.add_argument("action",choices=["gate","writer-check"])
    p.add_argument("--relay",required=True,help="fixed relay candidate blob; validation only")
    p.add_argument("--previous",required=True,help="actual previous canonical site JSON")
    p.add_argument("--current",help="current relay file, required for writer CAS preflight")
    p.add_argument("--static",default=str(jkm.NATIONAL_SNAPSHOT));a=p.parse_args()
    now=dt.datetime.now(jkm.MYT)
    try:previous=read_json(a.previous,4_000_000)
    except (OSError,ValueError,TypeError):previous=None
    if a.action=="gate":return 0 if gate(a.relay,previous,a.static,now) else 1
    try:
        if not a.current:raise ValueError("a pre-created current relay file is required")
        candidate=read_json(a.relay);current=read_json(a.current)
        verdict=writer_decision(candidate,current,previous,a.static,now)
    except (OSError,ValueError,TypeError):verdict="hold"
    print(verdict)
    return 0 if verdict in ("accept","noop") else 1


if __name__=="__main__":raise SystemExit(main())
