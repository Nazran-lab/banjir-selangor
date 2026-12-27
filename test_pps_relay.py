"""Offline protocol and actual generator regression. All synthetic test cases are fixtures."""
import copy
import datetime as dt
import json
import pathlib
import tempfile
import unittest
from unittest import mock
from urllib.error import URLError
import jkm_pps as jkm
import pps_relay as relay
import laman_banjir as lb
from test_jkm_pps import row,page
from test_paparan import stesen

NOW=dt.datetime.fromisoformat("2026-12-27T14:20:00+08:00")


def fixture(offset=0,people=5,source_count=1):
    """Synthetic stable JKM snapshot; never a public source."""
    source=(NOW+dt.timedelta(minutes=offset-10)).replace(second=0)
    start=source+dt.timedelta(seconds=60);first=start+dt.timedelta(seconds=4)
    table=first+dt.timedelta(seconds=16);after=table+dt.timedelta(seconds=16)
    stamp=source.strftime("%d %b %Y, %I:%M %p")
    agg=f"Dikemaskini pada {stamp} PPS Buka {source_count} Mangsa {people} Keluarga 1"
    a={"id":"overviewPPS","data-bs-a":"0","data-bs-b":"0","data-bs-seasonmain-id":"221","data-bs-seasonnegeri-id":""}
    lm={"overviewPPS":[a],"source_update_strings":[stamp]*3,"national_aggregate_text":agg}
    info,url=jkm.parse_landing_metadata([a],[stamp]*3,first,True,agg)
    rr=[dict(row(id="22",negeri="Pahang",idnegeri="6",seasonmain_id="6",season_id="1482",mangsa=people,keluarga=1),buka="27 Dec")]
    info=copy.deepcopy(info);values,info=jkm.parse_national_table({"ppsbuka":rr},info)
    audit={k:v for k,v in info.items() if k in relay.AUDIT}
    l={"url":jkm.LANDING_NATIONAL,"final_url":jkm.LANDING_NATIONAL,"http_status":200,"raw_sha256":"a"*64,"raw_bytes":70000,"retrieved_myt":first.isoformat(),"metadata":lm}
    t={"url":url,"final_url":url,"http_status":200,"raw_sha256":"b"*64,"raw_bytes":20000,"retrieved_myt":table.isoformat(),"raw_count":len(values)}
    x={"audit":audit,"landing":l,"limitations":["Fixture only"],"retrieved_myt":table.isoformat(),"rows":values,"schema":1,"scope":relay.SCOPE,"source":"InfoBencana JKM","source_status":"semasa","source_time":source.isoformat(timespec="minutes"),"started_myt":start.isoformat(),"table":t}
    rc={k:v for k,v in l.items() if k!="metadata"};rc["retrieved_myt"]=after.isoformat()
    return {"schema":1,"snapshot":x,"snapshot_sha256":relay.digest(x),"landing_recheck":rc}


def recalc(e):
    e["snapshot_sha256"]=relay.digest(e["snapshot"]);return e


def public(e,now=NOW):
    rr,i=relay.validate_envelope(e,now)
    return {"dikemas_kini":now.isoformat(),"pps_nasional":rr,"pps_nasional_info":i}


