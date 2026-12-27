"""Regression: all peak times are predictions, never current observations."""
import datetime as dt
import unittest
import laman_banjir as lb


class PeakLabels(unittest.TestCase):
    def setUp(self):
        self.day = dt.date(2026, 12, 27)
        self.period = lb.baca_air_pasang(self.day)[0]

    def when(self, hour, minute):
        return dt.datetime.combine(self.day, dt.time(hour, minute), lb.MYT)

    def test_strict_next_klang(self):
        pp = lb.puncak_pasang(self.period, "Klang")
        for hh, mm, expected in [(8, 6, "08:07"), (8, 7, "20:45"),
                                  (8, 39, "20:45"), (9, 8, "20:45")]:
            with self.subTest(hh=hh, mm=mm):
                nearby, nxt = lb._ramalan_puncak(pp, self.when(hh, mm))
                self.assertEqual(lb._masa_pasang(nxt), expected)
                self.assertGreater(nxt["mula"], self.when(hh, mm))
                if (hh, mm) == (8, 39):
                    self.assertEqual(lb._masa_pasang(nearby), "08:07")

    def test_last_peak_has_no_future(self):
        nearby, nxt = lb._ramalan_puncak(lb.puncak_pasang(self.period, "Klang"),
                                         self.when(20, 46))
        self.assertEqual(lb._masa_pasang(nearby), "20:45")
        self.assertIsNone(nxt)

    def test_estimated_window_not_future_after_start(self):
        nearby, nxt = lb._ramalan_puncak(lb.puncak_pasang(self.period, "Kuala Selangor"),
                                         self.when(7, 30))
        self.assertEqual(lb._masa_pasang(nearby), "07:22 hingga 07:42")
        self.assertEqual(lb._masa_pasang(nxt), "20:00 hingga 20:20")

    def test_display_0839(self):
        html, hero = lb.air_pasang_html(self.day, self.when(8, 39))
        self.assertIn("Dalam lingkungan waktu puncak ramalan di Pelabuhan Klang: 08:07", hero)
        self.assertIn("Puncak ramalan seterusnya di Pelabuhan Klang pada 20:45", hero)
        self.assertNotIn("Puncak seterusnya", hero)
        self.assertIn("Puncak ramalan seterusnya:</b> 20:45", html)
        self.assertIn("class='lepas'>08:07", html)

    def test_no_actual_claim_map(self):
        source = lb.PETA_JS
        self.assertIn("Dekat puncak ramalan", source)
        self.assertNotIn("Air pasang sedang memuncak sekarang", source)


if __name__ == "__main__":
    unittest.main()
