"""Regresi cap masa cerapan JPS, pilihan sumber dan sejarah (tanpa rangkaian)."""
import copy
import datetime as dt
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import laman_banjir as l

BUILD = dt.datetime.fromisoformat("2027-01-02T14:23:00+08:00")
KOD = "BKSL0024L"
ID = "0220341WL"


def stamp(h, m, s=0):
    return BUILD.replace(hour=h, minute=m, second=s).isoformat()


def ijok(masa, paras=3.67):
    return dict(kod=KOD, id=ID, nama="Pintu Air Ijok", nama_asal="PINTU AIR IJOK",
                daerah="Kuala Selangor", sungai="", lat=3.300469, lon=101.387881,
                paras=paras, aras="amaran", normal=2.1, waspada=3.1,
                amaran=3.5, bahaya=3.7, masa=masa, sumber="jps")


def pib(masa, paras=3.67):
    return dict(id=ID, nama="Pintu Air Ijok", daerah="Kuala Selangor",
                paras=paras, masa=masa, normal=2.1, waspada=3.1,
                amaran=3.5, bahaya=3.7)


def lain(masa):
    r=ijok(masa, 2.1)
    return dict(r, kod="LAIN", id="LAIN", nama="Stesen Lain", nama_asal="Stesen Lain",
                aras="normal", lat=3.5, lon=101.5)


def snap(*rows, build=BUILD):
    return dict(dikemas_kini=l._iso(build), sungai=list(rows),
                sungai_gagal_daerah=[], sungai_ralat=None, hujan=None, met=None, pps=None)


def gabung(d, old=None, national=(), build=BUILD):
    with patch.object(l, "baca_pib_sumber", return_value=(list(national), {}, {})):
        l.gabung_sumber(d,old,build)
    l.tapis_masa_sungai(d)
    l.gabung_sejarah(d,old)
    l.pantau_stesen(d,old)
    return d


