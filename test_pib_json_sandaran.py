"""Ujian sandaran JSON rasmi PIB; tiada kebergantungan rangkaian."""
import copy
import datetime as dt
import unittest
from unittest.mock import patch
import laman_banjir as l


class TestPIBJSON(unittest.TestCase):
    def setUp(self):
        self.bila = dt.datetime(2026,12,27,6,45,tzinfo=l.MYT)
        self.r = dict(kod="BSPG0022",id="BSPG0022",nama="Jalan Meranti KDR",nama_asal="JALAN MERANTI KDR (F2)",
                      daerah="Sepang",normal=8.25,waspada=10.,amaran=10.5,bahaya=11.,dalam_talian=False)
        self.h = dict(id="0230991WL",nama="Sg. Klang di Jalan Meranti KDR (F2)",daerah="Sepang",
                      normal=8.25,waspada=10.,amaran=10.5,bahaya=11.,graf_id="12345",
                      paras=8.73,masa="2026-12-27T06:30+08:00")
        self.j = dict(a="12345",b=self.h["nama"],e="Sepang",f="SELANGOR",i="RF,WL",
                      q="27/12/2026 06:30",m="8.73",n="Normal",o="999")
        self.stesen = [[self.r,False,None,False]]

    def boot(self, html=None, raw=None):
        with patch.object(l,"baca_pib_sungai",return_value=[self.h] if html is None else html), \
             patch.object(l,"baca_pib_json",return_value=[self.j] if raw is None else raw):
            p,c,m=l.baca_pib_sumber({},self.stesen,self.bila,False)
        return p,c,m

    def fallback(self, raw=None, cache=None):
        if cache is None:
            _,cache,_=self.boot()
        with patch.object(l,"baca_pib_sungai",side_effect=TimeoutError), \
             patch.object(l,"baca_pib_json",return_value=[dict(self.j,q="27/12/2026 06:45",m="8.75")] if raw is None else raw):
            return l.baca_pib_sumber({"pib_padanan_json":cache},self.stesen,self.bila+dt.timedelta(minutes=15),False)

    def test_bootstrap_exact(self):
        p,c,m=self.boot()
        self.assertEqual(p,[self.h])
        self.assertEqual(len(c["stesen"]),1)
        self.assertTrue(c["lengkap"])
        self.assertEqual(c["stesen"][0]["bahaya"],11.)
        self.assertNotEqual(c["stesen"][0]["bahaya"],float(self.j["o"]))

    def test_verified_json_first(self):
        _,c,_=self.boot()
        j=dict(self.j,m="8.75",q="27/12/2026 06:45")
        with patch.object(l,"baca_pib_json",return_value=[j]) as pj, patch.object(l,"baca_pib_sungai") as ph:
            p,cache,m=l.baca_pib_sumber({"pib_padanan_json":c},self.stesen,self.bila+dt.timedelta(minutes=15),False)
        self.assertEqual(p[0]["paras"],8.75)
        self.assertEqual(p[0]["bahaya"],11.)
        self.assertEqual(m["laluan"],"json")
        self.assertEqual(cache["stesen"][0]["disahkan"],c["stesen"][0]["disahkan"])
        ph.assert_not_called()
        pj.assert_called_once()

    def test_incomplete_json_still_fallback_html_failure(self):
        _,c,_=self.boot()
        c["lengkap"]=False
        p,_,m=self.fallback(cache=c)
        self.assertEqual(p[0]["paras"],8.75)
        self.assertEqual(m["calon_json"],1)

    def test_no_bootstrap_no_guess(self):
        with patch.object(l,"baca_pib_sungai",side_effect=TimeoutError), patch.object(l,"baca_pib_json") as pj:
            p,c,m=l.baca_pib_sumber({},self.stesen,self.bila,False)
        self.assertFalse(p)
        self.assertFalse(c["stesen"])
        pj.assert_not_called()

    def test_time_disagreement_bootstrap_hold(self):
        _,c,_=self.boot(raw=[dict(self.j,q="27/12/2026 06:15")])
        self.assertFalse(c["stesen"])

    def test_reading_and_status_disagree_bootstrap_hold(self):
        for j in [dict(self.j,m="9"),dict(self.j,n="Danger"),dict(self.j,n="Error")]:
            with self.subTest(j=j):
                p,c,_=self.boot(raw=[j])
                self.assertEqual(p,[self.h])
                self.assertFalse(c["stesen"])

    def test_stale_future_error_ambiguous_invalid(self):
        for raw in ([dict(self.j,q="27/12/2026 03:45")],[dict(self.j,q="27/12/2026 07:01")],
                    [dict(self.j,n="Error")],[dict(self.j,n="Warning")],[dict(self.j,e="Klang")],
                    [dict(self.j,b="Jalan lain (F2)")],[dict(self.j,m="NaN")],
                    [self.j,dict(self.j)], [self.j,dict(self.j,a="99999")]):
            with self.subTest(raw=raw):
                p,_,_=self.fallback(raw=raw)
                self.assertFalse(p)

    def test_json_does_not_regress_or_change_verified_reading(self):
        for raw in ([dict(self.j,q="27/12/2026 06:15")],[dict(self.j,m="8.75")],
                    [dict(self.j,b="Sg. lain di Jalan Meranti KDR (F2)")]):
            with self.subTest(raw=raw):
                p,_,_=self.fallback(raw=raw)
                self.assertFalse(p)

    def test_expired_cache_and_threshold_changed(self):
        _,c,_=self.boot()
        for perubahan in ("expired","threshold"):
            old=copy.deepcopy(c)
            if perubahan=="expired":
                old["stesen"][0]["disahkan"]="2026-12-27T03:00+08:00"
            else:
                old["stesen"][0]["bahaya"]=10.9
            p,_,_=self.fallback(cache=old)
            self.assertFalse(p)

    def test_unknown_json_does_not_add(self):
        _,c,_=self.boot(raw=[self.j,dict(self.j,a="67890",b="Unknown F2 (F2)")])
        self.assertFalse(c["lengkap"])
        p,_,_=self.fallback(raw=[self.j,dict(self.j,a="67890",b="Unknown F2 (F2)")],cache=c)
        self.assertEqual(len(p),1)
        self.assertEqual(p[0]["graf_id"],self.h["graf_id"])

    def test_new_legacy_json_triggers_html(self):
        _,c,_=self.boot()
        j=dict(self.j,q="27/12/2026 06:45")
        # Non-F2 not eligible for JSON fallback, but its presence must trigger HTML.
        legacy=dict(j,a="67890",b="Legacy station")
        with patch.object(l,"baca_pib_json",return_value=[j,legacy]) as pj, \
             patch.object(l,"baca_pib_sungai",return_value=[self.h]) as ph:
            p,_,m=l.baca_pib_sumber({"pib_padanan_json":c},self.stesen,self.bila+dt.timedelta(minutes=15),False)
        self.assertEqual(p,[self.h])
        ph.assert_called_once()
        pj.assert_called_once()
    def test_invalid_unknown_json_triggers_html_and_preserves_cache(self):
        _,c,_=self.boot()
        j=dict(self.j,q="27/12/2026 06:45")
        for extra in ([dict(j,a="67890",b="Unknown (F2)",n="Error")],["bad"]):
            with self.subTest(extra=extra), patch.object(l,"baca_pib_json",return_value=[j]+extra), \
                 patch.object(l,"baca_pib_sungai",return_value=[self.h]) as ph:
                p,cache,m=l.baca_pib_sumber({"pib_padanan_json":c},self.stesen,self.bila+dt.timedelta(minutes=15),False)
            self.assertEqual(p,[self.h])
            self.assertEqual(cache["stesen"][0]["disahkan"],c["stesen"][0]["disahkan"])
            self.assertFalse(cache["lengkap"])
            ph.assert_called_once()

    def test_malformed_cache_or_json_keeps_html(self):
        _,c,_=self.boot()
        c["stesen"][0]["nama"]=["invalid"]
        with patch.object(l,"baca_pib_json",return_value=[dict(self.j,n=["invalid"])]), \
             patch.object(l,"baca_pib_sungai",return_value=[self.h]):
            p,_,_=l.baca_pib_sumber({"pib_padanan_json":c},self.stesen,self.bila+dt.timedelta(hours=2),False)
        self.assertEqual(p,[self.h])

    def test_html_threshold_change_revokes_old_crosswalk(self):
        _,c,_=self.boot()
        c["lengkap"]=False
        with patch.object(l,"baca_pib_json") as pj, patch.object(l,"baca_pib_sungai",return_value=[dict(self.h,bahaya=12.)]):
            p,cache,_=l.baca_pib_sumber({"pib_padanan_json":c},self.stesen,self.bila+dt.timedelta(minutes=15),False)
        pj.assert_not_called()
        self.assertFalse(cache["stesen"])
        self.assertEqual(p[0]["bahaya"],12.)

    def test_healthy_primary_does_not_fetch_json(self):
        with patch.object(l,"baca_pib_json") as pj, patch.object(l,"baca_pib_sungai",return_value=[self.h]) as ph:
            p,c,m=l.baca_pib_sumber({},self.stesen,self.bila,True)
        self.assertEqual(p,[self.h])
        pj.assert_not_called()
        ph.assert_called_once()

    def test_mismatched_json_does_not_override_html(self):
        _,c,_=self.boot()
        with patch.object(l,"baca_pib_json",return_value=[dict(self.j,n="Error")]), \
             patch.object(l,"baca_pib_sungai",return_value=[self.h]):
            p,_,m=l.baca_pib_sumber({"pib_padanan_json":c},self.stesen,self.bila+dt.timedelta(minutes=15),False)
        self.assertEqual(p,[self.h])
        self.assertFalse(m["calon_json"])

    def test_gabung_sumber_existing_guards(self):
        _,c,_=self.boot()
        c["lengkap"]=False
        now=self.bila+dt.timedelta(minutes=15)
        output={"sungai":[],"sungai_gagal_daerah":[]}
        with patch.object(l,"baca_pib_sungai",side_effect=TimeoutError), \
             patch.object(l,"baca_pib_json",return_value=[dict(self.j,m="8.75",q="27/12/2026 06:45")]):
            l.gabung_sumber(output,{"rujukan_jps":[self.r],"pib_padanan_json":c},now)
        x=output["sungai"][0]
        self.assertEqual((x["paras"],x["aras"],x["sumber"]),(8.75,"normal","pib"))
        self.assertEqual((x["waspada"],x["amaran"],x["bahaya"]),(10.,10.5,11.))


if __name__ == "__main__":
    unittest.main()
