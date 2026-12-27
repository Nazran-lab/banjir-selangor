"""Ujian offline. Semua polygon di sini REKAAN UJIAN, bukan GIS JPS."""
import copy
import datetime as dt
import gzip
import hashlib
import json
import pathlib
import subprocess
import tempfile
import unittest
from unittest import mock
import shutil

import lembangan as geo
import laman_banjir as lb

NOW = "2026-12-27T07:00:00+08:00"
RECENT = "2026-12-27T06:45:00+08:00"
STALE = "2026-12-27T02:00:00+08:00"


def rect(x,y,w,h):
    return [[x,y],[x+w,y],[x+w,y+h],[x,y+h],[x,y]]


def feature(key, rings, name=None):
    return {"type":"Feature","properties":{"ID_BASIN":key,"NAME":name or f"REKAAN UJIAN {key}"},"geometry":{"type":"Polygon","coordinates":rings}}


def dataset(*features):
    return {"type":"FeatureCollection","crs":{"type":"name","properties":{"name":"EPSG:4326"}},"features":list(features)}


def make_sensor(k, x, y, nama=None, **more):
    return {"kod":k,"id":k,"nama":nama or k,"nama_asal":nama or k,"daerah":"Sepang","sungai":"Sungai ujian","lat":y,"lon":x,"paras":3.1,"aras":"normal","sumber":"jps","masa":RECENT,"normal":2.5,"waspada":3.5,"amaran":4.0,"bahaya":4.5,**more}


def make_rain(name,x,y,t=RECENT,h=0,i=0):
    return {"nama":name,"kodp":name,"lat":y,"lon":x,"masa":t,"sejam":h,"hari_ini":i}


def adapt(data,grouped,names,meta=None, groups=None):
    return geo.build_context(data,grouped,names,meta or {"source":geo.SOURCE,"sha256_geojson":"a"*64,"retrieved_myt":NOW,"source_updated":None},
                             groups or lb.kumpulan_kembar,lb.kumpul_lokasi,lb.bacaan_semasa,lb._trend)


class Geometry(unittest.TestCase):
    def test_known_outside_missing_and_boundary(self):
        g,_,_=geo.read_features(dataset(feature(1,[rect(101,3,1,1)])))
        self.assertEqual(geo.match(101.5,3.5,g),(1,"padan"))
        self.assertEqual(geo.match(100.5,3.5,g),(None,"luar"))
        self.assertEqual(geo.match(None,3.5,g),(None,"koordinat_tiada"))
        self.assertEqual(geo.match(float("nan"),3.5,g),(None,"koordinat_tiada"))
        self.assertEqual(geo.match(101,3.5,g),(None,"sempadan"))
        self.assertEqual(geo.match(101.00005,3.5,g),(None,"sempadan"))

    def test_holes_overlap_nested_and_duplicate_part(self):
        outer=rect(101,3,1,1)
        g,_,_=geo.read_features(dataset(feature(1,[outer,rect(101.2,3.2,.1,.1)]),feature(1,[rect(101.4,3.4,.2,.2)]),feature(2,[rect(101.7,3.7,.2,.2)])))
        self.assertEqual(geo.match(101.25,3.25,g),(None,"luar"))
        self.assertEqual(geo.match(101.2,3.25,g),(None,"sempadan"))
        self.assertEqual(geo.match(101.5,3.5,g),(1,"padan"))
        self.assertEqual(geo.match(101.8,3.8,g),(None,"bertindih"))

    def test_exact_duplicate_polygon_dedup_preserves_raw_count(self):
        f=feature(1,[rect(101,3,1,1)])
        g,n,c=geo.read_features(dataset(f,copy.deepcopy(f)))
        self.assertEqual(c,2);self.assertEqual(len(g[1]),1)
        self.assertEqual(geo.match(101.5,3.5,g),(1,"padan"))
        with tempfile.TemporaryDirectory() as d:
            info=geo.publish_geometry(g,n,{"sha256_geojson":"a"*64},d)["1"]
            out=json.loads((pathlib.Path(d)/info["fail"]).read_text())
            self.assertEqual(len(out["geometry"]["coordinates"]),1)

    def test_bad_crs_empty_unclosed_degenerate_and_duplicate_name(self):
        cases=[{"type":"FeatureCollection","features":[]},
               dataset(feature(1,[[[101,3],[102,3],[102,4],[101,4]]])),
               dataset(feature(1,[[[101,3],[101,3],[101,3],[101,3]]])),
               dataset(feature(1,[rect(101,3,1,1)]),feature(1,[rect(101,3,1,1)],"NAMA BERLAINAN"))]
        for case in cases:
            with self.subTest(case=case):
                with self.assertRaises(ValueError):geo.read_features(case)

    def test_real_versioned_official_asset(self):
        g,n,m=geo.read_asset()
        self.assertEqual(m["sha256_geojson"],"65042790357a72efd27f5d70aa8f00ef8c2e8144526e78a0256ba9393173cd86")
        self.assertEqual(m["features"],98);self.assertEqual(len(g),9)
        self.assertEqual(sum(map(len,g.values())),49)
        self.assertIsNone(m["source_updated"])
        with tempfile.TemporaryDirectory() as d:
            info=geo.publish_geometry(g,n,m,d)
            self.assertEqual(len(info),9)
            self.assertTrue(all(x["fail"] and x["gzip_bait"]<150000 for x in info.values()))

    def test_static_hash_and_missing(self):
        raw=json.dumps(dataset(feature(1,[rect(101,3,1,1)]))).encode()
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"g.gz";m=pathlib.Path(d)/"m.json"
            with self.assertRaises(FileNotFoundError):geo.read_asset(p,m)
            p.write_bytes(gzip.compress(raw,mtime=0))
            meta={"source":geo.SOURCE,"crs":"EPSG:4326","sha256_geojson":hashlib.sha256(raw).hexdigest(),"retrieved_myt":NOW,"source_updated":None,"features":1,"basins":1}
            m.write_text(json.dumps(meta))
            g,n,c=geo.read_asset(p,m);self.assertEqual(len(g),1)
            info=geo.publish_geometry(g,n,c,d)["1"];self.assertLess(info["gzip_bait"],geo.MAX_GZIP_BYTES)
            out=json.loads((pathlib.Path(d)/info["fail"]).read_text())
            self.assertEqual(out["geometry"]["coordinates"],[[rect(101,3,1,1)]])
            with mock.patch.object(geo,"MAX_GZIP_BYTES",1):
                self.assertIsNone(geo.publish_geometry(g,n,c,d)["1"]["fail"])
            m.write_text(json.dumps(dict(meta,sha256_geojson="wrong")))
            with self.assertRaises(ValueError):geo.read_asset(p,m)


