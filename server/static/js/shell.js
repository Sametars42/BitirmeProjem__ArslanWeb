/* Uygulama iskeleti: yonlendirme, ust cubuk, canli nabiz, bildirimler, komut paleti, kisayollar */
import { $, $$, h, icon, svg, temizle, css, api, toast, depo, once, bip, DURUM, pencere, tarihSaat } from './util.js';
import { hedefFormu, hepsiniTara } from './ortak.js';
import { TANIM, SABIT, atamalar, gosterim, kisayollariKur as kisayolTetikleyici } from './kisayol.js';

const SEKMELER = [
  { r: 'genel', ad: 'Genel Bakış' }, { r: 'hedefler', ad: 'Hedefler' }, { r: 'olaylar', ad: 'Olaylar', sayac: true },
  { r: 'rapor', ad: 'Rapor' }, { r: 'notlar', ad: 'Notlar' }, { r: 'gunluk', ad: 'Günlük' },
  { r: 'sunucu', ad: 'Sunucu' }, { r: 'guvenlik', ad: 'Güvenlik', sayac: 'alarm-sayac' },
];
const BASLIK = { ...Object.fromEntries(SEKMELER.map((s) => [s.r, s.ad])), ayarlar: 'Ayarlar' };
const ASLAN_IKON = "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'><path d='M16 1.5 27.6 5.4Q28.8 5.8 28.8 7V15.4C28.8 22.9 23.6 28 16 30.6 8.4 28 3.2 22.9 3.2 15.4V7Q3.2 5.8 4.4 5.4Z' fill='__R__'/><polygon points='16,4.3 18.5,6.4 21.9,5.3 22.6,8.3 26.1,9.2 24.9,12.3 27.6,14.6 25.2,17 26.6,20.4 22.9,20.9 22.4,24.4 18.9,23.9 16,27.3 16,27.3 13.1,23.9 9.6,24.4 9.1,20.9 5.4,20.4 6.8,17 4.4,14.6 7.1,12.3 5.9,9.2 9.4,8.3 10.1,5.3 13.5,6.4' fill='#fff'/><polygon points='16,10.4 20.3,11.2 22.1,15.9 20.9,19.9 18,22.7 16,23.3 16,23.3 14,22.7 11.1,19.9 9.9,15.9 11.7,11.2' fill='__R__'/><polygon points='11.7,11.2 10.1,9.1 9.6,12.6' fill='__R__'/><polygon points='20.3,11.2 21.9,9.1 22.4,12.6' fill='__R__'/><polygon points='16,11.7 16.9,13.1 16,14.4 15.1,13.1' fill='#fff'/><polygon points='14.6,15.4 11.8,14.3 12.3,16.3 14.2,16.5' fill='#fff'/><polygon points='17.4,15.4 20.2,14.3 19.7,16.3 17.8,16.5' fill='#fff'/><polygon points='13.8,17.7 18.2,17.7 17,19.6 15,19.6' fill='#fff'/><path d='M16 19.6v1.5M13.9 22.1 16 21.1l2.1 1' stroke='#fff' fill='none' stroke-width='.9' stroke-linecap='round' stroke-linejoin='round'/></svg>";
const sayfalar = {};
let gecerli = null;
let sonUyari = null, sonAlarm = null, okunmamis = 0, nabizHata = 0, sonNabiz = null;
export const ONEM = { bilgi: ['Bilgi', ''], dusuk: ['Düşük', 'accent'], orta: ['Orta', 'warn'], yuksek: ['Yüksek', 'bad'], kritik: ['Kritik', 'bad kritik'] };

