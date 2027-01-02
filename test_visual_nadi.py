"""Regresi paparan graf dan maksud bacaan hujan pada peta (tanpa rangkaian)."""
import datetime as dt
import json
import re
import shutil
import subprocess
import unittest
import laman_banjir as lb


NOW = dt.datetime.fromisoformat("2026-12-26T13:45:00+08:00")


class Graf(unittest.TestCase):
    def setUp(self):
        self.stesen = {"kod": "A", "id": "A", "masa": NOW.isoformat(),
                       "waspada": 3.3, "amaran": 3.8, "bahaya": 4.2}

    def graf(self, hours):
        return lb._graf(self.stesen, {lb._kunci(self.stesen): [
            ((NOW - dt.timedelta(hours=t)).isoformat(), 3.5 + i / 10)
            for i, t in enumerate(hours)
        ]})

    def test_graf_tanpa_jurang_dan_had_tepat_tiga_jam(self):
        h = self.graf((6, 3, 0))
        self.assertEqual(h.count("<polyline"), 1)
        self.assertNotIn("Jurang bacaan", h)
        self.assertNotIn("<circle", h)
        self.assertEqual(h.count('<line '), 3)

    def test_putus_graf_bagi_jurang_melebihi_tiga_jam(self):
        h = self.graf((15, 14, 1, 0))
        lines = re.findall(r'<polyline points="([^"]+)"/>', h)
        self.assertEqual([len(x.split()) for x in lines], [2, 2])
        self.assertIn("Jurang bacaan melebihi 3 jam", h)
        self.assertIn('class="graf-jurang"', h)
        self.assertEqual(h.count("<line "), 3)

    def test_cerapan_terasing_tidak_hilang(self):
        h = self.graf((15, 1, 0))
        self.assertEqual(h.count("<circle"), 1)
        self.assertEqual(h.count("<polyline"), 1)
        self.assertIn("Jurang bacaan", h)


# Use actual browser JS and an isolated minimal DOM/Leaflet mock; exercise the
# registered map click, not a duplicated version of the rainfall logic.
NODE_MOCK = r"""
const assert = require('node:assert/strict');
let input = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
const D = input.data;
global.window = {__PETA:D, L:{}};
function element(tag) {
  return {tag, className:'', textContent:'', hidden:false, childNodes:[],
    appendChild(c){this.childNodes.push(c);return c},
    replaceChildren(){this.childNodes=[]}, addEventListener(){}, focus(){}};
}
const elements = {'kawasan-hasil':element('div'),'kawasan-btn':element('button'),
                  'kawasan-jejari':{...element('select'),value:'10'}};
global.document = {createElement:element,createDocumentFragment:()=>element('fragment'),
                   getElementById:id=>elements[id]};
global.sessionStorage = {getItem:()=>null};
const mapa={handlers:{},setView(){return this},fitBounds(){},removeLayer(){},
            on(type,fn){this.handlers[type]=fn}};
const markers=[];
const layer=()=>({count:0,addTo(){return this},getLayers(){return Array(this.count)}});
let layers;
global.L={map:()=>mapa,tileLayer:layer,layerGroup:layer,divIcon:x=>x,
  marker:(loc,opts)=>({addTo(g){g.count++;markers.push(opts);return this},bindPopup(){return this}}),
  circle:()=>({addTo(){return this},getBounds(){return[]}}),control:{layers:(base,o)=>{layers=o;return layer()}}};
eval(input.js);
mapa.handlers.click({latlng:{lat:3.2,lng:101.45}});
const flatten=e=>[e.textContent,...(e.childNodes||[]).map(flatten)].join(' ');
process.stdout.write(JSON.stringify({text:flatten(elements['kawasan-hasil']),markers:markers.map(m=>m.icon.html||''),labels:Object.keys(layers)}));
"""


