/* Sunucu bolumu: AWS Sunucu Saglik Merkezi (sol menulu) */
import { svg, h, icon, temizle, css, api, toast, sayi, tarihSaat, sure, depo, pencere } from './util.js';
import { cokluCizgi } from './charts.js';
import { sayfaKaydet, SUNUCU_SAYFALARI, ONEM } from './shell.js';
const logoSembol = () => { const s = svg('svg', { class: 'logo', 'aria-hidden': 'true' }); s.append(svg('use', { href: '#logo' })); return s; };

const ALT = {};
export const SUNUCU_ALT = ALT;

/* ---------- Ortak ---------- */
const yukleniyor = () => h('div', { class: 'yukleniyor', text: 'Yükleniyor…' });
const hataKutusu = (m) => h('div', { class: 'bos-durum' }, h('p', { text: m }));
const kpi = (etiket, deger, alt, sinif) => h('div', { class: 'kpi ' + (sinif || '') }, h('div', { class: 'etiket', text: etiket }), h('div', { class: 'deger', text: deger }), h('div', { class: 'alt', text: alt || '' }));
const panel = (baslik, govde, ek, sinif) => h('section', { class: 'panel ' + (sinif || '') }, h('div', { class: 'panel-head' }, typeof baslik === 'string' ? h('h2', { text: baslik }) : baslik, ek || null), govde);
export const boyut = (b) => (b === null || b === undefined ? '—' : b >= 1099511627776 ? sayi(b / 1099511627776, 2) + ' TB' : b >= 1073741824 ? sayi(b / 1073741824, 1) + ' GB' : b >= 1048576 ? sayi(b / 1048576, 1) + ' MB' : b >= 1024 ? sayi(b / 1024, 0) + ' KB' : sayi(b) + ' B');
const hiz = (bps) => { if (bps === null || bps === undefined) return '—'; const bit = bps * 8; return bit >= 1e9 ? sayi(bit / 1e9, 2) + ' Gbit/s' : bit >= 1e6 ? sayi(bit / 1e6, 2) + ' Mbit/s' : bit >= 1e3 ? sayi(bit / 1e3, 1) + ' kbit/s' : sayi(bit, 0) + ' bit/s'; };
const yuzdeYaz = (v) => (v === null || v === undefined ? '—' : '%' + sayi(v, v % 1 ? 1 : 0));
const seviye = (v, esik) => (v === null || v === undefined || !esik ? '' : v >= esik ? 'bad' : v >= esik * 0.85 ? 'warn' : 'ok');
const onemChip = (o) => { const [ad, sinif] = ONEM[o] || ONEM.orta; return h('span', { class: 'chip ' + sinif, text: ad }); };
function cubuk(yuzde, sinif) {
  const dolu = h('span', { class: 'dolgu ' + (sinif || '') });
  css(dolu, { width: Math.max(0, Math.min(100, yuzde || 0)) + '%' });
  return h('span', { class: 'cubuk-izi', role: 'img', 'aria-label': yuzdeYaz(yuzde) }, dolu);
}

