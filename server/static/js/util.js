/* Ortak yardimcilar: DOM, bicimlendirme, API, bildirim, onay penceresi */
export const $ = (s, r = document) => r.querySelector(s);
export const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const SVG = 'http://www.w3.org/2000/svg';

export function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === 'text') el.textContent = v;
    else if (k === 'class') el.className = v;
    else if (k === 'value') el.value = v;
    else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? '' : v);
  }
  ekle(el, kids);
  return el;
}

export function ekle(el, kids) {
  for (const k of kids.flat(Infinity)) {
    if (k === null || k === undefined || k === false) continue;
    el.append(k.nodeType ? k : document.createTextNode(String(k)));
  }
  return el;
}

export function svg(tag, attrs, ...kids) {
  const el = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs || {})) if (v !== null && v !== undefined) el.setAttribute(k, v);
  ekle(el, kids);
  return el;
}

export function icon(ad, sinif) {
  const s = svg('svg', { class: 'i' + (sinif ? ' ' + sinif : ''), 'aria-hidden': 'true' });
  s.append(svg('use', { href: '#i-' + ad }));
  return s;
}

export function temizle(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
export function css(el, o) { for (const [k, v] of Object.entries(o)) el.style.setProperty(k, v); return el; }

/* ---------- Depolama ---------- */
export const depo = {
  al(k, varsayilan = null) { try { const v = localStorage.getItem(k); return v === null ? varsayilan : v; } catch (e) { return varsayilan; } },
  yaz(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* depolama yok */ } },
};

