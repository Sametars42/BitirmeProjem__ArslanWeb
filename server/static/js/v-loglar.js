/* Guvenlik > Log Merkezi: uygulama, guvenlik ve sistem loglari tek akista; filtre, arama, ayrinti, sayfali yukleme */
import { h, icon, temizle, api, pencere, tarihSaat, debounce, sayi } from './util.js';
import { ALT } from './v-guvenlik.js';

const ONEM = { kritik: ['Kritik', 'bad kritik'], hata: ['Hata', 'bad'], uyari: ['Uyarı', 'warn'], bilgi: ['Bilgi', ''] };
const KAYNAK = { uygulama: ['Uygulama', 'kaynak-chip'], guvenlik: ['Güvenlik', 'kaynak-chip'], sistem: ['Sistem', 'kaynak-chip'] };
const KAYNAK_SEC = [['tum', 'Tümü'], ['uygulama', 'Uygulama'], ['guvenlik', 'Güvenlik'], ['sistem', 'Sistem']];
const chip = (harita, k) => { const [ad, s] = harita[k] || [k, '']; return h('span', { class: 'chip ' + s, text: ad }); };
const tarihGirdisi = (etiket) => h('input', { class: 'input', type: 'date', 'aria-label': etiket, title: etiket });
const sorgu = (o) => Object.entries(o).filter(([, v]) => v !== '' && v !== null && v !== undefined).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join('&');

function ayrintiPenceresi(k) {
  const satirlar = Array.isArray(k.ayrinti) ? k.ayrinti : Object.entries(k.ayrinti || {});
  const d = pencere([h('h2', { text: 'Log kaydı ayrıntısı' }),
    h('div', { class: 'log-ayrinti-ust' }, chip(ONEM, k.onem), chip(KAYNAK, k.kaynak), h('span', { class: 'muted num', text: tarihSaat(Math.floor(k.zaman)) })),
    h('pre', { class: 'log-mesaj' }, k.mesaj || '(boş mesaj)'),
    h('dl', { class: 'bilgi-listesi' }, h('dt', { text: 'Tür' }), h('dd', { text: k.tur_ad || k.tur }),
      ...satirlar.flatMap(([a, v]) => [h('dt', { text: a }), h('dd', { class: /IP|PID|no|unit/i.test(a) ? 'mono' : '', text: v })])),
    h('p', { class: 'hint', text: 'Parola, jeton, anahtar ve benzeri gizli değerler gösterilmeden önce “[gizlendi]” ile maskelenir.' }),
    h('div', { class: 'pencere-alt' }, h('button', { class: 'btn primary', type: 'button', text: 'Kapat', onclick: () => d.close() }))]);
  d.classList.add('genis');
}

