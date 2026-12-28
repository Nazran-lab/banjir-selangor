import copy, datetime as dt, json, unittest
from pathlib import Path
import laman_banjir as lb
import selangor_live as sl
import jkm_pps as j

NOW=dt.datetime.fromisoformat("2026-12-28T12:17:00+08:00")

class Live(unittest.TestCase):
    def test_actual_geography_and_accessibility(self):
        h=sl._geometry(lb.DAERAH_SELANGOR)
        self.assertEqual(h.count('role="button" tabindex="0"'),9)
        for d in lb.DAERAH_SELANGOR:self.assertIn(f'aria-label="{d}"',h)
        self.assertIn("DOSM",h)
        self.assertEqual(sl._geometry(("Unknown",)), "")
    def test_actual_snapshot_and_comparison(self):
        n=j.national_snapshot(NOW,{})
        # Repo snapshot may advance later; use fixture clock from its actual source.
        raw=json.loads(Path(j.NATIONAL_SNAPSHOT).read_text())
        t=dt.datetime.fromisoformat(raw["source_time"])+dt.timedelta(minutes=1)
        n=j.national_snapshot(t,{})
        self.assertIsNotNone(n)
        data={"dikemas_kini":t.isoformat(),"pps_nasional":n[0],"pps_nasional_info":n[1]}
        before=copy.deepcopy(data)
        self.assertIsNone(sl.pps_change(data,before))
        prior=copy.deepcopy(data);meta=prior["pps_nasional_info"]
        pt=t-dt.timedelta(minutes=30)
        prior["dikemas_kini"]=pt.isoformat();meta["masa_sumber"]=pt.isoformat();meta["masa_semakan"]=pt.isoformat()
        prior["pps_nasional"][0]["mangsa"]+=1;meta["mangsa_sumber_nasional"]+=1
        self.assertEqual(sl.pps_change(data,prior)[0],(0,0,-1))
        meta["musim_utama"]="DIFFERENT"
        self.assertIsNone(sl.pps_change(data,prior))
        meta["musim_utama"]=data["pps_nasional_info"]["musim_utama"];meta["senarai_lengkap_disahkan"]=False
        self.assertIsNone(sl.pps_change(data,prior))
        self.assertEqual(data,before)
        out=sl.render(data,None,[],lb.DAERAH_SELANGOR,lb._slug,lb.bacaan_semasa)
        self.assertIn('id="sl-national"',out)
        data["dikemas_kini"]=(t+dt.timedelta(hours=4)).isoformat()
        self.assertNotIn('id="sl-national"',sl.render(data,None,[],lb.DAERAH_SELANGOR,lb._slug,lb.bacaan_semasa))
    def test_district_unknown_does_not_show_zero_status(self):
        h=sl.render({"dikemas_kini":NOW.isoformat()},None,[],lb.DAERAH_SELANGOR,lb._slug,lb.bacaan_semasa)
        self.assertEqual(h.count("Data belum tersedia."),10)
        self.assertNotIn('sl-count normal',h)
        self.assertIn('id="sl-district" disabled',h)
        self.assertIn("aria-live",h)
    def test_emitted_js_selection_keyboard_and_expiry(self):
        import shutil,subprocess
        node=shutil.which("node")
        if not node:self.skipTest("Node unavailable")
        harness=r"""
const assert=require('node:assert/strict');
class Elem{constructor(d){this.dataset={district:d};this.hidden=false;this.handlers={};this.attrs={};}
addEventListener(k,f){this.handlers[k]=f}setAttribute(k,v){this.attrs[k]=v}}
const sel=new Elem('');sel.options=[{value:''},{value:'Klang'}];sel.value='';
const all=new Elem(''),klang=new Elem('Klang'),p=new Elem('Klang'),n=new Elem('');
n.dataset.masa='2026-12-28T12:16:00+08:00';
const results={querySelectorAll:()=>[all,klang]};
const state={},ev={},win={},timers=[];
global.document={getElementById:id=>({'sl-district':sel,'sl-district-results':results,'sl-national':n}[id]),querySelectorAll:()=>[p],addEventListener:(k,f)=>ev[k]=f};
global.window={addEventListener:(k,f)=>win[k]=f};global.sessionStorage={getItem:k=>state[k],setItem:(k,v)=>state[k]=v};
global.setInterval=(f)=>timers.push(f);Date.now=()=>Date.parse('2026-12-28T12:17:00+08:00');
"""
        tail=r"""
assert.equal(sel.disabled,false);assert.equal(all.hidden,false);assert.equal(klang.hidden,true);
let stopped=false;p.handlers.keydown({key:'Enter',preventDefault:()=>stopped=true});
assert.equal(stopped,true);assert.equal(sel.value,'Klang');assert.equal(klang.hidden,false);
assert.equal(all.hidden,true);assert.equal(p.attrs['aria-pressed'],'true');
sel.value='';sel.handlers.change();assert.equal(klang.hidden,true);assert.equal(all.hidden,false);
assert.equal(n.hidden,false);Date.now=()=>Date.parse('2026-12-28T15:17:00+08:00');ev.visibilitychange();assert.equal(n.hidden,true);
win.pageshow();assert.equal(n.hidden,true);
"""
        r=subprocess.run([node,"-e",harness+sl.JS+tail],capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stderr)

    def test_existing_html_sections_and_data_unchanged(self):
        data={"dikemas_kini":NOW.isoformat(),"sungai":[],"hujan":[]}
        # Test renderer only to avoid unrelated full-generator required fields.
        frozen=copy.deepcopy(data)
        h=sl.render(data,None,[],lb.DAERAH_SELANGOR,lb._slug,lb.bacaan_semasa)
        self.assertEqual(data,frozen)
        self.assertIn('href="#cuaca"',h);self.assertIn('href="#pps"',h)

if __name__=="__main__":unittest.main()
