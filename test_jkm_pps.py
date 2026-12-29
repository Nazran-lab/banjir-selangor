"""JKM PPS regressions (local source-shape fixtures, not real current data)."""
import copy
import datetime as dt
import json
import pathlib
import tempfile
import subprocess
import sys
import unittest
from unittest import mock
import jkm_pps as jkm

NOW="2026-12-27T08:00:00+08:00"
STAMP="27 Dec 2026, 07:44 AM"


def page(stamp=STAMP,a="10",b="0",main="221",state="123",more=""):
    return f"""<html><div>Dikemaskini pada {stamp}</div>{more}
    <table id="overviewPPS" class="table-senarai-pps" data-bs-a="{a}" data-bs-b="{b}"
     data-bs-seasonmain-id="{main}" data-bs-seasonnegeri-id="{state}"><tbody><tr><td>Tiada Data</td></tr></tbody></table></html>"""


def row(id="33",name="PPS Ujian",district="Klang",**over):
    return {"id":id,"nama":name,"negeri":"Selangor","idnegeri":"10","daerah":district,
            "mukim":"Mukim Ujian","seasonmain_id":"221","season_id":"123","buka":"26 Dec",
            "mangsa":"0","keluarga":0,**over}


class Landing(unittest.TestCase):
    def test_source_shape_current_and_dynamic_url(self):
        info,url=jkm.parse_landing(page(main="999",state="777",b=""),NOW)
        self.assertEqual(info["masa_sumber"],"2026-12-27T07:44+08:00")
        self.assertIn("a=10&b=&seasonmain_id=999&seasonnegeri_id=777",url)
        self.assertEqual(info["musim_negeri"],"777")
    def test_no_update_no_season_wrong_scope_and_bad_page(self):
        for p in (page("{Tiada Data Kemaskini}",state="baru"),page(state="baru"),page(a="0"),
                  page(b="1"),"<html><div>Tiada Data</div></html>",None,page(more="<div>Dikemaskini pada {Tiada Data Kemaskini}</div>")):
            with self.subTest(page=p):
                data,url=jkm.parse_landing(p,NOW)
                self.assertIsNone(url);self.assertIsNone(data["jumlah_pps"])
    def test_expired_future_and_conflicting_time(self):
        for stamp in ("27 Dec 2026, 03:00 AM","27 Dec 2026, 09:01 AM"):
            a,b=jkm.parse_landing(page(stamp),NOW)
            self.assertIsNone(b);self.assertEqual(a["status"],"lapuk")
        a,b=jkm.parse_landing(page(more="<div>Dikemaskini pada 27 Dec 2026, 07:30 AM</div>"),NOW)
        self.assertIsNone(b);self.assertIn("tidak sepadan",a["sebab"])