/* ---------- Bicimlendirme (Turkiye saati) ---------- */
const TARIH = new Intl.DateTimeFormat('tr-TR', { timeZone: 'Europe/Istanbul', day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
const SAAT = new Intl.DateTimeFormat('tr-TR', { timeZone: 'Europe/Istanbul', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
const SAAT_DK = new Intl.DateTimeFormat('tr-TR', { timeZone: 'Europe/Istanbul', hour: '2-digit', minute: '2-digit', hour12: false });
const GUN = new Intl.DateTimeFormat('tr-TR', { timeZone: 'Europe/Istanbul', day: '2-digit', month: 'short' });
export const tarihSaat = (s) => TARIH.format(new Date(s * 1000));
export const saat = (s) => SAAT.format(new Date(s * 1000));
export const saatDk = (s) => SAAT_DK.format(new Date(s * 1000));
export const gunAy = (s) => GUN.format(new Date(s * 1000));
export const sayi = (n, d = 0) => Number(n).toLocaleString('tr-TR', { minimumFractionDigits: d, maximumFractionDigits: d });
export const yuzde = (n) => (n === null || n === undefined ? '—' : '%' + sayi(n, n >= 99.995 || n === 0 ? 0 : 2));

export function sure(sn) {
  sn = Math.max(0, Math.floor(sn));
  const g = Math.floor(sn / 86400), sa = Math.floor((sn % 86400) / 3600), dk = Math.floor((sn % 3600) / 60), s = sn % 60;
  if (g) return `${g} gün ${sa} sa`;
  if (sa) return `${sa} sa ${dk} dk`;
  if (dk) return `${dk} dk ${s} sn`;
  return `${s} sn`;
}

export function once(epoch) {
  const sn = Math.floor(Date.now() / 1000 - epoch);
  if (sn < 45) return 'az önce';
  if (sn < 3600) return `${Math.round(sn / 60)} dk önce`;
  if (sn < 86400) return `${Math.floor(sn / 3600)} sa önce`;
  return `${Math.floor(sn / 86400)} gün önce`;
}

export const DURUM = {
  calisiyor: { etiket: 'Çalışıyor', sinif: 'ok', ikon: 'check' },
  kesinti: { etiket: 'Erişilemiyor', sinif: 'bad', ikon: 'x' },
  dogrulaniyor: { etiket: 'Doğrulanıyor', sinif: 'warn', ikon: 'clock' },
  olculuyor: { etiket: 'Ölçülüyor', sinif: '', ikon: 'clock' },
};
export const durumChip = (d) => { const b = DURUM[d] || DURUM.olculuyor; return h('span', { class: 'chip ' + b.sinif }, icon(b.ikon), b.etiket); };

/* ---------- API ---------- */
const csrf = () => ($('meta[name="csrf-token"]') || {}).content || '';
export class ApiHata extends Error { constructor(m, kod) { super(m); this.kod = kod; } }

export async function api(url, { yontem = 'GET', govde } = {}) {
  const secenek = { method: yontem, credentials: 'same-origin', headers: { Accept: 'application/json' }, cache: 'no-store' };
  if (yontem !== 'GET') secenek.headers['X-CSRF-Token'] = csrf();
  if (govde !== undefined) { secenek.headers['Content-Type'] = 'application/json'; secenek.body = JSON.stringify(govde); }
  let r;
  try { r = await fetch(url, secenek); } catch (e) { throw new ApiHata('Sunucuya ulaşılamadı. Bağlantınızı kontrol edin.', 0); }
  if (r.status === 401) { location.href = '/login'; throw new ApiHata('Oturum süresi doldu.', 401); }
  let j = {};
  try { j = await r.json(); } catch (e) { /* govde yok */ }
  if (!r.ok) throw new ApiHata(j.hata || 'İşlem tamamlanamadı.', r.status);
  return j;
}

/* ---------- Bildirim kutusu ---------- */
export function toast(mesaj, tur = 'ok', sure = 4200) {
  const kutu = $('#toasts');
  const t = h('div', { class: 'toast ' + tur }, icon(tur === 'bad' ? 'x' : tur === 'warn' ? 'alert' : 'check'), h('span', { text: mesaj }));
  kutu.append(t);
  setTimeout(() => t.remove(), tur === 'bad' ? Math.max(sure, 6500) : sure);
}

/* ---------- Pencereler ---------- */
export function pencere(icerik) {
  const d = h('dialog', { class: 'pencere' }, h('div', { class: 'pencere-ic' }, icerik));
  d.addEventListener('click', (e) => { if (e.target === d) d.close(); });
  d.addEventListener('close', () => d.remove());
  $('#katman').append(d);
  d.showModal();
  return d;
}

export function onayla({ baslik, metin, buton = 'Onayla', tehlike = false }) {
  return new Promise((coz) => {
    let sonuc = false;
    const d = pencere([
      h('h2', { text: baslik }), h('p', { class: 'muted', text: metin }),
      h('div', { class: 'pencere-alt' },
        h('button', { class: 'btn', type: 'button', onclick: () => d.close(), text: 'Vazgeç' }),
        h('button', { class: 'btn ' + (tehlike ? 'danger-solid' : 'primary'), type: 'button', text: buton, onclick: () => { sonuc = true; d.close(); } })),
    ]);
    d.addEventListener('close', () => coz(sonuc));
  });
}

export function debounce(fn, ms = 250) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }

/* ---------- Sesler (bildirim sesi) ---------- */
let ac = null;
export function bip(tur) {
  if (depo.al('ses', 'acik') !== 'acik') return;
  try {
    const C = window.AudioContext || window.webkitAudioContext;
    if (!C) return;
    ac = ac || new C();
    if (ac.state === 'suspended') ac.resume();
    const notalar = tur === 'kurtarma' ? [[660, 0], [880, 0.14]] : [[520, 0], [390, 0.18], [520, 0.36]];
    notalar.forEach(([f, gecikme]) => {
      const t = ac.currentTime + gecikme, o = ac.createOscillator(), g = ac.createGain();
      o.type = 'sine'; o.frequency.value = f;
      g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(0.18, t + 0.02); g.gain.exponentialRampToValueAtTime(0.0001, t + 0.28);
      o.connect(g); g.connect(ac.destination); o.start(t); o.stop(t + 0.3);
    });
  } catch (e) { /* ses calinamadi */ }
}

/* Her buton tiklamasinda kisa "tik" sesi (Ayarlar'daki ses secenegine uyar) */
export function tikSesi() {
  if (depo.al('ses', 'acik') !== 'acik') return;
  try {
    const C = window.AudioContext || window.webkitAudioContext;
    if (!C) return;
    ac = ac || new C();
    if (ac.state === 'suspended') ac.resume();
    const t = ac.currentTime, o = ac.createOscillator(), g = ac.createGain();
    o.type = 'square';
    o.frequency.setValueAtTime(1500, t); o.frequency.exponentialRampToValueAtTime(420, t + 0.03);
    g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(0.07, t + 0.004); g.gain.exponentialRampToValueAtTime(0.0001, t + 0.05);
    o.connect(g); g.connect(ac.destination); o.start(t); o.stop(t + 0.06);
  } catch (e) { /* ses calinamadi */ }
}