class Context(unittest.TestCase):
    def setUp(self):
        self.g,self.n,_=geo.read_features(dataset(feature(1,[rect(101,2.5,1,1)]),feature(2,[rect(102,2.5,1,1)])))

    def test_dedup_f2_source_time_stale_zero_unknown_and_no_mutation(self):
        # Two colocated sensors remain two physical records / one public location.
        a=make_sensor("a",101.5,3.1,"Kampung Ujian",paras=3.2);b=make_sensor("b",101.50005,3.10005,"Kampung Ujian (F2)",aras="amaran",paras=4.2,sumber="pib")
        stale=make_sensor("c",101.8,3.3,"Lokasi lain",masa=STALE)
        missing=make_sensor("d",None,None,"Tanpa koordinat")
        duplicate=make_sensor("dup",101.9,3.4,"Identiti Kabur")
        data={"dikemas_kini":NOW,"sungai":[a,b,stale,missing,duplicate,dict(duplicate)],
              "hujan_peta":[make_rain("sifar",101.4,3.0,h=0,i=0),make_rain("lapuk",101.6,3.2,t=STALE,h=99,i=99),
                             make_rain("tiada",101.7,3.1,t=None,h=None,i=None),make_rain("luar",100,3.1)],
              "sejarah":{lb._kunci(b):[("2026-12-27T05:45:00+08:00",4.0),(RECENT,4.2)]}}
        before=copy.deepcopy(data);c=adapt(data,self.g,self.n,groups=lambda s:[[0,1],[2],[3],[4,5]])
        self.assertEqual(data,before)
        g=c["lembangan"]["1"];self.assertEqual((g["sensor"],g["sensor_sah"]),(3,2));self.assertEqual((g["lokasi"],g["lokasi_sah"]),(2,1))
        f=next(s for s in g["sungai"] if s["kod"]=="b");self.assertEqual(f["aras"],"amaran");self.assertIn("JPS Malaysia",f["sumber"]);self.assertEqual(f["trend"],[.2,1.0])
        self.assertIsNone(next(s for s in g["sungai"] if s["kod"]=="c")["paras"])
        self.assertEqual(c["kiraan"]["sensor_identiti_tidak_pasti"],2)
        self.assertEqual(c["kiraan"]["sensor_koordinat_tiada"],1)
        self.assertEqual(g["hujan_sah"],1)
        matched=next(h for h in g["hujan"] if h["nama"]=="sifar")
        unmatched=next(h for h in g["hujan"] if h["nama"]=="tiada")
        self.assertEqual(matched["sejam"],0)
        self.assertEqual(matched["sumber"],"JPS Malaysia (Public InfoBanjir)")
        self.assertEqual((unmatched["sejam"],unmatched["hari_ini"],unmatched["masa"]),(None,None,None))
        self.assertEqual(unmatched["sumber"],"Tiada bacaan; sumber cerapan tidak disahkan")
        self.assertIsNone(next(h for h in g["hujan"] if h["nama"]=="lapuk")["sejam"])
        self.assertEqual(c["kiraan"]["hujan_luar"],1)

    def test_cross_basin_group_and_missing_coordinate_not_inferred(self):
        a=make_sensor("a",101.5,3.1);b=make_sensor("b",102.5,3.1)
        c=make_sensor("c",101.6,3.2);d=make_sensor("d",None,None,paras=4.4,aras="bahaya")
        data={"dikemas_kini":NOW,"sungai":[a,b,c,d]}
        ctx=adapt(data,self.g,self.n,groups=lambda s:[[0,1],[2,3]])
        self.assertEqual(ctx["kiraan"]["lokasi_tidak_pasti"],1)
        self.assertEqual(ctx["lembangan"]["1"]["lokasi"],1)
        self.assertEqual(ctx["lembangan"]["1"]["sungai"][0]["kod"],"c")
        self.assertEqual(ctx["lembangan"]["1"]["sungai"][0]["sensor_padan"],1)

    def test_daily_value_after_midnight_not_today(self):
        data={"dikemas_kini":"2026-12-27T00:45+08:00","sungai":[],"hujan_peta":[make_rain("Semalam",101.5,3.1,t="2026-12-26T23:45+08:00",h=0,i=30)]}
        v=adapt(data,self.g,self.n)["lembangan"]["1"]["hujan"][0]
        self.assertEqual(v["sejam"],0);self.assertIsNone(v["hari_ini"])