class Table(unittest.TestCase):
    def setUp(self):
        self.info,_=jkm.parse_landing(page(),NOW)
    def parse(self,*rows):
        return jkm.parse_table({"ppsbuka":list(rows)},self.info)
    def test_empty_table_is_unknown_even_with_fresh_metadata(self):
        rows,info=self.parse()
        self.assertIsNone(rows);self.assertEqual(info["status"],"tiada_data")
        self.assertEqual((info["jumlah_pps"],info["jumlah_keluarga"],info["jumlah_mangsa"]),(None,None,None))
        self.assertIn("Data belum tersedia",jkm.render(rows,info,NOW))
        self.assertNotIn("merekodkan 0 PPS",jkm.render(rows,info,NOW))
        for bad in ([],{},{"points":[]},None,{"ppsbuka":"none"}):
            r,i=jkm.parse_table(bad,self.info)
            self.assertIsNone(r);self.assertIsNone(i["jumlah_pps"])
            self.assertNotIn("merekodkan 0 PPS",jkm.render(r,i,NOW))
    def test_count_zero_unknown_partial_and_whitelist_fields(self):
        a=row();b=row("44","PPS Ujian B",mangsa=None,keluarga="2",ic="PRIVATE_TEST")
        r,i=self.parse(a,b)
        self.assertEqual(i["status"],"separa");self.assertEqual(i["jumlah_pps"],2)
        self.assertIsNone(i["jumlah_mangsa"]);self.assertEqual(i["jumlah_keluarga"],2)
        self.assertEqual(r[0]["mangsa"],0);self.assertIsNone(r[1]["mangsa"])
        self.assertNotIn("ic",r[1]);self.assertNotIn("PRIVATE_TEST",str(r))
        h=jkm.render(r,i,NOW);self.assertIn("Rekod separa",h);self.assertIn("Tidak tersedia",h);self.assertNotIn("PRIVATE_TEST",h)
    def test_missing_foreign_state_or_season_no_default(self):
        for bad in (row(negeri=None),row(idnegeri=None),row(negeri="Pahang"),
                    row(season_id="999"),row(seasonmain_id="0"),row(id=None),row(nama=None)):
            with self.subTest(bad=bad):
                r,i=self.parse(bad)
                self.assertIsNone(r);self.assertIsNone(i["jumlah_pps"]);self.assertEqual(i["rekod_ditolak"],1)
        r,i=self.parse(row(),row("99","Foreign",negeri="Pahang"))
        self.assertEqual(len(r),1);self.assertIsNone(i["jumlah_pps"]);self.assertEqual(i["status"],"separa")
    def test_dedup_exact_conflict_cross_id_and_count_validation(self):
        a=row();r,i=self.parse(a,dict(a))
        self.assertEqual(len(r),1);self.assertEqual(i["jumlah_pps"],1);self.assertEqual(i["duplikat"],1)
        r,i=self.parse(a,dict(a,mangsa=1))
        self.assertIsNone(r);self.assertIsNone(i["jumlah_pps"])
        r,i=self.parse(a,row("44"))
        self.assertIsNone(r);self.assertIsNone(i["jumlah_pps"])
        for v in (None,"",True,-2,"-1","N/A","1.5",float("nan")):self.assertIsNone(jkm.count(v))
        self.assertEqual(jkm.count("1,234"),1234)
    def test_legacy_empty_zero_cannot_be_republished(self):
        legacy=dict(self.info,status="disahkan_kosong",jumlah_pps=0,jumlah_keluarga=0,jumlah_mangsa=0)
        h=jkm.render([],legacy,NOW)
        self.assertIn("Data belum tersedia",h)
        self.assertNotIn("merekodkan 0 PPS",h)
    def test_public_text_does_not_reveal_internal_failure(self):
        reason="JKM_INTERNAL_TEST_ERROR URLError"
        info=dict(self.info,status="tiada_data",sebab=reason)
        h=jkm.render(None,info,NOW)
        self.assertNotIn(reason,h);self.assertEqual(info["sebab"],reason)
        self.assertIn("Data belum tersedia",h);self.assertNotIn("0 PPS",h);self.assertNotIn("tiada bencana",h);self.assertNotIn("Status PPS belum dapat disahkan",h)
        r,i=self.parse(row(mangsa=None));i["sebab"]=reason
        self.assertNotIn(reason,jkm.render(r,i,NOW));self.assertIn("Rekod separa",jkm.render(r,i,NOW))
        r,i=jkm.parse_national_table({"ppsbuka":[]},jkm.parse_landing(page(a="0",state=""),NOW,nasional=True)[0]);i["sebab"]=reason
        self.assertNotIn(reason,jkm.render_national(r,i,NOW));self.assertIn("belum tersedia",jkm.render_national(r,i,NOW))

    def test_html_no_data_legacy_and_expired_unsafe(self):
        self.assertIn("Data belum tersedia",jkm.render([],None,NOW))
        self.assertNotIn("merekodkan 0 PPS",jkm.render([],None,NOW))
        r,i=self.parse(row())
        self.assertIn("PPS Ujian",jkm.render(r,i,NOW))
        self.assertIn("jkm-bacaan",jkm.render(r,i,NOW))
        h=jkm.render(r,i,"2026-12-27T12:30:00+08:00")
        self.assertNotIn("PPS Ujian",h);self.assertIn("Data belum tersedia",h)


class Collector(unittest.TestCase):
    def test_only_metadata_request_when_missing_and_conditional_official_table(self):
        f=mock.Mock(return_value=page("{Tiada Data Kemaskini}",state="baru"))
        r,i=jkm.collect(f,NOW);self.assertIsNone(r);self.assertEqual(f.call_count,1)
        f=mock.Mock(side_effect=[page(main="999",state="777"),{"ppsbuka":[row(seasonmain_id="999",season_id="777")]}])
        r,i=jkm.collect(f,NOW);self.assertEqual(f.call_count,2);self.assertEqual(i["jumlah_pps"],1)
        self.assertIn("seasonmain_id=999&seasonnegeri_id=777",f.call_args_list[1].args[0])
        self.assertNotIn("a=0",str(f.call_args_list))
    def test_fetch_failure_never_zero(self):
        for f in (mock.Mock(side_effect=RuntimeError("x")),mock.Mock(side_effect=[page(),RuntimeError("x")])):
            r,i=jkm.collect(f,NOW);self.assertIsNone(r);self.assertIsNone(i["jumlah_pps"])


