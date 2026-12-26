/* Ozellestirilebilir klavye kisayollari: tanimlar, kalici saklama (tarayici), cakisma denetimi, kayit arayuzu, tetikleyici */
import { h, depo, toast, onayla } from './util.js';

const KAPALI_DEPO = 'kisayollar';
const GEZINME = [['genel', 'Genel Bakış', 'b'], ['hedefler', 'Hedefler', 'h'], ['olaylar', 'Olaylar', 'o'], ['rapor', 'Rapor', 'r'], ['notlar', 'Notlar', 'n'],
  ['gunluk', 'Günlük', 'l'], ['sunucu', 'Sunucu', 's'], ['guvenlik', 'Güvenlik', 'g'], ['ayarlar', 'Ayarlar', 'a']];
export const TANIM = [
  { id: 'palet', ad: 'Komut paleti', varsayilan: 'Ctrl+k', grup: 'Genel' },
  { id: 'palet2', ad: 'Komut paleti (alternatif)', varsayilan: '/', grup: 'Genel' },
  { id: 'yardim', ad: 'Kısayol yardımı', varsayilan: '?', grup: 'Genel' },
  { id: 'yeni', ad: 'Yeni hedef ekle', varsayilan: 'n', grup: 'Genel' },
  { id: 'tema', ad: 'Temayı değiştir', varsayilan: 't', grup: 'Genel' },
  ...GEZINME.map(([s, ad, k]) => ({ id: 'git:' + s, ad, varsayilan: 'g ' + k, grup: 'Sayfaya git' })),
];
export const SABIT = [['Esc', 'Pencereyi / çekmeceyi / paleti kapat']];

let onbellek = null;
function oku() {
  if (onbellek) return onbellek;
  let ozel = {};
  try { const v = JSON.parse(depo.al(KAPALI_DEPO, '{}')); if (v && typeof v === 'object') ozel = v; } catch (e) { /* bozuk kayit: varsayilanlar */ }
  onbellek = Object.fromEntries(TANIM.map((t) => [t.id, typeof ozel[t.id] === 'string' && ozel[t.id] ? ozel[t.id] : t.varsayilan]));
  return onbellek;
}
function yaz(harita) {
  const ozel = {};
  TANIM.forEach((t) => { if (harita[t.id] !== t.varsayilan) ozel[t.id] = harita[t.id]; });
  if (Object.keys(ozel).length) depo.yaz(KAPALI_DEPO, JSON.stringify(ozel)); else { try { localStorage.removeItem(KAPALI_DEPO); } catch (e) { /* depolama yok */ } }
  onbellek = null;
}
window.addEventListener('storage', (e) => { if (e.key === KAPALI_DEPO) onbellek = null; });
export const atamalar = () => ({ ...oku() });

/* ---------- Tus birlesimi: "Ctrl+k", "Alt+Shift+n", "?" ; dizi: "g b" ---------- */
const SADECE_DEGISTIRICI = ['Control', 'Shift', 'Alt', 'Meta', 'AltGraph', 'Dead', 'CapsLock', 'Process', 'Unidentified'];
const harfMi = (k) => /^\p{L}$/u.test(k);
export function birlesim(e) {
  const k = e.key;
  if (!k || SADECE_DEGISTIRICI.includes(k)) return null;
  const anahtar = k === ' ' ? 'Space' : k.length === 1 ? k.toLocaleLowerCase('tr') : k;
  const m = [];
  if (e.ctrlKey || e.metaKey) m.push('Ctrl');
  if (e.altKey) m.push('Alt');
  if (e.shiftKey && (k.length > 1 || harfMi(k))) m.push('Shift');   // simgelerde (?, /) Shift karakterin kendisinde gizlidir
  return [...m, anahtar].join('+');
}
const adimlar = (c) => c.split(' ');
export function gosterim(c) {
  const bas = (a) => a.split('+').map((p) => (p.length === 1 ? p.toLocaleUpperCase('tr') : p === 'Space' ? 'Boşluk' : p)).join(' + ');
  return adimlar(c).map(bas).join('  sonra  ');
}