class Generation(unittest.TestCase):
    def test_actual_entrypoint_fixture_only_and_missing_gis(self):
        import sys
        g,n,_=geo.read_features(dataset(feature(1,[rect(101,2.5,1,1)])))
        meta={"source":geo.SOURCE,"sha256_geojson":"a"*64,"retrieved_myt":NOW,"source_updated":None}
        data={"dikemas_kini":NOW,"sungai":[make_sensor("A",101.5,3.1,"REKAAN UJIAN A")],"hujan_peta":[],
              "hujan":None,"met":None,"pps":None,"sungai_gagal_daerah":[],"sungai_ralat":None}
        with tempfile.TemporaryDirectory() as d:
            root=pathlib.Path(d);fixture=root/"fixture.json";fixture.write_text(json.dumps(data))
            for name, result in [("with", (g,n,meta)),("missing",None)]:
                out=root/name
                patch=mock.patch.object(geo,"read_asset",return_value=result) if result else mock.patch.object(geo,"read_asset",side_effect=FileNotFoundError("REKAAN UJIAN"))
                with patch,mock.patch.object(sys,"argv",["laman_banjir.py","--contoh",str(fixture),"--keluar",str(out),"--nota-contoh","REKAAN UJIAN – BUKAN GIS JPS"]):
                    self.assertEqual(lb.main(),0)
                html=(out/"index.html").read_text();v=json.loads((out/"data.json").read_text())
                self.assertIn('id="peta"',html);self.assertIn('id="kawasan-jejari"',html)
                # Scoped presentation changes only; source notes are not warning cards.
                self.assertIn("#pps>.lebar>p:not(.intro):not(.kecil)",html)
                self.assertIn("#pps>.lebar>p.kecil {margin:8px 0 22px",html)
                self.assertIn("#jkm-nasional details>summary {display:block",html)
                self.assertIn("overflow-wrap:anywhere;min-height:44px",html)
                self.assertIn("#jkm-nasional details[open]>summary::after",html)
                self.assertIn("Status PPS belum dapat disahkan",html)

                if result:
                    self.assertIn('id="lembangan-panel"',html);self.assertTrue((out/"lembangan-ui.js").exists())
                    self.assertTrue((out/v["lembangan"]["lembangan"]["1"]["geometri"]["fail"]).exists())
                    self.assertEqual(v["lembangan"]["lembangan"]["1"]["lokasi_sah"],1)
                else:
                    self.assertFalse(v["lembangan"]["tersedia"]);self.assertNotIn('id="lembangan-panel"',html)
            a=json.loads((root/"with"/"data.json").read_text());b=json.loads((root/"missing"/"data.json").read_text())
            a.pop("lembangan");b.pop("lembangan");self.assertEqual(a,b)