class Relay(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.dir=pathlib.Path(self.tmp.name);self.path=self.dir/"relay.json";self.static=self.dir/"static.json"
        self.prev=fixture(-20);self.latest=fixture();self.previous=public(self.prev)
        self.static.write_text(json.dumps(self.prev["snapshot"]));self.write(self.latest)
    def write(self,e):self.path.write_text(json.dumps(e))
    def receive(self,fetch=None,previous=None,path=None,now=NOW):
        return relay.collect(fetch or mock.Mock(side_effect=URLError("network")),now,lambda m:None,path or self.path,previous if previous is not None else self.previous,self.static)
    def test_actual_reviewed_projection(self):
        raw=json.loads(jkm.NATIONAL_SNAPSHOT.read_text())
        # The existing repository projection is genuine; recheck time in this test
        # is intentionally synthetic. Live recheck evidence verified separately.
        after=jkm.as_time(raw["retrieved_myt"])+dt.timedelta(seconds=16)
        rc={k:v for k,v in raw["landing"].items() if k!="metadata"};rc["retrieved_myt"]=after.isoformat()
        e={"schema":1,"snapshot":raw,"snapshot_sha256":relay.digest(raw),"landing_recheck":rc}
        pair=relay.validate_envelope(e,after+dt.timedelta(minutes=1))
        self.assertIsNotNone(pair)
        self.assertEqual(jkm.national_list_totals(*pair,after+dt.timedelta(minutes=1)),(len(raw["rows"]),sum(r["keluarga"] for r in raw["rows"]),sum(r["mangsa"] for r in raw["rows"])))
    def test_exact_captured_1301_to_1415_chronology(self):
        # Frozen sanitized PR22/PR23 captures, not current runtime snapshots.
        # Actual source observations/recheck times, not website build times.
        import hashlib
        items=json.loads(pathlib.Path(__file__).with_name("test_fixtures_pps_chronology.json").read_text())
        envelopes=[]
        for item in items:
            raw_bytes=item["projection_utf8"].encode("utf-8")
            self.assertEqual(hashlib.sha256(raw_bytes).hexdigest(),item["captured_projection_sha256"])
            s=json.loads(raw_bytes);r={k:v for k,v in s["landing"].items() if k!="metadata"}
            r["retrieved_myt"]=item["verified_recheck_myt"]
            envelopes.append({"schema":1,"snapshot":s,"snapshot_sha256":relay.digest(s),"landing_recheck":r})
        first,latest=envelopes
        self.assertEqual(first["snapshot"]["source_time"],"2026-12-27T13:01+08:00")
        self.assertEqual(latest["snapshot"]["source_time"],"2026-12-27T14:15+08:00")
        self.assertEqual(jkm.national_list_totals(*relay.validate_envelope(first,NOW),NOW),(42,812,2561))
        self.assertEqual(jkm.national_list_totals(*relay.validate_envelope(latest,NOW),NOW),(45,856,2710))
        self.static.write_text(json.dumps(first["snapshot"]))
        before=public(first,dt.datetime.fromisoformat("2026-12-27T13:08:00+08:00"))
        self.assertEqual(relay.writer_decision(latest,first,before,self.static,NOW),"accept")
        self.write(latest);self.assertTrue(relay.gate(self.path,before,self.static,NOW))
        rr,i,w=self.receive(previous=before)
        self.assertEqual(jkm.national_list_totals(rr,i,NOW),(45,856,2710))
        self.assertEqual(i["masa_sumber"],"2026-12-27T14:15+08:00")
        published={"dikemas_kini":"2026-12-27T14:19:00+08:00","pps_nasional":rr,"pps_nasional_info":i,relay.WATERMARK:w}
        self.assertEqual(relay.writer_decision(first,latest,published,self.static,NOW),"hold")
        self.write(first)
        self.assertFalse(relay.gate(self.path,published,self.static,NOW))
        rr,i,w2=self.receive(previous=published)
        self.assertIsNone(rr);self.assertEqual(w2,w)
        self.assertEqual(relay.writer_decision(latest,latest,published,self.static,NOW),"noop")
        # Synthetic mutations of genuine fixture: not source observations.
        conflict=copy.deepcopy(latest);conflict["snapshot"]["rows"][0]["mangsa"]+=1
        lm=conflict["snapshot"]["landing"]["metadata"]
        lm["national_aggregate_text"]=lm["national_aggregate_text"].replace("2,710","2,711")
        recalc(conflict)
        self.assertIsNotNone(relay.validate_envelope(conflict,NOW))
        self.assertEqual(relay.writer_decision(conflict,latest,published,self.static,NOW),"hold")
        self.write(conflict);self.assertFalse(relay.gate(self.path,published,self.static,NOW))
        self.assertIsNone(self.receive(previous=published)[0])
        partial=copy.deepcopy(latest);partial["snapshot"]["rows"][0]["keluarga"]=None;recalc(partial)
        self.assertIsNone(relay.validate_envelope(partial,NOW))
        self.assertEqual(relay.writer_decision(partial,latest,published,self.static,NOW),"hold")

    def test_failed_network_valid_branch_and_no_duplicate(self):
        f=mock.Mock(side_effect=URLError("network"));rr,i,w=self.receive(f)
        self.assertEqual(f.call_count,1);self.assertEqual(i["mod_sumber"],"relay_github");self.assertEqual(i["masa_sumber"],self.latest["snapshot"]["source_time"])
        self.assertEqual(jkm.national_list_totals(rr,i,NOW),(1,1,5))
        self.assertEqual(w,relay.record((rr,i)))
        self.assertTrue(relay.gate(self.path,self.previous,self.static,NOW))
        self.assertFalse(relay.gate(self.path,public(self.latest),self.static,NOW))
        rr,i,w2=self.receive(previous=public(self.latest));self.assertEqual(w,w2)
    def test_direct_priority_and_no_override_on_invalid(self):
        direct=fixture(5,11);s=direct["snapshot"]
        page_text=page(stamp=s["landing"]["metadata"]["source_update_strings"][0],a="0",b="0",state="",more=s["landing"]["metadata"]["national_aggregate_text"])
        f=mock.Mock(side_effect=[page_text,{"ppsbuka":s["rows"]}]);rr,i,w=self.receive(f)
        self.assertEqual(f.call_count,2);self.assertNotIn("mod_sumber",i);self.assertEqual(i["masa_sumber"],s["source_time"]);self.assertEqual(rr[0]["mangsa"],11)
        partial=copy.deepcopy(s["rows"]);partial[0]["keluarga"]=None
        f=mock.Mock(side_effect=[page_text,{"ppsbuka":partial}]);rr,i,w=self.receive(f)
        self.assertEqual(i["status"],"separa");self.assertIsNone(jkm.national_list_totals(rr,i,NOW));self.assertNotIn("mod_sumber",i)
        for responses in [[page_text,URLError("fail")],[page_text,{"ppsbuka":[]}],["malformed html"],[ValueError("bad payload")]]:
            f=mock.Mock(side_effect=responses);rr,i,w=self.receive(f);self.assertIsNone(rr);self.assertNotIn("mod_sumber",i)
    def test_direct_same_time_conflict_and_older_rollback_rejected(self):
        for e in [fixture(-30,8),fixture(0,8)]:
            s=e["snapshot"]; stamp=s["landing"]["metadata"]["source_update_strings"][0]
            f=mock.Mock(side_effect=[page(stamp=stamp,a="0",b="0",state="",more=s["landing"]["metadata"]["national_aggregate_text"]),{"ppsbuka":s["rows"]}])
            rr,i,w=self.receive(f,previous=public(self.latest));self.assertIsNone(rr);self.assertEqual(w["source"],self.latest["snapshot"]["source_time"])
    def test_absent_invalid_branch_static_only_if_not_older(self):
        self.path.unlink();rr,i,w=self.receive();self.assertEqual(i["mod_sumber"],"salinan_github");self.assertEqual(w,relay.public_baseline(self.previous,NOW))
        rr,i,w=self.receive(previous=public(self.latest));self.assertIsNone(rr);self.assertEqual(w,relay.public_baseline(public(self.latest),NOW))
        rr,i,w=self.receive(previous={});self.assertIsNone(rr);self.assertIsNone(w)
    def test_replay_future_expiry_and_watermark_when_unavailable(self):
        self.write(self.prev);rr,i,w=self.receive(previous=public(self.latest));self.assertIsNone(rr);self.assertEqual(w["source"],self.latest["snapshot"]["source_time"])
        next_prev={"dikemas_kini":NOW.isoformat(),relay.WATERMARK:w}
        self.assertFalse(relay.gate(self.path,next_prev,self.static,NOW))
        self.assertIsNone(self.receive(previous=next_prev)[0])
        future=fixture(20);self.assertIsNone(relay.validate_envelope(future,NOW))
        self.assertIsNone(relay.validate_envelope(self.latest,NOW+dt.timedelta(hours=3)))
        rr,i,w=self.receive(previous=next_prev,now=NOW+dt.timedelta(hours=3));self.assertIsNone(rr);self.assertEqual(w["source"],self.latest["snapshot"]["source_time"])
    def test_wrong_scope_bad_time_shape_private_fields_partial_duplicates(self):
        edits=[
            lambda e:e.update(extra="bad"),
            lambda e:e["snapshot"].update(scope="banjir sahaja"),
            lambda e:e["snapshot"]["landing"].update(final_url="https://example.org"),
            lambda e:e["landing_recheck"].update(raw_sha256="c"*64),
            lambda e:e["landing_recheck"].update(raw_bytes=70001),
            lambda e:e["landing_recheck"].update(retrieved_myt=NOW.isoformat()),
            lambda e:e["snapshot"]["table"].update(raw_count=True),
            lambda e:e["snapshot"]["rows"][0].update(keluarga=True),
            lambda e:e["snapshot"]["rows"][0].update(pic="PRIVATE"),
            lambda e:e["snapshot"]["rows"][0].update(mangsa=None),
            lambda e:e["snapshot"]["rows"].append(copy.deepcopy(e["snapshot"]["rows"][0])),
            lambda e:e["snapshot"]["landing"]["metadata"].update(national_aggregate_text=""),
            lambda e:e["snapshot"]["audit"].update(rekod_ditolak=1),
            lambda e:e["snapshot"]["table"].update(url="https://example.org"),
            lambda e:e["snapshot"]["landing"]["metadata"]["overviewPPS"][0].update({"data-bs-b":"1"}),
            lambda e:e["snapshot"].update(source_time=(NOW+dt.timedelta(minutes=1)).isoformat()),
            lambda e:e["snapshot"].update(rows=[]),
            lambda e:e["snapshot"]["landing"]["metadata"]["source_update_strings"].append("Tiada Data Kemaskini"),
        ]
        for edit in edits:
            e=copy.deepcopy(self.latest);edit(e);recalc(e);self.assertIsNone(relay.validate_envelope(e,NOW),edit)
        e=copy.deepcopy(self.latest);e["snapshot_sha256"]="0"*64;self.assertIsNone(relay.validate_envelope(e,NOW))
        self.path.write_text('{"schema":1,"schema":1}');self.assertIsNone(relay.relay_file(self.path,NOW))
        self.path.write_bytes(b"a"*(relay.MAX_BYTES+1));self.assertIsNone(relay.relay_file(self.path,NOW))
    def test_writer_noop_equal_conflict_race_preflight(self):
        older=fixture(-2);newer=fixture(-1);conflict=fixture(-1,10)
        self.assertEqual(relay.writer_decision(older,None,self.previous,self.static,NOW),"accept")
        self.assertEqual(relay.writer_decision(newer,older,self.previous,self.static,NOW),"accept")
        # Writer A used old blob; writer B writes newer and wins CAS. A rereads
        # current blob once and must hold rather than force a write.
        self.assertEqual(relay.writer_decision(older,newer,self.previous,self.static,NOW),"hold")
        self.assertEqual(relay.writer_decision(newer,newer,self.previous,self.static,NOW),"noop")
        self.assertEqual(relay.writer_decision(conflict,newer,self.previous,self.static,NOW),"hold")
        shifted=copy.deepcopy(newer);shifted["landing_recheck"]["retrieved_myt"]=(jkm.as_time(shifted["landing_recheck"]["retrieved_myt"])+dt.timedelta(seconds=5)).isoformat()
        self.assertEqual(relay.writer_decision(shifted,newer,self.previous,self.static,NOW),"noop")
        self.assertEqual(relay.writer_decision(newer,{},self.previous,self.static,NOW),"hold")
    def test_workflow_fetches_fixed_blob_without_checkout_or_execution(self):
        import re,subprocess,os
        workflow=pathlib.Path(".github/workflows/laman.yml").read_text()
        self.assertIn("if: vars.PPS_RELAY_ENABLED == '1'",workflow)
        self.assertIn("cron: \"7,22,37,52 * * * *\"",workflow)
        self.assertIn("types: [verified-river-level]",workflow)
        self.assertIn("cancel-in-progress: false",workflow)
        self.assertEqual(workflow.count("actions/checkout@v4"),1)
        self.assertIn("python3 pps_relay.py gate --relay .pps-relay.json --previous sebelum.json",workflow)
        self.assertIn("python3 laman_banjir.py --keluar _site --sejarah sebelum.json --pps-relay .pps-relay.json",workflow)
        self.assertIn("else\n            python3 laman_banjir.py --keluar _site --sejarah sebelum.json",workflow)
        start=workflow.index("          rm -f .pps-relay.json")
        end=workflow.index("      - name: Semak sama ada laman masih baharu",start)
        body="\n".join(x[10:] for x in workflow[start:end].splitlines())
        remote=self.dir/"origin";remote.mkdir();checkout=self.dir/"checkout"
        def git(c,*args):return subprocess.run(["git","-C",str(c),*args],check=True,capture_output=True,text=True).stdout.strip()
        git(remote,"init","-b","main");git(remote,"config","user.name","Test");git(remote,"config","user.email","test@example.invalid")
        (remote/"main.txt").write_text("main");git(remote,"add",".");git(remote,"commit","-m","main")
        subprocess.run(["git","clone","--quiet",str(remote),str(checkout)],check=True,capture_output=True)
        # Branch absence does not fail existing pipeline.
        subprocess.run(["bash","-e","-c",body],cwd=checkout,check=True,capture_output=True)
        self.assertFalse((checkout/".pps-relay.json").exists())
        git(remote,"checkout","-b",relay.BRANCH);(remote/"relay").mkdir()
        (remote/relay.RELAY_FILE).write_bytes(relay.canonical(self.latest));(remote/"untrusted.sh").write_text("touch SHOULD_NOT_EXIST")
        git(remote,"add",".");git(remote,"commit","-m","relay fixture")
        subprocess.run(["bash","-e","-c",body],cwd=checkout,check=True,capture_output=True)
        self.assertEqual((checkout/".pps-relay.json").read_bytes(),relay.canonical(self.latest))
        self.assertEqual(git(checkout,"branch","--show-current"),"main")
        self.assertFalse((checkout/"untrusted.sh").exists());self.assertFalse((checkout/"SHOULD_NOT_EXIST").exists())
        # Oversized relay blob is ignored without stale file carry-over.
        (remote/relay.RELAY_FILE).write_bytes(b"x"*(relay.MAX_BYTES+1));git(remote,"add",".");git(remote,"commit","-m","too big")
        subprocess.run(["bash","-e","-c",body],cwd=checkout,check=True,capture_output=True)
        self.assertFalse((checkout/".pps-relay.json").exists())

    def render_main(self,envelope,now):
        # Exercise real generator main -> kumpul -> direct error -> verified relay,
        # patch only non-PPS external source calls, and fix clock in fixture.
        from contextlib import ExitStack
        self.write(envelope)
        out=self.dir/"out";prev=self.dir/"before.json";prev.write_text(json.dumps(self.previous))
        sensor=stesen("Ujian",age=0);sensor["masa"]=(now-dt.timedelta(minutes=5)).isoformat()
        empty_map={"koordinat":{},"hujan":[],"siren":[]}
        original=relay.collect
        # Actual current timestamp can be later than fixture; use bounded test clock
        # for collector only, while the generator rendering date is set from mock.
        with ExitStack() as stack:
            for name,val in [("baca_sungai",([sensor],[])),("gabung_sumber",None),("baca_peta",empty_map),("sandaran_peta",None),("baca_hujan",None),("gabung_hujan",None),("baca_met",None),("baca_pps",(None,jkm.base_info(now)))]:
                stack.enter_context(mock.patch.object(lb,name,return_value=val))
            stack.enter_context(mock.patch.object(lb,"_ambil",side_effect=URLError("offline")))
            stack.enter_context(mock.patch.object(relay,"collect",side_effect=lambda f,n,l,p,pr:original(f,now.isoformat(),l,p,pr,self.static)))
            stack.enter_context(mock.patch("sys.argv",["laman_banjir.py","--keluar",str(out),"--sejarah",str(prev),"--pps-relay",str(self.path)]))
            # Use a fixed datetime subclass for generator build time without changing wall clock.
            class Fixed(dt.datetime):
                @classmethod
                def now(cls,tz=None):return now if tz else now.replace(tzinfo=None)
            stack.enter_context(mock.patch.object(lb.dt,"datetime",Fixed))
            self.assertEqual(lb.main(),0)
        d=json.loads((out/"data.json").read_text())
        self.assertEqual(d["pps_nasional_info"]["mod_sumber"],"relay_github")
        self.assertEqual(d["pps_nasional_info"]["masa_sumber"],envelope["snapshot"]["source_time"])
        self.assertEqual(d[relay.WATERMARK],relay.record((d["pps_nasional"],d["pps_nasional_info"])))
        markup=(out/"index.html").read_text()
        self.assertIn("Jumlah keseluruhan dalam senarai JKM",markup)
        return d,markup

    def test_real_main_mocked_sources_relay_path(self):
        d,h=self.render_main(self.latest,NOW)
        self.assertIn("Data setakat 27/12/2026 14:10 MYT",h)

    def test_real_main_exact_1415_envelope(self):
        import hashlib
        raw_bytes=jkm.NATIONAL_SNAPSHOT.read_bytes()
        if hashlib.sha256(raw_bytes).hexdigest()!="71e1da15e3ac7fe952c6a501493f8f9323cae765bebcf2964a7cd130001fa43b":
            self.skipTest("Independent 14:15 capture replaced by newer reviewed fixture")
        raw=json.loads(raw_bytes); rc={k:v for k,v in raw["landing"].items() if k!="metadata"}
        rc["retrieved_myt"]="2026-12-27T14:17:28+08:00"
        envelope={"schema":1,"snapshot":raw,"snapshot_sha256":relay.digest(raw),"landing_recheck":rc}
        d,h=self.render_main(envelope,NOW)
        self.assertEqual(jkm.national_list_totals(d["pps_nasional"],d["pps_nasional_info"],NOW),(45,856,2710))
        self.assertIn("Data setakat 27/12/2026 14:15 MYT",h)
        self.assertIn("Kelantan",h);self.assertIn("2,710",h)


if __name__=="__main__":unittest.main()