class National(unittest.TestCase):
    def setUp(self):
        self.page=page(a="0",b="0",state="")
        self.meta,self.url=jkm.parse_landing(self.page,NOW,nasional=True)
    def nrow(self,id="1",name="PPS Contoh",state="Pahang",sid="6",**over):
        return row(id,name,negeri=state,idnegeri=sid,seasonmain_id=sid,season_id="1481",**over)
    def parse(self,*rows):return jkm.parse_national_table({"ppsbuka":list(rows)},self.meta)
    def test_live_source_shape_and_scope(self):
        self.assertIn("a=0&b=0&seasonmain_id=221&seasonnegeri_id=",self.url)
        self.assertEqual(self.meta["musim_negeri"],None)
        for invalid in (page(a="10",state=""),page(a="0",b="1",state=""),page(a="0",state="baru"),page(a="0",state="123"),page(a="0",state="",stamp="{Tiada Data Kemaskini}")):
            self.assertIsNone(jkm.parse_landing(invalid,NOW,nasional=True)[1])
        # Observed source rows use own season keys, not landing's 221.
        r,i=self.parse(self.nrow(),self.nrow("9",state="Perak",sid="8",mangsa="3",keluarga="1"))
        self.assertEqual(len(r),2);self.assertEqual(i["status"],"semasa")
        self.assertIsNone(i["jumlah_pps"])
        h=jkm.render_national(r,i,NOW)
        self.assertIn("Pahang",h);self.assertIn("Perak",h);self.assertIn("2 PPS tersenarai di 2 negeri",h)
        self.assertIn("Data setakat 27/12/2026 07:44 MYT",h);self.assertEqual(h.count("27/12/2026 07:44 MYT"),1)
        self.assertIn("bukan jumlah keseluruhan negara",h);self.assertIn("bukan banjir sahaja",h)
        self.assertIn("bukan semestinya sifar PPS",h);self.assertNotIn("Selangor: 0",h)
        self.assertNotIn("PPS Contoh",jkm.render_national(r,i,"2026-12-27T12:00:00+08:00"))
    def test_missing_and_conflicting_state_season_and_duplicate_id(self):
        good=self.nrow()
        for bad in (dict(good,negeri=None),dict(good,idnegeri=None),dict(good,season_id=""),dict(good,seasonmain_id="0"),dict(good,id=None)):
            r,i=self.parse(bad);self.assertIsNone(r);self.assertEqual(i["rekod_ditolak"],1)
        r,i=self.parse(good,dict(good,id="2",negeri="Perak"));self.assertIsNone(r)
        r,i=self.parse(good,dict(good,id="3",idnegeri="8"));self.assertIsNone(r)
        r,i=self.parse(good,dict(good,negeri="Perak",idnegeri="8"));self.assertIsNone(r)
        r,i=self.parse(good,dict(good));self.assertEqual(len(r),1);self.assertEqual(i["duplikat"],1)
        r,i=self.parse(good,dict(good,id="99"));self.assertIsNone(r)
    def test_unknown_and_zero_never_absent_state_or_totals(self):
        r,i=self.parse();self.assertIsNone(r);self.assertIsNone(i["jumlah_pps"])
        self.assertNotIn("0 PPS",jkm.render_national(r,i,NOW))
        r,i=self.parse(self.nrow(),self.nrow("2",state="Perak",sid="8",mangsa=None,keluarga="4"))
        self.assertEqual(i["status"],"separa");self.assertIsNone(i["jumlah_mangsa"])
        h=jkm.render_national(r,i,NOW);self.assertIn("Tidak tersedia",h);self.assertIn("<b>0</b><span>Keluarga</span>",h)
        r,i=jkm.parse_national_table({"ppsbuka":[self.nrow()]},jkm.parse_landing(page(),NOW)[0]);self.assertIsNone(r)
    def test_one_pair_and_no_flood_only_fallback(self):
        f=mock.Mock(side_effect=[self.page,{"ppsbuka":[self.nrow()]}]);r,i=jkm.collect_national(f,NOW)
        self.assertEqual(len(r),1);self.assertEqual(f.call_count,2);self.assertIn("a=0&b=0",f.call_args_list[1].args[0])
        f=mock.Mock(return_value=page(a="0",b="1",state=""));r,i=jkm.collect_national(f,NOW);self.assertIsNone(r);self.assertEqual(f.call_count,1)