@unittest.skipUnless(shutil.which("node"),"Node diperlukan")
class UI(unittest.TestCase):
    def test_lazy_load_selection_detail_zero_and_failed_geo(self):
        script=r"""
const assert=require('node:assert/strict'),fs=require('node:fs');
Date.now=()=>Date.parse('2026-12-27T07:00:00+08:00');
function node(tag){return {tag,textContent:'',childNodes:[],handlers:{},dataset:{masa:'2026-12-27T07:00:00+08:00'},open:false,value:'',disabled:true,appendChild(x){this.childNodes.push(x);return x},replaceChildren(){this.childNodes=[]},addEventListener(t,fn){this.handlers[t]=fn}}}
const ids=['lembangan-panel','lembangan-pilih','lembangan-stesen','lembangan-ringkas','lembangan-konteks','lembangan-status'];
const E=Object.fromEntries(ids.map(id=>[id,node(id)]));const at=n=>E['lembangan-'+n];
global.window={};global.document={getElementById:id=>E[id],createElement:node};
const row=(id,n,extra={})=>({id,nama:n,daerah:'Sepang',lat:3.1,lon:101.5,aras:'normal',paras:3.1,masa:'2026-12-27T06:45:00+08:00',sumber:'JPS Selangor',...extra});
const b={id:1,nama:'REKAAN UJIAN',sensor:3,sungai:[row('r1','Pertama'),row('r2','Kedua',{lat:3.11,trend:[.1,1]}),row('r3','Lapuk',{masa:'2026-12-27T02:00:00+08:00',aras:'bahaya'})],hujan:[{id:'h1',nama:'Sifar',lat:3.11,lon:101.5,masa:'2026-12-27T06:45:00+08:00',sejam:0,hari_ini:null,sumber:'JPS Malaysia (Public InfoBanjir)'}],geometri:{fail:'lembangan/1-aaaaaaaaaaaa.geojson'}};
const d={schema:1,masa_semakan:at('panel').dataset.masa,masa_ambil_gis:at('panel').dataset.masa,kiraan:{sensor_padan:3},jumlah_sensor:3,lembangan:{'1':b}};
const calls=[];global.fetch=async url=>{calls.push(url);return {ok:url.startsWith('data.json'),json:async()=>({lembangan:d})}};
const m={removeLayer(){},fitBounds(){}},L={geoJSON(){throw Error('unexpected')}};
eval(fs.readFileSync('lembangan-ui.js','utf8'));window.pasangLembangan(m,L);
const tick=()=>new Promise(r=>setImmediate(r));const flatten=n=>[n.textContent,...n.childNodes.map(flatten)].join(' ');
(async()=>{assert.equal(calls.length,0);at('panel').open=true;at('panel').handlers.toggle();await tick();assert.equal(calls.length,1);at('pilih').value='1';at('pilih').handlers.change();await tick();assert.equal(calls.length,2);assert.match(flatten(at('ringkas')),/2\/3 lokasi sungai/);assert.doesNotMatch(flatten(at('ringkas')),/Bahaya/);assert.match(at('status').textContent,/tidak dapat dimuatkan/);at('stesen').value='r1';at('stesen').handlers.change();assert.match(flatten(at('konteks')),/Kedua/);assert.doesNotMatch(flatten(at('konteks')),/Lapuk/);assert.match(flatten(at('konteks')),/0\.0 mm sejam lalu/);assert.match(flatten(at('konteks')),/JPS Malaysia \(Public InfoBanjir\)/);assert.match(flatten(at('konteks')),/tiada bacaan hari ini/);assert.match(flatten(at('konteks')),/tidak membuktikan hubungan hulu-hilir/);console.log('UI PASS')})().catch(e=>{console.error(e);process.exitCode=1});
"""
        subprocess.run(["node","-e",script],check=True,capture_output=True,text=True)


if __name__=="__main__":
    unittest.main()
