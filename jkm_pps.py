"""InfoBencana JKM: list active PPS in Selangor only, with provenance.
One existing collector. The landing page supplies state/season/source time;
the official table endpoint supplies PPS list only if that state metadata is usable.
A blank/expired/unbound listing is not evidence of zero PPS.
"""
import datetime as dt
import html
from html.parser import HTMLParser
import math
import re
import json
from pathlib import Path
from urllib.parse import urlencode
from urllib.error import URLError

HOST = "infobencanajkmv2.jkm.gov.my"
BASE = "https://" + HOST
LANDING = BASE + "/landing/index.php?a=10&b=0"
LANDING_NATIONAL = BASE + "/landing/index.php?a=0&b=0"
TABLE = BASE + "/api/data-dashboard-table-pps.php"
MYT = dt.timezone(dt.timedelta(hours=8))
NATIONAL_SNAPSHOT = Path(__file__).with_name("jkm_national_snapshot.json")
MAX_HOURS = 3  # konservatif untuk paparan maklumat JKM; bukan ambang/piawaian amaran rasmi.
DIGITS = re.compile(r"[0-9]+")
DATE_RE = re.compile(r"Dikemaskini\s+pada\s*(\{?Tiada\s+Data\s+Kemaskini\}?|[0-9]{1,2}\s+[A-Za-z]{3}\s+[0-9]{4},\s*[0-9]{1,2}:[0-9]{2}\s*(?:AM|PM))", re.I)
# Observed official national summary container (27 Dec 2026); no generic zero inference.
AGGREGATE_RE=re.compile(r"Dikemaskini\s+pada\s*([0-9]{1,2}\s+[A-Za-z]{3}\s+[0-9]{4},\s*[0-9]{1,2}:[0-9]{2}\s*(?:AM|PM))\s+PPS\s+Buka\s+([0-9,]+)\s+Mangsa\s+([0-9,]+)\s+Keluarga\s+([0-9,]+)(?=\s|$)",re.I)