@unittest.skipUnless(shutil.which("node"), "Node diperlukan untuk ujian JS peta (tanpa rangkaian)")
class Hujan(unittest.TestCase):
    def papar(self, *hujan):
        data = {"sungai": [], "hujan": [dict(n=f"Hujan {i}", x=101.45, y=3.2,
                  t=NOW.isoformat(), **h) for i, h in enumerate(hujan)],
                "siren": [], "sirenLabel": {}, "pasang": []}
        result = subprocess.run(["node","-e",NODE_MOCK],
                                input=json.dumps({"js":lb.PETA_JS,"data":data}),
                                capture_output=True,text=True,check=True)
        return json.loads(result.stdout)

    def test_tiada_lokasi_atau_bacaan(self):
        for hujan in ((), ({"h":None,"i":None},)):
            with self.subTest(hujan=hujan):
                r = self.papar(*hujan)
                self.assertIn("Tiada bacaan hujan sejam lalu", r["text"])
                self.assertIn("Tiada jumlah hujan harian", r["text"])
                self.assertNotIn("0 mm", r["text"])
                self.assertFalse(any("Hujan hari ini" in s for s in r["labels"]))

    def test_sifar_sah_tidak_disamakan_dengan_tiada_bacaan(self):
        r = self.papar({"h":0,"i":0},{"h":None,"i":None})
        self.assertIn("0 mm sejam lalu pada 1 lokasi", r["text"])
        self.assertIn("0 mm hari ini pada 1 lokasi", r["text"])
        self.assertIn("tidak mewakili seluruh kawasan", r["text"])
        self.assertNotIn("Tiada hujan direkodkan", r["text"])

    def test_sifar_harian_sah_tiada_bacaan_sejam(self):
        r = self.papar({"h":None,"i":0})
        self.assertIn("Tiada bacaan hujan sejam lalu", r["text"])
        self.assertIn("0 mm hari ini pada 1 lokasi", r["text"])

    def test_harian_positif_tanpa_bacaan_sejam(self):
        r = self.papar({"h":None,"i":8})
        self.assertIn("tiada bacaan sejam lalu, 8 mm hari ini", r["text"])
        self.assertIn("pukul 1.45 tengah hari", r["text"])
        self.assertTrue(any("Hujan (sejam lalu / hari ini)" in s for s in r["labels"]))
        # Awan kosong: tidak melambangkan hujan 8 mm dalam sejam lalu.
        self.assertEqual(sum("M7.4 14.6" in x for x in r["markers"]), 0)

    def test_hujan_sejam_positif_masih_bertitis(self):
        r = self.papar({"h":2,"i":8})
        self.assertIn("2 mm sejam lalu", r["text"])
        self.assertIn("8 mm hari ini", r["text"])
        self.assertTrue(any("M7.4 14.6" in x for x in r["markers"]))


