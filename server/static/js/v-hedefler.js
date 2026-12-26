/* Hedefler: tam yonetim tablosu ve ayrintili yan cekmece */
import { $, h, icon, temizle, api, toast, durumChip, DURUM, sayi, yuzde, sure, tarihSaat, once, debounce, gunAy } from './util.js';
import { cubuklar, alanGrafik } from './charts.js';
import { hedefFormu, hedefTest, hedefSil, hepsiniTara, bosHedefDurumu } from './ortak.js';
import { sayfaKaydet, git } from './shell.js';
import { siraKarsilastir } from './v-genel.js';

const sslMetni = (g, yok) => (g >= 0 ? g + ' gün' : g === -2 ? 'Geçersiz' : yok);

const SUTUNLAR = [
  { k: 'ad', ad: 'Hedef' }, { k: 'durum', ad: 'Durum' }, { k: 'gecikme', ad: 'Yanıt', sag: true },
  { k: 'erisim30', ad: '30 gün', sag: true }, { k: 'cubuk', ad: 'Son 30 gün', siralanmaz: true, dar: true },
  { k: 'ssl_gun', ad: 'SSL', sag: true, dar: true }, { k: 'son_kontrol', ad: 'Son kontrol', sag: true, dar: true },
];

sayfaKaydet('hedefler', (kok, ilkParam) => {
  let hedefler = [], istatistik = null, olu = false;
  let filtre = 'tum', ara = '', siralama = { k: 'durum', yon: 1 };
  let cekmece = null;

  const arama = h('input', { class: 'input', type: 'search', placeholder: 'Ad veya adres ara', 'aria-label': 'Hedef ara', autocomplete: 'off' });
  const seg = h('div', { class: 'seg', role: 'group', 'aria-label': 'Duruma göre filtrele' },
    [['tum', 'Tümü'], ['calisiyor', 'Çalışıyor'], ['kesinti', 'Kesinti']].map(([k, ad]) => h('button', { type: 'button', 'data-f': k, 'aria-pressed': String(k === filtre), text: ad,
      onclick: () => { filtre = k; seg.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.f === k))); ciz(); } })));
  const tara = h('button', { class: 'btn', type: 'button' }, icon('zap'), 'Tümünü tara');
  const ekle = h('button', { class: 'btn primary', type: 'button' }, icon('plus'), 'Hedef ekle');
  const sayac = h('p', { class: 'muted' });
  const govde = h('div', { class: 'panel-body flush' }, h('div', { class: 'yukleniyor', text: 'Yükleniyor…' }));

  kok.append(
    h('div', { class: 'page-head' }, h('div', {}, h('h1', { text: 'Hedefler' }), sayac), h('div', { class: 'actions' }, tara, ekle)),
    h('section', { class: 'panel' }, h('div', { class: 'panel-head' }, h('div', { class: 'actions' }, h('div', { class: 'search', style: null }, icon('search'), arama), seg)), govde));

  arama.addEventListener('input', debounce(() => { ara = arama.value.trim().toLocaleLowerCase('tr'); ciz(); }, 120));
  tara.addEventListener('click', () => hepsiniTara(tara, yukle));
  ekle.addEventListener('click', () => hedefFormu(null, yukle));

  function filtreliListe() {
    let l = hedefler.filter((x) => (filtre === 'tum' || (filtre === 'calisiyor' ? x.durum === 'calisiyor' || x.durum === 'dogrulaniyor' : x.durum === 'kesinti'))
      && (!ara || `${x.ad} ${x.adres}:${x.port}`.toLocaleLowerCase('tr').includes(ara)));
    const { k, yon } = siralama;
    l = l.slice().sort((a, b) => {
      if (k === 'durum') return siraKarsilastir(a, b) * yon;
      const x = a[k], y = b[k];
      if (typeof x === 'string') return x.localeCompare(y, 'tr') * yon;
      return ((x === null ? -1 : x) - (y === null ? -1 : y)) * yon;
    });
    return l;
  }

  function ciz() {
    sayac.textContent = istatistik ? `${istatistik.toplam} hedef · ${istatistik.calisiyor} çalışıyor · ${istatistik.kesinti} kesinti` : '';
    if (!hedefler.length) { temizle(govde).append(bosHedefDurumu(() => hedefFormu(null, yukle))); return; }
    const l = filtreliListe();
    if (!l.length) { temizle(govde).append(h('div', { class: 'bos-durum' }, h('div', { class: 'ikon' }, icon('search')), h('h3', { text: 'Eşleşen hedef yok' }), h('p', { text: 'Aramayı veya filtreyi değiştirin.' }))); return; }
    const baslik = h('tr', {}, SUTUNLAR.map((s) => h('th', { class: (s.sag ? 'sag ' : '') + (s.dar ? 'gizle-dar' : ''), 'aria-sort': siralama.k === s.k ? (siralama.yon > 0 ? 'ascending' : 'descending') : null },
      s.siralanmaz ? s.ad : h('button', { type: 'button', onclick: () => { siralama = { k: s.k, yon: siralama.k === s.k ? -siralama.yon : 1 }; ciz(); } }, s.ad, siralama.k === s.k ? icon(siralama.yon > 0 ? 'up' : 'down') : null))), h('th', {}));
    const satirlar = l.map((x) => h('tr', { tabindex: '0', 'aria-selected': String(cekmece && cekmece.id === x.id), onclick: () => git('hedefler/' + x.id), onkeydown: (e) => { if (e.key === 'Enter') git('hedefler/' + x.id); } },
      h('td', {}, h('div', { class: 'hedef-hucre' }, h('b', { text: x.ad }), h('small', { text: `${x.adres}:${x.port}` }), x.ayrinti && x.durum !== 'calisiyor' ? h('small', { class: 'neden', text: x.ayrinti }) : null)),
      h('td', {}, durumChip(x.durum)),
      h('td', { class: 'sag num ' + (x.gecikme >= 500 ? 'gecikme-yavas' : ''), text: x.durum === 'kesinti' ? '—' : x.gecikme + ' ms' }),
      h('td', { class: 'sag num', text: yuzde(x.erisim30) }),
      h('td', { class: 'gizle-dar' }, cubuklar(x.cubuk)),
      h('td', { class: 'sag num gizle-dar', text: sslMetni(x.ssl_gun, '—') }),
      h('td', { class: 'sag num gizle-dar muted', text: x.son_kontrol || '—' }),
      h('td', {}, h('div', { class: 'satir-islem' },
        h('button', { class: 'icon-sm', type: 'button', title: 'Şimdi test et', 'aria-label': `${x.ad} test et`, onclick: (e) => { e.stopPropagation(); hedefTest(x, e.currentTarget, yukle); } }, icon('zap')),
        h('button', { class: 'icon-sm', type: 'button', title: 'Düzenle', 'aria-label': `${x.ad} düzenle`, onclick: (e) => { e.stopPropagation(); hedefFormu(x, yukle); } }, icon('edit')),
        h('button', { class: 'icon-sm bad', type: 'button', title: 'Sil', 'aria-label': `${x.ad} sil`, onclick: (e) => { e.stopPropagation(); hedefSil(x, () => { if (cekmece && cekmece.id === x.id) git('hedefler'); yukle(); }); } }, icon('trash'))))));
    temizle(govde).append(h('table', { class: 'tbl' }, h('thead', {}, baslik), h('tbody', {}, satirlar)));
  }

  async function yukle() {
    if (olu) return;
    try { const v = await api('/api/hedefler'); hedefler = v.hedefler; istatistik = v.istatistik; if (!olu) { ciz(); if (cekmece) cekmece.yenile(); } }
    catch (err) { if (!hedefler.length) temizle(govde).append(h('div', { class: 'bos-durum' }, h('p', { text: err.message }))); }
  }

  /* ---------- Yan cekmece ---------- */
  function cekmeceAc(id) {
    if (cekmece && cekmece.id === id) return;
    cekmeceKapat(false);
    const katman = $('#katman');
    let aralik = '1s', olu2 = false, sonVeri = null;
    const baslikAd = h('h2'), baslikAdres = h('div', { class: 'mono' }), baslikDurum = h('div');
    const kapat = h('button', { class: 'icon-sm', type: 'button', 'aria-label': 'Kapat', onclick: () => git('hedefler') }, icon('close'));
    const olcuAlani = h('div', { class: 'olcu-izgara' });
    const grafikAlani = h('div', {});
    const cubukAlani = h('div', {});
    const olayAlani = h('ul', { class: 'mini-liste' });
    const notListe = h('ul', { class: 'mini-liste' });
    const notGirdi = h('textarea', { class: 'textarea', maxlength: '4000', placeholder: 'Örn. SSL sertifikasını yeniledim.', 'aria-label': 'Yeni bakım notu' });
    const notDugme = h('button', { class: 'btn primary sm', type: 'button', text: 'Notu kaydet' });
    const seg2 = h('div', { class: 'seg', role: 'group', 'aria-label': 'Zaman aralığı' }, [['1s', '1 saat'], ['24s', '24 saat'], ['7g', '7 gün']].map(([k, ad]) =>
      h('button', { type: 'button', 'aria-pressed': String(k === aralik), text: ad, onclick: () => { aralik = k; seg2.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b.textContent === ad))); yukle2(); } })));
    const testBtn = h('button', { class: 'btn', type: 'button' }, icon('zap'), 'Test et');
    const duzenleBtn = h('button', { class: 'btn', type: 'button' }, icon('edit'), 'Düzenle');
    const silBtn = h('button', { class: 'btn danger', type: 'button' }, icon('trash'), 'Sil');
    const perde = h('div', { class: 'perde', onclick: () => git('hedefler') });
    const kutu = h('aside', { class: 'cekmece', role: 'dialog', 'aria-label': 'Hedef ayrıntısı' },
      h('div', { class: 'cekmece-bas' }, h('div', { style: null }, baslikAd, baslikAdres), h('div', { style: null }, baslikDurum), kapat),
      h('div', { class: 'cekmece-govde' },
        h('div', { class: 'bolum' }, olcuAlani),
        h('div', { class: 'bolum' }, h('div', { class: 'bolum-baslik' }, h('h3', { text: 'Yanıt süresi' }), seg2), grafikAlani),
        h('div', { class: 'bolum' }, h('h3', { text: 'Son 30 gün' }), cubukAlani),
        h('div', { class: 'bolum' }, h('h3', { text: 'Son olaylar' }), olayAlani),
        h('div', { class: 'bolum' }, h('h3', { text: 'Bakım notları' }), notGirdi, h('div', { class: 'actions', style: null }, notDugme), notListe)),
      h('div', { class: 'cekmece-alt' }, testBtn, duzenleBtn, silBtn));
    katman.append(perde, kutu);
    kapat.focus();
    const tus = (e) => { if (e.key === 'Escape' && !document.querySelector('dialog[open]')) git('hedefler'); };
    document.addEventListener('keydown', tus);

    async function yukle2() {
      if (olu2) return;
      try {
        const v = await api(`/api/hedefler/${id}?aralik=${aralik}`);
        if (olu2) return;
        sonVeri = v; doldur(v);
      } catch (err) {
        if (err.kod === 404) { toast('Bu hedef artık yok.', 'warn'); git('hedefler'); } else if (!sonVeri) temizle(grafikAlani).append(h('p', { class: 'muted', text: err.message }));
      }
    }
    function doldur(v) {
      const x = v.hedef;
      baslikAd.textContent = x.ad;
      baslikAdres.textContent = `${x.adres}:${x.port}`;
      temizle(baslikDurum).append(durumChip(x.durum));
      temizle(olcuAlani).append(
        olcu('Erişilebilirlik 24 sa', yuzde(v.erisim['24s'])), olcu('Erişilebilirlik 7 gün', yuzde(v.erisim['7g'])), olcu('Erişilebilirlik 30 gün', yuzde(v.erisim['30g'])),
        olcu('Anlık yanıt', x.durum === 'kesinti' ? '—' : x.gecikme + ' ms'), olcu('Ort. yanıt (24 sa)', v.gecikme24.ort !== null ? v.gecikme24.ort + ' ms' : '—'),
        olcu('SSL sertifikası', sslMetni(x.ssl_gun, 'Okunamadı')),
        asamaMetni(x.asamalar) ? h('div', { class: 'olcu genis', title: 'Yanıt süresi = TCP + TLS + sunucu yanıtı. DNS çözümleme ayrı gösterilir, yanıt süresine dahil değildir.' }, h('span', { text: 'Son ölçümün aşamaları' }), h('b', { text: asamaMetni(x.asamalar) })) : '',
        x.ayrinti ? h('div', { class: 'olcu genis' }, h('span', { text: 'Son kontrol notu' }), h('b', { text: x.ayrinti })) : '');
      temizle(grafikAlani).append(alanGrafik(v.seri, { aralik: v.aralik }));
      const bugun = Math.floor(Date.now() / 1000);
      temizle(cubukAlani).append(cubuklar(x.cubuk, { etiketler: x.cubuk.map((_, i) => gunAy(bugun - (29 - i) * 86400)) }),
        h('div', { class: 'cubuk-tarihler' }, h('small', { class: 'muted', text: '30 gün önce' }), h('small', { class: 'muted', text: 'Bugün' })));
      temizle(olayAlani);
      if (!v.olaylar.length) olayAlani.append(h('li', { class: 'muted', text: 'Bu hedef için kayıtlı olay yok.' }));
      v.olaylar.forEach((o) => olayAlani.append(h('li', {}, h('a', { href: '#/olaylar/' + o.id }, h('span', {}, h('b', { text: o.son ? (o.sonuc || 'Kapandı') : 'Açık kesinti' }), h('time', { text: tarihSaat(o.bas) + (o.neden ? ' · ' + o.neden : '') })), h('span', { class: 'muted num', text: sure((o.son || bugun) - o.bas) })))));
      temizle(notListe);
      if (!v.notlar.length) notListe.append(h('li', { class: 'muted', text: 'Henüz not yok.' }));
      v.notlar.forEach((n) => notListe.append(h('li', {}, h('time', { text: tarihSaat(n.zaman) }), h('p', { text: n.metin }))));
      testBtn.onclick = () => hedefTest(x, testBtn, () => { yukle(); yukle2(); });
      duzenleBtn.onclick = () => hedefFormu(x, () => { yukle(); yukle2(); });
      silBtn.onclick = () => hedefSil(x, () => { git('hedefler'); yukle(); });
    }
    const olcu = (e, d) => h('div', { class: 'olcu' }, h('span', { text: e }), h('b', { text: d }));
    notDugme.addEventListener('click', async () => {
      const metin = notGirdi.value.trim();
      if (!metin) { toast('Önce bir not yazın.', 'warn'); return; }
      notDugme.disabled = true;
      try { await api('/api/notlar', { yontem: 'POST', govde: { hedef: id, metin } }); notGirdi.value = ''; toast('Bakım notu kaydedildi.'); yukle2(); }
      catch (err) { toast(err.message, 'bad'); } finally { notDugme.disabled = false; }
    });
    const zaman = setInterval(() => { if (!document.hidden) yukle2(); }, 10000);
    yukle2();
    cekmece = {
      id, yenile: () => { /* tablo yenilenince cekmece kendi zamanlayicisini kullanir */ },
      kapat() { olu2 = true; clearInterval(zaman); document.removeEventListener('keydown', tus); perde.remove(); kutu.remove(); },
    };
  }

  const asamaMetni = (a) => a ? [['dns', 'DNS'], ['tcp', 'TCP'], ['tls', 'TLS'], ['yanit', 'Sunucu yanıtı']].filter(([k]) => a[k] !== null && a[k] !== undefined).map(([k, ad]) => `${ad} ${a[k]} ms`).join(' · ') : '';

  function cekmeceKapat(tablo = true) {
    if (!cekmece) return;
    cekmece.kapat(); cekmece = null;
    if (tablo) ciz();
  }

  function param(p) {
    const id = Number(p);
    if (id) cekmeceAc(id); else cekmeceKapat();
    ciz();
  }

  yukle();
  const zaman = setInterval(() => { if (!document.hidden) yukle(); }, 5000);
  const dinleyici = () => yukle();
  document.addEventListener('veri-degisti', dinleyici);
  if (ilkParam) param(ilkParam);

  return { param, destroy() { olu = true; clearInterval(zaman); document.removeEventListener('veri-degisti', dinleyici); cekmeceKapat(false); } };
});
