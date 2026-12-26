"""Ujian pemantauan sensor aktif dan pemulihan (tanpa rangkaian)."""
import copy
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
import laman_banjir as lb

NOW = dt.datetime.fromisoformat("2026-12-26T13:00:00+08:00")


def stesen(kod="A", nama="Sungai Ujian di Bandar Alfa", *, umur=0.5, aras="normal", sumber="jps", id=None):
    return dict(kod=kod, id=id or kod, nama=nama, nama_asal=nama, daerah="Klang",
                sungai="Sungai Ujian", lat=None, lon=None, paras=1.3 if aras is not None else None,
                aras=aras, normal=1, waspada=2, amaran=3, bahaya=4, sumber=sumber,
                masa=(NOW-dt.timedelta(hours=umur)).isoformat() if umur is not None else None)


def snapshot(*s, umur=0):
    return dict(dikemas_kini=(NOW-dt.timedelta(hours=umur)).isoformat(), sungai=list(s),
                sungai_gagal_daerah=[], sungai_ralat=None, hujan=None, met=None, pps=None)


def pantau(semasa, lama=None):
    lb.pantau_stesen(semasa, lama)
    return semasa["pemantauan_stesen"]


class Pantau(unittest.TestCase):
    def test_pengasingan_dan_peralihan(self):
        lama = snapshot(stesen(umur=5, aras=None), stesen("B", "Beta", umur=2), umur=1)
        kini = snapshot(stesen(sumber="pib"), stesen("B", "Beta", umur=5, aras=None))
        p = pantau(kini, lama)
        self.assertEqual([x["kod"] for x in p["aktif"]], ["A"])
        self.assertEqual([x["kod"] for x in p["tanpa_bacaan"]], ["B"])
        self.assertEqual([x["kod"] for x in p["pulih"]], ["A"])
        self.assertEqual(p["pulih"][0]["sumber"], "pib")
        self.assertEqual([x["kod"] for x in p["baru_tiada"]], ["B"])
        self.assertEqual(len(p["aktif"])+len(p["tanpa_bacaan"])+len(p["identiti_tidak_pasti"]), p["jumlah_sensor"])
        # Tiada peralihan berulang pada kemas kini seterusnya.
        self.assertEqual(pantau(snapshot(*kini["sungai"]), kini)["pulih"], [])

    def test_tiada_pulih_palsu(self):
        lama = snapshot(stesen(aras=None, umur=0.5), umur=1)
        self.assertEqual(pantau(snapshot(stesen()), lama)["pulih"], [])
        self.assertEqual(pantau(snapshot(stesen()))["pulih"], [])
        self.assertEqual(pantau(snapshot(stesen()), snapshot(umur=1))["pulih"], [])

    def test_masa_tiada_hadapan_dan_lapuk(self):
        p = pantau(snapshot(stesen("A", "A", umur=None), stesen("B", "B", umur=-1),
                            stesen("C", "C", umur=3.1), stesen("D", "D", umur=3)))
        self.assertEqual([x["kod"] for x in p["aktif"]], ["D"])
        self.assertEqual(len(p["tanpa_bacaan"]), 3)
        self.assertTrue(all(x["paras"] is None and x["aras"] is None for x in p["tanpa_bacaan"]))

    def test_sensor_kembar(self):
        a = stesen()
        b = stesen("B", "Sungai Ujian di Bandar Alfa (F2)", umur=4, aras=None)
        a.update(lat=3.1,lon=101.5)
        b.update(lat=3.1,lon=101.5)
        p = pantau(snapshot(a,b))
        self.assertEqual(p["jumlah_sensor"], 2)
        self.assertEqual(p["jumlah_lokasi"], 1)
        self.assertEqual(p["lokasi_aktif"], 1)
        self.assertEqual(len(p["aktif"]), 1)
        self.assertEqual(len(p["tanpa_bacaan"]), 1)

    def test_id_mentah_bertindan(self):
        a = stesen("A","Batu 9",id="3118446")
        b = stesen("B","Batu 20",id="3118446")
        p = pantau(snapshot(a,b))
        self.assertEqual(len(p["aktif"]),2)
        p = pantau(snapshot(a,a))
        self.assertEqual(len(p["identiti_tidak_pasti"]),2)
        self.assertEqual(p["aktif"],[])
        self.assertTrue(all(x["paras"] is None and x["aras"] is None for x in p["identiti_tidak_pasti"]))

    def test_stesen_tidak_ditemui(self):
        lama = snapshot(stesen(umur=2),umur=1)
        kini = snapshot(stesen("B","Beta"))
        p = pantau(kini,lama)
        self.assertEqual([x["kod"] for x in p["tidak_ditemui"]],["A"])
        self.assertEqual(p["baru_tiada"],[])
        self.assertEqual(p["pulih"],[])
        seterusnya = snapshot(stesen("B","Beta"))
        self.assertEqual([x["kod"] for x in pantau(seterusnya,kini)["tidak_ditemui"]],["A"])
        p = pantau(snapshot(stesen(), stesen("B","Beta")),seterusnya)
        self.assertEqual(p["tidak_ditemui"],[])
        self.assertEqual([x["kod"] for x in p["ditemui_semula"]], ["A"])
        self.assertEqual(p["pulih"], [])
        # Tidak anggap bacaan sama/lama atau tiada bacaan sebagai pemulihan.
        p = pantau(snapshot(stesen(umur=2), stesen("B","Beta")),seterusnya)
        self.assertEqual(p["ditemui_semula"], [])
        p = pantau(snapshot(stesen(aras=None), stesen("B","Beta")),seterusnya)
        self.assertEqual(p["ditemui_semula"], [])

    def test_tidak_mengubah_bacaan(self):
        d = snapshot(stesen())
        sebelum = copy.deepcopy(d)
        pantau(d)
        d.pop("pemantauan_stesen")
        self.assertEqual(d,sebelum)

    def test_main_export(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td)
            lama = snapshot(stesen(umur=5,aras=None),umur=1)
            kini = snapshot(stesen())
            (path/"lama.json").write_text(json.dumps(lama))
            (path/"kini.json").write_text(json.dumps(kini))
            r = subprocess.run([sys.executable,str(Path(lb.__file__).resolve()),"--contoh",
                                str(path/"kini.json"),"--sejarah",str(path/"lama.json"),
                                "--keluar",str(path/"out")],capture_output=True,text=True,check=True)
            p = json.loads((path/"out/data.json").read_text())["pemantauan_stesen"]
            self.assertEqual([x["kod"] for x in p["pulih"]],["A"])
            self.assertIn("1 pulih",r.stderr)
            self.assertTrue((path/"out/index.html").exists())


if __name__ == "__main__":
    unittest.main()
