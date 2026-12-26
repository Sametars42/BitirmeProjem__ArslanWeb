/* Sunucu > Canli Ag Trafigi Merkezi: anlik hiz, toplam veri, canli/gecmis grafik, arayuz bazli tablo */
import { h, icon, temizle, api, toast, sayi, tarihSaat, sure, depo } from './util.js';
import { cokluCizgi } from './charts.js';
import { SUNUCU_ALT } from './v-sunucu.js';

const kpi = (etiket, deger, alt, sinif) => h('div', { class: 'kpi ' + (sinif || '') }, h('div', { class: 'etiket', text: etiket }), h('div', { class: 'deger', text: deger }), h('div', { class: 'alt', text: alt || '' }));
const panel = (baslik, govde, ek) => h('section', { class: 'panel' }, h('div', { class: 'panel-head' }, typeof baslik === 'string' ? h('h2', { text: baslik }) : baslik, ek || null), govde);
export const boyutB = (b) => (b === null || b === undefined ? '—' : b >= 1099511627776 ? sayi(b / 1099511627776, 2) + ' TB' : b >= 1073741824 ? sayi(b / 1073741824, 2) + ' GB' : b >= 1048576 ? sayi(b / 1048576, 1) + ' MB' : b >= 1024 ? sayi(b / 1024, 1) + ' KB' : sayi(b, 0) + ' B');
/* Hiz: bayt/saniye -> anlasilir birim (KB/s, MB/s). 1 KB = 1024 bayt. */
export const hizB = (bps) => (bps === null || bps === undefined ? '—' : bps >= 1073741824 ? sayi(bps / 1073741824, 2) + ' GB/s' : bps >= 1048576 ? sayi(bps / 1048576, 2) + ' MB/s' : bps >= 1024 ? sayi(bps / 1024, 1) + ' KB/s' : sayi(bps, 0) + ' B/s');
const ARALIK = [['canli', 'Canlı (15 dk)'], ['1s', '1 saat'], ['6s', '6 saat'], ['24s', '24 saat'], ['7g', '7 gün']];
const DURUM_AD = { cevrimici: '', gecikmeli: ' (gecikmeli)', cevrimdisi: ' (çevrimdışı)', bekliyor: ' (kurulum bekleniyor)' };