ALT.loglar = (kok) => {
  let olu = false, kaynak = 'tum', sonraki = null, turler = null, kayitSayisi = 0, canli = false, yukleniyorMu = false;
  const seg = h('div', { class: 'seg', role: 'group', 'aria-label': 'Log kaynağı' });
  const onemSec = h('select', { class: 'select dar', 'aria-label': 'Önem seviyesi' },
    [['', 'Tüm seviyeler'], ['kritik', 'Kritik'], ['hata', 'Hata'], ['uyari', 'Uyarı'], ['bilgi', 'Bilgi']].map(([v, a]) => h('option', { value: v, text: a })));
  const turSec = h('select', { class: 'select', 'aria-label': 'Olay türü' }, h('option', { value: '', text: 'Tüm türler' }));
  const ara = h('input', { class: 'input', type: 'search', placeholder: 'Metin ara', 'aria-label': 'Loglarda ara', autocomplete: 'off', maxlength: '100' });
  const ilk = tarihGirdisi('Başlangıç'), son = tarihGirdisi('Bitiş');
  const canliSw = h('button', { class: 'switch', type: 'button', role: 'switch', 'aria-checked': 'false', 'aria-label': 'Son kayıtları canlı izle' });
  const yenile = h('button', { class: 'btn', type: 'button' }, icon('refresh'), 'Yenile');
  const uyarilar = h('div', {});
  const govde = h('div', { class: 'panel-body flush' }, h('div', { class: 'yukleniyor', text: 'Yükleniyor…' }));
  const alt = h('div', { class: 'sayfalama' });
  const bilgi = h('span', { class: 'sub' });
  kok.append(
    h('div', { class: 'page-head' }, h('div', {}, h('h1', { text: 'Log Merkezi' }),
      h('p', { text: 'Uygulama, güvenlik ve sistem (journal) kayıtları tek yerde. Kayıtlar 50’şer yüklenir; gizli bilgiler maskelenir.' })),
    h('div', { class: 'actions' }, h('label', { class: 'oto-yenile' }, canliSw, h('span', { text: 'Son kayıtları izle' })), yenile)),
    h('section', { class: 'panel arac-cubugu' }, seg, onemSec, turSec, h('div', { class: 'search' }, icon('search'), ara),
      h('div', { class: 'tarih-cifti' }, ilk, h('span', { class: 'muted', text: '–' }), son),
      h('button', { class: 'btn', type: 'button', text: 'Temizle', onclick: () => { [onemSec, turSec, ara, ilk, son].forEach((g) => { g.value = ''; }); yukle(false); } })),
    uyarilar, h('section', { class: 'panel' }, h('div', { class: 'panel-head' }, h('h2', {}, 'Kayıtlar', bilgi)), govde, alt));

  function segCiz() {
    temizle(seg).append(...KAYNAK_SEC.map(([k, a]) => h('button', { type: 'button', 'aria-pressed': String(k === kaynak), text: a,
      onclick: () => { kaynak = k; turSec.value = ''; segCiz(); turCiz(); yukle(false); } })));
  }
  function turCiz() {
    temizle(turSec).append(h('option', { value: '', text: kaynak === 'tum' ? 'Tür filtresi için kaynak seçin' : 'Tüm türler' }));
    turSec.disabled = kaynak === 'tum';
    if (turler && kaynak !== 'tum') turSec.append(...Object.entries(turler[kaynak] || {}).filter(([k]) => k).map(([k, a]) => h('option', { value: k, text: a })));
  }
  segCiz();
  const yeniden = () => yukle(false);
  [onemSec, turSec, ilk, son].forEach((g) => g.addEventListener('change', yeniden));
  ara.addEventListener('input', debounce(yeniden, 400));
  yenile.addEventListener('click', yeniden);
  canliSw.addEventListener('click', () => { canli = !canli; canliSw.setAttribute('aria-checked', String(canli)); if (canli) yukle(false); });

  function satir(k) {
    return h('tr', { tabindex: '0', class: 'tiklanir', onclick: () => ayrintiPenceresi(k), onkeydown: (e) => { if (e.key === 'Enter') ayrintiPenceresi(k); } },
      h('td', { class: 'num nowrap', text: tarihSaat(Math.floor(k.zaman)) }), h('td', {}, chip(ONEM, k.onem)), h('td', {}, chip(KAYNAK, k.kaynak)),
      h('td', { class: 'gizle-dar kir', text: k.tur_ad || k.tur }), h('td', { class: 'kir log-ozet', text: k.mesaj.length > 220 ? k.mesaj.slice(0, 220) + '…' : k.mesaj }),
      h('td', { class: 'sag' }, h('button', { class: 'btn sm ghost', type: 'button', 'aria-label': 'Ayrıntı', onclick: (e) => { e.stopPropagation(); ayrintiPenceresi(k); } }, icon('eye'))));
  }

  async function yukle(ekle) {
    if (yukleniyorMu) return;
    yukleniyorMu = true;
    try {
      const v = await api('/api/loglar?' + sorgu({ kaynak, onem: onemSec.value, tur: kaynak === 'tum' ? '' : turSec.value, q: ara.value.trim(), ilk: ilk.value, son: son.value, once: ekle ? sonraki : '' }));
      if (olu) return;
      if (!turler) { turler = v.turler; turCiz(); }
      temizle(uyarilar).append(...Object.entries(v.uyarilar).map(([ad, m]) => h('div', { class: 'alert warn bosluk' }, h('b', { text: `${KAYNAK[ad][0]}: ` }), m)));
      if (!ekle) {
        kayitSayisi = 0;
        temizle(govde);
        if (!v.kayitlar.length) { govde.append(h('div', { class: 'bos-durum' }, h('div', { class: 'ikon' }, icon('file')), h('h3', { text: 'Kayıt yok' }), h('p', { text: 'Bu filtreyle eşleşen log kaydı bulunamadı.' }))); }
        else govde.append(h('table', { class: 'tbl duz' }, h('thead', {}, h('tr', {}, ['Zaman', 'Önem', 'Kaynak'].map((b) => h('th', { text: b })), h('th', { class: 'gizle-dar', text: 'Tür / program' }), h('th', { text: 'Mesaj' }), h('th', {}))),
          h('tbody', {})));
      }
      const tbody = govde.querySelector('tbody');
      if (tbody) v.kayitlar.forEach((k) => tbody.append(satir(k)));
      kayitSayisi += v.kayitlar.length;
      sonraki = v.sonraki;
      bilgi.textContent = `${sayi(kayitSayisi)} kayıt gösteriliyor · güncellendi ${new Date().toLocaleTimeString('tr-TR')}`;
      temizle(alt).append(h('span', { class: 'muted', text: sonraki ? 'Daha eski kayıtlar var.' : (kayitSayisi ? 'Tüm eşleşen kayıtlar gösterildi.' : '') }),
        sonraki ? h('button', { class: 'btn sm', type: 'button', onclick: () => yukle(true) }, icon('down'), 'Daha eski kayıtlar') : '');
    } catch (err) { if (!olu) temizle(govde).append(h('div', { class: 'bos-durum' }, h('p', { text: err.message }))); }
    finally { yukleniyorMu = false; }
  }
  yukle(false);
  const zaman = setInterval(() => { if (canli && !document.hidden && !document.querySelector('dialog[open]')) yukle(false); }, 15000);
  return { destroy() { olu = true; clearInterval(zaman); } };
};