class MasaCerapan(unittest.TestCase):
    def test_ijok_future_primary_does_not_discard_valid_pib(self):
        d=gabung(snap(ijok(stamp(14,30), 9.2)),national=[pib(stamp(14,15))])
        r=d["sungai"][0]
        self.assertEqual((r["masa"],r["paras"],r["sumber"],r["aras"]),(stamp(14,15),3.67,"pib","amaran"))
        self.assertEqual((r["waspada"],r["amaran"],r["bahaya"]),(3.1,3.5,3.7))
        self.assertEqual(len(d["pemantauan_stesen"]["aktif"]),1)
        self.assertEqual(d["sejarah"][KOD],[[l._iso(l._masa(stamp(14,15))),3.67]])

    def test_future_pib_does_not_discard_primary(self):
        d=gabung(snap(ijok(stamp(14,15))),national=[pib(stamp(14,30),9.2)])
        self.assertEqual((d["sungai"][0]["sumber"],d["sungai"][0]["paras"]),("jps",3.67))

    def test_future_both_stays_unknown_not_normal(self):
        d=gabung(snap(ijok(stamp(14,30)),lain(stamp(14,15))),national=[pib(stamp(14,45))])
        self.assertIsNone(d["sungai"][0]["paras"])
        self.assertIsNone(d["sungai"][0]["masa"])
        self.assertNotIn(KOD,d["sejarah"])
        self.assertEqual([x["kod"] for x in d["pemantauan_stesen"]["aktif"]],["LAIN"])

    def test_prior_valid_fresh_retained_with_original_time(self):
        old=snap(ijok(stamp(14,0)),build=BUILD.replace(minute=5))
        d=gabung(snap(ijok(stamp(14,30)),lain(stamp(14,15))),old)
        self.assertEqual((d["sungai"][0]["masa"],d["sungai"][0]["paras"]),(stamp(14,0),3.67))
        self.assertEqual(d["sumber_segar"]["stesen_bacaan_lalu"],1)

    def test_previous_future_does_not_become_valid_by_clock_passing(self):
        previous=snap(ijok(stamp(14,30)),lain(stamp(14,15)))
        previous["sejarah"]={KOD:[[stamp(14,0),3.68],[stamp(14,30),3.67]],"LAIN":[[stamp(14,15),2.1]]}
        previous["beku"]={KOD:{"sejak":stamp(14,30),"p":3.67},"LAIN":{"sejak":stamp(14,15),"p":2.1}}
        previous["tahan"]={KOD:{"m":stamp(14,30)}}
        before=copy.deepcopy(previous)
        cleaned=l.bersih_masa_lama(previous)
        self.assertNotIn(KOD,cleaned["sejarah"])
        self.assertNotIn(KOD,cleaned["beku"])
        self.assertNotIn(KOD,cleaned["tahan"])
        self.assertIn("LAIN",cleaned["sejarah"])
        self.assertEqual(previous,before)
        now=BUILD.replace(minute=40)
        d=gabung(snap(ijok(stamp(14,45)),lain(stamp(14,30)),build=now),previous,build=now)
        self.assertIsNone(d["sungai"][0]["paras"])
        self.assertNotIn(KOD,d["sejarah"])
        # Independent, actually received current source confirms 14:30.
        d2=gabung(snap(ijok(stamp(14,30)),lain(stamp(14,30)),build=now),previous,build=now)
        self.assertEqual(d2["sejarah"][KOD],[[l._iso(l._masa(stamp(14,30))),3.67]])

    def test_receipt_rejection_survives_minute_truncation(self):
        # A response at 14:23:05 must not validate 14:23:59 just because
        # the externally displayed reading is rounded down to 14:23.
        d=gabung(snap(dict(ijok(l._iso(BUILD)),_ditolak_masa=True),lain(stamp(14,15))))
        self.assertIsNone(d["sungai"][0]["paras"])
        self.assertNotIn("_ditolak_masa",d["sungai"][0])

    def test_actual_sel_parser_checks_seconds_at_response_receipt(self):
        receipt=dt.datetime.fromisoformat(stamp(14,23,5))
        class Receipt(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return receipt
        source=dict(stationCode=KOD, stationId=ID, stationName="PINTU AIR IJOK",
                    districtName="Kuala Selangor", waterLevel=3.67, wlth_normal=2.1,
                    wlth_alert=3.1, wlth_warning=3.5, wlth_danger=3.7)
        with patch.object(l.dt,"datetime",Receipt), patch.object(l,"_ambil",side_effect=[
                [{"districtId":1,"district":"Kuala Selangor"}],
                {"stations":[dict(source,lastUpdate=stamp(14,23,59)),
                             dict(source,lastUpdate=stamp(14,23,0))]}]):
            rows,_=l.baca_sungai()
        self.assertTrue(rows[0]["_ditolak_masa"])
        self.assertFalse(rows[1]["_ditolak_masa"])
        self.assertEqual(rows[0]["masa"],rows[1]["masa"])

    def test_actual_pib_parser_checks_seconds_before_rounding(self):
        receipt=dt.datetime.fromisoformat(stamp(14,23,5))
        class Receipt(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return receipt
        def row(m):
            return ["1",ID,"Pintu Air Ijok","Kuala Selangor","","",m,"3.67","2.1","3.1","3.5","3.7",None]
        with (patch.object(l.dt,"datetime",Receipt), patch.object(l,"_ambil",return_value=""),
                patch.object(l,"_jadual",return_value=[row(stamp(14,23,59)),row(stamp(14,23,0))])):
            rows=l.baca_pib_sungai()
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["masa"],l._iso(BUILD))

    def test_before_network_finish_build_boundary_unchanged(self):
        # A 14:24 observation may be genuine at receipt14:25, but cannot
        # be used in a 14:23 snapshot. We keep the earlier verified candidate.
        self.assertTrue(l._masa_tidak_hadapan(stamp(14,24),stamp(14,25)))
        self.assertFalse(l._masa_tidak_hadapan(stamp(14,24),BUILD))
        d=gabung(snap(ijok(stamp(14,24)),lain(stamp(14,15))),national=[pib(stamp(14,15))])
        self.assertEqual(d["sungai"][0]["masa"],stamp(14,15))
        self.assertEqual(d["dikemas_kini"],l._iso(BUILD))

    def test_graph_takes_only_points_at_or_before_accepted_observation(self):
        row=ijok(stamp(14,15))
        h={KOD:[[stamp(12,0),3.64],[stamp(13,0),3.65],[stamp(14,15),3.67]]}
        base=l._graf(row,h)
        self.assertIn("<polyline",base)
        bad=copy.deepcopy(h);bad[KOD].append([stamp(14,30),9.2])
        self.assertEqual(l._graf(row,bad),base)

    def test_cli_preview_no_future_raw_history_or_active(self):
        d=snap(ijok(stamp(14,30)),lain(stamp(14,15)))
        old=snap(ijok(stamp(14,30)),build=BUILD.replace(minute=5))
        old["sejarah"]={KOD:[[stamp(13,0),3.66],[stamp(14,30),3.67]]}
        with tempfile.TemporaryDirectory() as td:
            p=Path(td);(p/"kini.json").write_text(json.dumps(d));(p/"lama.json").write_text(json.dumps(old))
            subprocess.run([sys.executable,str(Path(l.__file__).resolve()),"--contoh",str(p/"kini.json"),
                            "--sejarah",str(p/"lama.json"),"--keluar",str(p/"out")],
                           check=True,capture_output=True,text=True)
            hasil=json.loads((p/"out/data.json").read_text())
            self.assertNotIn(KOD,hasil["sejarah"])
            self.assertIsNone(hasil["sungai"][0]["paras"])
            self.assertNotIn(KOD,[x["kod"] for x in hasil["pemantauan_stesen"]["aktif"]])
            self.assertTrue((p/"out/index.html").exists())
            self.assertNotIn("2027-01-02T14:30", (p/"out/index.html").read_text())


if __name__=="__main__":
    unittest.main()