sayfaKaydet('sunucu', (kok, ilkAlt) => {
  const linkler = {};
  const menu = h('nav', { class: 'yan-menu', 'aria-label': 'Sunucu sayfaları' },
    h('div', { class: 'yan-menu-bas' }, logoSembol(), 'Sunucu'),
    SUNUCU_SAYFALARI.map((s) => (linkler[s.r] = h('a', { href: '#/sunucu/' + s.r }, icon(s.ikon), h('span', { text: s.ad })))));
  const icerik = h('div', { class: 'guv-icerik' });
  kok.append(h('div', { class: 'guv-duzen' }, menu, icerik));
  let aktif = null;
  function ac(alt) {
    if (!ALT[alt]) alt = 'saglik';
    Object.entries(linkler).forEach(([r, a]) => (r === alt ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current')));
    if (aktif && aktif.destroy) { try { aktif.destroy(); } catch (e) { /* bos */ } }
    temizle(icerik);
    document.title = `${SUNUCU_SAYFALARI.find((x) => x.r === alt).ad} · Arslan Web`;
    aktif = ALT[alt](icerik) || null;
  }
  ac(ilkAlt);
  return { param: (p) => { ac(p); window.scrollTo(0, 0); }, destroy() { if (aktif && aktif.destroy) aktif.destroy(); } };
});

/* ======================= AWS SUNUCU SAGLIK MERKEZI ======================= */
const ARALIK_AD = [['canli', 'Canlı (15 dk)'], ['1s', '1 saat'], ['6s', '6 saat'], ['24s', '24 saat'], ['7g', '7 gün']];

ALT.saglik = (kok) => {
  let olu = false, zamanlayici = null, gecmisZaman = null, aralik = depo.al('saglik-aralik', 'canli'), son = null, yukleniyorMu = false;
  let otomatik = depo.al('saglik-otomatik', 'acik') === 'acik';
  let siklik = Number(depo.al('saglik-siklik', '5')) || 5;
  const altBaslik = h('p', { text: 'Sunucunun gerçek işletim sistemi verileri okunuyor…' });
  const guncellendi = h('span', { class: 'muted guncel-not', 'aria-live': 'polite' });
  const otoSw = h('button', { class: 'switch', type: 'button', role: 'switch', 'aria-checked': String(otomatik), 'aria-label': 'Otomatik yenileme' });
  const siklikSec = h('select', { class: 'select kucuk', 'aria-label': 'Yenileme sıklığı' }, [5, 15, 30, 60].map((n) => h('option', { value: n, text: `${n} sn`, selected: n === siklik })));
  const yenile = h('button', { class: 'btn', type: 'button' }, icon('refresh'), 'Şimdi yenile');
  const uyariKutusu = h('div', { class: 'saglik-uyarilar' });
  const kartlar = h('section', { class: 'kpis guv-kpis' });
  const grafikler = h('div', { class: 'panel-body saglik-grafikler' }, yukleniyor());
  const bilgi = h('div', { class: 'panel-body' });
  const cekirdekGovde = h('div', { class: 'panel-body' });
  const diskGovde = h('div', { class: 'panel-body flush' });
  const agGovde = h('div', { class: 'panel-body flush' });
  const servisGovde = h('div', { class: 'panel-body flush' });
  const servisAlt = h('div', { class: 'panel-body' });
  const esikGovde = h('div', { class: 'panel-body' });
  const seg = h('div', { class: 'seg', role: 'group', 'aria-label': 'Grafik aralığı' }, ARALIK_AD.map(([k, a]) => h('button', { type: 'button', 'data-k': k, 'aria-pressed': String(k === aralik), text: a,
    onclick: () => { aralik = k; depo.yaz('saglik-aralik', k); seg.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.k === k))); grafikCiz(); } })));

  kok.append(
    h('div', { class: 'page-head' }, h('div', {}, h('h1', { text: 'AWS Sunucu Sağlık Merkezi' }), altBaslik),
      h('div', { class: 'actions' }, h('label', { class: 'oto-yenile' }, otoSw, h('span', { text: 'Otomatik' })), siklikSec, yenile)),
    h('div', { class: 'satir-ara bosluk-alt' }, guncellendi, h('a', { class: 'btn sm ghost', href: '#/guvenlik/alarmlar' }, icon('bell'), 'Alarm geçmişi')),
    uyariKutusu, kartlar,
    h('div', { class: 'iki-esit genis-sol' },
      panel('Kaynak kullanımı', grafikler, seg),
      panel('Sistem bilgileri', bilgi)),
    h('div', { class: 'iki-esit' }, panel('Çekirdek başına CPU', cekirdekGovde), panel('Uyarı eşikleri', esikGovde)),
    panel('Diskler', diskGovde),
    panel('Ağ arayüzleri', agGovde),
    panel(h('h2', {}, 'Servisler', h('span', { class: 'sub', text: 'systemd' })), h('div', {}, servisGovde, servisAlt)));

  otoSw.addEventListener('click', () => { otomatik = !otomatik; otoSw.setAttribute('aria-checked', String(otomatik)); depo.yaz('saglik-otomatik', otomatik ? 'acik' : 'kapali'); planla(); });
  siklikSec.addEventListener('change', () => { siklik = Number(siklikSec.value); depo.yaz('saglik-siklik', String(siklik)); planla(); });
  yenile.addEventListener('click', () => yukle(true));

  function planla() {
    clearInterval(zamanlayici);
    if (otomatik) zamanlayici = setInterval(() => { if (!document.hidden) yukle(false); }, siklik * 1000);
  }

  let gecmisVeri = null;
  async function gecmisAl() {
    try { gecmisVeri = await api('/api/sunucu/saglik/gecmis?aralik=' + aralik); gecmisZaman = Date.now(); } catch (e) { gecmisVeri = null; toast(e.message, 'bad'); }
  }
  async function grafikCiz() {
    if (!son) return;
    let noktalar, gunlu = false;
    if (aralik === 'canli') noktalar = son.canli;
    else {
      if (!gecmisVeri || gecmisVeri.aralik !== aralik || Date.now() - gecmisZaman > 60000) await gecmisAl();
      if (olu) return;
      noktalar = gecmisVeri ? gecmisVeri.noktalar : [];
      gunlu = aralik === '7g';
    }
    const e = son.esikler;
    const cekirdek = son.statik.cekirdek_mantiksal || 1;
    const yukNoktalar = noktalar.map((p) => ({ an: p.an, yuk1: p.yuk1, yukYuzde: p.yuk1 === null || p.yuk1 === undefined ? null : (100 * p.yuk1) / cekirdek }));
    temizle(grafikler).append(
      h('div', { class: 'grafik-baslik' }, h('b', { text: 'CPU · RAM · Swap · Disk (%)' }), lejant([['CPU', 's1'], ['RAM', 's2'], ['Swap', 's3'], ['Disk', 's4']])),
      cokluCizgi(noktalar, [{ k: 'cpu', ad: 'CPU', sinif: 's1' }, { k: 'ram', ad: 'RAM', sinif: 's2' }, { k: 'swap', ad: 'Swap', sinif: 's3' }, { k: 'disk', ad: 'Disk', sinif: 's4' }],
        { yMax: 100, esik: e.cpu.etkin ? e.cpu.esik : null, etiket: 'CPU, RAM, swap ve disk kullanımı', gunlu }),
      h('div', { class: 'grafik-baslik' }, h('b', { text: 'Ağ trafiği' }), lejant([['Gelen', 's2'], ['Giden', 's1']])),
      cokluCizgi(noktalar, [{ k: 'gelen', ad: 'Gelen', sinif: 's2' }, { k: 'giden', ad: 'Giden', sinif: 's1' }], { bicim: hiz, etiket: 'Ağ trafiği', gunlu }),
      h('div', { class: 'grafik-baslik' }, h('b', { text: `Yük ortalaması (1 dk) · ${cekirdek} çekirdek` }), lejant([['Çekirdek başına %', 's5']])),
      cokluCizgi(yukNoktalar, [{ k: 'yukYuzde', ad: 'Çekirdek başına', sinif: 's5' }], { esik: e.yuk.etkin ? e.yuk.esik : null, etiket: 'Yük ortalaması', gunlu }),
      h('p', { class: 'kaynak-not', text: aralik === 'canli' ? 'Canlı görünüm: 5 saniyede bir ölçülen son 15 dakika. Kesikli çizgi uyarı eşiğidir.' : 'Geçmiş: dakikada bir kaydedilen ölçümlerin ortalaması (8 gün saklanır). Kesikli çizgi uyarı eşiğidir.' }));
  }
  const lejant = (liste) => h('span', { class: 'lejant' }, liste.map(([ad, s]) => h('span', {}, h('i', { class: 'renk ' + s }), ad)));

  function bilgiSatiri(ad, deger, mono) { return [h('dt', { text: ad }), h('dd', { class: mono ? 'mono' : '', text: deger === null || deger === undefined || deger === '' ? '—' : String(deger) })]; }

  function ciz(v) {
    const a = v.anlik, st = v.statik, e = v.esikler;
    altBaslik.textContent = `${st.makine_adi} · ${st.isletim_sistemi} · kernel ${st.kernel}`;
    guncellendi.textContent = `Son ölçüm: ${tarihSaat(Math.floor(a.an))} · ${otomatik ? `${siklik} saniyede bir yenileniyor` : 'otomatik yenileme kapalı'}`;
    temizle(uyariKutusu).append(v.uyarilar.length
      ? h('section', { class: 'panel bosluk uyari-listesi' }, v.uyarilar.map((u) => h('div', { class: 'uyari-satiri' }, onemChip(u.onem), h('span', { text: u.metin }))))
      : h('div', { class: 'alert ok bosluk' }, icon('check'), ' Tüm değerler uyarı eşiklerinin altında; izlenen servisler çalışıyor.'));
    const fiziksel = st.cekirdek_fiziksel ? ` (${st.cekirdek_fiziksel} fiziksel)` : '';
    temizle(kartlar).append(
      kpi('CPU', yuzdeYaz(a.cpu), `${st.cekirdek_mantiksal} çekirdek${fiziksel} · eşik %${e.cpu.esik}`, seviye(a.cpu, e.cpu.esik)),
      kpi('RAM', yuzdeYaz(a.ram), `${boyut(a.ram_kullanilan)} / ${boyut(a.ram_toplam)}`, seviye(a.ram, e.ram.esik)),
      kpi('Disk (/)', yuzdeYaz(a.disk), `${boyut(a.disk_kullanilan)} / ${boyut(a.disk_toplam)}`, seviye(a.disk, e.disk.esik)),
      kpi('Yük ortalaması', a.yuk1 === null ? '—' : sayi(a.yuk1, 2), a.yuk1 === null ? 'okunamadı' : `5 dk ${sayi(a.yuk5, 2)} · 15 dk ${sayi(a.yuk15, 2)}`, seviye(a.yuk_yuzde, e.yuk.esik)),
      kpi('Ağ (gelen / giden)', hiz(a.ag.gelen_bps), `giden ${hiz(a.ag.giden_bps)}`),
      kpi('Çalışma süresi', sure(a.uptime), `açılış ${tarihSaat(st.acilis).slice(0, 16)}`));
    const ec2 = st.ec2 || {};
    temizle(bilgi).append(h('dl', { class: 'bilgi-listesi' },
      ...bilgiSatiri('Makine adı', st.makine_adi, true),
      ...bilgiSatiri('İşletim sistemi', st.isletim_sistemi),
      ...bilgiSatiri('Kernel', `${st.kernel} (${st.mimari})`, true),
      ...bilgiSatiri('İşlemci', st.cpu_modeli),
      ...bilgiSatiri('Çekirdek sayısı', `${st.cekirdek_mantiksal} mantıksal` + (st.cekirdek_fiziksel ? ` · ${st.cekirdek_fiziksel} fiziksel` : '')),
      ...bilgiSatiri('Toplam RAM', boyut(st.ram_toplam)),
      ...bilgiSatiri('Swap', a.swap_toplam ? `${boyut(a.swap_kullanilan)} / ${boyut(a.swap_toplam)} (%${sayi(a.swap, 1)})` : 'Tanımlı değil'),
      ...bilgiSatiri('Uptime', `${sure(a.uptime)} (açılış ${tarihSaat(st.acilis)})`),
      ...bilgiSatiri('Yük (1 / 5 / 15 dk)', a.yuk1 === null ? '—' : `${a.yuk1} / ${a.yuk5} / ${a.yuk15}`, true),
      ...bilgiSatiri('Süreç sayısı', sayi(a.surec)),
      ...bilgiSatiri('Donanım', [st.sanallastirma, st.urun].filter(Boolean).join(' · ') || '—'),
      ...(ec2.durum === 'ok' ? [
        ...bilgiSatiri('EC2 örneği', `${ec2.ornek_kimligi || '—'} · ${ec2.ornek_turu || '—'}`, true),
        ...bilgiSatiri('Bölge', `${ec2.bolge || '—'} (${ec2.erisilebilirlik_bolgesi || '—'})`),
        ...bilgiSatiri('IP adresleri', `özel ${ec2.ozel_ip || '—'} · genel ${ec2.genel_ip || '—'}`, true),
        ...bilgiSatiri('AMI', ec2.ami, true)]
        : bilgiSatiri('EC2 meta verisi', ec2.durum === 'kapali' ? 'Kapalı (EC2_META_KAPALI=1)' : 'Alınamadı: sunucu EC2 değil ya da IMDS kapalı'))));
    temizle(cekirdekGovde).append(a.cekirdekler && a.cekirdekler.length ? h('div', { class: 'cekirdekler' }, a.cekirdekler.map((c, i) => h('div', { class: 'cekirdek' },
      h('small', { class: 'muted', text: `Çekirdek ${i}` }), cubuk(c, seviye(c, e.cpu.esik)), h('b', { class: 'num', text: yuzdeYaz(c) })))) : h('p', { class: 'muted', text: 'Çekirdek verisi okunamadı.' }));
    temizle(diskGovde).append(h('table', { class: 'tbl duz' }, h('thead', {}, h('tr', {}, ['Bölüm', 'Aygıt', 'Tür', 'Kullanım', 'Kullanılan', 'Boş', 'Toplam'].map((b) => h('th', { text: b })))),
      h('tbody', {}, v.diskler.map((d) => h('tr', {}, h('td', { class: 'mono', text: d.bolum }), h('td', { class: 'mono muted', text: d.aygit }), h('td', { class: 'muted', text: d.tur }),
        h('td', { class: 'kullanim-hucre' }, cubuk(d.yuzde, seviye(d.yuzde, e.disk.esik)), h('b', { class: 'num', text: yuzdeYaz(d.yuzde) })),
        h('td', { class: 'num', text: boyut(d.kullanilan) }), h('td', { class: 'num', text: boyut(d.bos) }), h('td', { class: 'num', text: boyut(d.toplam) }))))));
    temizle(agGovde).append(h('table', { class: 'tbl duz' }, h('thead', {}, h('tr', {}, ['Arayüz', 'Gelen', 'Giden', 'Toplam gelen', 'Toplam giden', 'Hata / düşen'].map((b) => h('th', { text: b })))),
      h('tbody', {}, a.ag.arayuzler.map((i) => h('tr', {}, h('td', {}, h('b', { class: 'mono', text: i.ad }), i.sanal ? h('small', { class: 'muted', text: ' (sanal)' }) : null),
        h('td', { class: 'num', text: hiz(i.gelen_bps) }), h('td', { class: 'num', text: hiz(i.giden_bps) }), h('td', { class: 'num', text: boyut(i.toplam_gelen) }),
        h('td', { class: 'num', text: boyut(i.toplam_giden) }), h('td', { class: 'num ' + (i.hata || i.dusen ? 'warn-metin' : 'muted'), text: `${sayi(i.hata)} / ${sayi(i.dusen)}` }))))));
    servisCiz(v);
    if (!esikGovde.dataset.cizildi) esikCiz(e);
  }

  const SERVIS_DURUM = { calisiyor: ['Çalışıyor', 'ok'], basliyor: ['Başlıyor', 'warn'], durdu: ['Durdu', 'bad'], hatali: ['Hatalı', 'bad'], bulunamadi: ['Bulunamadı', ''], okunamadi: ['Okunamadı', ''] };
  function servisCiz(v) {
    const s = v.servisler;
    temizle(servisGovde);
    if (s.mesaj) servisGovde.append(h('div', { class: 'alert warn kenarli', text: s.mesaj }));
    if (s.izlenen.length) {
      servisGovde.append(h('table', { class: 'tbl duz' }, h('thead', {}, h('tr', {}, ['Servis', 'Durum', 'Ayrıntı', 'PID', 'Bellek', 'Açılışta', 'Başlama'].map((b) => h('th', { text: b })))),
        h('tbody', {}, s.izlenen.map((x) => { const [ad, sinif] = SERVIS_DURUM[x.durum] || ['?', '']; return h('tr', {},
          h('td', {}, h('b', { class: 'mono', text: x.ad }), x.kendi ? h('span', { class: 'chip accent', text: 'Arslan Web' }) : null, x.aciklama ? h('small', { class: 'muted blok', text: x.aciklama }) : null),
          h('td', {}, h('span', { class: 'chip ' + sinif, text: ad })), h('td', { class: 'mono muted', text: x.aktif ? `${x.aktif}/${x.alt}` : '—' }),
          h('td', { class: 'num muted', text: x.pid || '—' }), h('td', { class: 'num', text: x.bellek ? boyut(x.bellek) : '—' }),
          h('td', { class: 'muted', text: x.acilista || '—' }), h('td', { class: 'muted kir', text: x.baslama || '—' })); }))));
    }
    if (servisAlt.dataset.cizildi) { servisListesiGuncelle(s); return; }
    servisAlt.dataset.cizildi = '1';
    const girdi = h('input', { class: 'input mono', id: 'izlenen-servisler', value: v.izlenen_ayar.join(', '), placeholder: 'ssh, caddy, cron, nginx', autocomplete: 'off', spellcheck: 'false' });
    const kaydet = h('button', { class: 'btn', type: 'button', text: 'Listeyi kaydet' });
    kaydet.addEventListener('click', async () => {
      kaydet.disabled = true;
      try {
        const liste = girdi.value.split(/[\s,]+/).map((x) => x.trim()).filter(Boolean);
        toast((await api('/api/sunucu/saglik/servisler', { yontem: 'PUT', govde: { servisler: liste } })).mesaj);
        yukle(true);
      } catch (e) { toast(e.message, 'bad'); } finally { kaydet.disabled = false; }
    });
    const tumu = h('div', { class: 'servis-listeleri' });
    servisAlt.append(h('div', { class: 'satir-form tek' }, h('div', { class: 'field' }, h('label', { for: 'izlenen-servisler', text: 'İzlenen servisler' }), girdi,
      h('div', { class: 'hint', text: 'Virgülle ayırın. Arslan Web’in kendi servisi otomatik eklenir. Çalışmayan bir servis “Servis durumu” alarmı üretir.' })), kaydet), tumu);
    servisListesiGuncelle(s);
  }
  function servisListesiGuncelle(s) {
    const tumu = servisAlt.querySelector('.servis-listeleri');
    if (!tumu || !s.systemd) { if (tumu) temizle(tumu); return; }
    const acik = tumu.querySelector('details') && tumu.querySelector('details').open;
    temizle(tumu).append(
      s.hatali.length ? h('div', { class: 'alert bad kenarli' }, h('b', { text: `Hatalı (failed) servisler: ` }), s.hatali.map((x) => x.ad).join(', ')) : null,
      h('details', { open: acik || null }, h('summary', { text: `Çalışan tüm servisler (${s.calisan.length})` }),
        h('ul', { class: 'servis-bulutu' }, s.calisan.map((x) => h('li', { title: x.aciklama }, h('span', { class: 'mono', text: x.ad }))))));
  }

  function esikCiz(e) {
    esikGovde.dataset.cizildi = '1';
    const girdiler = {};
    const satir = (k, ad, min, max) => {
      const g = h('input', { class: 'input kucuk', type: 'number', min, max, value: e[k].esik, id: 'esik-' + k });
      girdiler[k] = g;
      return h('div', { class: 'esik-satir' }, h('label', { for: 'esik-' + k, text: ad }), h('span', { class: 'satir-ara' }, g, h('small', { class: 'muted', text: e[k].etkin ? 'açık' : 'kapalı' })));
    };
    const kaydet = h('button', { class: 'btn primary', type: 'button', text: 'Eşikleri kaydet' });
    kaydet.addEventListener('click', async () => {
      kaydet.disabled = true;
      try {
        const kurallar = Object.entries(girdiler).map(([k, g]) => ({ ...e[k], kural: k, etkin: !!e[k].etkin, esik: Number(g.value) }));
        toast((await api('/api/guvenlik/alarmlar/kurallar', { yontem: 'PUT', govde: { kurallar } })).mesaj);
        delete esikGovde.dataset.cizildi;
        yukle(false);
      } catch (err) { toast(err.message, 'bad'); } finally { kaydet.disabled = false; }
    });
    temizle(esikGovde).append(satir('cpu', 'CPU (%)', 1, 100), satir('ram', 'RAM (%)', 1, 100), satir('disk', 'Disk (%)', 1, 100), satir('yuk', 'Yük, çekirdek başına (%)', 10, 2000), kaydet,
      h('p', { class: 'hint' }, 'Eşik aşılınca bu sayfada uyarı görünür ve Alarm Yönetimi’nde alarm açılır (süre, önem ve tekrar ayarları oradadır). ', h('a', { href: '#/guvenlik/alarmlar', text: 'Tüm alarm ayarları' })));
  }

  async function yukle(taze) {
    if (yukleniyorMu) return;
    yukleniyorMu = true;
    if (taze) yenile.disabled = true;
    try {
      const v = await api('/api/sunucu/saglik' + (taze ? '?taze=1' : ''));
      if (olu) return;
      son = v;
      ciz(v);
      await grafikCiz();
    } catch (err) {
      if (!olu) { if (!son) temizle(grafikler).append(hataKutusu(err.message)); else toast(err.message, 'bad'); }
    } finally { yukleniyorMu = false; yenile.disabled = false; }
  }
  yukle(false);
  planla();
  return { destroy() { olu = true; clearInterval(zamanlayici); } };
};
