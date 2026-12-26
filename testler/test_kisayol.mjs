// Klavye kisayollari mantigi testi (Node): node testler/test_kisayol.mjs
import assert from 'node:assert/strict';
import { fileURLToPath, pathToFileURL } from 'node:url';
import path from 'node:path';

const depolama = new Map();
globalThis.localStorage = { getItem: (k) => (depolama.has(k) ? depolama.get(k) : null), setItem: (k, v) => depolama.set(k, String(v)), removeItem: (k) => depolama.delete(k) };
const dinleyiciler = [];
globalThis.window = { addEventListener() {} };
globalThis.document = { addEventListener: (t, f) => { if (t === 'keydown') dinleyiciler.push(f); }, removeEventListener() {}, querySelector: () => null };
const kok = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../server/static/js');
const K = await import(pathToFileURL(path.join(kok, 'kisayol.js')).href);

const olay = (key, o = {}, hedef = { closest: () => null }) => ({ key, ctrlKey: false, altKey: false, shiftKey: false, metaKey: false, repeat: false, isComposing: false,
  target: hedef, getModifierState: () => false, _durdu: false, preventDefault() { this._durdu = true; }, ...o });
let adet = 0; const t = async (ad, f) => { await f(); adet++; console.log('OK    ', ad); };

await t('birlesim: harf, simge, Shift, Turkce karakterler', () => {
  assert.equal(K.birlesim(olay('k', { ctrlKey: true })), 'Ctrl+k');
  assert.equal(K.birlesim(olay('K', { ctrlKey: true, shiftKey: true })), 'Ctrl+Shift+k');
  assert.equal(K.birlesim(olay('?', { shiftKey: true })), '?');          // simge: Shift karakterin icinde
  assert.equal(K.birlesim(olay('/', { shiftKey: true })), '/');          // TR klavyede / = Shift+7
  assert.equal(K.birlesim(olay('ı')), 'ı'); assert.equal(K.birlesim(olay('I', { shiftKey: true })), 'Shift+ı'); assert.notEqual(K.birlesim(olay('i')), K.birlesim(olay('ı')));
  assert.equal(K.birlesim(olay('Control')), null); assert.equal(K.birlesim(olay('Shift')), null); assert.equal(K.birlesim(olay('Dead')), null);
  assert.equal(K.birlesim(olay('ArrowUp', { altKey: true })), 'Alt+ArrowUp');
  assert.equal(K.gosterim('g b'), 'G  sonra  B'); assert.equal(K.gosterim('Ctrl+k'), 'Ctrl + K');
});
await t('varsayilanlar mevcut kisayollarla ayni', () => {
  const a = K.atamalar();
  assert.equal(a.palet, 'Ctrl+k'); assert.equal(a.palet2, '/'); assert.equal(a.yardim, '?'); assert.equal(a.yeni, 'n'); assert.equal(a.tema, 't');
  assert.deepEqual(['b', 'h', 'o', 'r', 'n', 'l', 's', 'g', 'a'].map((k) => a['git:' + { b: 'genel', h: 'hedefler', o: 'olaylar', r: 'rapor', n: 'notlar', l: 'gunluk', s: 'sunucu', g: 'guvenlik', a: 'ayarlar' }[k]]), ['b', 'h', 'o', 'r', 'n', 'l', 's', 'g', 'a'].map((k) => 'g ' + k));
});
await t('yasakli (tarayici) birlesimler reddedilir, gecerliler kabul edilir', () => {
  for (const c of ['Ctrl+t', 'Ctrl+w', 'Ctrl+r', 'Ctrl+l', 'Ctrl+c', 'Ctrl+v', 'Ctrl+1', 'Ctrl+Shift+k', 'F5', 'Ctrl+F5', 'Ctrl+Alt+k', 'Alt+ArrowLeft', 'Alt+f', 'Escape', 'Enter', 'ArrowUp', 'Space', 'Tab', 'Ctrl+Tab'])
    assert.ok(K.yasakNedeni(c), c + ' reddedilmeliydi');
  for (const c of ['Ctrl+k', 'Ctrl+m', 'Ctrl+Enter', 'Alt+k', 'Alt+Shift+k', 'x', '?', 'Shift+x', 'g y', '1'])
    assert.equal(K.yasakNedeni(c), '', c + ' kabul edilmeliydi');
  assert.ok(K.yasakNedeni('g Enter')); assert.ok(K.yasakNedeni('a b c'));
});
await t('cakisma: ayni birlesim ve dizi on eki', () => {
  assert.equal(K.cakisan('yeni', 't').id, 'tema');                 // ayni tus
  assert.equal(K.cakisan('yeni', 'g').id.startsWith('git:'), true); // "g" tek basina, "g b" dizilerinin on eki
  assert.equal(K.cakisan('tema', 'g x'), null);
  assert.equal(K.cakisan('git:genel', 'n').id, 'yeni');
  assert.equal(K.cakisan('tema', 't'), null);                      // kendisiyle cakismaz
});
await t('atama: cakisma uyarisi, basarili atama, kalicilik, varsayilana donus', () => {
  let r = K.ata('tema', 'n'); assert.equal(r.ok, false); assert.match(r.mesaj, /Yeni hedef ekle/);
  assert.equal(K.atamalar().tema, 't');                            // reddedilen atama kaydedilmedi
  r = K.ata('tema', 'Ctrl+Shift+k'); assert.equal(r.ok, false);
  r = K.ata('tema', 'Alt+k'); assert.equal(r.ok, true);
  assert.equal(K.atamalar().tema, 'Alt+k');
  assert.deepEqual(JSON.parse(depolama.get('kisayollar')), { tema: 'Alt+k' });   // yalnizca degisen saklanir
  r = K.ata('git:ayarlar', 'g z'); assert.equal(r.ok, true);
  // "sayfa yenilendi": modul onbellegi sifirlanir, depodan yeniden okunur
  globalThis.dispatchStorage = true;
  const yeniden = (async () => (await import(pathToFileURL(path.join(kok, 'kisayol.js')).href + '?yenile=1')))();
  return yeniden.then((K2) => { assert.equal(K2.atamalar().tema, 'Alt+k'); assert.equal(K2.atamalar()['git:ayarlar'], 'g z'); K.varsayilanaDon(); assert.equal(K.atamalar().tema, 't'); assert.equal(depolama.has('kisayollar'), false); });
});
// ---- tetikleyici ----
const cagrilar = [];
let engel = false;
const eylemler = Object.fromEntries(K.TANIM.map((x) => [x.id, () => cagrilar.push(x.id)]));
K.kisayollariKur(eylemler, () => engel);
const gonder = (e) => dinleyiciler.forEach((f) => f(e));
const yazi = { closest: (s) => (s.includes('input') ? {} : null) };
await t('tetikleyici: varsayilan kisayollar calisir (n, t, ?, Ctrl+K, g sonra b)', () => {
  cagrilar.length = 0; K.varsayilanaDon();
  let e = olay('n'); gonder(e); assert.deepEqual(cagrilar, ['yeni']); assert.equal(e._durdu, true);
  gonder(olay('t')); gonder(olay('?', { shiftKey: true })); gonder(olay('k', { ctrlKey: true })); gonder(olay('/', { shiftKey: true }));
  gonder(olay('g')); gonder(olay('b'));
  assert.deepEqual(cagrilar, ['yeni', 'tema', 'yardim', 'palet', 'palet2', 'git:genel']);
});
await t('tetikleyici: yazi alanlarinda (input/textarea/parola) yanlislikla tetiklenmez', () => {
  cagrilar.length = 0;
  for (const k of ['n', 't', '?', '/', 'g']) gonder(olay(k, {}, yazi));
  gonder(olay('g', {}, yazi)); gonder(olay('b', {}, yazi));
  assert.deepEqual(cagrilar, []);
  gonder(olay('k', { ctrlKey: true }, yazi)); assert.deepEqual(cagrilar, ['palet']);   // mevcut davranis: yazi alaninda Ctrl+K paleti acar
});
await t('tetikleyici: AltGr (Ctrl+Alt), dizi zaman asimi, yanlis dizi, acik pencere, repeat', () => {
  cagrilar.length = 0;
  gonder(olay('n', { ctrlKey: true, altKey: true })); gonder(olay('n', {}, undefined));
  assert.deepEqual(cagrilar, ['yeni']); cagrilar.length = 0;
  gonder(olay('g')); gonder(olay('x')); gonder(olay('b')); assert.deepEqual(cagrilar, []);        // g x gecersiz; sonra tek b hicbir sey yapmaz
  gonder(olay('g')); gonder(olay('g')); assert.deepEqual(cagrilar, ['git:guvenlik']); cagrilar.length = 0;
  engel = true; gonder(olay('n')); gonder(olay('k', { ctrlKey: true })); engel = false; assert.deepEqual(cagrilar, []);
  gonder(olay('n', { repeat: true })); assert.deepEqual(cagrilar, []);
});
await t('tetikleyici: degistirilen kisayol calisir, eskisi calismaz', () => {
  cagrilar.length = 0; assert.equal(K.ata('tema', 'Alt+k').ok, true);
  gonder(olay('t')); assert.deepEqual(cagrilar, []);
  gonder(olay('k', { altKey: true })); assert.deepEqual(cagrilar, ['tema']);
  assert.equal(K.ata('yeni', 'x y').ok, true); cagrilar.length = 0; gonder(olay('x')); gonder(olay('y')); assert.deepEqual(cagrilar, ['yeni']);
  K.varsayilanaDon();
});
console.log(`\n${adet} test gecti`);
