"""Read-only local overview of the existing canonical data. No collection or writes."""
import html
from datetime import timedelta
from jkm_pps import national_list_totals, as_time, LANDING_NATIONAL, national_excludes_selangor

E=lambda x:html.escape(str(x),quote=True)

def _stamp(t):
    return as_time(t).strftime("%d/%m %H:%M MYT")

def _national(data):
    meta=data.get("pps_nasional_info") or {}
    t=as_time(data.get("dikemas_kini"))
    check=as_time(meta.get("masa_semakan"))
    if not t:return None
    if check and check>t:t=check
    totals=national_list_totals(data.get("pps_nasional"),meta,t)
    if totals is None:return None
    return totals,meta,as_time(meta["masa_sumber"]),t

def pps_change(data, previous):
    """Only successive official complete same-scope/season observations, within freshness."""
    if not isinstance(previous,dict):return None
    cur,old=_national(data),_national(previous)
    if not cur or not old:return None
    a,ma,ta,now=cur;b,mb,tb,_=old
    if not ma.get("musim_utama") or ma["musim_utama"]!=mb.get("musim_utama") or ma.get("skop")!=mb.get("skop"):
        return None
    if not (timedelta(0)<ta-tb<=timedelta(hours=3)) or now-tb>timedelta(hours=3):return None
    if a==b:return None
    return tuple(n-o for n,o in zip(a,b)),mb["masa_sumber"]

def _geometry(daerah):
    """Use the existing DOSM-attributed district source, never infer boundaries."""
    try:
        import peta_met
        def district_name(f):
            n=f["properties"].get("name")
            return {"Ulu Langat":"Hulu Langat","Ulu Selangor":"Hulu Selangor"}.get(n,n)
        fs=[f for f in peta_met._muat("malaysia.district.min.geojson")
            if f["properties"].get("state_name")=="Selangor" and district_name(f) in daerah]
        if len(fs)!=len(daerah) or {district_name(f) for f in fs}!=set(daerah):return ""
        polys={district_name(f):peta_met._poligon(f["geometry"]) for f in fs}
        coords=[(u,v) for ps in polys.values() for p in ps for r in p for u,v in r]
        x0,y0=min(x for x,y in coords),min(y for x,y in coords)
        x1,y1=max(x for x,y in coords),max(y for x,y in coords)
        # Longitude corrected at local latitude; no geometry simplification.
        from math import cos,radians
        cx=cos(radians((y0+y1)/2))
        s=min(284/((x1-x0)*cx),284/(y1-y0))
        ox=(320-(x1-x0)*cx*s)/2;oy=(320-(y1-y0)*s)/2
        def xy(u,v):return f"{ox+(u-x0)*cx*s:.2f},{oy+(y1-v)*s:.2f}"
        paths=[]
        for name,ps in sorted(polys.items()):
            path=" ".join("M"+"L".join(xy(u,v) for u,v in r)+"Z" for p in ps for r in p)
            paths.append(f'<path role="button" tabindex="0" aria-label="{E(name)}" aria-pressed="false" data-district="{E(name)}" d="{path}" fill-rule="evenodd"><title>{E(name)}</title></path>')
        return ('<svg class="sl-map" role="group" aria-label="Pilih daerah Selangor pada peta" viewBox="0 0 320 320">'
                +''.join(paths)+'<g aria-hidden="true"><text x="301" y="21">N</text><path d="M306 27l-5 12h10z" class="sl-north"/></g></svg>'
                '<p class="sl-source">Sempadan: DOSM / malaysia-geojson (MIT). Pilihan daerah, bukan peta tahap bahaya.</p>')
    except (OSError,ValueError,KeyError,TypeError,ImportError,ZeroDivisionError):return ""

