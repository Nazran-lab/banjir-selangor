/* Paparan tambahan. Tiada pengumpul data atau logik amaran. */
window.pasangLembangan = function (m, L) {
  const $ = id => document.getElementById(id);
  const panel = $('lembangan-panel'), pilih = $('lembangan-pilih'), station = $('lembangan-stesen');
  const summary = $('lembangan-ringkas'), detail = $('lembangan-konteks'), state = $('lembangan-status');
  if (!panel || !pilih || !station || !summary || !detail || !state) return;
  const el = (tag, text) => {const n=document.createElement(tag); if(text!=null)n.textContent=text; return n};
  const put = (parent,tag,text) => {const n=el(tag,text);parent.appendChild(n);return n};
  const status = {normal:'Normal',waspada:'Waspada',amaran:'Amaran',bahaya:'Bahaya'};
  const time = iso => {
    if(!iso||!Number.isFinite(Date.parse(iso)))return 'Masa tidak dinyatakan';
    return new Intl.DateTimeFormat('ms-MY',{timeZone:'Asia/Kuala_Lumpur',dateStyle:'medium',timeStyle:'short'}).format(new Date(iso))+' MYT';
  };
  const fresh = t => {const age=Date.now()-Date.parse(t);return Number.isFinite(age)&&age>=0&&age<=10800000};
  const riverOK = s => Object.prototype.hasOwnProperty.call(status,s.aras)&&Number.isFinite(s.paras)&&fresh(s.masa);
  const myDate = iso => new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Kuala_Lumpur',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date(iso));
  const dayVal = h => fresh(h.masa)&&myDate(h.masa)===myDate(Date.now())?h.hari_ini:null;
  const rainOK = h => fresh(h.masa)&&(Number.isFinite(h.sejam)||Number.isFinite(dayVal(h)));
  const num = (v,suffix,dec=1) => Number.isFinite(v)?v.toFixed(dec)+' '+suffix:'tiada bacaan';
  const dist = (a,b) => {
    const rad=x=>x*Math.PI/180;
    const p=rad(b.lat-a.lat),q=rad(b.lon-a.lon),t=Math.sin(p/2)**2+Math.cos(rad(a.lat))*Math.cos(rad(b.lat))*Math.sin(q/2)**2;
    return 6371*2*Math.asin(Math.sqrt(Math.min(1,t)));
  };
  const km = d => d<1?Math.round(d*1000)+' m':d.toFixed(1)+' km';
  const fmtRiver = s => riverOK(s)?status[s.aras]+' · '+num(s.paras,'m',2):'Tiada bacaan sah semasa';
  const fmtTrend = s => riverOK(s)&&Array.isArray(s.trend)&&s.trend.length===2&&s.trend.every(Number.isFinite) ?
    (s.trend[0]>0?'+':'')+s.trend[0].toFixed(2)+' m dalam '+Math.round(s.trend[1]*60)+' minit' : 'Trend belum mencukupi';
  function addRow(ul,name,value,sub){const li=put(ul,'li');put(li,'strong',name);put(li,'div',value);put(li,'small',sub)}
  function list(parent,title,rows,draw,empty) {put(parent,'h4',title);if(!rows.length){put(parent,'p',empty);return} const ul=put(parent,'ul');rows.forEach(x=>draw(ul,x));}
  function option(select,value,text){const o=el('option',text);o.value=value;select.appendChild(o)}
  let data=null, loaded=false, pending=false, overlay=null, seq=0;
  function clearMap(){if(overlay&&m){m.removeLayer(overlay);overlay=null}}
  async function loadMap(b,token){
    if(!m||!L){state.textContent='Peta interaktif tidak tersedia; ringkasan teks masih boleh disemak.';return}
    if(!b.geometri||!b.geometri.fail){state.textContent='Sempadan peta belum tersedia dalam had saiz; ringkasan teks masih boleh disemak.';return}
    if(!/^lembangan\/[0-9]+-[a-f0-9]{12}\.geojson$/.test(b.geometri.fail)){state.textContent='Fail geometri tidak sah.';return}
    state.textContent='Memuatkan sempadan lembangan…';
    try{
      const r=await fetch(b.geometri.fail); if(!r.ok)throw Error('fail');
      const g=await r.json();
      if(token!==seq || !panel.open)return;
      if(!g||g.type!=='Feature'||g.properties?.ID_BASIN!==b.id||g.geometry?.type!=='MultiPolygon')throw Error('geometri');
      overlay=L.geoJSON(g,{style:{color:'#4c6280',weight:2,fillOpacity:0.035,dashArray:'6 4'},interactive:false}).addTo(m);
      if(overlay.bringToBack)overlay.bringToBack();
      // Fokus pada stesen Selangor dalam basin, bukan semua kawasan antara negeri.
      const loc=b.sungai.concat(b.hujan).filter(s=>Number.isFinite(s.lat)&&Number.isFinite(s.lon));
      if(loc.length&&L.latLngBounds){const bounds=L.latLngBounds(loc.map(o=>[o.lat,o.lon]));m.fitBounds(bounds,{padding:[25,25],maxZoom:11})}
      state.textContent='Garis biru putus-putus: sempadan lembangan, bukan kawasan amaran.';
    }catch(e){if(token===seq)state.textContent='Sempadan peta tidak dapat dimuatkan. Ringkasan teks kekal; cuba pilih semula.'}
  }
  function showDetail(b){
    detail.replaceChildren();
    const s=b.sungai.find(x=>x.id===station.value);
    if(!s){put(detail,'p','Pilih satu lokasi untuk melihat bacaan dan konteks sekeliling.');return}
    put(detail,'h3',s.nama);
    put(detail,'p',fmtRiver(s)+' · '+fmtTrend(s));
    put(detail,'p',time(s.masa)+' · '+s.sumber+(s.kod?' · Kod '+s.kod:''));
    const nearest=(rows,pred)=>rows.filter(o=>o.id!==s.id&&pred(o)&&[o.lat,o.lon,s.lat,s.lon].every(Number.isFinite)).map(o=>({o,d:dist(s,o)})).sort((a,b)=>a.d-b.d).slice(0,5);
    list(detail,'Lokasi sungai lain dalam lembangan sama',nearest(b.sungai,riverOK),(ul,{o,d})=>addRow(ul,o.nama,fmtRiver(o)+' · '+fmtTrend(o),km(d)+' garis lurus · '+time(o.masa)+' · '+o.sumber),'Tiada lokasi lain dalam lembangan ini dengan bacaan sah semasa.');
    list(detail,'Lokasi hujan dalam lembangan sama',nearest(b.hujan,rainOK),(ul,{o,d})=>addRow(ul,o.nama,num(o.sejam,'mm')+' sejam lalu · '+num(dayVal(o),'mm')+' hari ini',km(d)+' garis lurus · '+time(o.masa)+' · '+o.sumber),'Tiada bacaan hujan sah semasa yang dapat dipadankan.');
    put(detail,'p','Jarak ialah garis lurus. Lembangan sama, hujan atau perubahan paras tidak membuktikan hubungan hulu-hilir, arah aliran atau punca kenaikan air.');
  }
  function choose(){
    seq++;clearMap();summary.replaceChildren();detail.replaceChildren();station.replaceChildren();option(station,'','Pilih lokasi sungai');station.disabled=true;
    const b=data?.lembangan?.[pilih.value];
    if(!b){state.textContent='Pilih lembangan untuk melihat sempadan dan liputan stesen.';return}
    const valid=b.sungai.filter(riverOK), rain=b.hujan.filter(rainOK);
    put(summary,'h3',b.nama);
    put(summary,'p',valid.length+'/'+b.sungai.length+' lokasi sungai ada bacaan sah semasa; '+(b.sungai.length-valid.length)+' tanpa bacaan semasa.');
    put(summary,'p',b.sensor+' sensor fizikal dipadankan, '+b.sungai.length+' lokasi unik yang dapat disahkan geografinya. Sensor tanpa koordinat atau padanan pasti tidak dimasukkan dalam lembangan.');
    put(summary,'p',rain.length+'/'+b.hujan.length+' lokasi hujan ada bacaan sah semasa. '+rain.filter(x=>Number.isFinite(x.sejam)&&x.sejam===0).length+' lokasi mencatat 0 mm sejam lalu (bacaan sifar sah).');
    put(summary,'p','Koordinat lokasi hujan daripada peta JPS Selangor; cerapan hujan yang dipadankan daripada JPS Malaysia (Public InfoBanjir). Titik tanpa bacaan bukan cerapan 0 mm.');
    const worst=valid.slice().sort((a,b)=>Object.keys(status).indexOf(b.aras)-Object.keys(status).indexOf(a.aras))[0];
    if(worst) put(summary,'p','Status tertinggi dicerap di lokasi '+worst.nama+': '+fmtRiver(worst)+' · '+time(worst.masa)+' · '+worst.sumber+'. Ini status di stesen, bukan seluruh lembangan.');
    else put(summary,'p','Tiada bacaan sungai sah semasa; keadaan lembangan tidak dapat disimpulkan.');
    put(summary,'p','Sempadan: JPS Selangor GIS, diambil '+time(data.masa_ambil_gis)+'. Tarikh kemas kini sumber '+(data.tarikh_kemas_kini_gis?String(data.tarikh_kemas_kini_gis):'tidak diketahui')+'. Penjanaan bacaan '+time(data.masa_semakan)+'.');
    put(summary,'p','Lembangan boleh merentasi sempadan negeri; hanya data stesen dalam rekod laman Selangor ditunjukkan. Bukan peta bahaya atau jaminan keselamatan.');
    for(const s of b.sungai)option(station,s.id,s.nama+(s.daerah?' – '+s.daerah:'')+' ('+fmtRiver(s)+')');
    station.disabled=!b.sungai.length;
    showDetail(b);loadMap(b,seq);
  }
  async function start(){
    if(loaded||pending)return;
    pending=true;state.textContent='Memuatkan ringkasan lembangan…';
    try{
      const r=await fetch('data.json?v='+encodeURIComponent(panel.dataset.masa));
      if(!r.ok)throw Error('snapshot');
      const d=(await r.json()).lembangan;
      if(!d||d.schema!==1||!d.lembangan||d.masa_semakan!==panel.dataset.masa||Object.entries(d.lembangan).some(([key,b])=>!b||String(b.id)!==key||typeof b.nama!=='string'||!Array.isArray(b.sungai)||!Array.isArray(b.hujan)))throw Error('snapshot');
      data=d;loaded=true;
      for(const b of Object.values(data.lembangan).sort((a,b)=>a.nama.localeCompare(b.nama,'ms'))) if(b.sungai.length||b.hujan.length)option(pilih,String(b.id),b.nama);
      pilih.disabled=false;
      const unknown=Object.entries(d.kiraan||{}).filter(([k])=>k.startsWith('sensor_')&&k!=='sensor_padan').reduce((n,[k,v])=>n+v,0);
      state.textContent='Pilih lembangan. '+(d.kiraan?.sensor_padan||0)+'/'+d.jumlah_sensor+' rekod sensor sungai dipadankan; '+unknown+' tidak dapat dipadankan dengan pasti.';
    }catch(e){state.textContent='Data lembangan tidak dapat dimuatkan atau laman sedang dikemas kini. Peta biasa dan semakan jarak kekal tersedia.'}
    finally{pending=false}
  }
  panel.addEventListener('toggle',()=>{if(panel.open){if(loaded){if(pilih.value)choose()}else start()}else{seq++;clearMap()}});
  pilih.addEventListener('change',choose);
  station.addEventListener('change',()=>{const b=data?.lembangan?.[pilih.value];if(b)showDetail(b)});
};
