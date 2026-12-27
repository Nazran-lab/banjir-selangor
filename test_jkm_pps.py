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
    def test_confirmed_zero_only_explicit_valid_shape(self):
        rows,info=self.parse()
        self.assertEqual(rows,[]);self.assertEqual(info["status"],"disahkan_kosong")
        self.assertEqual((info["jumlah_pps"],info["jumlah_keluarga"],info["jumlah_mangsa"]),(0,0,0))
        self.assertIn("0 PPS",jkm.render(rows,info,NOW))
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
        h=jkm.render(r,i,NOW);self.assertIn("Data separa",h);self.assertIn("Tidak tersedia",h);self.assertNotIn("PRIVATE_TEST",h)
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
    def test_html_no_data_legacy_and_expired_unsafe(self):
        self.assertIn("belum dapat disahkan",jkm.render([],None,NOW))
        self.assertNotIn("merekodkan 0 PPS",jkm.render([],None,NOW))
        r,i=self.parse(row())
        self.assertIn("PPS Ujian",jkm.render(r,i,NOW))
        self.assertIn("jkm-bacaan",jkm.render(r,i,NOW))
        h=jkm.render(r,i,"2026-12-27T12:30:00+08:00")
        self.assertNotIn("PPS Ujian",h);self.assertIn("belum dapat disahkan",h)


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


class Generation(unittest.TestCase):
    def test_real_entrypoint_old_data_and_active_fixture(self):
        import test_paparan as p
        d=p.data(p.stesen("Alfa"));d["dikemas_kini"]=NOW
        info,_=jkm.parse_landing(page(),NOW)
        r,info=jkm.parse_table({"ppsbuka":[row(mangsa="10",keluarga="3")]},info)
        with tempfile.TemporaryDirectory() as td:
            root=pathlib.Path(td)
            for label,values in [("legacy",{"pps":[]}),("active",{"pps":r,"pps_info":info})]:
                src=root/(label+".json");out=root/label
                src.write_text(json.dumps(d|values))
                subprocess.run([sys.executable,"laman_banjir.py","--contoh",str(src),"--keluar",str(out),"--nota-contoh","DATA REKAAN UJIAN"],check=True,capture_output=True)
                h=(out/"index.html").read_text();v=json.loads((out/"data.json").read_text())
                self.assertIn('id="pps"',h)
                if label=="legacy":
                    self.assertIn("Status PPS belum dapat disahkan",h)
                    self.assertNotIn("Tiada PPS yang dibuka di Selangor.",h)
                else:
                    self.assertIn("PPS Ujian",h);self.assertIn("10",h)
                    self.assertEqual(v["pps_info"]["jumlah_mangsa"],10)


if __name__=="__main__":unittest.main()