/* Tarayicinin onemli kisayollarini ve normal gezinmeyi bozacak atamalari reddeder */
const CTRL_AYRILMIS = new Set([...'cvxazyspfdhjuotwnrleqb0123456789'].concat(['tab', 'pageup', 'pagedown']));
export function yasakNedeni(c) {
  const a = adimlar(c);
  if (a.length > 2) return 'En fazla iki tuşluk dizi atanabilir.';
  if (a.length === 2) return a.every((x) => /^\P{C}$/u.test(x) && !x.includes('+') && x !== 'Space') ? '' : 'Dizilerde yalnızca düz harf, rakam ya da simge tuşları kullanılabilir.';
  const parcalar = c.split('+');
  const anahtar = c.endsWith('++') ? '+' : parcalar[parcalar.length - 1];
  if (anahtar === '+' ) return '“+” tuşu atanamaz.';
  const mod = c.endsWith('++') ? parcalar.slice(0, -2) : parcalar.slice(0, -1);
  const ctrl = mod.includes('Ctrl'), alt = mod.includes('Alt'), shift = mod.includes('Shift');
  const k = anahtar.toLocaleLowerCase('tr');
  if (anahtar === 'Escape') return 'Esc tuşu pencereleri kapatmaya ayrılmıştır.';
  if (ctrl && alt) return 'Ctrl+Alt birlesimi AltGr ile karışır (Türkçe klavyede @, €, { gibi karakterler); başka bir birleşim seçin.';
  if (/^F\d+$/.test(anahtar)) return 'Fonksiyon tuşları tarayıcıya aittir (yenile, tam ekran, geliştirici araçları…).';
  if (ctrl && shift) return 'Ctrl+Shift birleşimleri tarayıcı kısayollarıyla çakışır (sekme geri aç, geliştirici araçları…).';
  if (ctrl && CTRL_AYRILMIS.has(k)) return `Ctrl+${k.toLocaleUpperCase('tr')} tarayıcının önemli bir kısayoludur (kopyala, yapıştır, sekme, yenile, adres çubuğu…).`;
  if (alt && (['arrowleft', 'arrowright', 'home', 'tab'].includes(k) || ['f', 'e', 'd'].includes(k))) return 'Bu Alt birleşimi tarayıcı menüsüne ya da gezinmeye aittir.';
  if (!ctrl && !alt) {
    if (anahtar.length > 1) return 'Enter, ok tuşları, Tab gibi tuşlar tek başına atanamaz; Ctrl ya da Alt ile birlikte kullanın.';
    if (anahtar === 'Space' || anahtar === ' ') return 'Boşluk tuşu tek başına atanamaz.';
  }
  if (anahtar.length > 1 && ['Tab', 'PageUp', 'PageDown', 'Backspace', 'Delete'].includes(anahtar)) return `${anahtar} tuşu atanamaz.`;
  return '';
}

/* Ayni birlesim ya da biri digerinin basi olan diziler (ornek: "g" ile "g b") cakisir */
export function cakisan(id, c, harita = oku()) {
  const a = adimlar(c);
  for (const t of TANIM) {
    if (t.id === id) continue;
    const b = adimlar(harita[t.id]), n = Math.min(a.length, b.length);
    if (a.slice(0, n).join(' ') === b.slice(0, n).join(' ')) return t;
  }
  return null;
}

export function ata(id, c) {
  const harita = oku();
  const sorun = yasakNedeni(c);
  if (sorun) return { ok: false, mesaj: sorun };
  const diger = cakisan(id, c, harita);
  if (diger) return { ok: false, mesaj: `“${gosterim(c)}” zaten “${diger.ad}” işlemine atanmış. Önce onu değiştirin.` };
  yaz({ ...harita, [id]: c });
  return { ok: true };
}
export const varsayilanaDon = () => yaz(Object.fromEntries(TANIM.map((t) => [t.id, t.varsayilan])));

/* ---------- Tetikleyici ---------- */
let kayitModu = false;
const YAZI_ALANI = 'input, textarea, select, [contenteditable=""], [contenteditable="true"]';

/* eylemler: {id: islev}; engelle(): palet / pencere aciksa true */
export function kisayollariKur(eylemler, engelle) {
  let tampon = [], zaman = 0;
  document.addEventListener('keydown', (e) => {
    if (kayitModu || e.isComposing || e.repeat) return;
    if (e.getModifierState && e.getModifierState('AltGraph')) return;
    if (e.ctrlKey && e.altKey) return;                                  // Windows'ta AltGr = Ctrl+Alt
    const c = birlesim(e);
    if (!c || c === 'Escape') { tampon = []; return; }
    const t = e.target;
    const alan = t && t.closest && t.closest(YAZI_ALANI);
    if (alan && !(e.ctrlKey || e.metaKey)) { tampon = []; return; }     // yazarken yalnizca Ctrl'li birlesimler
    if (engelle()) { tampon = []; return; }
    const simdi = Date.now();
    tampon = simdi - zaman < 1200 ? [...tampon, c] : [c];
    zaman = simdi;
    const harita = oku();
    for (let deneme = 0; deneme < 2; deneme++) {
      const dizi = tampon.join(' ');
      const tam = TANIM.find((x) => harita[x.id] === dizi);
      if (tam) { tampon = []; if (eylemler[tam.id]) { e.preventDefault(); eylemler[tam.id](); } return; }
      if (TANIM.some((x) => harita[x.id].startsWith(dizi + ' '))) return;   // dizinin devami bekleniyor
      if (tampon.length === 1) break;
      tampon = [c];                                                          // yanlis devam: bu tustan yeniden basla
    }
    tampon = [];
  });
}