SUNUCU_ALT.ag = (kok) => {
  let olu = false, son = null, gecmis = null, gecmisZaman = 0, yukleniyorMu = false;
  let sunucu = depo.al('ag-sunucu', 'yerel');
  let aralik = depo.al('ag-aralik', 'canli');
  let arayuz = '';
  let otomatik = depo.al('ag-otomatik', 'acik') === 'acik';
  const sunucuSec = h('select', { class: 'select', 'aria-label': 'Sunucu' });
  const otoSw = h('button', { class: 'switch', type: 'button', role: 'switch', 'aria-checked': String(otomatik), 'aria-label': 'Canlı güncelleme' });
  const yenile = h('button', { class: 'btn', type: 'button' }, icon('refresh'), 'Şimdi yenile');
  const durumKutusu = h('div', {});
  const kartlar = h('section', { class: 'kpis guv-kpis' });
  const arayuzSec = h('select', { class: 'select kucuk', 'aria-label': 'Grafikte gösterilecek arayüz' }, h('option', { value: '', text: 'Tüm fiziksel arayüzler' }));
  const seg = h('div', { class: 'seg', role: 'group', 'aria-label': 'Grafik aralığı' }, ARALIK.map(([k, a]) => h('button', { type: 'button', 'data-k': k, 'aria-pressed': String(k === aralik), text: a,
    onclick: () => { aralik = k; depo.yaz('ag-aralik', k); seg.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.k === k))); arayuzSec.disabled = k !== 'canli'; grafikCiz(); } })));
  const grafik = h('div', { class: 'panel-body' }, h('div', { class: 'yukleniyor', text: 'Yükleniyor…' }));
  const tabloGovde = h('div', { class: 'panel-body flush' });
  const guncel = h('span', { class: 'muted guncel-not', 'aria-live': 'polite' });
  kok.append(
    h('div', { class: 'page-head' }, h('div', {}, h('h1', { text: 'Canlı Ağ Trafiği Merkezi' }),
      h('p', { text: 'Anlık indirme/yükleme hızı, toplam aktarılan veri ve arayüz bazlı trafik. Değerler işletim sisteminin ağ sayaçlarından okunur.' })),
    h('div', { class: 'actions' }, sunucuSec, h('label', { class: 'oto-yenile' }, otoSw, h('span', { text: 'Canlı' })), yenile)),
    h('div', { class: 'satir-ara bosluk-alt' }, guncel, h('a', { class: 'btn sm ghost', href: '#/sunucu/sunucular' }, icon('server'), 'Sunucular')),
    durumKutusu, kartlar,
    panel(h('h2', {}, 'Ağ kullanımı', h('span', { class: 'sub', text: 'indirme / yükleme' })), grafik, h('div', { class: 'actions' }, arayuzSec, seg)),
    panel(h('h2', {}, 'Ağ arayüzleri', h('span', { class: 'sub', text: 'sanal arayüzler toplama katılmaz' })), tabloGovde));
  arayuzSec.disabled = aralik !== 'canli';
  sunucuSec.addEventListener('change', () => { sunucu = sunucuSec.value; depo.yaz('ag-sunucu', sunucu); arayuz = ''; gecmis = null; son = null; yukle(); });
  arayuzSec.addEventListener('change', () => { arayuz = arayuzSec.value; grafikCiz(); });
  otoSw.addEventListener('click', () => { otomatik = !otomatik; otoSw.setAttribute('aria-checked', String(otomatik)); depo.yaz('ag-otomatik', otomatik ? 'acik' : 'kapali'); });
  yenile.addEventListener('click', () => { gecmis = null; yukle(); });

  const lejant = h('span', { class: 'lejant' }, h('span', {}, h('i', { class: 'renk s2' }), 'İndirme (gelen)'), h('span', {}, h('i', { class: 'renk s1' }), 'Yükleme (giden)'));

  async function grafikCiz() {
    if (!son || son.durum === 'okunamadi' || son.durum === 'bekliyor') { temizle(grafik).append(h('p', { class: 'muted', text: son && son.mesaj ? son.mesaj : 'Veri yok.' })); return; }
    let noktalar, not, aktarim = null;
    if (aralik === 'canli') {
      const sec = arayuz && (son.arayuzler || []).find((a) => a.ad === arayuz);
      noktalar = sec ? sec.seri : son.canli;
      not = `Canlı görünüm: ${son.olcum_araligi} saniyede bir alınan son ölçümler (en fazla 15 dakika, sunucu belleğinde tutulur).`;
    } else {
      if (!gecmis || gecmis.aralik !== aralik || gecmis.sunucu !== sunucu || Date.now() - gecmisZaman > 60000) {
        try { gecmis = { ...(await api(`/api/ag/gecmis?sunucu=${encodeURIComponent(sunucu)}&aralik=${aralik}`)), sunucu }; gecmisZaman = Date.now(); }
        catch (e) { toast(e.message, 'bad'); gecmis = null; }
        if (olu) return;
      }
      noktalar = gecmis ? gecmis.noktalar : [];
      aktarim = gecmis ? gecmis.aktarim : null;
      not = 'Geçmiş: dakikalık ortalama hızlar (8 gün saklanır). Toplam aktarım, kayıtlı dakikaların ortalama hızından hesaplanan yaklaşık değerdir.';
    }
    temizle(grafik).append(h('div', { class: 'grafik-baslik' }, h('b', { text: aralik === 'canli' && arayuz ? `Arayüz: ${arayuz}` : 'Toplam (fiziksel arayüzler)' }), lejant),
      cokluCizgi(noktalar, [{ k: 'gelen', ad: 'İndirme', sinif: 's2' }, { k: 'giden', ad: 'Yükleme', sinif: 's1' }], { bicim: hizB, etiket: 'Ağ kullanımı grafiği', gunlu: aralik === '7g', yukseklik: 220 }),
      aktarim && aktarim.dakika ? h('p', { class: 'kaynak-not', text: `Bu dönemde yaklaşık ${boyutB(aktarim.gelen)} indirildi, ${boyutB(aktarim.giden)} yüklendi (${sayi(aktarim.dakika)} kayıtlı dakika).` }) : '',
      h('p', { class: 'kaynak-not', text: not }));
  }

  function ciz(v) {
    son = v;
    const onceki = sunucuSec.value || sunucu;
    temizle(sunucuSec).append(...v.sunucular.map((s) => h('option', { value: String(s.id), text: s.ad + (DURUM_AD[s.durum] || '') })));
    sunucuSec.value = v.sunucular.some((s) => String(s.id) === onceki) ? onceki : 'yerel';
    temizle(durumKutusu);
    if (v.mesaj) durumKutusu.append(h('div', { class: 'alert warn bosluk', text: v.mesaj }));
    if (v.durum === 'okunamadi' || v.durum === 'bekliyor') { temizle(kartlar); temizle(tabloGovde); guncel.textContent = ''; grafikCiz(); return; }
    guncel.textContent = `Son ölçüm: ${v.an ? tarihSaat(Math.floor(v.an)) : '—'} · ${otomatik ? '5 saniyede bir güncelleniyor' : 'canlı güncelleme kapalı'}`;
    const hazir = v.durum === 'hazirlaniyor' ? 'ilk ölçüm hazırlanıyor' : null;
    temizle(kartlar).append(
      kpi('İndirme (anlık)', hizB(v.gelen_bps), hazir || `15 dk tepe ${hizB(v.canli_ozet.gelen.tepe)}`, ''),
      kpi('Yükleme (anlık)', hizB(v.giden_bps), hazir || `15 dk tepe ${hizB(v.canli_ozet.giden.tepe)}`, ''),
      kpi('Toplam gelen', boyutB(v.toplam_gelen), v.acilis ? `açılıştan beri (${sure(Math.floor(v.simdi) - v.acilis)})` : 'sayaç başlangıcından beri'),
      kpi('Toplam giden', boyutB(v.toplam_giden), v.acilis ? 'açılıştan beri' : 'sayaç başlangıcından beri'),
      kpi('Ortalama (15 dk)', hizB(v.canli_ozet.gelen.ortalama), `yükleme ${hizB(v.canli_ozet.giden.ortalama)}`),
      kpi('TCP bağlantı', v.baglanti ? sayi(v.baglanti.sayi) : '—', v.baglanti ? `kurulu bağlantı · ${tarihSaat(v.baglanti.an).slice(11, 16)}` : (sunucu === 'yerel' ? 'henüz ölçülmedi' : 'ajan bu bilgiyi göndermez')));
    const secili = arayuzSec.value;
    temizle(arayuzSec).append(h('option', { value: '', text: 'Tüm fiziksel arayüzler' }), ...v.arayuzler.map((a) => h('option', { value: a.ad, text: a.ad + (a.sanal ? ' (sanal)' : '') })));
    arayuzSec.value = v.arayuzler.some((a) => a.ad === secili) ? secili : '';
    arayuz = arayuzSec.value;
    temizle(tabloGovde).append(v.arayuzler.length ? h('table', { class: 'tbl duz' },
      h('thead', {}, h('tr', {}, ['Arayüz', 'Durum', 'İndirme', 'Yükleme', 'Toplam gelen', 'Toplam giden', 'Hata / düşen'].map((b) => h('th', { text: b })),
        h('th', { class: 'gizle-dar', text: 'Adresler' }))),
      h('tbody', {}, v.arayuzler.map((a) => h('tr', { class: a.ad === arayuz ? 'secili' : '', tabindex: '0', title: 'Grafikte göster',
        onclick: () => { if (aralik !== 'canli') return; arayuzSec.value = a.ad; arayuz = a.ad; grafikCiz(); },
        onkeydown: (e) => { if (e.key === 'Enter' && aralik === 'canli') { arayuzSec.value = a.ad; arayuz = a.ad; grafikCiz(); } } },
        h('td', {}, h('b', { class: 'mono', text: a.ad }), a.sanal ? h('small', { class: 'muted', text: ' (sanal)' }) : null),
        h('td', {}, a.acik === undefined || a.acik === null ? h('span', { class: 'muted', text: '—' }) : h('span', { class: 'chip ' + (a.acik ? 'ok' : 'bad'), text: a.acik ? 'Açık' : 'Kapalı' }),
          a.hiz_mbit ? h('small', { class: 'muted blok', text: `${sayi(a.hiz_mbit)} Mbit/s bağlantı` }) : null),
        h('td', { class: 'num', text: hizB(a.gelen_bps) }), h('td', { class: 'num', text: hizB(a.giden_bps) }),
        h('td', { class: 'num', text: boyutB(a.toplam_gelen) }), h('td', { class: 'num', text: boyutB(a.toplam_giden) }),
        h('td', { class: 'num ' + (a.hata || a.dusen ? 'warn-metin' : 'muted'), text: a.hata === null || a.hata === undefined ? '—' : `${sayi(a.hata)} / ${sayi(a.dusen)}` }),
        h('td', { class: 'gizle-dar mono muted kir', text: (a.ipler || []).join(', ') || '—' }))))) : h('p', { class: 'muted bos-satir', text: 'Ağ arayüzü bulunamadı.' }));
    grafikCiz();
  }

  async function yukle() {
    if (yukleniyorMu) return;
    yukleniyorMu = true;
    try { const v = await api(`/api/ag?sunucu=${encodeURIComponent(sunucu)}`); if (!olu) ciz(v); }
    catch (err) {
      if (err.kod === 404 && sunucu !== 'yerel') { sunucu = 'yerel'; depo.yaz('ag-sunucu', 'yerel'); yukleniyorMu = false; yukle(); return; }
      if (!olu && !son) temizle(grafik).append(h('div', { class: 'bos-durum' }, h('p', { text: err.message })));
    } finally { yukleniyorMu = false; }
  }
  yukle();
  const zaman = setInterval(() => { if (otomatik && !document.hidden) yukle(); }, 5000);
  return { destroy() { olu = true; clearInterval(zaman); } };
};
