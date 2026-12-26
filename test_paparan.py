import copy
import datetime as dt
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest
import laman_banjir as lb

NOW = dt.datetime.fromisoformat("2026-12-26T10:00:00+08:00")
def stesen(nama, aras="normal", age=1, *, kod=None):
    p = {"normal":1.2,"waspada":2.5,"amaran":3.5,"bahaya":4.5,None:None}[aras]
    return dict(nama=nama, nama_asal=nama, daerah="Klang", sungai="Sungai Ujian",
                kod=kod or nama,id=kod or nama,lat=None,lon=None,paras=p,
                aras=aras,normal=1,waspada=2,amaran=3,bahaya=4,
                masa=(NOW-dt.timedelta(hours=age)).isoformat() if age is not None else None)
def data(*s):
    return dict(dikemas_kini=NOW.isoformat(),sungai=list(s),sungai_gagal_daerah=[],
                sungai_ralat=None,hujan=None,met=None,pps=None)
def run_cli(d):
    with tempfile.TemporaryDirectory() as td:
        path=Path(td)
        (path/'input.json').write_text(json.dumps(d))
        r=subprocess.run([sys.executable,str(Path(lb.__file__).resolve()),"--contoh",str(path/'input.json'),
                          "--keluar",str(path/'out'),"--nota-contoh","DATA REKAAN - BUKAN KEADAAN SEBENAR"],
                         capture_output=True,text=True,check=True)
        return (path/'out/index.html').read_text(),r.stderr

class Paparan(unittest.TestCase):
    def hero(self, d, title, css):
        h,logs=run_cli(d)
        self.assertNotIn("Semua sungai di Selangor berada pada paras normal",h)
        self.assertNotIn("Tiada amaran banjir",h)
        self.assertIn(f'<section class="band hero {css}">',h)
        self.assertIn(f'<h1>{title}</h1>',h)
        self.assertIn("https://publicinfobanjir.water.gov.my/?lang=en",h)
        self.assertNotIn("Traceback",logs)
        return h
    def test_kosong(self):
        self.hero(data(),"Bacaan semasa belum mencukupi","luar")
    def test_normal_lengkap(self):
        h=self.hero(data(stesen("Alfa"),stesen("Beta")),"2 lokasi pemantauan sungai mencatat paras normal","normal")
        self.assertIn("2 daripada 2",h)
    def test_normal_separa(self):
        h=self.hero(data(stesen("Alfa"),stesen("Beta",age=4)),"1 lokasi pemantauan sungai mencatat paras normal","luar")
        self.assertIn("1 daripada 2",h)
        self.assertIn("Liputan bacaan terhad",h)
    def test_lapuk(self):
        h=self.hero(data(stesen("Alfa",age=4),stesen("Beta","bahaya",age=8)),"Bacaan semasa belum mencukupi","luar")
        self.assertIn("0 daripada 2",h)
    def test_amaran_semasa(self):
        h=self.hero(data(stesen("Alfa","amaran"),stesen("Beta",age=4)),"Alfa pada paras amaran","amaran")
        self.assertIn("1 daripada 2",h)
        self.assertIn("Bacaan pada pukul",h)
    def test_bahaya_semasa(self):
        self.hero(data(stesen("Alfa","bahaya"),stesen("Beta",age=None)),"Alfa pada paras bahaya","bahaya")
    def test_masa_tiada_dan_masa_hadapan(self):
        self.hero(data(stesen("Alfa","normal",None),stesen("Beta","bahaya",-1)),"Bacaan semasa belum mencukupi","luar")
    def test_daerah_gagal(self):
        d=data(stesen("Alfa"))
        d["sungai_gagal_daerah"]=["Sepang"]
        h=self.hero(d,"1 lokasi pemantauan sungai mencatat paras normal","luar")
        self.assertIn("Data tidak lengkap bagi daerah Sepang",h)
    def test_hujan_tiada_bacaan_semasa(self):
        d=data(stesen("Alfa"))
        d["hujan"]=[dict(nama="Hujan A",sejam=None,hari_ini=None)]
        h=self.hero(d,"1 lokasi pemantauan sungai mencatat paras normal","normal")
        self.assertIn("Keadaan hujan tidak dapat ditentukan",h)
        self.assertNotIn("Tiada hujan dicatatkan dalam sejam yang lalu di 0",h)
    def test_hujan_sah_tanpa_sungai(self):
        d=data(stesen("Alfa",age=4))
        d["hujan"]=[dict(nama="Hujan A",sejam=0,hari_ini=0)]
        h=self.hero(d,"Bacaan semasa belum mencukupi","luar")
        self.assertIn("Tiada bacaan semasa yang sah untuk menilai paras sungai.",h)
    def test_peta_semua_tiada_data(self):
        a=stesen("Alfa","normal",None)
        a.update(lat=3.1,lon=101.5)
        d=data(a)
        h=self.hero(d,"Bacaan semasa belum mencukupi","luar")
        self.assertIn('"a": "luar", "p": null',h)
        self.assertIn("Bacaan semasa belum mencukupi dalam lingkungan",h)
    def test_had_tiga_jam(self):
        self.assertTrue(lb.bacaan_semasa(stesen("A",age=3),NOW.isoformat()))
        self.assertFalse(lb.bacaan_semasa(stesen("A",age=3.1),NOW.isoformat()))
    def test_sensor_kembar(self):
        a=stesen("Sungai Ujian di Bandar Alfa","bahaya",None,kod="A")
        b=stesen("Sungai Ujian di Bandar Alfa (F2)","normal",1,kod="B")
        a.update(lat=3.1,lon=101.5)
        b.update(lat=3.1,lon=101.5)
        loc=lb.kumpul_lokasi([a,b],kini=NOW.isoformat())
        self.assertEqual(len(loc),1)
        self.assertEqual(loc[0]["kod"],"B")

    def test_sensor_kembar_amaran_sah(self):
        a=stesen("Sungai Ujian di Bandar Alfa","normal",1,kod="A")
        b=stesen("Sungai Ujian di Bandar Alfa (F2)","amaran",1,kod="B")
        a.update(lat=3.1,lon=101.5)
        b.update(lat=3.1,lon=101.5)
        d=data(a,b)
        before=copy.deepcopy(d)
        loc=lb.kumpul_lokasi(d["sungai"],kini=NOW.isoformat())
        self.assertEqual(len(loc),1)
        self.assertEqual(loc[0]["kod"],"B")
        h=lb.jana_html(d,contoh="DATA REKAAN")
        self.assertIn("pada paras amaran",h)
        self.assertEqual(before,d)

if __name__=="__main__":
    unittest.main()
