import datetime as dt
import unittest
from unittest.mock import patch
import laman_banjir as l


class TestPIBF2Sandaran(unittest.TestCase):
    def setUp(self):
        self.kini = dt.datetime(2026, 12, 27, 6, 8, tzinfo=l.MYT)
        self.r = dict(kod="BSPG0022", id="BSPG0022", nama="Jalan Meranti KDR", nama_asal="JALAN MERANTI KDR (F2)",
                      daerah="Sepang", normal=8.25, waspada=10., amaran=10.5, bahaya=11., dalam_talian=False)
        self.p = dict(id="0230991WL", nama="Sg. Klang di Jalan Meranti KDR (F2)", daerah="Sepang",
                      paras=8.73, masa=l._iso(self.kini-dt.timedelta(minutes=8)),
                      waspada=10., amaran=10.5, bahaya=11.)
    def sah(self, p=None, r=None, pib=None, stesen=None, mp=None):
        p = self.p if p is None else p
        r = self.r if r is None else r
        return l.pib_f2_sandaran_sah(p, r, [p] if pib is None else pib,
                                      [[r, False, None, False]] if stesen is None else stesen,
                                      self.kini, l._masa(p["masa"]) if mp is None else mp)
    def test_fresh_exact_f2(self):
        self.assertTrue(self.sah())
    def test_older_than_two_hours(self):
        self.assertFalse(self.sah(mp=self.kini-dt.timedelta(hours=2,seconds=1)))
    def test_future(self):
        self.assertFalse(self.sah(mp=self.kini+dt.timedelta(minutes=1)))
    def test_wrong_district(self):
        self.assertFalse(self.sah(p=dict(self.p, daerah="Klang")))
    def test_no_f2(self):
        self.assertFalse(self.sah(p=dict(self.p, nama="Jalan Meranti KDR")))
    def test_partial_name(self):
        self.assertFalse(self.sah(p=dict(self.p, nama="Jalan Meranti (F2)")))
    def test_duplicate_source(self):
        self.assertFalse(self.sah(pib=[self.p,dict(self.p)]))
    def test_duplicate_reference(self):
        self.assertFalse(self.sah(stesen=[[self.r,False,None,False],[dict(self.r),False,None,False]]))
    def test_threshold_disagreement(self):
        self.assertFalse(self.sah(p=dict(self.p, waspada=9.5)))
    def test_missing_threshold(self):
        self.assertFalse(self.sah(p=dict(self.p, bahaya=None)))
    def test_invalid_threshold(self):
        self.assertFalse(self.sah(p=dict(self.p, waspada=0),r=dict(self.r,waspada=0)))
    def test_outage_gabung_sumber(self):
        data = {"sungai": [],"sungai_gagal_daerah":[]}
        with patch.object(l,"baca_pib_sungai",return_value=[self.p]):
            l.gabung_sumber(data,{"rujukan_jps":[self.r]},self.kini)
        x=data["sungai"][0]
        self.assertEqual((x["paras"],x["sumber"],x["masa"]),(8.73,"pib",self.p["masa"]))
        self.assertEqual((x["waspada"],x["amaran"],x["bahaya"]),(10.,10.5,11.))
        self.assertEqual(x["aras"],"normal")
    def test_outage_keeps_conflict_without_current_reading(self):
        data = {"sungai": [],"sungai_gagal_daerah":[]}
        with patch.object(l,"baca_pib_sungai",return_value=[dict(self.p,waspada=9.)]):
            with self.assertRaises(RuntimeError):
                l.gabung_sumber(data,{"rujukan_jps":[self.r]},self.kini)
        self.assertIsNone(data["sungai"][0]["paras"])
    def test_primary_online_preserved(self):
        jps=dict(self.r,paras=8.8,aras="normal",masa=l._iso(self.kini-dt.timedelta(minutes=2)))
        data={"sungai":[jps],"sungai_gagal_daerah":[]}
        with patch.object(l,"baca_pib_sungai",return_value=[self.p]):
            l.gabung_sumber(data,{"rujukan_jps":[self.r]},self.kini)
        self.assertEqual(data["sungai"][0]["sumber"],"jps")
        self.assertEqual(data["sungai"][0]["paras"],8.8)
    def test_primary_reported_offline_stays_offline(self):
        data={"sungai":[dict(self.r,paras=None,aras=None)],"sungai_gagal_daerah":[]}
        with patch.object(l,"baca_pib_sungai",return_value=[self.p]):
            with self.assertRaises(RuntimeError):
                l.gabung_sumber(data,{"rujukan_jps":[self.r]},self.kini)
        self.assertIsNone(data["sungai"][0]["paras"])

if __name__ == "__main__":
    unittest.main()