def render(data, previous, stations, districts, slug, current):
    """stations are the existing deduplicated, fresh-masked location rows."""
    options=['<option value="">Seluruh Selangor</option>']+[f'<option>{E(n)}</option>' for n in districts]
    cards=[]
    for name in ("",*districts):
        rows=[s for s in stations if not name or s.get("daerah")==name]
        active=[s for s in rows if current(s,data["dikemas_kini"])]
        counts=[sum(s.get("aras")==k for s in active) for k in ("bahaya","amaran","waspada","normal")]
        title=name or "Seluruh Selangor"
        text=(f'<p><b>{len(active)}</b> / {len(rows)} lokasi mempunyai bacaan sah pada masa kemas kini.</p>'
              if rows else '<p>Data belum tersedia.</p>')
        status=''.join(f'<span class="sl-count {k}"><b>{v}</b> {l}</span>'
                       for k,l,v in zip(("bahaya","amaran","waspada","normal"),("Bahaya","Amaran","Waspada","Normal"),counts)) if active else ""
        valid=[as_time(s.get("masa")) for s in active];valid=[t for t in valid if t]
        stamp=(f'<p class="sl-source">JPS • Bacaan {_stamp(min(valid))} – {_stamp(max(valid))}</p>' if valid else "")
        target=f"d-{slug(name)}" if name and active else "semua"
        cards.append(f'<article class="sl-district" data-district="{E(name)}"><h3>{E(title)}</h3>{text}<div class="sl-counts">{status}</div>{stamp}<a href="#{E(target)}">Lihat stesen mengikut daerah →</a></article>')
    n=_national(data)
    pps=""
    if n:
        totals,meta,source,_=n
        cells=''.join(f'<div><b>{v:,}</b><span>{label}</span></div>' for v,label in zip(totals,("PPS tersenarai","Keluarga","Mangsa")))
        change=pps_change(data,previous)
        delta=""
        if change:
            values,t=change
            delta=f'<p class="sl-delta">Perubahan: {values[0]:+d} PPS, {values[1]:+d} keluarga, {values[2]:+d} mangsa <span>berbanding {_stamp(t)}</span></p>'
        absent='<p>Tiada PPS Selangor tersenarai.</p>' if national_excludes_selangor(data["pps_nasional"],meta,n[3]) else ""
        # JS expiry guard uses source time, not retrieval/build time.
        pps=(f'<article class="sl-national" id="sl-national" data-masa="{E(meta["masa_sumber"])}" hidden>'
             '<h3>PPS Malaysia · Semua bencana</h3><div class="sl-metrics">'+cells+'</div>'+delta+absent
             +f'<p class="sl-source">Sumber: <a href="{E(LANDING_NATIONAL)}">JKM</a> • {_stamp(source)}</p><a href="#pps">Lihat butiran PPS →</a></article>')
    map_link = '<p><a href="#kawasan">Peta stesen dan semakan kawasan →</a></p>' if any(x.get('lat') is not None and x.get('lon') is not None for x in stations) else '<p class="sl-source">Peta stesen belum tersedia.</p>'
    geo = _geometry(districts) or '<p class="sl-source">Peta daerah belum tersedia. Gunakan pilihan daerah.</p>'
    return ('<section class="band sl-overview" id="ringkasan"><div class="lebar"><div class="sl-heading">'
            '<div><p class="sl-eyebrow">SELANGOR LIVE · RINGKASAN SETEMPAT</p><h2>Apa berlaku dekat saya?</h2>'
            '<p>Cuaca, paras sungai dan pusat pemindahan dalam satu paparan.</p></div>'
            '<div><label for="sl-district">Pilih daerah</label><select id="sl-district" disabled>'+''.join(options)+'</select></div></div>'
            '<div class="sl-grid"><div class="sl-card"><h3>Peta daerah</h3>'+geo+map_link+'</div>'
            '<div class="sl-card"><div id="sl-district-results" aria-live="polite">'+''.join(cards)+'</div>'
            '<div class="sl-actions"><a href="#cuaca">Amaran dan ramalan cuaca →</a><a href="#pps">Semak PPS →</a><a href="#panduan">Panduan tindakan →</a></div></div></div>'+pps+'</div></section>')