export function sayfaKaydet(ad, mount) { sayfalar[ad] = mount; }
export const GUVENLIK_SAYFALARI = [
  { r: 'ozet', ad: 'Güvenlik Özeti', ikon: 'shield', ara: 'ozet' },
  { r: 'ipler', ad: 'IP Güvenliği', ikon: 'ban', ara: 'ip engel izin listesi' },
  { r: 'girisler', ad: 'Giriş Denemeleri', ikon: 'key', ara: 'giris basarisiz login' },
  { r: 'olaylar', ad: 'Güvenlik Olayları', ikon: 'list', ara: 'denetim audit islem gecmisi log' },
  { r: 'loglar', ad: 'Log Merkezi', ikon: 'file', ara: 'log merkezi uygulama sistem guvenlik journal syslog auth kayit' },
  { r: 'oturumlar', ad: 'IP ve Oturum Analizi', ikon: 'users', ara: 'oturum session ip analiz aktif sonlandir supheli giris' },
  { r: 'supheli', ad: 'Şüpheli Etkinlikler', ikon: 'eye', ara: 'supheli tespit' },
  { r: 'portlar', ad: 'Port İzleme', ikon: 'plug', ara: 'port tcp udp' },
  { r: 'alarmlar', ad: 'Alarm Yönetimi', ikon: 'bell', ara: 'alarm esik', sayac: true },
  { r: 'yedekler', ad: 'Yedekleme Yönetimi', ikon: 'archive', ara: 'yedek backup' },
  { r: 'hesap', ad: 'Hesap Güvenliği', ikon: 'lock', ara: 'hesap guvenligi 2fa eposta kurtarma kodu dogrulama' },
];
export const SUNUCU_SAYFALARI = [
  { r: 'saglik', ad: 'Sağlık Merkezi', ikon: 'activity', ara: 'saglik cpu ram disk ag uptime load servis aws ec2' },
  { r: 'sunucular', ad: 'Sunucular', ikon: 'server', ara: 'coklu sunucu ajan linux ekle uzak' },
  { r: 'ag', ad: 'Ağ Trafiği Merkezi', ikon: 'network', ara: 'ag trafik network bant genisligi indirme yukleme arayuz' },
];
export const git = (yol) => { location.hash = '#/' + yol; };

/* ---------- Yonlendirici ---------- */
function rota() {
  const [, ad = 'genel', param = ''] = location.hash.split('/');
  return [sayfalar[ad] ? ad : 'genel', decodeURIComponent(param)];
}

