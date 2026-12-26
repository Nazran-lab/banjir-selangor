"""Ujian penerima refresh SIAR; tiada token, rangkaian atau dispatch sebenar."""
import copy
import datetime as dt
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import laman_banjir as lb
import sync_laman as sync

NOW = dt.datetime.fromisoformat("2026-12-26T17:06:00+08:00")
KOD = "BSPG0025L"


def obs(kod=KOD, masa="2026-12-26T16:45:00+08:00", aras="bahaya"):
    return {"kod": kod, "masa": masa, "aras": aras}


def event(*rows):
    return {"action": sync.EVENT_TYPE, "client_payload": {"observations": list(rows)}}


def data(masa="2026-12-26T16:30:00+08:00", aras="normal",
         build="2026-12-26T16:45:00+08:00", kod=KOD):
    p = {"normal": 14.06, "waspada": 14.8, "amaran": 15.1, "bahaya": 15.39}[aras]
    s = {"nama":"Pulau Meranti","nama_asal":"PULAU MERANTI","daerah":"Sepang","sungai":"",
         "kod":kod,"id":"0230991WL","lat":2.969105,"lon":101.639443,"paras":p,
         "aras":aras,"normal":14.4,"waspada":14.7,"amaran":15.0,"bahaya":15.3,
         "masa":masa,"sumber":"jps"}
    d = {"dikemas_kini":build,"sungai":[s],"sungai_gagal_daerah":[],
         "sungai_ralat":None,"hujan":None,"met":None,"pps":None}
    lb.pantau_stesen(d, None)
    return d


class Payload(unittest.TestCase):
    def test_coalesce_latest_station_and_duplicate(self):
        x = sync.rekod_permintaan(event(obs(), obs(), obs(aras="amaran"),
                                        obs(masa="2026-12-26T17:00:00+08:00", aras="amaran")), NOW)
        self.assertEqual(x, [obs(masa="2026-12-26T17:00:00+08:00", aras="amaran")])

    def test_timezone_aware_same_instant(self):
        self.assertEqual(sync.rekod_permintaan(event(obs(masa="2026-12-26T08:45:00Z")), NOW),
                         [obs(masa="2026-12-26T08:45:00+00:00")])

    def test_malformed_unsafe_late_and_future_events_rejected(self):
        bad = [event(), event(*([obs()] * 21)), {"action":"other"},
               event(obs(kod="../other")), event(obs(aras="normal")),
               event(obs(masa="2026-12-26T17:07:00+08:00")),
               event(obs(masa="2026-12-26T14:05:00+08:00")),
               event(obs(masa="2026-12-26T16:45:00")),
               event(obs() | {"paras":99}), event(obs(aras=["bahaya"]))]
        for e in bad:
            with self.subTest(event=e), self.assertRaises(ValueError):
                sync.rekod_permintaan(e, NOW)

    def test_three_hour_boundary_is_accepted(self):
        self.assertEqual(len(sync.rekod_permintaan(event(obs(masa="2026-12-26T14:06:00+08:00")), NOW)),1)