/* ---------- Ayarlar sayfasi paneli ---------- */
export function kisayolPaneli() {
  const govde = h('div', { class: 'panel-body flush' });
  const uyari = h('div', { class: 'alert bad', role: 'alert', hidden: true });
  const panel = h('section', { class: 'panel' },
    h('div', { class: 'panel-head' }, h('h2', { text: 'Klavye kısayolları' }),
      h('button', { class: 'btn sm', type: 'button', text: 'Varsayılana dön', onclick: async () => {
        if (!(await onayla({ baslik: 'Varsayılan kısayollar', metin: 'Tüm kısayollar varsayılan değerlerine döndürülecek.', buton: 'Varsayılana dön' }))) return;
        varsayilanaDon(); ciz(); toast('Kısayollar varsayılana döndürüldü.');
      } })),
    h('div', { class: 'panel-body' }, h('p', { class: 'muted', text: 'Bir işlemin “Değiştir” düğmesine basın, ardından yeni tuş birleşimine basın (Ctrl, Alt, Shift desteklenir). Düz tuşlar iki tuşluk dizi olabilir (ör. G sonra B). Yazı alanlarında yazarken tek tuşlu kısayollar çalışmaz. Tercihler bu tarayıcıda kalıcı saklanır.' }), uyari),
    govde);

  function ciz() {
    const harita = oku();
    govde.replaceChildren(...TANIM.map((t, i) => {
      const durum = h('small', { class: 'muted', text: i === 0 || TANIM[i - 1].grup !== t.grup ? t.grup : t.grup });
      const kbd = h('kbd', { text: gosterim(harita[t.id]) });
      const dugme = h('button', { class: 'btn sm', type: 'button', text: 'Değiştir' });
      dugme.addEventListener('click', () => kayit(t, kbd, dugme));
      return h('div', { class: 'ayar-satir' }, h('div', {}, h('b', { text: t.ad }), durum),
        h('div', { class: 'actions' }, kbd, harita[t.id] !== t.varsayilan ? h('small', { class: 'muted', text: `varsayılan: ${gosterim(t.varsayilan)}` }) : '', dugme));
    }), ...SABIT.map(([k, a]) => h('div', { class: 'ayar-satir' }, h('div', {}, h('b', { text: a }), h('small', { class: 'muted', text: 'Sabit' })), h('kbd', { text: k }))));
  }

  function kayit(t, kbd, dugme) {
    if (kayitModu) return;
    kayitModu = true; uyari.hidden = true;
    const onceki = kbd.textContent;
    let dizi = [], sayac;
    kbd.textContent = 'Tuşlara basın…'; dugme.textContent = 'Vazgeç';
    const bitir = () => { clearTimeout(sayac); document.removeEventListener('keydown', dinle, true); kayitModu = false; };
    const iptal = () => { bitir(); kbd.textContent = onceki; dugme.textContent = 'Değiştir'; dugme.onclick = null; ciz(); };
    const tamam = () => {
      bitir();
      const sonuc = ata(t.id, dizi.join(' '));
      if (!sonuc.ok) { uyari.textContent = sonuc.mesaj; uyari.hidden = false; toast(sonuc.mesaj, 'warn', 6000); }
      else toast(`“${t.ad}” kısayolu ${gosterim(dizi.join(' '))} olarak ayarlandı.`);
      ciz();
    };
    function dinle(e) {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); iptal(); return; }
      if (e.target === dugme && (e.key === 'Enter' || e.key === ' ') && !dizi.length) return;   // klavye ile "Vazgeç"e basmak
      const c = birlesim(e);
      if (!c) return;
      e.preventDefault(); e.stopPropagation();
      clearTimeout(sayac);
      dizi.push(c);
      const duz = !c.includes('+') && c.length === 1;
      if (dizi.length === 2 || !duz) { kbd.textContent = gosterim(dizi.join(' ')); tamam(); return; }
      kbd.textContent = gosterim(dizi.join(' ')) + ' … (devamı için tuşa basın)';
      sayac = setTimeout(tamam, 1200);
    }
    document.addEventListener('keydown', dinle, true);
    dugme.onclick = (ev) => { ev.stopImmediatePropagation(); iptal(); };
  }
  ciz();
  return panel;
}