let gecerliAd = null;
function yonlendir() {
  const [ad, param] = rota();
  if (ad === gecerliAd && gecerli && gecerli.param) { gecerli.param(param); return; }   // ayni sayfa: yalnizca secim degisti
  gecerliAd = ad;
  if (gecerli && gecerli.destroy) { try { gecerli.destroy(); } catch (e) { /* bos */ } }
  $$('.tabs a').forEach((a) => (a.dataset.r === ad ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current')));
  const kok = temizle($('#icerik'));
  document.title = `${BASLIK[ad]} · Arslan Web`;
  baslikGuncelle();
  gecerli = sayfalar[ad](kok, param) || null;
  window.scrollTo(0, 0);
}

function sekmeleriKur() {
  const nav = $('#sekmeler');
  SEKMELER.forEach((s) => nav.append(h('a', { href: '#/' + s.r, 'data-r': s.r }, s.ad, s.sayac ? h('span', { class: 'sayac', id: s.sayac === true ? 'olay-sayac' : s.sayac, hidden: true }) : null)));
}

/* ---------- Tema ---------- */
function temaUygula(t) {
  document.documentElement.dataset.tema = t;
  depo.yaz('tema', t);
  const b = $('#tema-dugme');
  temizle(b).append(icon(t === 'dark' ? 'sun' : 'moon'));
  b.setAttribute('aria-label', t === 'dark' ? 'Açık temaya geç' : 'Koyu temaya geç');
}
export const temaDegistir = () => temaUygula(document.documentElement.dataset.tema === 'dark' ? 'light' : 'dark');
export const temaAyarla = (t) => {
  if (t === 'sistem') { temaUygula(matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'); depo.yaz('tema', 'sistem'); } else temaUygula(t);
};
export function yogunlukAyarla(y) {
  if (y === 'siki') document.documentElement.dataset.yogunluk = 'siki'; else delete document.documentElement.dataset.yogunluk;
  depo.yaz('yogunluk', y);
}

/* ---------- Canli nabiz, bildirimler ---------- */
export const tarayiciBildirimiAcik = () => 'Notification' in window && Notification.permission === 'granted' && depo.al('tarayici-bildirim', 'kapali') === 'acik';

function baslikGuncelle() {
  const [ad] = rota();
  const n = sonNabiz ? sonNabiz.kesinti : 0;
  document.title = `${n ? `(${n}) ` : ''}${BASLIK[ad]} · Arslan Web`;
  const ikon = $('#favicon');
  if (ikon) {
    const rozet = n ? `<circle cx='23.5' cy='23.5' r='8' fill='#c0302a' stroke='#fff' stroke-width='2'/><text x='23.5' y='27.5' font-size='11' font-weight='700' text-anchor='middle' fill='#fff' font-family='sans-serif'>${Math.min(n, 9)}</text>` : '';
    const svgMetni = ASLAN_IKON.replace(/__R__/g, '#2b44d6').replace('</svg>', rozet + '</svg>');
    ikon.href = 'data:image/svg+xml,' + encodeURIComponent(svgMetni);
  }
}

function yeniUyari(u) {
  const kotu = u.tur === 'kesinti';
  toast(`${u.baslik} — ${u.ayrinti}`, kotu ? 'bad' : 'ok', kotu ? 9000 : 6000);
  bip(u.tur);
  okunmamis += 1;
  zilGuncelle();
  if (tarayiciBildirimiAcik()) {
    try {
      const n = new Notification(u.baslik, { body: u.ayrinti, tag: 'ca-' + u.id });
      n.onclick = () => { window.focus(); location.hash = u.olay_id ? '#/olaylar/' + u.olay_id : '#/olaylar'; n.close(); };
    } catch (e) { /* bildirim gosterilemedi */ }
  }
}

function yeniAlarm(a) {
  const ciddi = a.onem === 'yuksek' || a.onem === 'kritik';
  toast(`Alarm (${(ONEM[a.onem] || ONEM.orta)[0]}) · ${a.baslik} — ${a.ayrinti}`, ciddi ? 'bad' : 'warn', 9000);
  bip('kesinti');
  okunmamis += 1;
  zilGuncelle();
  if (tarayiciBildirimiAcik()) {
    try {
      const n = new Notification('Alarm · ' + a.baslik, { body: a.ayrinti, tag: 'alarm-' + a.id });
      n.onclick = () => { window.focus(); location.hash = '#/guvenlik/alarmlar'; n.close(); };
    } catch (e) { /* bildirim gosterilemedi */ }
  }
}

function zilGuncelle() {
  const r = $('#zil-rozet');
  r.hidden = okunmamis === 0;
  r.textContent = okunmamis > 9 ? '9+' : okunmamis;
}

async function nabizYokla() {
  try {
    const q = [];
    if (sonUyari !== null) q.push(`sonra=${sonUyari}`);
    if (sonAlarm !== null) q.push(`alarm_sonra=${sonAlarm}`);
    const n = await api('/api/nabiz' + (q.length ? '?' + q.join('&') : ''));
    nabizHata = 0;
    const ilk = sonUyari === null;
    sonNabiz = n;
    sonUyari = n.son_uyari;
    sonAlarm = n.alarm_son;
    if (!ilk) { n.uyarilar.forEach(yeniUyari); (n.alarmlar || []).forEach(yeniAlarm); }
    $('#canli').classList.remove('off');
    $('#canli-metin').textContent = `Canlı · ${n.zaman}`;
    $('#baglanti-bandi').hidden = true;
    const s = $('#olay-sayac');
    if (s) { s.hidden = n.acik_olay === 0; s.textContent = n.acik_olay; }
    const as = $('#alarm-sayac');
    if (as) { as.hidden = !n.aktif_alarm; as.textContent = n.aktif_alarm > 99 ? '99+' : n.aktif_alarm; }
    baslikGuncelle();
    document.dispatchEvent(new CustomEvent('nabiz', { detail: { nabiz: n, yeni: ilk ? [] : n.uyarilar } }));
  } catch (e) {
    nabizHata += 1;
    if (nabizHata >= 2) {
      $('#canli').classList.add('off'); $('#canli-metin').textContent = 'Bağlantı yok';
      $('#baglanti-bandi').hidden = false;
    }
  }
}

/* ---------- Acilir menuler ---------- */
let acikMenu = null;
export function menuKapat() { if (acikMenu) { acikMenu.remove(); acikMenu = null; } }
function menuAc(dugme, icerik, sinif = '') {
  if (acikMenu) { menuKapat(); return; }
  const m = h('div', { class: 'pop ' + sinif, role: 'menu' }, icerik);
  $('#katman').append(m);
  const r = dugme.getBoundingClientRect();
  css(m, { top: r.bottom + 8 + 'px', left: Math.max(8, Math.min(window.innerWidth - m.offsetWidth - 8, r.right - m.offsetWidth)) + 'px' });
  acikMenu = m;
  const ilk = $('button, a', m); if (ilk) ilk.focus();
}
const menuOge = (ikon, metin, fn, ek) => h('button', { class: 'pop-item', type: 'button', role: 'menuitem', onclick: () => { menuKapat(); fn(); } }, icon(ikon), metin, ek || null);

async function zilMenusu() {
  const dugme = $('#zil');
  okunmamis = 0; zilGuncelle();
  let liste = [], alarmlar = [];
  try { liste = (await api('/api/ozet')).uyarilar; } catch (e) { /* bos */ }
  try { alarmlar = (await api('/api/guvenlik/alarmlar?durum=aktif')).kayitlar.slice(0, 5); } catch (e) { /* bos */ }
  const alarmBolumu = alarmlar.length ? [h('div', { class: 'pop-bas', text: 'Aktif alarmlar' }),
    alarmlar.map((a) => h('a', { class: 'zil-oge', href: '#/guvenlik/alarmlar', onclick: menuKapat },
      h('span', { class: 'ikon ' + ((a.onem === 'yuksek' || a.onem === 'kritik') ? 'bad' : 'warn') }, icon('bell')),
      h('span', {}, h('b', { text: a.baslik }), h('small', { text: `${(ONEM[a.onem] || ONEM.orta)[0]} · ${once(a.olusma)}` })))),
    h('div', { class: 'pop-ayrac' })] : [];
  menuAc(dugme, [...alarmBolumu, h('div', { class: 'pop-bas', text: 'Son uyarılar' }),
    liste.length ? liste.map((u) => h('a', { class: 'zil-oge', href: u.olay_id ? '#/olaylar/' + u.olay_id : '#/olaylar', onclick: menuKapat },
      h('span', { class: 'ikon ' + (u.tur === 'kesinti' ? 'bad' : 'ok') }, icon(u.tur === 'kesinti' ? 'alert' : 'check')),
      h('span', {}, h('b', { text: u.baslik }), h('small', { text: `${u.ayrinti} · ${once(u.zaman)}` }))))
      : h('div', { class: 'bos-durum' }, h('p', { text: 'Henüz uyarı yok.' }))], 'zil-liste');
}

function kullaniciMenusu() {
  menuAc($('#kullanici-dugme'), [
    h('div', { class: 'pop-bas', text: ($('meta[name="kullanici"]') || {}).content || 'Yönetici' }),
    menuOge('sliders', 'Ayarlar', () => git('ayarlar')),
    menuOge('lock', 'Hesap güvenliği', () => git('guvenlik/hesap')),
    menuOge('keyboard', 'Klavye kısayolları', kisayolYardimi),
    h('div', { class: 'pop-ayrac' }),
    menuOge('logout', 'Çıkış yap', cikis),
  ]);
}

async function cikis() {
  try { await fetch('/logout', { method: 'POST', credentials: 'same-origin', headers: { 'X-CSRF-Token': $('meta[name="csrf-token"]').content, 'X-Requested-With': 'fetch' } }); } catch (e) { /* bos */ }
  location.href = '/login';
}

/* ---------- Komut paleti ---------- */
let paletAcik = false;
let hedefOnbellek = { t: 0, liste: [] };

async function paletHedefleri() {
  if (Date.now() - hedefOnbellek.t < 30000) return hedefOnbellek.liste;
  try { hedefOnbellek = { t: Date.now(), liste: (await api('/api/hedefler')).hedefler }; } catch (e) { /* bos */ }
  return hedefOnbellek.liste;
}

export async function paletAc() {
  if (paletAcik) return;
  paletAcik = true;
  menuKapat();
  const hedefler = await paletHedefleri();
  const komutlar = [
    ...SEKMELER.map((s) => ({ ad: s.ad + ' sayfasına git', ikon: 'chevron', ek: 'Sayfa', ara: s.ad, calistir: () => git(s.r) })),
    ...SUNUCU_SAYFALARI.map((s) => ({ ad: s.ad, ikon: s.ikon, ek: 'Sunucu', ara: `${s.ad} sunucu ${s.ara || ''}`, calistir: () => git('sunucu/' + s.r) })),
    ...GUVENLIK_SAYFALARI.map((s) => ({ ad: s.ad, ikon: s.ikon, ek: 'Güvenlik', ara: `${s.ad} guvenlik ${s.ara || ''}`, calistir: () => git('guvenlik/' + s.r) })),
    { ad: 'Şimdi yedek al', ikon: 'archive', ek: 'Eylem', ara: 'yedek yedekle backup', calistir: () => git('guvenlik/yedekler') },
    { ad: 'Ayarlar', ikon: 'sliders', ek: 'Sayfa', ara: 'ayarlar tercihler', calistir: () => git('ayarlar') },
    { ad: 'Yeni hedef ekle', ikon: 'plus', ek: 'Eylem', ara: 'ekle yeni hedef sunucu', calistir: () => hedefFormu(null, () => document.dispatchEvent(new CustomEvent('veri-degisti'))) },
    { ad: 'Tüm hedefleri şimdi tara', ikon: 'zap', ek: 'Eylem', ara: 'tara kontrol et', calistir: () => hepsiniTara(null, () => document.dispatchEvent(new CustomEvent('veri-degisti'))) },
    { ad: 'SLA raporunu CSV indir', ikon: 'download', ek: 'Eylem', ara: 'csv indir rapor sla', calistir: () => { location.href = '/export'; } },
    { ad: 'Temayı değiştir', ikon: 'moon', ek: 'Eylem', ara: 'tema koyu açık', calistir: temaDegistir },
    { ad: 'Klavye kısayollarını göster', ikon: 'keyboard', ek: 'Yardım', ara: 'kisayol yardim', calistir: kisayolYardimi },
    { ad: 'Çıkış yap', ikon: 'logout', ek: 'Hesap', ara: 'cikis oturum', calistir: cikis },
    ...hedefler.map((x) => ({ ad: x.ad, ikon: 'server', ek: `${x.adres}:${x.port}`, ara: `${x.ad} ${x.adres} hedef`, calistir: () => git('hedefler/' + x.id) })),
  ];
  const girdi = h('input', { type: 'text', placeholder: 'Sayfa, hedef veya komut ara…', 'aria-label': 'Komut ara', autocomplete: 'off', spellcheck: 'false' });
  const liste = h('div', { class: 'palet-liste', role: 'listbox' });
  let secili = 0, gorunen = [];
  const perde = h('div', { class: 'perde', onclick: kapat });
  const kutu = h('div', { class: 'palet', role: 'dialog', 'aria-label': 'Komut paleti' },
    h('div', { class: 'palet-girdi' }, icon('search'), girdi), liste,
    h('div', { class: 'palet-alt' }, h('span', {}, h('kbd', { text: '↑↓' }), ' seç'), h('span', {}, h('kbd', { text: 'Enter' }), ' çalıştır'), h('span', {}, h('kbd', { text: 'Esc' }), ' kapat')));
  function kapat() { perde.remove(); kutu.remove(); paletAcik = false; document.removeEventListener('keydown', tus, true); }
  function ciz() {
    const q = girdi.value.trim().toLocaleLowerCase('tr');
    gorunen = komutlar.filter((k) => !q || `${k.ad} ${k.ara}`.toLocaleLowerCase('tr').includes(q)).slice(0, 40);
    secili = Math.min(secili, Math.max(0, gorunen.length - 1));
    temizle(liste);
    if (!gorunen.length) liste.append(h('div', { class: 'bos-durum' }, h('p', { text: 'Sonuç bulunamadı.' })));
    gorunen.forEach((k, i) => liste.append(h('button', { class: 'pop-item', type: 'button', role: 'option', 'aria-selected': String(i === secili),
      onclick: () => { kapat(); k.calistir(); }, onmousemove: () => { if (secili !== i) { secili = i; ciz(); } } }, icon(k.ikon), k.ad, h('small', { text: k.ek }))));
    const s = $('[aria-selected="true"]', liste); if (s) s.scrollIntoView({ block: 'nearest' });
  }
  function tus(e) {
    if (e.key === 'Escape') { e.preventDefault(); kapat(); }
    else if (e.key === 'ArrowDown') { e.preventDefault(); secili = Math.min(gorunen.length - 1, secili + 1); ciz(); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); secili = Math.max(0, secili - 1); ciz(); }
    else if (e.key === 'Enter') { e.preventDefault(); const k = gorunen[secili]; if (k) { kapat(); k.calistir(); } }
  }
  girdi.addEventListener('input', () => { secili = 0; ciz(); });
  document.addEventListener('keydown', tus, true);
  $('#katman').append(perde, kutu);
  ciz(); girdi.focus();
}

/* ---------- Kisayollar ---------- */
export function kisayolYardimi() {
  const harita = atamalar();
  const d = pencere([h('h2', { text: 'Klavye kısayolları' }), h('p', { class: 'muted', text: 'Fareye dokunmadan hızlıca gezinin. Kısayolları Ayarlar sayfasından değiştirebilirsiniz.' }),
    h('div', { class: 'kisayol-liste' }, [...TANIM.map((t) => [t.ad, gosterim(harita[t.id])]), ...SABIT.map(([k, a]) => [a, k])].flatMap(([a, k]) => [h('span', { text: a }), h('kbd', { text: k })])),
    h('div', { class: 'pencere-alt' }, h('a', { class: 'btn', href: '#/ayarlar', text: 'Değiştir', onclick: () => d.close() }), h('button', { class: 'btn primary', type: 'button', text: 'Tamam', onclick: () => d.close() }))]);
}

function kisayollariKur() {
  const yeniHedef = () => hedefFormu(null, () => document.dispatchEvent(new CustomEvent('veri-degisti')));
  kisayolTetikleyici({ palet: paletAc, palet2: paletAc, yardim: kisayolYardimi, yeni: yeniHedef, tema: temaDegistir,
    ...Object.fromEntries(TANIM.filter((t) => t.id.startsWith('git:')).map((t) => [t.id, () => git(t.id.slice(4))])) },
  () => !!$('dialog[open]') || paletAcik);
  document.addEventListener('click', (e) => { if (acikMenu && !acikMenu.contains(e.target) && !e.target.closest('#zil, #kullanici-dugme')) menuKapat(); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') menuKapat(); });
}

/* ---------- Baslat ---------- */
export function baslat() {
  sekmeleriKur();
  const kayitli = depo.al('tema', 'sistem');
  temaUygula(document.documentElement.dataset.tema || 'light');
  if (kayitli === 'sistem') depo.yaz('tema', 'sistem');
  const ad = (($('meta[name="kullanici"]') || {}).content || 'A');
  $('#kullanici-dugme').textContent = ad.slice(0, 1);
  $('#tema-dugme').addEventListener('click', temaDegistir);
  $('#palet-ac').addEventListener('click', paletAc);
  $('#zil').addEventListener('click', zilMenusu);
  $('#kullanici-dugme').addEventListener('click', kullaniciMenusu);
  kisayollariKur();
  window.addEventListener('hashchange', () => { menuKapat(); yonlendir(); });
  yonlendir();
  nabizYokla();
  setInterval(() => { if (!document.hidden) nabizYokla(); }, 5000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) nabizYokla(); });
}