class NationalFallback(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=pathlib.Path(self.tmp.name)/"snapshot.json"
        self.page=page(a="0",b="0",state="")
        self.meta,self.url=jkm.parse_landing(self.page,NOW,nasional=True)
        self.row=row(negeri="Pahang",idnegeri="6",seasonmain_id="6",season_id="1481",mangsa="23",keluarga="5")
        self.raw={"schema":1,"source":"InfoBencana JKM","scope":"Malaysia (semua bencana)","source_time":self.meta["masa_sumber"],"retrieved_myt":"2026-12-27T07:55:00+08:00",
            "landing":{"url":jkm.LANDING_NATIONAL,"final_url":jkm.LANDING_NATIONAL,"http_status":200,"raw_sha256":"a"*64,"raw_bytes":10,"retrieved_myt":"2026-12-27T07:54:00+08:00","metadata":{"overviewPPS":[{"id":"overviewPPS","data-bs-a":"0","data-bs-b":"0","data-bs-seasonmain-id":"221","data-bs-seasonnegeri-id":""}],"source_update_strings":[STAMP]}},
            "table":{"url":self.url,"final_url":self.url,"http_status":200,"raw_sha256":"b"*64,"raw_bytes":10,"retrieved_myt":"2026-12-27T07:55:00+08:00","raw_count":1},"rows":[self.row]}
        self.write()
    def write(self,**changes):self.path.write_text(json.dumps(self.raw|changes))
    def fail(self,now=NOW):return jkm.collect_national(mock.Mock(side_effect=TimeoutError("network")),now,snapshot_path=self.path)
    def test_direct_success_and_explicit_empty_no_fallback(self):
        direct=dict(self.row,mangsa="99")
        r,i=jkm.collect_national(mock.Mock(side_effect=[self.page,{"ppsbuka":[direct]}]),NOW,snapshot_path=self.path)
        self.assertEqual(r[0]["mangsa"],99);self.assertNotIn("mod_sumber",i)
        for result in ({"ppsbuka":[]},{"points":[]},None):
            r,i=jkm.collect_national(mock.Mock(side_effect=[self.page,result]),NOW,snapshot_path=self.path);self.assertIsNone(r);self.assertNotIn("mod_sumber",i)
        r,i=jkm.collect_national(mock.Mock(return_value=page(a="0",b="0",state="",stamp="{Tiada Data Kemaskini}")),NOW,snapshot_path=self.path);self.assertIsNone(r)
        r,i=jkm.collect_national(mock.Mock(side_effect=[self.page,json.JSONDecodeError("invalid","x",0)]),NOW,snapshot_path=self.path);self.assertIsNone(r)
    def test_timeout_fallback_preserves_source_and_discloses(self):
        r,i=self.fail();self.assertEqual(r[0]["mangsa"],23);self.assertEqual(i["mod_sumber"],"salinan_github")
        self.assertFalse(i["senarai_lengkap_disahkan"]);self.assertNotIn("Tiada PPS Selangor tersenarai",jkm.render(None,None,NOW,r,i))
        self.assertEqual(i["masa_sumber"],"2026-12-27T07:44+08:00");self.assertEqual(i["masa_semakan"],NOW[:16]+"+08:00")
        h=jkm.render_national(r,i,NOW);self.assertIn("Sumber: <a href=",h);self.assertIn("Data setakat",h);self.assertNotIn("salinan",h.casefold());self.assertNotIn("Capaian langsung gagal",h);self.assertNotIn("bukan bacaan langsung",h);self.assertIn("Data setakat 27/12/2026 07:44 MYT",h);self.assertEqual(h.count("27/12/2026 07:44 MYT"),1);self.assertIn("sebab_capaian",i)
        self.assertNotIn("PPS Ujian",jkm.render_national(r,i,"2026-12-27T11:00:00+08:00"))
        r,i=jkm.collect_national(mock.Mock(side_effect=[self.page,TimeoutError()]),NOW,snapshot_path=self.path);self.assertEqual(i["mod_sumber"],"salinan_github")
        newer=page(a="0",b="0",state="",stamp="27 Dec 2026, 07:50 AM")
        r,i=jkm.collect_national(mock.Mock(side_effect=[newer,TimeoutError()]),NOW,snapshot_path=self.path);self.assertIsNone(r)
    def test_fail_closed_expired_future_scope_empty_and_missing(self):
        for now in ("2026-12-27T11:00:00+08:00","2026-12-27T07:45:00+08:00"):
            self.assertIsNone(self.fail(now)[0])
        for changes in ({"landing":dict(self.raw["landing"],url=jkm.LANDING)},{"table":dict(self.raw["table"],url=self.url.replace("b=0","b=1"))},{"source_time":"2026-12-27T07:59+08:00"},{"rows":[]},{"landing":dict(self.raw["landing"],raw_sha256="?")},{"table":None},{"retrieved_myt":"invalid"},{"rows":[dict(self.row,pic="PRIVATE")]},{"table":dict(self.raw["table"],raw_count=2)}):
            self.write(**changes);self.assertIsNone(self.fail()[0])
        self.path.unlink();self.assertIsNone(self.fail()[0])
    def test_real_reviewed_snapshot_projection(self):
        p=pathlib.Path(jkm.NATIONAL_SNAPSHOT)
        raw=json.loads(p.read_text()); source=jkm.as_time(raw["source_time"]);now=(jkm.as_time(raw["retrieved_myt"])+dt.timedelta(minutes=2)).isoformat()
        expired=(source+dt.timedelta(hours=3,minutes=1)).isoformat()
        # Derive independent expected totals from the saved source text and all
        # projected rows; a reviewed snapshot can be refreshed without changing tests.
        import re
        text=raw["landing"]["metadata"]["national_aggregate_text"]
        expected=tuple(int(re.search(pattern,text).group(1).replace(",","")) for pattern in (r"PPS Buka ([\d,]+)",r"Keluarga ([\d,]+)",r"Mangsa ([\d,]+)"))
        self.assertEqual(expected,(len(raw["rows"]),sum(int(x["keluarga"]) for x in raw["rows"]),sum(int(x["mangsa"]) for x in raw["rows"])))
        r,i=jkm.collect_national(mock.Mock(side_effect=TimeoutError()),now,snapshot_path=p)
        self.assertEqual(len(r),expected[0]);self.assertEqual(i["masa_sumber"],raw["source_time"]);self.assertEqual(i["mod_sumber"],"salinan_github")
        states={x["negeri"] for x in raw["rows"]};self.assertEqual({x["negeri"] for x in r},states)
        self.assertTrue(i["senarai_lengkap_disahkan"]);self.assertEqual((i["pps_sumber_nasional"],i["keluarga_sumber_nasional"],i["mangsa_sumber_nasional"]),expected)
        h=jkm.render(None,jkm.base_info(now),now,r,i)
        absent=not any(str(x["idnegeri"])=="10" or x["negeri"].casefold()=="selangor" for x in raw["rows"])
        self.assertEqual("Tiada PPS Selangor tersenarai." in h,absent);self.assertIn("Data setakat "+source.strftime("%d/%m/%Y %H:%M MYT"),h);self.assertNotIn("0 PPS",h)
        self.assertNotIn("Tiada PPS Selangor tersenarai",jkm.render(None,None,expired,r,i))
        self.assertEqual("class='pps-list-absence'" in h,absent)
        self.assertNotIn("pps-list-absence",jkm.render(None,None,expired,r,i))
        old,oi=jkm.collect_national(mock.Mock(side_effect=TimeoutError()),expired,snapshot_path=p)
        self.assertEqual(old,r);self.assertEqual(oi["status"],"lapuk")
        self.assertEqual(oi["masa_sumber"],raw["source_time"])
        self.assertIsNone(jkm.national_list_totals(old,oi,expired))
        self.assertIsNone(jkm.national_snapshot(expired,{},p))
        self.assertEqual(jkm.national_historical_totals(old,oi,expired),expected)
        old_html=jkm.render_national(old,oi,expired)
        self.assertIn("Rekod terakhir, bukan status semasa.",old_html)
        self.assertIn("Data setakat "+source.strftime("%d/%m/%Y %H:%M MYT"),old_html)
        self.assertNotIn("Tiada PPS Selangor tersenarai",jkm.render(None,None,expired,old,oi))
        summary=jkm.render_national(r,i,now)
        self.assertIn("Jumlah keseluruhan dalam senarai JKM",summary);self.assertIn(f"{len(states)} negeri tersenarai",summary)
        for value,label in zip(expected,("PPS tersenarai","Keluarga","Mangsa")):self.assertIn(f"<b>{value:,}</b><span>{label}</span>",summary)
        import test_paparan as fixtures
        data=fixtures.data(fixtures.stesen("Alfa"));data["dikemas_kini"]=now;data.update(pps_nasional=r,pps_nasional_info=i)
        src=pathlib.Path(self.tmp.name)/"genuine.json";out=pathlib.Path(self.tmp.name)/"out";src.write_text(json.dumps(data))
        subprocess.run([sys.executable,"laman_banjir.py","--contoh",str(src),"--keluar",str(out),"--nota-contoh","Ujian dalaman data PPS rasmi"],check=True,capture_output=True)
        h=(out/"index.html").read_text();v=json.loads((out/"data.json").read_text())
        self.assertIn("Jumlah keseluruhan dalam senarai JKM",h);self.assertIn("class='pps-state-metrics pps-total-grid'",h);self.assertIn("#jkm-nasional .pps-total-grid",h);self.assertIn("class='pps-national-overview'",h);self.assertIn("Sumber: <a href=",h);self.assertIn("Data setakat",h);self.assertNotIn("salinan",h.casefold());self.assertEqual(v["pps_nasional_info"]["masa_sumber"],raw["source_time"]);self.assertTrue(v["pps_nasional_info"]["senarai_lengkap_disahkan"]);self.assertEqual("Tiada PPS Selangor tersenarai." in h,absent)


class StateAbsence(unittest.TestCase):
    def setUp(self):
        self.r=row(negeri="Pahang",idnegeri="6",seasonmain_id="6",season_id="1481",mangsa=23,keluarga=5)
        self.aggregate=f"<div>Dikemaskini pada {STAMP} PPS Buka 1 Mangsa 23 Keluarga 5</div>"
        self.meta,_=jkm.parse_landing(page(a="0",b="0",state="",more=self.aggregate),NOW,nasional=True)
        self.state_meta=jkm.base_info(NOW)
    def use(self,rows,meta=None,now=NOW,sel=None,state=None):
        r,i=jkm.parse_national_table({"ppsbuka":rows},meta or self.meta)
        return jkm.render(sel,state or self.state_meta,now,r,i),i
    def test_complete_list_only_absence_and_state_precedence(self):
        h,i=self.use([self.r]);self.assertTrue(i["senarai_lengkap_disahkan"])
        self.assertIn("Tiada PPS Selangor tersenarai.",h);self.assertIn("Data setakat 27/12/2026 07:44 MYT",h);self.assertNotIn("0 PPS",h)
        self.assertIn("10800000",h);self.assertIn("id='jkm-lapuk'",h)
        sm,_=jkm.parse_landing(page(),NOW);sr,sm=jkm.parse_table({"ppsbuka":[row(mangsa=17)]},sm)
        h,_=self.use([self.r],sel=sr,state=sm);self.assertIn("PPS Ujian",h);self.assertNotIn("Tiada PPS Selangor tersenarai",h)
        sr,sm=jkm.parse_table({"ppsbuka":[row(mangsa=None)]},sm)
        h,_=self.use([self.r],sel=sr,state=sm);self.assertNotIn("Tiada PPS Selangor tersenarai",h)
    def test_partial_expired_present_mismatched_and_old_schema(self):
        old,_=jkm.parse_landing(page(a="0",b="0",state=""),NOW,nasional=True)
        for rows,meta in (([self.r],old),([dict(self.r,mangsa=99)],self.meta),([dict(self.r,keluarga=None)],self.meta),([self.r,dict(self.r)],self.meta),([self.r,dict(self.r,id=None)],self.meta),([dict(self.r,negeri="Selangor",idnegeri="10")],self.meta),([dict(self.r,idnegeri="10")],self.meta),([dict(self.r,negeri="Selangor")],self.meta)):
            with self.subTest(rows=rows,meta=meta):
                h,i=self.use(rows,meta=meta);self.assertNotIn("Tiada PPS Selangor tersenarai",h);self.assertIn("Data belum tersedia",h)
        h,_=self.use([self.r],now="2026-12-27T11:00:00+08:00");self.assertNotIn("Tiada PPS Selangor tersenarai",h)
        wrong_stamp,_=jkm.parse_landing(page(a="0",b="0",state="",more=self.aggregate.replace(STAMP,"27 Dec 2026, 07:43 AM")),NOW,nasional=True)
        r,i=jkm.parse_national_table({"ppsbuka":[self.r]},wrong_stamp);self.assertFalse(i.get("senarai_lengkap_disahkan"))
    def test_national_totals_fresh_complete_partial_unknown_and_zero(self):
        source=self.meta
        rows,meta=jkm.parse_national_table({"ppsbuka":[self.r]},source)
        import copy
        old=copy.deepcopy((rows,meta));h=jkm.render_national(rows,meta,NOW)
        self.assertEqual(jkm.national_list_totals(rows,meta,NOW),(1,5,23));self.assertEqual((rows,meta),old)
        self.assertIn("Jumlah keseluruhan dalam senarai JKM",h);self.assertIn("aria-label='Jumlah dalam senarai JKM'",h)
        self.assertLess(h.index("pps-total-grid"),h.index("<details data-negeri="))
        partial=copy.deepcopy(meta);partial["status"]="separa"
        for rr,mm,now in [(rows,partial,NOW),(rows,dict(meta,senarai_lengkap_disahkan=False),NOW),(rows,dict(meta,mangsa_sumber_nasional=99),NOW),([],meta,NOW),([dict(rows[0],mangsa=None)],meta,NOW)]:
            self.assertIsNone(jkm.national_list_totals(rr,mm,now));self.assertNotIn("pps-total-grid",jkm.render_national(rr,mm,now))
        # Verified open records may have zero occupants; empty list does not establish zero PPS.
        zmeta,_=jkm.parse_landing(page(a="0",b="0",state="",more=f"<div>Dikemaskini pada {STAMP} PPS Buka 1 Mangsa 0 Keluarga 0</div>"),NOW,nasional=True)
        zr,zi=jkm.parse_national_table({"ppsbuka":[dict(self.r,mangsa=0,keluarga=0)]},zmeta)
        self.assertEqual(jkm.national_list_totals(zr,zi,NOW),(1,0,0));self.assertIn("<b>0</b><span>Mangsa</span>",jkm.render_national(zr,zi,NOW))
        self.assertIsNone(jkm.national_list_totals([],dict(zi,pps_sumber_nasional=0,pps_disahkan=0),NOW))

    def test_dynamic_expiry_for_absence(self):
        import re,shutil
        if not shutil.which("node"):self.skipTest("Node diperlukan")
        h,i=self.use([self.r]);script=next(x for x in re.findall(r"<script>(.*?)</script>",h,re.S) if "jkm-bacaan" in x)
        js=r"""const vm=require('vm'),assert=require('assert');let t=Date.parse('2026-12-27T10:43+08:00'),tick;const x={dataset:{masa:'2026-12-27T07:44+08:00'},hidden:false},y={hidden:true};vm.runInNewContext(process.argv[1],{Date:{parse:Date.parse,now:()=>t},document:{getElementById:id=>id==='jkm-bacaan'?x:y},setInterval:f=>tick=f});assert(!x.hidden);assert(y.hidden);t=Date.parse('2026-12-27T10:45+08:00');tick();assert(x.hidden);assert(!y.hidden);"""
        subprocess.run(["node","-e",js,script],check=True,capture_output=True)


class NationalFilter(unittest.TestCase):
    def test_live_snapshot_entrypoint_filter_and_expiry(self):
        import re,shutil
        if not shutil.which("node"):self.skipTest("Node diperlukan")
        raw=json.loads(pathlib.Path(jkm.NATIONAL_SNAPSHOT).read_text())
        now=(jkm.as_time(raw["retrieved_myt"])+dt.timedelta(minutes=2)).isoformat()
        expired=(jkm.as_time(raw["source_time"])+dt.timedelta(hours=3,minutes=1)).isoformat()
        rows,info=jkm.national_snapshot(now,jkm.base_info(now))
        original=copy.deepcopy((rows,info))
        markup=jkm.render_national(rows,info,now)
        self.assertEqual((rows,info),original)
        self.assertIn("aria-label='Tapis senarai PPS'",markup)
        self.assertIn("<option value=''>Semua negeri</option>",markup)
        self.assertIn("role='status' aria-live='polite'",markup)
        people=sum(r["mangsa"] for r in rows)
        self.assertIn(f"<b>{people:,}</b><span>Mangsa</span>",markup)
        self.assertEqual(markup.count("<details data-negeri="),len({r["idnegeri"] for r in rows}))
        self.assertIn("pps-filter",jkm.render_national(rows,info,expired))
        self.assertIn("Rekod terakhir, bukan status semasa.",jkm.render_national(rows,info,expired))
        # Execute the emitted browser script with the exact official rows used in the
        # disclosure list; no independent fetch, mutable public counts, HTML injection
        # or approximate geography. DOM-shaped doubles check all event branches.
        script=next(x for x in re.findall(r"<script>(.*?)</script>",markup,re.S) if "pps-filter" in x)
        js=r'''const vm=require("vm"),assert=require("assert");
 const records=JSON.parse(process.argv[2]),time=JSON.parse(process.argv[3]),clock={t:Date.parse(time.now)};
 function node(extra={}){return {hidden:false,value:"",open:false,handlers:{},addEventListener(k,f){this.handlers[k]=f},focus(){this.focused=true},...extra}}
 const cards=[...new Set(records.map(r=>r.idnegeri))].map(id=>node({dataset:{negeri:id},rows:records.filter(r=>r.idnegeri===id).map(r=>node({querySelectorAll(){return [{textContent:r.nama},{textContent:r.daerah}]}})),querySelectorAll(){return this.rows}}));
 const state=node({options:[{value:""},...cards.map(c=>({value:c.dataset.negeri}))]}), search=node(), reset=node(), status=node(), tools=node({hidden:true});
 const note=node({hidden:true}),expired=node({hidden:true}),panel=node({dataset:{masa:time.source,rekod:"lengkap"},querySelector(k){return {".pps-last-known":note,".pps-filter":tools,"#pps-filter-negeri":state,"#pps-filter-cari":search,"#pps-filter-reset":reset,"#pps-filter-status":status}[k]},querySelectorAll(){return cards},contains(e){return e===search}});
 const document=node({activeElement:null,getElementById(k){return k==="jkm-nasional"?panel:expired}}),window=node();
 let memory={},tick;const storage={getItem(k){return memory[k]},setItem(k,v){memory[k]=v}};
 const context={Date:{parse:Date.parse,now:()=>clock.t},document,window,setInterval:f=>tick=f,sessionStorage:storage};
 vm.runInNewContext(process.argv[1],context);
 assert(!tools.hidden&&!panel.hidden&&expired.hidden);assert(cards.every(c=>!c.hidden&&!c.open));
 const selected=cards.reduce((a,b)=>a.rows.length>=b.rows.length?a:b),key=selected.dataset.negeri;
 state.value=key;state.handlers.change();assert(cards.filter(c=>!c.hidden).length===1);assert(selected.open);assert(status.textContent.startsWith(selected.rows.length+" rekod"));
 const sample=records.find(r=>r.idnegeri===key).daerah, query=sample.toLowerCase();
 search.value=" "+sample.toUpperCase()+" ";search.handlers.input();const matches=records.filter(r=>r.idnegeri===key&&(r.nama+" "+r.daerah).toLowerCase().includes(query)).length;assert(matches>0);assert(status.textContent.startsWith(matches+" rekod"));
 assert.equal(selected.rows.filter(r=>!r.hidden).length,matches);
 search.value="<script>alert(1)</script>";search.handlers.input();assert(cards.every(c=>c.hidden));assert(status.textContent.startsWith("Tiada rekod sepadan"));
 search.value=sample;search.handlers.input();state.value="";search.value="";tools.hidden=true;vm.runInNewContext(process.argv[1],context);assert.equal(state.value,key);assert.equal(search.value,sample);
 reset.handlers.click();assert.equal(state.value,"");assert.equal(search.value,"");assert(cards.every(c=>!c.hidden&&!c.open));assert(state.focused);
 document.activeElement=search;clock.t=Date.parse(time.expired);document.handlers.visibilitychange();assert(!panel.hidden&&expired.hidden&&!note.hidden&&!expired.focused);state.value=key;state.handlers.change();assert(!panel.hidden&&expired.hidden);tick();assert(!panel.hidden);panel.dataset.rekod="separa";tick();assert(panel.hidden&&!expired.hidden);
 '''
        subprocess.run(["node","-e",js,script,json.dumps(rows),json.dumps(dict(now=now,source=raw["source_time"],expired=expired))],check=True,capture_output=True)
        self.assertIn("10800000",script)
        self.assertIn(f"<b>{people:,}</b><span>Mangsa</span>",markup)

class Generation(unittest.TestCase):
    def test_real_entrypoint_old_data_and_active_fixture(self):
        import test_paparan as p
        d=p.data(p.stesen("Alfa"));d["dikemas_kini"]=NOW
        info,_=jkm.parse_landing(page(),NOW)
        r,info=jkm.parse_table({"ppsbuka":[row(mangsa="10",keluarga="3")]},info)
        national_meta,_=jkm.parse_landing(page(a="0",b="0",state=""),NOW,nasional=True)
        national_rows,national_meta=jkm.parse_national_table({"ppsbuka":[row(negeri="Pahang",idnegeri="6",seasonmain_id="6",season_id="1481",mangsa="10")]},national_meta)
        national_meta.update(mod_sumber="salinan_github",masa_salinan="2026-12-27T07:50+08:00")
        with tempfile.TemporaryDirectory() as td:
            root=pathlib.Path(td)
            for label,values in [("legacy",{"pps":[]}),("empty",dict(zip(("pps","pps_info"),jkm.parse_table({"ppsbuka":[]},jkm.parse_landing(page(),NOW)[0])))),("active",{"pps":r,"pps_info":info})]:
                src=root/(label+".json");out=root/label
                src.write_text(json.dumps(d|values|{"pps_nasional":national_rows,"pps_nasional_info":national_meta}))
                subprocess.run([sys.executable,"laman_banjir.py","--contoh",str(src),"--keluar",str(out),"--nota-contoh","DATA REKAAN UJIAN"],check=True,capture_output=True)
                h=(out/"index.html").read_text();v=json.loads((out/"data.json").read_text())
                self.assertIn('id="pps"',h)
                self.assertIn("Selangor – PPS dalam rekod JKM",h)
                self.assertIn("Malaysia – PPS dalam senarai JKM",h)
                self.assertIn("#pps>.lebar>p:not(.intro):not(.kecil)",h)
                self.assertIn("#pps>.lebar>p.kecil {margin:10px 0 24px",h)
                self.assertIn(".pps-state-metrics {display:grid;grid-template-columns:repeat(3,minmax(0,1fr))",h)
                self.assertIn("#jkm-nasional details[open]>summary::after",h)
                self.assertIn("class='pps-snapshot'",h)
                self.assertIn("class='pps-state-name'",h)
                self.assertIn("class='pps-state-metrics'",h)
                self.assertIn("class='pps-stat'",h)
                self.assertIn("class='pps-filter' hidden",h)
                self.assertIn("grid-template-columns:minmax(145px,.75fr)",h)
                self.assertIn("pps-filter-controls {grid-template-columns:minmax(0,1fr)",h)
                # Approved PPS-only theme: semantic neutral absence, flat hero,
                # all three existing state metrics and keyboard/touch controls.
                self.assertIn("#pps #jkm-bacaan>p.pps-list-absence",h)
                self.assertNotIn("#pps #jkm-bacaan>p:only-child::before",h)
                self.assertIn("background:#0b3d7a;box-shadow:none",h)
                self.assertIn("min-height:46px",h)
                self.assertIn("#pps #jkm-nasional details>summary:focus-visible",h)
                self.assertIn("#pps #jkm-nasional details .pps-state-metrics {display:contents}",h)
                self.assertIn("#pps #jkm-nasional details .pps-stat:nth-child(1) {grid-area:2/1",h)
                self.assertIn("#pps #jkm-nasional details .pps-stat:nth-child(2) {grid-area:2/2",h)
                self.assertIn("#pps #jkm-nasional details .pps-stat:nth-child(3) {grid-area:1/2",h)
                self.assertIn("#pps #jkm-nasional .pps-filter-controls {grid-template-columns:minmax(0,1fr) auto",h)
                self.assertNotIn("class='pps-list-absence'",h)

                self.assertIn("Sumber: <a href=",h);self.assertIn("Data setakat",h);self.assertNotIn("salinan",h.casefold())
                self.assertIn("Pahang",h);self.assertEqual(v["pps_nasional"][0]["negeri"],"Pahang")
                if label in ("legacy","empty"):
                    self.assertIn("Data belum tersedia",h)
                    self.assertNotIn("Tiada PPS yang dibuka di Selangor.",h)
                    self.assertNotIn("merekodkan 0 PPS",h)
                    if label=="empty":
                        self.assertIsNone(v["pps"]);self.assertIsNone(v["pps_info"]["jumlah_pps"])
                else:
                    self.assertIn("PPS Ujian",h);self.assertIn("10",h)
                    self.assertEqual(v["pps_info"]["jumlah_mangsa"],10)

    def test_real_entrypoint_retains_complete_historical_then_recovers(self):
        import test_paparan as fixtures
        raw=json.loads(pathlib.Path(jkm.NATIONAL_SNAPSHOT).read_text())
        fresh=(jkm.as_time(raw["retrieved_myt"])+dt.timedelta(minutes=1)).isoformat()
        expired=(jkm.as_time(raw["source_time"])+dt.timedelta(hours=3,minutes=1)).isoformat()
        for now,status in ((expired,"lapuk"),(fresh,"semasa")):
            with self.subTest(status=status):
                rows,info=jkm.collect_national(mock.Mock(side_effect=TimeoutError()),now)
                self.assertEqual(info["status"],status)
                self.assertEqual(info["masa_sumber"],raw["source_time"])
                self.assertEqual(jkm.national_list_totals(rows,info,now) is None,status=="lapuk")
                data=fixtures.data(fixtures.stesen("Alfa"));data["dikemas_kini"]=now
                data.update(pps_nasional=rows,pps_nasional_info=info)
                with tempfile.TemporaryDirectory() as td:
                    root=pathlib.Path(td);src=root/"input.json";out=root/"out";src.write_text(json.dumps(data))
                    subprocess.run([sys.executable,"laman_banjir.py","--contoh",str(src),"--keluar",str(out),"--nota-contoh","Ujian sejarah PPS"],check=True,capture_output=True)
                    h=(out/"index.html").read_text();v=json.loads((out/"data.json").read_text())
                    self.assertEqual(v["pps_nasional_info"]["status"],status)
                    self.assertEqual(v["pps_nasional_info"]["masa_sumber"],raw["source_time"])
                    self.assertIn("Jumlah keseluruhan dalam senarai JKM",h)
                    self.assertIn("Data setakat "+jkm.as_time(raw["source_time"]).strftime("%d/%m/%Y %H:%M MYT"),h)
                    if status=="lapuk":
                        self.assertIn("class='pps-last-known'>Rekod terakhir",h)
                        self.assertNotIn("Tiada PPS Selangor tersenarai",h)
                    else:self.assertIn("class='pps-last-known' hidden>",h)


if __name__=="__main__":unittest.main()