class Gate(unittest.TestCase):
    def test_same_incident_requires_build_even_when_site_build_is_recent(self):
        # Snapshot from 16:45 contains a 16:30 reading. Build freshness alone insufficient.
        d = data(build="2026-12-26T17:01:00+08:00")
        before = copy.deepcopy(d)
        accepted, pending, rejected = sync.keputusan([obs()], d, NOW)
        self.assertEqual(accepted, [obs()])
        self.assertEqual([x for x,_ in pending], [obs()])
        self.assertEqual(rejected, [])
        self.assertEqual(d, before)

    def test_coverage_equal_or_higher_and_newer_normal(self):
        for d, r in ((data(masa=obs()["masa"], aras="bahaya", build="2026-12-26T17:01:00+08:00"), obs()),
                     (data(masa=obs()["masa"], aras="bahaya", build="2026-12-26T17:01:00+08:00"), obs(aras="amaran")),
                     (data(masa="2026-12-26T17:00:00+08:00", aras="normal", build="2026-12-26T17:01:00+08:00"), obs())):
            with self.subTest(snapshot=d, request=r):
                self.assertTrue(sync.dipenuhi(r,d,NOW)[0])
                self.assertEqual(sync.keputusan([r],d,NOW)[1],[])

    def test_equal_older_severity_not_satisfied(self):
        d = data(masa=obs()["masa"], aras="amaran", build="2026-12-26T17:01:00+08:00")
        self.assertFalse(sync.dipenuhi(obs(),d,NOW)[0])

    def test_absent_or_ambiguous_exact_station_does_not_build(self):
        for d in (data(kod="OTHER"),data()):
            if d["sungai"][0]["kod"] == KOD:
                d["sungai"].append(copy.deepcopy(d["sungai"][0]))
            with self.subTest(snapshot=d):
                accepted,pending,rejected = sync.keputusan([obs()],d,NOW)
                self.assertEqual(accepted,[])
                self.assertEqual(pending,[])
                self.assertEqual(len(rejected),1)

    def test_unsatisfied_mixed_batch_builds_only_known_unmet(self):
        accepted,pending,rejected = sync.keputusan([obs(),obs("OTHER")],data(),NOW)
        self.assertEqual(accepted,[obs()])
        self.assertEqual([r for r,_ in pending],[obs()])
        self.assertEqual([r["kod"] for r,_ in rejected],["OTHER"])

    def test_missing_snapshot_requests_official_build_not_data_injection(self):
        accepted,pending,rejected = sync.keputusan([obs()],None,NOW)
        self.assertEqual(accepted,[obs()])
        self.assertEqual([r for r,_ in pending],[obs()])
        self.assertEqual(rejected,[])

    def test_wrong_metadata_and_timestamp_cannot_satisfy(self):
        base = data(masa=obs()["masa"],aras="bahaya",build="2026-12-26T17:01:00+08:00")
        variants = []
        d=copy.deepcopy(base); d["pemantauan_stesen"]["aktif"][0]["id"]="WRONG";variants.append(d)
        d=copy.deepcopy(base); d["pemantauan_stesen"]["aktif"][0]["paras"]=14.1;variants.append(d)
        d=copy.deepcopy(base); d["pemantauan_stesen"]["aktif"]=[];variants.append(d)
        d=copy.deepcopy(base); d["pemantauan_stesen"]["masa_semakan"]="2026-12-26T16:00:00+08:00";variants.append(d)
        d=data(masa="2026-12-26T17:07:00+08:00",aras="bahaya",build="2026-12-26T17:07:00+08:00");variants.append(d)
        for d in variants:
            self.assertFalse(sync.dipenuhi(obs(),d,NOW)[0])


class WorkflowCLI(unittest.TestCase):
    def test_gate_generated_and_public_from_fixture_without_network(self):
        script = Path(sync.__file__).resolve()
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)
            now=dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
            oldtime=(now-dt.timedelta(minutes=25)).isoformat()
            target=(now-dt.timedelta(minutes=15)).isoformat()
            build=(now-dt.timedelta(minutes=5)).isoformat()
            pre=data(masa=oldtime,build=build)
            post=data(masa=target,aras="bahaya",build=build)
            (p/"event.json").write_text(json.dumps(event(obs(masa=target))))
            (p/"pre.json").write_text(json.dumps(pre))
            (p/"post.json").write_text(json.dumps(post))
            out=p/"output"
            req=p/"req"
            cmd=[sys.executable,str(script),"gate","--event",str(p/"event.json"),"--snapshot",str(p/"pre.json"),
                 "--request",str(req),"--output",str(out)]
            r=subprocess.run(cmd,capture_output=True,text=True,check=True)
            self.assertIn("perlu_bina=1",r.stdout)
            self.assertEqual(out.read_text(),"langkau=tidak\n")
            self.assertEqual(json.loads(req.read_text()), [obs(masa=target)])
            for stage in ("generated","public"):
                for path, rc in (("pre.json",2),("post.json",0)):
                    r=subprocess.run([sys.executable,str(script),"verify","--snapshot",str(p/path),
                                      "--request",str(req),"--stage",stage],capture_output=True,text=True)
                    self.assertEqual(r.returncode,rc,r.stderr+r.stdout)
                    self.assertIn("belum disahkan" if rc else f"{stage} disahkan",r.stdout)
            cmd[cmd.index(str(p/"pre.json"))]=str(p/"post.json")
            r=subprocess.run(cmd,capture_output=True,text=True,check=True)
            self.assertIn("perlu_bina=0",r.stdout)
            self.assertTrue(out.read_text().endswith("langkau=ya\n"))


if __name__ == "__main__":
    unittest.main()
