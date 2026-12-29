"""Offline publication guards. Real reviewed snapshot reused; no copied live fixture."""
import copy
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from contextlib import ExitStack
from unittest import mock
from urllib.error import URLError
import jkm_pps as jkm
import pps_publish as pp
import laman_banjir as lb
from test_paparan import stesen

class PPSPublish(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.dir=Path(self.temp.name);self.previous=self.dir/"before.json";self.gen=self.dir/"generated.json"
        self.raw=json.loads(jkm.NATIONAL_SNAPSHOT.read_text())
        self.now=jkm.as_time(self.raw["retrieved_myt"])+dt.timedelta(minutes=1)
        self.rows,self.info=jkm.national_snapshot(self.now,{})
        self.src=jkm.as_time(self.info["masa_sumber"])
        # Synthetic metadata for unit tests only; actual chronological pair
        # is tested offline separately from preserved original verified snapshots.
        older=copy.deepcopy(self.info);older["masa_sumber"]=(self.src-dt.timedelta(minutes=15)).isoformat(timespec="minutes")
        self.put(self.previous,self.rows,older)
        self.put(self.gen,self.rows,self.info)
    def put(self,path,rows,info):
        path.write_text(json.dumps({"dikemas_kini":self.now.isoformat(),"pps_nasional":rows,"pps_nasional_info":info}))
    def test_new_and_exact_noop(self):
        self.assertTrue(pp.gate(self.previous,self.now))
        self.assertTrue(pp.verify(self.previous,self.gen,self.now))
        self.put(self.previous,self.rows,self.info)
        self.assertFalse(pp.gate(self.previous,self.now))
        self.assertFalse(pp.verify(self.previous,self.gen,self.now))
    def test_historical_baseline_never_fresh_candidate(self):
        historic=copy.deepcopy(self.info);historic["status"]="lapuk"
        historic["masa_sumber"]=(self.src-dt.timedelta(hours=4)).isoformat(timespec="minutes")
        self.put(self.previous,self.rows,historic)
        self.assertTrue(pp.gate(self.previous,self.now))
        self.assertTrue(pp.verify(self.previous,self.gen,self.now))
        self.assertIsNone(pp.record(self.rows,historic,self.now))
        self.put(self.gen,self.rows,historic)
        self.assertFalse(pp.verify(self.previous,self.gen,self.now))
    def test_same_time_changed_and_older(self):
        a=copy.deepcopy(self.rows);i=copy.deepcopy(self.info)
        a[0]["mangsa"]+=1;i["mangsa_sumber_nasional"]+=1
        self.put(self.previous,a,i)
        self.assertFalse(pp.gate(self.previous,self.now))
        self.assertFalse(pp.verify(self.previous,self.gen,self.now))
        i["masa_sumber"]=(self.src+dt.timedelta(minutes=1)).isoformat(timespec="minutes")
        self.put(self.previous,a,i)
        self.assertFalse(pp.gate(self.previous,self.now))
    def test_unknown_partial_expired_replay_and_no_baseline(self):
        self.previous.unlink()
        self.assertFalse(pp.gate(self.previous,self.now))
        self.put(self.previous,self.rows,{})
        self.assertFalse(pp.gate(self.previous,self.now))
        a=copy.deepcopy(self.rows);a[0]["keluarga"]=None
        self.put(self.previous,a,self.info)
        self.assertFalse(pp.gate(self.previous,self.now))
        self.put(self.previous,self.rows,self.info)
        self.assertFalse(pp.gate(self.previous,self.src+dt.timedelta(hours=3,seconds=1)))
        self.assertFalse(pp.gate(self.previous,self.src-dt.timedelta(seconds=1)))
        self.previous.write_text('{"dikemas_kini":false,"dikemas_kini":true}')
        self.assertFalse(pp.gate(self.previous,self.now))
    def test_generated_newer_direct_vs_conflicts_and_partial(self):
        i=copy.deepcopy(self.info);r=copy.deepcopy(self.rows)
        r[0]["mangsa"]+=1;i["mangsa_sumber_nasional"]+=1
        self.put(self.gen,r,i)
        self.assertFalse(pp.verify(self.previous,self.gen,self.now))
        i["masa_sumber"]=(self.src+dt.timedelta(minutes=1)).isoformat(timespec="minutes")
        # Only newer, complete direct record may replace the reviewed candidate.
        self.assertLessEqual(jkm.as_time(i["masa_sumber"]),self.now)
        self.put(self.gen,r,i)
        self.assertTrue(pp.verify(self.previous,self.gen,self.now))
        r[0]["keluarga"]=None
        self.put(self.gen,r,i)
        self.assertFalse(pp.verify(self.previous,self.gen,self.now))
        self.put(self.gen,None,jkm.base_info(self.now))
        self.assertFalse(pp.verify(self.previous,self.gen,self.now))
    def test_bad_candidate_and_original_scope(self):
        p=self.dir/"candidate.json";bad=copy.deepcopy(self.raw)
        bad["scope"]="banjir sahaja";p.write_text(json.dumps(bad))
        self.assertFalse(pp.gate(self.previous,self.now,p))
        bad=copy.deepcopy(self.raw);bad["rows"][0]["keluarga"]=None;p.write_text(json.dumps(bad))
        self.assertFalse(pp.gate(self.previous,self.now,p))
        bad=copy.deepcopy(self.raw);bad["rows"].append(bad["rows"][0]);p.write_text(json.dumps(bad))
        self.assertFalse(pp.gate(self.previous,self.now,p))
    def test_workflow_exact_path_existing_lifecycle_and_shell(self):
        # PyYAML BaseLoader keeps GitHub Actions "on" as a literal key.
        try:import yaml
        except ImportError:self.skipTest("optional existing YAML parser unavailable")
        workflow=yaml.load(Path(".github/workflows/laman.yml").read_text(),Loader=yaml.BaseLoader)
        self.assertEqual(workflow["on"]["push"],{"branches":["main"],"paths":["jkm_national_snapshot.json"]})
        self.assertEqual(workflow["on"]["schedule"],[{"cron":"7,22,37,52 * * * *"}])
        self.assertEqual(workflow["on"]["repository_dispatch"],{"types":["verified-river-level"]})
        self.assertEqual(workflow["concurrency"],{"group":"laman-banjir","cancel-in-progress":"false"})
        self.assertEqual(workflow["permissions"],{"contents":"write","pages":"write","id-token":"write"})
        steps=workflow["jobs"]["bina"]["steps"]
        self.assertEqual(sum(x.get("uses")=="actions/checkout@v4" for x in steps),1)
        gate=next(x for x in steps if x.get("id")=="semak")["run"]
        self.assertIn('pps_publish.py gate --previous sebelum.json',gate)
        self.assertIn('0 <= umur < 20',gate)
        self.assertIn('pps_publish.gate("sebelum.json"',gate)
        idx=next(i for i,x in enumerate(steps) if x.get("name")=="Sahkan penerbitan segera PPS")
        self.assertIn("pps_segera == 'ya'",steps[idx]["if"])
        self.assertLess(idx,next(i for i,x in enumerate(steps) if x.get("uses")=="actions/upload-pages-artifact@v3"))
        for step in steps:
            if "run" in step:subprocess.run(["bash","-n"],input=step["run"],text=True,check=True,capture_output=True)
    def test_executed_schedule_skip_and_fallback_path(self):
        # Execute exact inline semak Python body, no network/dispatch.
        try:import yaml
        except ImportError:self.skipTest("optional YAML parser unavailable")
        wf=yaml.load(Path(".github/workflows/laman.yml").read_text(),Loader=yaml.BaseLoader)
        script=next(x for x in wf["jobs"]["bina"]["steps"] if x.get("id")=="semak")["run"]
        py=script.split("python3 - <<'PY'\n",1)[1].rsplit("\nPY",1)[0]
        base=json.loads(self.previous.read_text());now=self.now
        out=self.dir/"outputs";oldcwd=Path.cwd()
        class Fixed(dt.datetime):
            @classmethod
            def now(cls,tz=None):return cls.fromisoformat((now.astimezone(tz) if tz else now.replace(tzinfo=None)).isoformat())
        def run(data,event="schedule"):
            (self.dir/"sebelum.json").write_text(json.dumps(data))
            out.write_text("")
            with mock.patch.dict(os.environ,{"PERISTIWA":event,"GITHUB_OUTPUT":str(out)}),mock.patch.object(dt,"datetime",Fixed):
                exec(compile(py,"workflow-semak","exec"),{})
            return out.read_text()
        try:
            os.chdir(self.dir)
            self.assertEqual(run(base),"langkau=tidak\npps_segera=ya\n")
            same=copy.deepcopy(base);same["pps_nasional_info"]=self.info
            self.assertEqual(run(same),"langkau=ya\npps_segera=tidak\n")
            unknown=copy.deepcopy(base);unknown["pps_nasional_info"]={}
            self.assertEqual(run(unknown),"langkau=ya\npps_segera=tidak\n")
            unknown["dikemas_kini"]=(now-dt.timedelta(minutes=21)).isoformat()
            self.assertEqual(run(unknown),"langkau=tidak\npps_segera=tidak\n")
            self.assertEqual(run(base,"workflow_dispatch"),"langkau=tidak\npps_segera=tidak\n")
        finally:os.chdir(oldcwd)

    def test_real_generator_entrypoint_mock_network_then_verify(self):
        # No external requests; actual main -> kumpul -> direct fetch failure ->
        # reviewed genuine current snapshot -> generated artifact -> post gate.
        sensor=stesen("Ujian",age=0);sensor["masa"]=(self.now-dt.timedelta(minutes=5)).isoformat()
        out=self.dir/"out";now=self.now;before=self.previous
        class Fixed(dt.datetime):
            @classmethod
            def now(cls,tz=None):return cls.fromisoformat((now if tz else now.replace(tzinfo=None)).isoformat())
        empty_map={"koordinat":{},"hujan":[],"siren":[]}
        with ExitStack() as st:
            for name,val in [("baca_sungai",([sensor],[])),("gabung_sumber",None),("baca_peta",empty_map),("sandaran_peta",None),("baca_hujan",None),("gabung_hujan",None),("baca_met",None),("baca_pps",(None,jkm.base_info(now)))]:
                st.enter_context(mock.patch.object(lb,name,return_value=val))
            st.enter_context(mock.patch.object(lb,"_ambil",side_effect=URLError("offline")))
            st.enter_context(mock.patch.object(lb.dt,"datetime",Fixed))
            st.enter_context(mock.patch("sys.argv",["laman_banjir.py","--keluar",str(out),"--sejarah",str(before)]))
            self.assertEqual(lb.main(),0)
        self.assertTrue(pp.verify(before,out/"data.json",self.now))
        d=json.loads((out/"data.json").read_text())
        self.assertEqual(d["pps_nasional_info"]["masa_sumber"],self.info["masa_sumber"])

if __name__=="__main__":unittest.main()