class Landing(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables=[]
        self.text=[]
        self.skip=0
    def handle_starttag(self, tag, attrs):
        a=dict(attrs)
        if tag in ("script","style"):
            self.skip+=1
        if not self.skip and tag=="table" and a.get("id")=="overviewPPS":
            self.tables.append(a)
    def handle_endtag(self, tag):
        if tag in ("script","style") and self.skip:
            self.skip-=1
    def handle_data(self, s):
        if not self.skip:
            self.text.append(s)


def as_time(value):
    if isinstance(value,dt.datetime):
        return value.astimezone(MYT) if value.tzinfo else None
    try:
        t=dt.datetime.fromisoformat(value)
        return t.astimezone(MYT) if t.tzinfo else None
    except (TypeError,ValueError,OverflowError):
        return None


def iso(value):
    t=as_time(value)
    return t.isoformat(timespec="minutes") if t else None


def is_fresh(source, now):
    a,b=as_time(source),as_time(now)
    return bool(a and b and dt.timedelta(0)<=b-a<=dt.timedelta(hours=MAX_HOURS))


def base_info(now):
    return {"schema":1,"status":"tiada_data","sumber":"InfoBencana JKM","pautan":LANDING,
            "masa_semakan":iso(now),"masa_sumber":None,"musim_utama":None,"musim_negeri":None,
            "jumlah_pps":None,"jumlah_mangsa":None,"jumlah_keluarga":None,
            "pps_disahkan":0,"rekod_ditolak":0,"duplikat":0,"sebab":"Data belum dapat disahkan"}


def parse_landing(page, now, nasional=False):
    """Recognize official public table metadata, never infer a state or current season.
    Require all observed source-update stamps to agree and be fresh.
    """
    info=base_info(now)
    if nasional:
        info.update(pautan=LANDING_NATIONAL,skop="Malaysia (semua bencana)")
    if not isinstance(page,str) or not page:
        info["sebab"]="Halaman JKM tidak dapat dibaca"
        return info, None
    p=Landing()
    try:
        p.feed(page);p.close()
    except (TypeError,ValueError):
        return info,None
    return parse_landing_metadata(p.tables,DATE_RE.findall(" ".join(p.text)),now,nasional,aggregate_text=" ".join(p.text))


def parse_landing_metadata(tables,stamps,now,nasional=False,aggregate_text=None):
    """Same official scope/season/time validation for HTML and source projection."""
    info=base_info(now)
    if nasional:info.update(pautan=LANDING_NATIONAL,skop="Malaysia (semua bencana)")
    if not isinstance(tables,list) or len(tables)!=1 or not isinstance(tables[0],dict) or tables[0].get("id")!="overviewPPS":
        info["sebab"]="Skema jadual JKM tidak dapat disahkan"
        return info,None
    a=tables[0]
    if a.get("data-bs-a")!=("0" if nasional else "10") or a.get("data-bs-b") not in (("0",) if nasional else ("","0")):
        info["sebab"]="Skop negeri / semua bencana tidak dapat disahkan"
        return info,None
    if not isinstance(stamps,list) or not stamps or any(not isinstance(t,str) or "tiada" in t.casefold() for t in stamps):
        info["sebab"]="JKM memaparkan Tiada Data Kemaskini atau masa tidak tersedia"
        return info,None
    parsed=set()
    for v in stamps:
        try:
            parsed.add(dt.datetime.strptime(" ".join(v.split()),"%d %b %Y, %I:%M %p").replace(tzinfo=MYT))
        except ValueError:
            info["sebab"]="Masa sumber JKM tidak dapat dibaca"
            return info,None
    if len(parsed)!=1:
        info["sebab"]="Masa kemas kini JKM tidak sepadan"
        return info,None
    stamp=next(iter(parsed));info["masa_sumber"]=iso(stamp)
    if not is_fresh(stamp,now):
        info["status"]="lapuk"
        info["sebab"]="Masa sumber di luar had kesegaran paparan atau berada di hadapan"
        return info,None
    main=a.get("data-bs-seasonmain-id","");state=a.get("data-bs-seasonnegeri-id","")
    if not positive_id(main) or (nasional and state!="") or (not nasional and not positive_id(state)):
        info["sebab"]="Musim JKM belum dapat disahkan"
        return info,None
    info.update(musim_utama=str(int(main)),musim_negeri=None if nasional else str(int(state)),sebab=None)
    if nasional and isinstance(aggregate_text,str):
        match=AGGREGATE_RE.findall(aggregate_text)
        if len(match)==1:
            av=match[0]
            try:at=dt.datetime.strptime(" ".join(av[0].split()),"%d %b %Y, %I:%M %p").replace(tzinfo=MYT)
            except ValueError:at=None
            totals=[count(v) for v in av[1:]]
            if at==stamp and all(v is not None for v in totals):
                info.update(pps_sumber_nasional=totals[0],mangsa_sumber_nasional=totals[1],keluarga_sumber_nasional=totals[2])
    url=TABLE+"?"+urlencode({"a":a["data-bs-a"],"b":a["data-bs-b"],"seasonmain_id":main,"seasonnegeri_id":state})
    return info,url


def public_text(value, limit=160):
    if not isinstance(value,str):
        return None
    s=" ".join(value.split())
    if not s or len(s)>limit or "<" in s or ">" in s:
        return None
    return s


def count(value):
    if isinstance(value,bool):
        return None
    if isinstance(value,int):
        return value if value>=0 else None
    if isinstance(value,float) and math.isfinite(value) and value.is_integer():
        return int(value) if value>=0 else None
    if isinstance(value,str):
        s=value.strip()
        if re.fullmatch(r"[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+",s):
            return int(s.replace(",",""))
    return None


def positive_id(value):
    if isinstance(value,bool):
        return None
    s=str(value) if isinstance(value,(str,int)) else ""
    return str(int(s)) if DIGITS.fullmatch(s) and int(s)>0 else None


def parse_table(raw, meta):
    """Only 'ppsbuka' official shape. Unknown/mismatched state or identity withheld.
    Counts remain None unless explicit nonnegative integers. Duplicate conflicting
    records are excluded, not silently summed or arbitrarily chosen.
    """
    info=dict(meta)
    if not isinstance(raw,dict) or not isinstance(raw.get("ppsbuka"),list):
        info["sebab"]="Format senarai PPS JKM tidak dapat disahkan"
        return None,info
    records={}; conflicts=set();bad=0;dups=0
    for x in raw["ppsbuka"]:
        if not isinstance(x,dict):
            bad+=1;continue
        state=public_text(x.get("negeri")); sid=positive_id(x.get("idnegeri"))
        if not state or state.casefold()!="selangor" or sid!="10":
            bad+=1;continue
        # Both season IDs are fields in the official open-PPS table.
        if positive_id(x.get("seasonmain_id"))!=meta.get("musim_utama") or positive_id(x.get("season_id"))!=meta.get("musim_negeri"):
            bad+=1;continue
        k=positive_id(x.get("id"));name=public_text(x.get("nama"));district=public_text(x.get("daerah"))
        if not k or not name or not district:
            bad+=1;continue
        opened=public_text(x.get("buka"),40)
        if opened and not re.fullmatch(r"[0-9]{1,2}\s+[A-Za-z]{3}(?:\s+[0-9]{4})?",opened):
            opened=None
        row={"id":k,"nama":name,"daerah":district,"mukim":public_text(x.get("mukim")),
             "buka":opened,"mangsa":count(x.get("mangsa")),"keluarga":count(x.get("keluarga"))}
        if k in conflicts:
            dups+=1;continue
        if k in records:
            dups+=1
            if records[k]!=row:
                conflicts.add(k);del records[k];bad+=1
        else:
            records[k]=row
    # Different record IDs for the exact same site and district cannot be safely counted twice.
    site={}
    for k,row in list(records.items()):
        key=(row["nama"].casefold(),row["daerah"].casefold())
        site.setdefault(key,[]).append(k)
    for ids in site.values():
        if len(ids)>1:
            for k in ids:del records[k]
            bad+=len(ids);dups+=len(ids)-1
    rows=sorted(records.values(),key=lambda r:(r["daerah"].casefold(),r["nama"].casefold(),r["id"]))
    info.update(rekod_ditolak=bad,duplikat=dups,pps_disahkan=len(rows))
    if bad:
        info.update(status="separa" if rows else "tiada_data",sebab="Sebahagian identiti/skop PPS tidak dapat disahkan")
    else:
        if not rows:
            # Fresh landing metadata proves scope and time, not an empty list's
            # completeness. No independent official aggregate-zero field has
            # been validated. Do not infer zero camps, families or victims.
            info.update(status="tiada_data",sebab="Senarai PPS kosong; jumlah sifar belum dapat disahkan oleh sumber rasmi")
            return None,info
        info["jumlah_pps"]=len(rows)
        for field in ("mangsa","keluarga"):
            if all(r[field] is not None for r in rows):
                info["jumlah_"+field]=sum(r[field] for r in rows)
        complete=all(info["jumlah_"+f] is not None for f in ("mangsa","keluarga"))
        info.update(status="semasa" if complete else "separa",
                    sebab=None if complete else "Sebahagian jumlah mangsa/keluarga tidak tersedia")
    return (rows if rows else None),info


def collect(fetch, now, log=lambda m:None):
    """Exactly one landing request; one additional official table only if
    scoped current season/timestamp confirmed. No independent schedule, no national fetch.
    """
    try:
        page=fetch(LANDING,HOST,20,BASE+"/landing/",jenis="html")
        info,url=parse_landing(page,now)
    except Exception as ex:
        info=base_info(now)
        info["sebab"]="Halaman JKM tidak dapat dicapai"
        log(f"PPS JKM: halaman gagal ({type(ex).__name__})")
        return None,info
    if not url:
        log("PPS JKM: "+info["sebab"])
        return None,info
    try:
        raw=fetch(url,HOST,20,LANDING)
        return parse_table(raw,info)
    except Exception as ex:
        info["sebab"]="Senarai PPS JKM tidak dapat dicapai"
        log(f"PPS JKM: senarai gagal ({type(ex).__name__})")
        return None,info


def national_list_totals(rows,info,now):
    """Render totals only for a complete, reconciled and fresh official list.
    No changes to the collected data; missing or unreliable values stay unknown.
    """
    if not isinstance(info,dict) or info.get("schema")!=1 or info.get("skop")!="Malaysia (semua bencana)" or info.get("pautan")!=LANDING_NATIONAL or info.get("status")!="semasa" or info.get("senarai_lengkap_disahkan") is not True:
        return None
    if not is_fresh(info.get("masa_sumber"),now) or not isinstance(rows,list) or not rows or info.get("pps_disahkan")!=len(rows) or info.get("rekod_ditolak")!=0 or info.get("duplikat")!=0:
        return None
    ids=set()
    for r in rows:
        if not isinstance(r,dict) or not positive_id(r.get("idnegeri")) or not public_text(r.get("negeri")) or not positive_id(r.get("id")) or count(r.get("mangsa")) is None or count(r.get("keluarga")) is None:
            return None
        ids.add(positive_id(r["id"]))
    totals=(len(rows),sum(count(r["keluarga"]) for r in rows),sum(count(r["mangsa"]) for r in rows))
    if len(ids)!=len(rows) or totals!=(count(info.get("pps_sumber_nasional")),count(info.get("keluarga_sumber_nasional")),count(info.get("mangsa_sumber_nasional"))):return None
    return totals


def national_historical_totals(rows,info,now):
    """Verified complete last-known record only; never eligible as fresh."""
    if not isinstance(info,dict):return None
    stamp=as_time(info.get("masa_sumber"));t=as_time(now)
    if not stamp or not t or stamp>t:return None
    if info.get("status") not in ("semasa","lapuk"):return None
    return national_list_totals(rows,dict(info,status="semasa"),stamp)


def national_excludes_selangor(rows,info,now):
    """Absence from a reconciled list is not an independently confirmed zero."""
    if national_list_totals(rows,info,now) is None:return False
    return not any(positive_id(r["idnegeri"])=="10" or "selangor" in r["negeri"].casefold() for r in rows)


def render(rows,info,now,national_rows=None,national_info=None):
    """Only display identified active PPS numbers when provenance is present and fresh."""
    e=lambda x:html.escape(str(x),quote=True)
    meta=info if isinstance(info,dict) and info.get("schema")==1 else base_info(now)
    source=meta.get("masa_sumber")
    check_t=as_time(meta.get("masa_semakan"))
    t=as_time(now)
    # Collection starts before the JKM request; a newer JKM check can legitimately
    # be later than the global generation timestamp. Never use an unparsed clock.
    if check_t and t and check_t>t:
        now=check_t
    def guard(content):
        # Static pages can remain open or cached after build; no network request.
        return (f"<div id='jkm-bacaan' data-masa='{e(source)}'>{content}</div>"
                "<p id='jkm-lapuk' hidden role='status'><strong>Data belum tersedia.</strong></p>"
                "<script>(()=>{const x=document.getElementById('jkm-bacaan'),y=document.getElementById('jkm-lapuk');"
                "if(!x||!y)return;const f=()=>{const a=Date.now()-Date.parse(x.dataset.masa);const lapuk=!Number.isFinite(a)||a<0||a>10800000;x.hidden=lapuk;y.hidden=!lapuk};f();setInterval(f,60000)})()</script>")
    stamp=(as_time(source).strftime("%d/%m/%Y %H:%M MYT") if as_time(source) else "tidak tersedia")
    foot=(f"<p class='kecil'>Sumber: <a href='{e(LANDING)}'>InfoBencana JKM – Selangor</a>. "
          f"Masa sumber JKM: {e(stamp)}. Semua bencana, bukan banjir sahaja. "
          f"Had paparan: {MAX_HOURS} jam dari masa sumber (bukan piawaian rasmi JKM).</p>")
    state=meta.get("status")
    if not is_fresh(source,now) or state not in ("semasa","separa"):
        # State source has precedence. When unavailable, use only a reconciled
        # national list to describe what is (not) listed, never a confirmed zero.
        check=as_time(national_info.get("masa_semakan")) if isinstance(national_info,dict) else None
        when=check if check and as_time(now) and check>as_time(now) else now
        if national_excludes_selangor(national_rows,national_info,when):
            source=national_info["masa_sumber"]
            stamp=as_time(source).strftime("%d/%m/%Y %H:%M MYT")
            foot=f"<p class='kecil'>Sumber: <a href='{e(LANDING_NATIONAL)}'>JKM – senarai Malaysia</a> | Data setakat {e(stamp)}.</p>"
            return guard("<p class='pps-list-absence'><strong>Tiada PPS Selangor tersenarai.</strong></p>")+foot
        return ("<p><strong>Data belum tersedia.</strong></p>"+foot)
    if not isinstance(rows,list) or not rows:
        return "<p><strong>Data belum tersedia.</strong></p>"+foot
    if not all(isinstance(r,dict) and r.get('nama') and r.get('daerah') for r in rows):
        return "<p><strong>Data belum tersedia.</strong></p>"+foot
    def number(v):
        n=count(v)
        return f"{n:,}" if n is not None else "Tidak tersedia"
    partial=state=="separa"
    camps=meta.get("jumlah_pps")
    label="PPS dibuka (direkodkan)" if camps is not None else "PPS dikenal pasti (separa)"
    first=number(camps if camps is not None else meta.get("pps_disahkan"))
    total=f"<div class='angka'><div><b>{first}</b><span>{label}</span></div>"
    for field,title in (("keluarga","keluarga"),("mangsa","mangsa")):
        v=meta.get("jumlah_"+field)
        total+=(f"<div><b>{number(v)}</b><span>{title}</span></div>" if v is not None else f"<div><strong>Tidak tersedia</strong><br><span>Jumlah {title}</span></div>")
    total+="</div>"
    if partial:
        total="<p><strong>Rekod separa.</strong> Angka yang tidak tersedia bukan sifar.</p>"+total
    cols=("PPS","Daerah","Mukim","Dibuka (JKM)","Keluarga","Mangsa")
    body=[]
    for r in rows:
        values=(r["nama"],r["daerah"],r.get("mukim") or "–",r.get("buka") or "–",number(r.get("keluarga")),number(r.get("mangsa")))
        body.append("<tr>"+"".join(f"<td data-l='{e(c)}'>{e(v)}</td>" for c,v in zip(cols,values))+"</tr>")
    table="<div class='jadual'><table class='stack'><thead><tr>"+"".join(f"<th scope='col'>{e(c)}</th>" for c in cols)+"</tr></thead><tbody>"+"".join(body)+"</tbody></table></div>"
    return guard(total+table)+foot


def parse_national_table(raw, meta):
    """Official a=0,b=0 response, not a census of all states. National row
    seasonmain_id differs from landing seasonmain_id in observed live data.
    Retain positive row season IDs, but do not assert an unverified linkage.
    """
    info=dict(meta)
    if meta.get("skop")!="Malaysia (semua bencana)" or meta.get("pautan")!=LANDING_NATIONAL or not positive_id(meta.get("musim_utama")) or meta.get("musim_negeri") is not None:
        info.update(status="tiada_data",sebab="Skop nasional atau musim tidak disahkan")
        return None,info
    if not isinstance(raw,dict) or not isinstance(raw.get("ppsbuka"),list):
        info["sebab"]="Format senarai PPS Malaysia tidak dapat disahkan"
        return None,info
    rows={};conflicts=set();bad=dups=0
    state_ids={};state_names={}
    for x in raw["ppsbuka"]:
        if not isinstance(x,dict):bad+=1;continue
        k=positive_id(x.get("id"));sid=positive_id(x.get("idnegeri"))
        state=public_text(x.get("negeri"));district=public_text(x.get("daerah"));name=public_text(x.get("nama"))
        sm=positive_id(x.get("seasonmain_id"));ss=positive_id(x.get("season_id"))
        if not all((k,sid,state,district,name,sm,ss)) or state.casefold() in ("malaysia","tiada data","-","tidak diketahui"):
            bad+=1;continue
        state_ids.setdefault(sid,set()).add(state.casefold());state_names.setdefault(state.casefold(),set()).add(sid)
        opened=public_text(x.get("buka"),40)
        if opened and not re.fullmatch(r"[0-9]{1,2}\s+[A-Za-z]{3}(?:\s+[0-9]{4})?",opened):opened=None
        row={"id":k,"idnegeri":sid,"negeri":state,"daerah":district,"nama":name,"mukim":public_text(x.get("mukim")),"buka":opened,
             "seasonmain_id":sm,"season_id":ss,"mangsa":count(x.get("mangsa")),"keluarga":count(x.get("keluarga"))}
        if k in conflicts:dups+=1;continue
        if k in rows:
            dups+=1
            if rows[k]!=row:del rows[k];conflicts.add(k);bad+=1
        else:rows[k]=row
    # Reject ambiguous state keys and duplicate site identities within state/district.
    sites={}
    for k,r in list(rows.items()):
        if len(state_ids[r["idnegeri"]])!=1 or len(state_names[r["negeri"].casefold()])!=1:
            del rows[k];bad+=1;continue
        sites.setdefault((r["idnegeri"],r["daerah"].casefold(),r["nama"].casefold()),[]).append(k)
    for ks in sites.values():
        if len(ks)>1:
            for k in ks:del rows[k]
            bad+=len(ks);dups+=len(ks)-1
    values=sorted(rows.values(),key=lambda r:(r["negeri"].casefold(),r["daerah"].casefold(),r["nama"].casefold(),r["id"]))
    info.update(pps_disahkan=len(values),rekod_ditolak=bad,duplikat=dups)
    if not values:
        info.update(status="tiada_data",sebab="Senarai Malaysia kosong atau tidak dapat disahkan; bukan bukti sifar")
        return None,info
    # These are sums of returned verified entries only, never national totals.
    info["status"]="separa" if bad or any(r[f] is None for r in values for f in ("mangsa","keluarga")) else "semasa"
    info["sebab"]="Sebahagian identiti atau angka PPS tidak dapat disahkan" if info["status"]=="separa" else None
    info["senarai_lengkap_disahkan"]=(info["status"]=="semasa" and not bad and not dups
        and count(info.get("pps_sumber_nasional"))==len(values)
        and count(info.get("mangsa_sumber_nasional"))==sum(r["mangsa"] for r in values)
        and count(info.get("keluarga_sumber_nasional"))==sum(r["keluarga"] for r in values))
    return values,info


def national_snapshot(now, failed_info, snapshot_path=NATIONAL_SNAPSHOT, *, allow_historical=False):
    """Only a repository-reviewed projection of a genuine official national query.
    Original source time and scope remain unchanged. Never refresh the timestamp.
    No snapshot on explicit contradictory/invalid data; caller must have a fetch error.
    """
    try:
        raw=json.loads(Path(snapshot_path).read_text(encoding="utf-8"))
        if not isinstance(raw,dict) or raw.get("schema")!=1 or raw.get("source")!="InfoBencana JKM" or raw.get("scope")!="Malaysia (semua bencana)":return None
        lp=raw.get("landing");tp=raw.get("table")
        if not all(isinstance(q,dict) and q.get("http_status")==200 and re.fullmatch(r"[0-9a-f]{64}",str(q.get("raw_sha256",""))) and isinstance(q.get("raw_bytes"),int) and q["raw_bytes"]>0 for q in (lp,tp)):return None
        if lp.get("url")!=LANDING_NATIONAL or lp.get("final_url")!=LANDING_NATIONAL:return None
        observed=as_time(raw.get("retrieved_myt"));now_t=as_time(now);landing_at=as_time(lp.get("retrieved_myt"));table_at=as_time(tp.get("retrieved_myt"))
        if not observed or not now_t or not landing_at or not table_at or not landing_at<=table_at==observed<=now_t or (not allow_historical and now_t-observed>dt.timedelta(hours=MAX_HOURS)):return None
        lm=lp.get("metadata",{})
        info,url=parse_landing_metadata(lm.get("overviewPPS"),lm.get("source_update_strings"),landing_at if allow_historical and not is_fresh(raw.get("source_time"),now) else now,nasional=True,aggregate_text=lm.get("national_aggregate_text"))
        if not url or tp.get("url")!=url or tp.get("final_url")!=url or raw.get("source_time")!=info.get("masa_sumber") or not is_fresh(info.get("masa_sumber"),landing_at):return None
        # A fresh, direct landing with different time/season is not compatible.
        if failed_info.get("masa_sumber") and any(failed_info.get(k)!=info.get(k) for k in ("masa_sumber","musim_utama","musim_negeri")):return None
        if any(failed_info.get(k) is not None and failed_info.get(k)!=info.get(k) for k in ("pps_sumber_nasional","mangsa_sumber_nasional","keluarga_sumber_nasional")):return None
        projected=raw.get("rows");allowed={"id","idnegeri","negeri","daerah","nama","mukim","buka","seasonmain_id","season_id","mangsa","keluarga"}
        if not isinstance(projected,list) or not projected or len(projected)!=count(tp.get("raw_count")) or not all(isinstance(r,dict) and set(r)==allowed for r in projected):return None
        rows,info=parse_national_table({"ppsbuka":projected},info)
        if not rows or len(rows)!=len(projected) or info.get("rekod_ditolak") or info.get("duplikat") or info.get("status") not in ("semasa","separa"):return None
        if not is_fresh(info.get("masa_sumber"),now):
            if not allow_historical or national_list_totals(rows,info,landing_at) is None:return None
            info.update(status="lapuk",masa_semakan=iso(now_t))
        info.update(mod_sumber="salinan_github",masa_salinan=iso(observed),sebab_capaian=failed_info.get("sebab"))
        return rows,info
    except (OSError,ValueError,TypeError,AttributeError,KeyError):return None


def collect_national(fetch,now,log=lambda m:None,snapshot_path=NATIONAL_SNAPSHOT):
    """One national landing/table pair in existing collection; no per-state loop.
    A reviewed snapshot is fallback only when the direct fetch throws an error.
    """
    def fallback(info):
        pair=national_snapshot(now,info,snapshot_path,allow_historical=True)
        if pair is not None:
            log("PPS Malaysia: salinan rekod rasmi JKM digunakan; masa sumber asal dikekalkan")
            return pair
        return None,info
    try:
        page=fetch(LANDING_NATIONAL,HOST,20,BASE+"/landing/",jenis="html")
    except Exception as ex:
        info=base_info(now);info.update(pautan=LANDING_NATIONAL,skop="Malaysia (semua bencana)",sebab="Halaman JKM Malaysia tidak dapat dicapai")
        log(f"PPS Malaysia: halaman gagal ({type(ex).__name__})")
        return fallback(info) if isinstance(ex,(URLError,TimeoutError,ConnectionError)) else (None,info)
    info,url=parse_landing(page,now,nasional=True)
    if not url:
        # Only an explicitly expired past observation is an unavailable source;
        # invalid/future/contradictory observations do not authorize fallback.
        stamp=as_time(info.get("masa_sumber"));t=as_time(now)
        if info.get("status")=="lapuk" and stamp and t and stamp<t:
            return fallback({k:v for k,v in info.items() if k not in ("masa_sumber","musim_utama","musim_negeri")})
        return None,info
    try:raw=fetch(url,HOST,20,LANDING_NATIONAL)
    except Exception as ex:
        info["sebab"]="Senarai PPS Malaysia tidak dapat dicapai";log(f"PPS Malaysia: senarai gagal ({type(ex).__name__})")
        return fallback(info) if isinstance(ex,(URLError,TimeoutError,ConnectionError)) else (None,info)
    return parse_national_table(raw,info)


# Progressive enhancement: without JS, the source list and native disclosures remain usable.
PPS_FILTER_JS=r'''(() => {
 const panel=document.getElementById('jkm-nasional'),expired=document.getElementById('jkm-nasional-lapuk');
 if(!panel||!expired)return;
 const tools=panel.querySelector('.pps-filter'),state=panel.querySelector('#pps-filter-negeri'),
       input=panel.querySelector('#pps-filter-cari'),reset=panel.querySelector('#pps-filter-reset'),
       status=panel.querySelector('#pps-filter-status'),cards=[...panel.querySelectorAll('details[data-negeri]')];
 const K='pps-filter-v1',normalize=s=>String(s||'').normalize('NFKD').toLocaleLowerCase('ms-MY').replace(/\s+/g,' ').trim();
 const saved=()=>{try{return JSON.parse(sessionStorage.getItem(K)||'{}')}catch(_){return {}}};
 const save=()=>{try{sessionStorage.setItem(K,JSON.stringify({negeri:state.value,cari:input.value.slice(0,100)}))}catch(_){}};
 const fresh=()=>{const a=Date.now()-Date.parse(panel.dataset.masa);const valid=Number.isFinite(a)&&a>=0, current=valid&&a<=10800000;const ok=valid&&(current||panel.dataset.rekod==='lengkap');
   const note=panel.querySelector('.pps-last-known');if(note)note.hidden=current;
   if(!ok&&!panel.hidden&&panel.contains(document.activeElement)){expired.tabIndex=-1;expired.hidden=false;expired.focus({preventScroll:true})}
   panel.hidden=!ok;expired.hidden=ok;return ok};
 setInterval(fresh,60000);document.addEventListener('visibilitychange',fresh);window.addEventListener('pageshow',fresh);
 if(!tools||!state||!input||!reset||!status){fresh();return}
 const apply=()=>{
   if(!fresh())return;
   const selected=state.value, query=normalize(input.value), filtered=Boolean(selected||query);
   let visibleRows=0,visibleStates=0;
   for(const card of cards){
     const inState=!selected||card.dataset.negeri===selected;
     let matches=0;
     for(const row of card.querySelectorAll('tbody tr')){
       const label=[...row.querySelectorAll('td')].slice(0,2).map(c=>c.textContent).join(' ');
       const show=inState&&(!query||normalize(label).includes(query));row.hidden=!show;if(show)matches++;
     }
     card.hidden=!inState||matches===0;
     if(!card.hidden){visibleStates++;visibleRows+=matches;if(filtered)card.open=true}
   }
   status.textContent=visibleRows===0?'Tiada rekod sepadan dengan carian.':filtered?
       visibleRows+' rekod PPS sepadan di '+visibleStates+' negeri. Jumlah negeri dan Malaysia kekal berdasarkan senarai JKM.':
       'Pilih negeri atau cari nama PPS / daerah. Tekan nama negeri untuk melihat butiran.';
   save();
 };
 if(fresh()){
   tools.hidden=false;
   const prior=saved();if(prior&&typeof prior.negeri==='string'&&[...state.options].some(o=>o.value===prior.negeri))state.value=prior.negeri;
   if(prior&&typeof prior.cari==='string')input.value=prior.cari.slice(0,100);
   state.addEventListener('change',apply);input.addEventListener('input',apply);
   reset.addEventListener('click',()=>{state.value='';input.value='';for(const card of cards)card.open=false;apply();state.focus()});
   apply();
 }
})()'''


def render_national(rows,info,now):
    """Listed records, not claims about states absent from the national table."""
    e=lambda x:html.escape(str(x),quote=True)
    meta=info if isinstance(info,dict) and info.get("schema")==1 and info.get("skop")=="Malaysia (semua bencana)" else base_info(now)
    source=meta.get("masa_sumber");check_t=as_time(meta.get("masa_semakan"));t=as_time(now)
    if check_t and t and check_t>t:now=check_t
    stamp=as_time(source).strftime("%d/%m/%Y %H:%M MYT") if as_time(source) else "tidak tersedia"
    source_line=f"Sumber: <a href='{e(LANDING_NATIONAL)}'>JKM</a> | " + (f"Data setakat {e(stamp)}" if as_time(source) else "Masa sumber tidak tersedia")
    qualifier="Masa sumber merujuk kepada senarai, bukan setiap PPS. Semua bencana (bukan banjir sahaja); jenis bagi setiap PPS tidak dinyatakan. Negeri yang tiada dalam senarai bukan semestinya sifar PPS. Angka Malaysia tidak ditambah pada angka Selangor."
    foot=f"<p class='kecil'>{source_line}. {qualifier}</p>"
    heading="<h3>Malaysia – PPS dalam senarai JKM</h3>"
    historical=national_historical_totals(rows,meta,now)
    current=is_fresh(source,now) and meta.get("status") in ("semasa","separa")
    if (not current and historical is None) or not isinstance(rows,list) or not rows:
        return heading+"<p><strong>Data belum tersedia.</strong></p>"+foot
    groups={}
    for r in rows:
        if not isinstance(r,dict) or not all(r.get(k) for k in ("idnegeri","negeri","daerah","nama")):
            return heading+"<p><strong>Data belum tersedia.</strong></p>"+foot
        groups.setdefault((r["idnegeri"],r["negeri"].casefold()),[]).append(r)
    def n(v):return f"{v:,}" if v is not None else "Tidak tersedia"
    def total(rs,f):
        return sum(count(r.get(f)) for r in rs) if all(count(r.get(f)) is not None for r in rs) and not meta.get("rekod_ditolak") else None
    cards=[]
    options=[]
    for (state_id,_),rs in sorted(groups.items(),key=lambda a:a[0][1]):
        state=rs[0]["negeri"]
        options.append(f"<option value='{e(state_id)}'>{e(state)}</option>")
        # Visual grouping only; values and scope unchanged.
        metrics=((str(len(rs)),"PPS tersenarai"),(n(total(rs,"keluarga")),"Keluarga"),(n(total(rs,"mangsa")),"Mangsa"))
        summary=(f"<span class='pps-state-name'>{e(state)}</span><span class='pps-state-metrics'>"
                 +"".join(f"<span class='pps-stat'><b>{e(v)}</b><span>{e(label)}</span></span>" for v,label in metrics)+"</span>")
        lines=[]
        for r in rs:
            vals=(r["nama"],r["daerah"],r.get("buka") or "–",n(count(r.get("keluarga"))),n(count(r.get("mangsa"))))
            labels=("PPS","Daerah","Dibuka (JKM)","Keluarga","Mangsa")
            lines.append("<tr>"+"".join(f"<td data-l='{e(c)}'>{e(v)}</td>" for c,v in zip(labels,vals))+"</tr>")
        table="<div class='jadual'><table class='stack'><thead><tr>"+"".join(f"<th scope='col'>{e(c)}</th>" for c in labels)+"</tr></thead><tbody>"+"".join(lines)+"</tbody></table></div>"
        cards.append(f"<details data-negeri='{e(state_id)}'><summary>{summary}</summary>{table}</details>")
    totals=national_list_totals(rows,meta,now) if current else historical
    if totals is not None:
        metrics=zip(totals,("PPS tersenarai","Keluarga","Mangsa"))
        notice=(f"<div class='pps-national-overview' role='group' aria-label='Jumlah dalam senarai JKM'><h4>Jumlah keseluruhan dalam senarai JKM</h4><p>{len(groups)} negeri tersenarai; jumlah berdasarkan rekod JKM.</p>"
                 +"<div class='pps-state-metrics pps-total-grid'>"
                 +"".join(f"<span class='pps-stat'><b>{e(n(v))}</b><span>{e(label)}</span></span>" for v,label in metrics)+"</div></div>")
    else:
        notice=f"<p class='pps-overview'><strong>{len(rows)} PPS tersenarai di {len(groups)} negeri</strong><span>Dalam respons sumber; bukan jumlah keseluruhan negara.</span></p>"
    # Public provenance is the actual source and its observation time for both
    # direct and reviewed-record data. Never label archived observations live.
    last_known=(f"<span class='pps-last-known'{" hidden" if current else ""}>Rekod terakhir, bukan status semasa. </span>" if historical is not None else "")
    notice=f"<p class='pps-snapshot'><strong>{last_known}{source_line}</strong></p>"+notice
    foot=f"<p class='kecil'>{qualifier}</p>"
    if meta.get("status")=="separa":notice+="<p>Rekod separa; angka yang tidak tersedia bukan sifar.</p>"
    controls=("<div class='pps-filter' hidden role='group' aria-label='Tapis senarai PPS'>"
              "<div class='pps-filter-controls'><label for='pps-filter-negeri'>Negeri<select id='pps-filter-negeri'><option value=''>Semua negeri</option>"
              +"".join(options)+"</select></label>"
              "<label for='pps-filter-cari'>Cari PPS atau daerah<input id='pps-filter-cari' type='search' placeholder='Contoh: Dungun' autocomplete='off' maxlength='100'></label>"
              "<button type='button' id='pps-filter-reset'>Set semula</button></div>"
              "<p id='pps-filter-status' role='status' aria-live='polite'></p></div>")
    content=notice+controls+"".join(cards)
    guard=(f"<div id='jkm-nasional' data-masa='{e(source)}' data-rekod='{"lengkap" if historical is not None else "separa"}'>{content}</div><p id='jkm-nasional-lapuk' hidden role='status'>Data belum tersedia.</p>"
           f"<script>{PPS_FILTER_JS}</script>")
    return heading+guard+foot