class DesktopLayout(unittest.TestCase):
    def test_desktop_rules_scoped_without_changing_mobile_or_data(self):
        import test_paparan as fixture
        st=fixture.stesen("Alfa",aras="amaran");st.update(lat=3.2,lon=101.45)
        h=lb.jana_html(fixture.data(st))
        marker="/* Desktop dashboard only:"
        self.assertEqual(h.count(marker),1)
        css=h.split(marker,1)[1].split("</style>",1)[0]
        self.assertIn("@media screen and (min-width:1280px)",css)
        self.assertIn('grid-template-areas:"sungai kawasan" "semua kawasan"',css)
        self.assertIn(".desktop-river-group:has(>#kawasan):not(:has(>#semua details.nd[open]))>#kawasan {grid-area:kawasan}",css)
        self.assertIn("#jkm-nasional:not([hidden]) {display:grid",css)
        self.assertIn("#jkm-nasional>details[open]",css)
        self.assertNotIn("display:none",css)
        self.assertIn(".desktop-river-group {grid-column:2/4;align-self:start;display:grid;grid-template-columns:minmax(0,1fr)",css)
        self.assertNotIn("dense",css.replace("without dense backfilling",""))
        self.assertIn("#cuaca .met-side,.desktop-river-group,.stesen-fakta,.stesen-ukur {display:contents}",h)
        self.assertIn("body>#cuaca .dua {display:block}",css)
        self.assertIn(".desktop-river-group>#sungai .grid {grid-template-columns:repeat(auto-fit",css)
        self.assertIn("class='met-side",h.replace('class="met-side', "class='met-side"))
        self.assertNotRegex(css,r"(?<![a-z-])order\s*:")
        self.assertLess(h.index('id="semua"'),h.index('id="kawasan"'))
        self.assertLess(h.index('id="kawasan"'),h.index('id="cuaca"'))
        self.assertIn('id="peta" role="region"',h)
        self.assertIn('id="kawasan-jejari"',h)
        self.assertIn('id="pps"',h)
    def test_missing_map_uses_default_full_width_rule(self):
        import test_paparan as fixture
        h=lb.jana_html(fixture.data())
        self.assertNotIn('<section class="band" id="kawasan">',h)
        self.assertIn('body>.band {grid-column:2/4',h)
        self.assertIn('.desktop-river-group:has(>#kawasan):not(:has(>#semua details.nd[open]))>#semua',h)
        self.assertIn('Bacaan semasa belum mencukupi',h)


    def test_weather_split_only_when_both_substantial(self):
        import test_paparan as fixture
        forecast=[dict(daerah="Klang",pagi="Hujan",petang="Cerah",malam="Cerah",min=25,maks=32)]
        alert=[dict(tajuk="Amaran ujian",teks="Contoh",mula=NOW.isoformat(),tamat=NOW.isoformat())]
        map_data={"ramalan":dict(tarikh="26 Dis",petunjuk=[dict(warna="#223344",tajuk="Hujan",negeri="Selangor")],
                                 fail="ujian.svg",lebar=400,tinggi=300)}
        cases=[
            (dict(amaran_ok=True,ramalan=forecast),False,"Tiada amaran cuaca MetMalaysia yang aktif bagi Selangor.","Klang"),
            (dict(ramalan=forecast),False,"Amaran MetMalaysia tidak dapat diperoleh","Klang"),
            (dict(amaran=alert),False,"Amaran ujian","Ramalan MetMalaysia tidak dapat diperoleh"),
            (dict(peta=map_data),False,"Peta ramalan cuaca negeri MetMalaysia","Ramalan MetMalaysia tidak dapat diperoleh"),
            (dict(),False,"Amaran MetMalaysia tidak dapat diperoleh","Ramalan MetMalaysia tidak dapat diperoleh"),
            (dict(amaran=alert,ramalan=forecast),True,"Amaran ujian","Klang"),
            (dict(peta=map_data,ramalan=forecast),True,"Peta ramalan cuaca negeri MetMalaysia","Klang"),
        ]
        for met,split,a,b in cases:
            with self.subTest(met=met):
                data=fixture.data();data["met"]=met
                h=lb.jana_html(data) if met.get("peta") else fixture.run_cli(data)[0]
                section=h.split('id="cuaca"',1)[1].split('id="pps"',1)[0]
                self.assertEqual('class="met-split"' in section,split)
                self.assertIn(a,section);self.assertIn(b,section)
                self.assertIn('class="met-side met-observasi"',section)
                self.assertIn('class="met-side met-ramalan"',section)
                self.assertLess(section.index('met-observasi'),section.index('met-ramalan'))
                self.assertLess(section.index('met-ramalan'),section.index('Hujan dalam sejam'))
                mobile,desktop=h.split('@media screen and (min-width:1280px)',1)
                self.assertIn('#cuaca .met-side,.desktop-river-group,.stesen-fakta,.stesen-ukur {display:contents}',mobile)
                self.assertNotIn('.met-split',mobile)
                self.assertIn('body>#cuaca .dua>div.met-split {grid-template-columns:minmax(0,.9fr) minmax(0,1.1fr)}',desktop)
                self.assertIn('body>#cuaca .dua>div:first-child {display:grid;grid-template-columns:minmax(0,1fr)',desktop)


    def test_exception_grid_counts_and_no_status_changes(self):
        import test_paparan as fixture
        for count in (0,1,2,3,4,6):
            with self.subTest(count=count):
                stations=[]
                for i in range(count):
                    st=fixture.stesen("Nama stesen sangat panjang "+("Kampung"*12)+str(i),aras=("bahaya","amaran","waspada")[i%3])
                    st.update(lat=3.2+i/1000,lon=101.45,sumber="pib")
                    stations.append(st)
                h,_=fixture.run_cli(fixture.data(*stations))
                section=h.split('id="sungai"',1)[1].split('id="semua"',1)[0]
                self.assertEqual(section.count('<article class="stesen '),count)
                self.assertEqual(section.count('class="stesen-fakta"'),count)
                self.assertEqual(section.count('class="stesen-ukur"'),count)
                self.assertEqual(section.count('Bacaan pada pukul'),count)
                self.assertEqual(section.count('JPS Malaysia'),count)
                if not count:
                    self.assertIn("Tiada bacaan semasa yang sah untuk menilai paras sungai",section)
                else:
                    self.assertIn('class="stesen bahaya"',section)
                    self.assertIn('class="tolok-label"',section)
                if count>=3:
                    self.assertLess(section.index('class="stesen bahaya"'),section.index('class="stesen amaran"'))
                    self.assertLess(section.index('class="stesen amaran"'),section.index('class="stesen waspada"'))
                css=h.split('@media screen and (min-width:1280px)',1)[1].split('</style>',1)[0]
                self.assertIn('@container (min-width:520px)',css)
                self.assertIn('grid-template-areas:"sungai sungai" "semua kawasan"',css)
                for n in (2,3,4):
                    self.assertIn(f'.stesen:nth-child({n}):last-child',css)
        h,_=fixture.run_cli(fixture.data(fixture.stesen("Normal")))
        section=h.split('id="sungai"',1)[1].split('id="semua"',1)[0]
        self.assertIn("Tiada bacaan melebihi paras normal dalam kalangan lokasi dengan data semasa",section)


if __name__ == "__main__":
    unittest.main()

