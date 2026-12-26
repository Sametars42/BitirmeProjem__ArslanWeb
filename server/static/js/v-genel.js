/* Genel Bakis: durum ozeti, hedefler, acik olaylar, kaynaklar, etkinlik */
import { svg, h, icon, temizle, api, durumChip, sayi, yuzde, sure, saat, DURUM, toast } from './util.js';
import { cubuklar, kucukCizgi, halka } from './charts.js';
import { hedefFormu, hepsiniTara } from './ortak.js';
import { sayfaKaydet, git } from './shell.js';
const logoSembol = () => { const s = svg('svg', { class: 'logo', 'aria-hidden': 'true' }); s.append(svg('use', { href: '#logo' })); return s; };

const SIRA = { kesinti: 0, dogrulaniyor: 1, olculuyor: 2, calisiyor: 3 };
export const siraKarsilastir = (a, b) => (SIRA[a.durum] - SIRA[b.durum]) || a.ad.localeCompare(b.ad, 'tr');

sayfaKaydet('genel', (kok) => {
  let veri = null, olu = false;
  const zamanlayicilar = [];
  const tara = h('button', { class: 'btn', type: 'button' }, icon('zap'), 'Şimdi tara');
  const ekleDugme = h('button', { class: 'btn primary', type: 'button' }, icon('plus'), 'Hedef ekle');
  const altBaslik = h('p', { text: 'Yükleniyor…' });
  const hero = h('section', { class: 'hero bos', 'aria-live': 'polite' });
  const kpi = h('section', { class: 'kpis seritli', 'aria-label': 'Özet' });
  const hedefGovde = h('div', { class: 'panel-body flush' }, h('div', { class: 'yukleniyor', text: 'Yükleniyor…' }));
  const hedefSayi = h('span', { class: 'sub' });
  const acikGovde = h('div', { class: 'panel-body flush' });
  const sistemGovde = h('div', { class: 'kaynak' });
  const etkinlikGovde = h('ul', { class: 'feed' });

  const panel = (baslik, govde, ek) => h('section', { class: 'panel' }, h('div', { class: 'panel-head' }, h('h2', { text: baslik }), ek || null), govde);
  kok.append(
    h('div', { class: 'page-head' }, h('div', {}, h('h1', { class: 'marka-baslik' }, logoSembol(), 'Genel Bakış'), altBaslik), h('div', { class: 'actions' }, tara, ekleDugme)),
    hero, kpi,
    h('div', { class: 'cols' },
      h('div', {}, h('section', { class: 'panel' },
        h('div', { class: 'panel-head' }, h('h2', {}, 'Hedefler', hedefSayi), h('a', { class: 'btn sm ghost', href: '#/hedefler' }, 'Tümünü gör', icon('chevron'))), hedefGovde)),
      h('div', {}, panel('Açık olaylar', acikGovde, h('a', { class: 'btn sm ghost', href: '#/olaylar' }, 'Olaylar', icon('chevron'))),
        panel('Sunucu kaynakları', sistemGovde),
        panel('Son etkinlik', etkinlikGovde, h('a', { class: 'btn sm ghost', href: '#/gunluk' }, 'Günlük', icon('chevron'))))));

  tara.addEventListener('click', () => hepsiniTara(tara, yukle));
  ekleDugme.addEventListener('click', () => hedefFormu(null, yukle));

  function kpiKart(etiket, deger, alt, sinif) {
    return h('div', { class: 'kpi ' + (sinif || '') }, h('div', { class: 'etiket', text: etiket }), h('div', { class: 'deger', text: deger }), h('div', { class: 'alt', text: alt }));
  }

  function ciz() {
    const { istatistik: st, hedefler, ortalama } = veri;
    // Durum bandi
    const kotu = hedefler.filter((x) => x.durum === 'kesinti');
    let sinif, ikon, baslik, aciklama;
    if (!st.toplam) { sinif = 'bos'; ikon = 'server'; baslik = 'Henüz izlenen hedef yok'; aciklama = 'Başlamak için ilk hedefinizi ekleyin.'; }
    else if (kotu.length) { sinif = 'bad'; ikon = 'alert'; baslik = `${kotu.length} hedefte kesinti var`; aciklama = kotu.slice(0, 3).map((x) => x.ad).join(', ') + (kotu.length > 3 ? ` ve ${kotu.length - 3} hedef daha` : ''); }
    else if (st.dogrulaniyor) { sinif = 'warn'; ikon = 'clock'; baslik = `${st.dogrulaniyor} hedefte olası sorun doğrulanıyor`; aciklama = 'Kesinti ilan etmeden önce yeniden kontrol ediliyor.'; }
    else { sinif = 'ok'; ikon = 'check'; baslik = 'Tüm sistemler çalışıyor'; aciklama = `${st.toplam} hedef izleniyor`; }
    hero.className = 'hero ' + sinif;
    temizle(hero).append(h('div', { class: 'ikon' }, icon(ikon)), h('div', {}, h('h2', { text: baslik }), h('p', { text: aciklama })),
      !st.toplam ? h('div', { class: 'yer' }, h('button', { class: 'btn primary', type: 'button', onclick: () => hedefFormu(null, yukle) }, icon('plus'), 'İlk hedefi ekle')) : '');
    altBaslik.textContent = `Son güncelleme ${veri.zaman} · her 5 saniyede yenilenir`;

    // KPI
    temizle(kpi).append(
      kpiKart('Hedef', sayi(st.toplam), 'izleniyor'),
      kpiKart('Çalışıyor', sayi(st.calisiyor), st.dogrulaniyor ? `${st.dogrulaniyor} doğrulanıyor` : 'sorunsuz', 'ok'),
      kpiKart('Kesinti', sayi(st.kesinti), st.kesinti ? 'müdahale gerekli' : 'açık olay yok', st.kesinti ? 'bad' : ''),
      kpiKart('Erişilebilirlik', yuzde(ortalama.erisim30), 'son 30 gün ortalaması'),
      kpiKart('Yanıt süresi', ortalama.gecikme !== null ? sayi(ortalama.gecikme) + ' ms' : '—', 'ortalama'));

    // Hedef tablosu
    hedefSayi.textContent = st.toplam ? `${st.toplam}` : '';
    if (!st.toplam) {
      temizle(hedefGovde).append(h('div', { class: 'bos-durum' }, h('div', { class: 'ikon' }, icon('server')), h('h3', { text: 'İzlenen hedef yok' }), h('p', { text: 'Bir sunucu veya web sitesi ekleyin.' })));
    } else {
      const satirlar = hedefler.slice().sort(siraKarsilastir).slice(0, 8).map((x) => {
        const tr = h('tr', { tabindex: '0', onclick: () => git('hedefler/' + x.id), onkeydown: (e) => { if (e.key === 'Enter') git('hedefler/' + x.id); } },
          h('td', {}, h('div', { class: 'hedef-hucre' }, h('b', { text: x.ad }), h('small', { text: `${x.adres}:${x.port}` }), x.ayrinti && x.durum !== 'calisiyor' ? h('small', { class: 'neden', title: x.ayrinti, text: x.ayrinti }) : null)),
          h('td', {}, durumChip(x.durum)),
          h('td', { class: 'gizle-dar' }, cubuklar(x.cubuk)),
          h('td', { class: 'sag num' }, kucukCizgi(x.seri, { w: 72, hh: 24 }), h('small', { class: x.gecikme >= 500 ? 'gecikme-yavas' : 'muted', text: x.durum === 'kesinti' ? '—' : x.gecikme + ' ms' })),
          h('td', { class: 'sag num', text: yuzde(x.erisim30) }));
        return tr;
      });
      temizle(hedefGovde).append(h('table', { class: 'tbl genel-tbl' },
        h('thead', {}, h('tr', {}, h('th', { text: 'Hedef' }), h('th', { text: 'Durum' }), h('th', { class: 'gizle-dar', text: 'Son 30 gün' }), h('th', { class: 'sag', text: 'Yanıt' }), h('th', { class: 'sag', text: '30 gün' }))),
        h('tbody', {}, satirlar)));
    }

    // Acik olaylar
    const acik = veri.acik_olaylar;
    temizle(acikGovde);
    if (!acik.length) acikGovde.append(h('div', { class: 'bos-durum' }, h('p', { text: 'Şu an açık olay yok.' })));
    acik.forEach((o) => acikGovde.append(h('a', { class: 'olay-kart', href: '#/olaylar/' + o.id },
      h('span', { class: 'ikon' }, icon('alert')), h('span', {}, h('b', { text: o.ad }), h('small', { text: o.neden || `${o.adres}:${o.port}` })),
      h('span', { class: 'sure', 'data-bas': o.bas, text: sure(Date.now() / 1000 - o.bas) }))));

    // Kaynaklar
    const s = veri.sunucu;
    temizle(sistemGovde).append(h('div', { class: 'gauges' },
      ...[['CPU', s.cpu], ['RAM', s.ram], ['Disk', s.disk]].map(([ad, d]) => h('div', {}, halka(d), h('div', { class: 'gauge-ad', text: ad })))),
      h('div', { class: 'kaynak-not', text: `İzleme sunucusu ${sure(s.acik_sure)} önce başlatıldı.` }));

    // Etkinlik
    temizle(etkinlikGovde);
    if (!veri.etkinlik.length) etkinlikGovde.append(h('li', {}, h('span', { class: 'metin muted', text: 'Henüz kayıt yok.' })));
    veri.etkinlik.slice(0, 6).forEach((e) => etkinlikGovde.append(h('li', {}, h('time', { text: `${e.tarih.slice(8, 10)}.${e.tarih.slice(5, 7)} ${e.tarih.slice(11, 16)}` }), h('span', { class: 'metin', text: e.islem }))));
  }

  async function yukle() {
    if (olu) return;
    try { veri = await api('/api/ozet'); if (!olu) ciz(); } catch (err) { if (!veri) temizle(hedefGovde).append(h('div', { class: 'bos-durum' }, h('p', { text: err.message }))); }
  }

  yukle();
  zamanlayicilar.push(setInterval(() => { if (!document.hidden) yukle(); }, 5000));
  zamanlayicilar.push(setInterval(() => {
    document.querySelectorAll('.olay-kart .sure').forEach((e) => { e.textContent = sure(Date.now() / 1000 - Number(e.dataset.bas)); });
  }, 1000));
  const dinleyici = () => yukle();
  const nabizDinleyici = (e) => { if (e.detail.yeni.length) yukle(); };
  document.addEventListener('veri-degisti', dinleyici);
  document.addEventListener('nabiz', nabizDinleyici);

  return {
    destroy() {
      olu = true; zamanlayicilar.forEach(clearInterval);
      document.removeEventListener('veri-degisti', dinleyici); document.removeEventListener('nabiz', nabizDinleyici);
    },
  };
});