CSS=r"""
:root{--bg:light-dark(#FBF7ED,#201e1a);--ink:light-dark(#272420,#f4eee4);--lembut:light-dark(#615B51,#d4cbbb);--permukaan:light-dark(#f5efe3,#292620);--sempadan:light-dark(#d9cbb8,#50483d);--garis:var(--sempadan);--biru:light-dark(#2D506D,#a9cee0);--w-aksen:light-dark(#196B62,#83cabe);--jejari:14px}
.top,footer{background:light-dark(#272420,#141310)}
.sl-overview{background:var(--bg)}
.sl-heading{display:grid;grid-template-columns:minmax(0,1fr) minmax(220px,300px);gap:18px;align-items:end;margin-bottom:24px}
.sl-heading h2{font-family:Georgia,serif;line-height:1.12;font-size:clamp(30px,4vw,45px);margin:2px 0 6px}
.sl-heading p{margin:0;color:var(--lembut)}
.sl-heading .sl-eyebrow{font-size:13px;letter-spacing:.09em;font-weight:750;color:light-dark(#A8432B,#ffb8a0)}
.sl-heading label{font-weight:700;display:block}
#sl-district{width:100%;min-height:44px;padding:8px 12px;font:inherit;color:var(--ink);background:var(--bg);border:1px solid var(--sempadan);border-radius:10px}
#sl-district:focus-visible,.sl-map path:focus-visible{outline:3px solid var(--biru);outline-offset:3px}
.sl-grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:18px}
.sl-card{border:1px solid var(--sempadan);padding:clamp(15px,2vw,24px);background:var(--permukaan);border-radius:var(--jejari)}
.sl-card h3,.sl-national h3{margin:0 0 10px;font-size:21px}
.sl-map{height:min(320px,65vw);width:100%;display:block;background:light-dark(#eeeae0,#272d29);border-radius:12px}
.sl-map path[data-district]{fill:light-dark(#cbd9cc,#526e62);stroke:light-dark(#496f62,#accab7);stroke-width:1.1;cursor:pointer}
.sl-map path[aria-pressed=true]{fill:light-dark(#196B62,#83cabe);stroke:var(--ink);stroke-width:2}
.sl-map path[data-district]:hover{stroke:var(--ink);stroke-width:2}
.sl-map text,.sl-map .sl-north{fill:var(--ink);font-size:12px}
.sl-source{font-size:13px;color:var(--lembut);line-height:1.4}
.sl-card p{margin:8px 0}
.sl-card a,.sl-actions a,.sl-national a{font-weight:650;text-decoration:underline;text-underline-offset:3px}
.sl-district[hidden],.sl-national[hidden]{display:none!important}
.sl-counts{display:flex;gap:6px;flex-wrap:wrap;margin:12px 0}
.sl-count{padding:6px 9px;border-radius:6px;border-left:4px solid var(--luar);background:var(--bg);font-size:14px}
.sl-count.bahaya{border-color:var(--bahaya)}.sl-count.amaran{border-color:var(--amaran)}
.sl-count.waspada{border-color:var(--waspada)}.sl-count.normal{border-color:var(--normal)}
.sl-actions{display:grid;gap:8px;border-top:1px solid var(--sempadan);padding-top:12px;margin-top:18px}
.sl-national{background:#272420;color:#FBF7ED;border-radius:var(--jejari);padding:clamp(16px,2.5vw,26px);margin-top:18px}
.sl-national a{color:#FBF7ED}.sl-national .sl-source{color:#e7d8c3}
.sl-metrics{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;line-height:1.3;margin:12px 0}
.sl-metrics b{display:block;font-size:clamp(24px,3.8vw,39px);font-variant-numeric:tabular-nums}
.sl-metrics span{font-size:14px;color:#e7d8c3}
.sl-delta{color:#F3C96B;font-weight:750}.sl-delta span{color:#e7d8c3;font-weight:400}
@media(max-width:760px){.sl-heading,.sl-grid{grid-template-columns:minmax(0,1fr)}.sl-map{height:260px}.sl-metrics{gap:6px}.sl-metrics b{font-size:clamp(23px,6vw,32px)}.sl-metrics span{font-size:12px}}
@media(prefers-reduced-motion:reduce){.sl-overview *{transition:none!important}}
"""
JS=r"""
(()=>{const sel=document.getElementById('sl-district'),results=document.getElementById('sl-district-results');
if(sel&&results){const paths=[...document.querySelectorAll('.sl-map path[data-district]')],articles=[...results.querySelectorAll('.sl-district')];
const choose=v=>{if(!Array.from(sel.options).some(o=>o.value===v))v='';sel.value=v;
for(const p of paths)p.setAttribute('aria-pressed',String(p.dataset.district===v));
for(const a of articles)a.hidden=a.dataset.district!==v;
try{sessionStorage.setItem('sl-district',v)}catch(e){}};
sel.disabled=false;let initial='';try{initial=sessionStorage.getItem('sl-district')||''}catch(e){}
choose(initial);sel.addEventListener('change',()=>choose(sel.value));
for(const p of paths){p.addEventListener('click',()=>choose(p.dataset.district));p.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();choose(p.dataset.district)}})}}
const n=document.getElementById('sl-national');if(n){const expire=()=>{const a=Date.now()-Date.parse(n.dataset.masa);n.hidden=!Number.isFinite(a)||a<0||a>10800000};
expire();setInterval(expire,60000);document.addEventListener('visibilitychange',expire);window.addEventListener('pageshow',expire)}})();
"""
