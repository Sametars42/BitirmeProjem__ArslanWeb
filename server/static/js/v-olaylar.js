/* Olaylar: kesinti dosyalari (liste + ayrinti) */
import { h, icon, temizle, api, toast, sayi, sure, tarihSaat, saatDk, debounce } from './util.js';
import { sayfaKaydet, git } from './shell.js';

const durumBilgi = (o) => o.son ? { etiket: o.sonuc === 'Servis geri geldi' ? 'Çözüldü' : (o.sonuc || 'Kapandı'), sinif: o.sonuc === 'Servis geri geldi' ? 'ok' : '', ikon: 'check' }
  : o.mudahale ? { etiket: 'Müdahale sürüyor', sinif: 'warn', ikon: 'clock' } : { etiket: 'Açık kesinti', sinif: 'bad', ikon: 'alert' };
export const olayChip = (o) => { const b = durumBilgi(o); return h('span', { class: 'chip ' + b.sinif }, icon(b.ikon), b.etiket); };

sayfaKaydet('olaylar', (kok, ilkParam) => {
  let liste = [], sonraki = null, acikSayisi = 0, olu = false;
  let filtre = 'tum', q = '', secili = Number(ilkParam) || null, simdi = Math.floor(Date.now() / 1000);

  const listeGovde = h('div', { class: 'olay-liste' }, h('div', { class: 'yukleniyor', text: 'Yükleniyor…' }));
  const detay = h('div', {});
  const arama = h('input', { class: 'input', type: 'search', placeholder: 'Hedef, adres veya neden ara', 'aria-label': 'Olay ara', autocomplete: 'off' });
  const seg = h('div', { class: 'seg', role: 'group', 'aria-label': 'Duruma göre filtrele' },
    [['tum', 'Tümü'], ['acik', 'Açık'], ['kapali', 'Kapanan']].map(([k, ad]) => h('button', { type: 'button', 'data-f': k, 'aria-pressed': String(k === filtre), text: ad,
      onclick: () => { filtre = k; seg.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.f === k))); yukle(true); } })));
  const sayac = h('p', { class: 'muted' });

  kok.append(h('div', { class: 'page-head' }, h('div', {}, h('h1', { text: 'Olaylar' }), sayac)),
    h('div', { class: 'bolunmus' },
      h('section', { class: 'panel' }, h('div', { class: 'panel-head' }, h('div', { class: 'search' }, icon('search'), arama), seg), listeGovde),
      detay));
  arama.addEventListener('input', debounce(() => { q = arama.value.trim(); yukle(true); }, 250));

  function ciz() {
    sayac.textContent = acikSayisi ? `${acikSayisi} açık olay` : 'Açık olay yok';
    temizle(listeGovde);
    if (!liste.length) {
      listeGovde.append(h('div', { class: 'bos-durum' }, h('div', { class: 'ikon' }, icon('check')), h('h3', { text: 'Kayıtlı olay yok' }), h('p', { text: 'Bir hedef erişilemez olduğunda otomatik olarak kesinti dosyası açılır.' })));
      return;
    }
    liste.forEach((o) => {
      const acik = !o.son;
      listeGovde.append(h('button', { class: 'olay-oge', type: 'button', 'aria-selected': String(o.id === secili), onclick: () => git('olaylar/' + o.id) },
        h('span', { class: 'ikon ' + (acik ? 'bad' : 'ok') }, icon(acik ? 'alert' : 'check')),
        h('span', {}, h('b', { text: o.ad }), h('small', { class: 'mono', text: `${o.adres}:${o.port}` }), o.neden ? h('small', { text: o.neden }) : null, h('div', { style: null }, olayChip(o))),
        h('span', { class: 'sag' }, h('b', { class: 'num', text: sure((o.son || simdi) - o.bas) }), h('small', { text: tarihSaat(o.bas) }))));
    });
    if (sonraki) listeGovde.append(h('div', { class: 'daha' }, h('button', { class: 'btn', type: 'button', text: 'Daha eski olaylar', onclick: dahaFazla })));
  }

  async function yukle(sifirla) {
    if (olu) return;
    try {
      const v = await api(`/api/olaylar?durum=${filtre}&q=${encodeURIComponent(q)}`);
      if (olu) return;
      liste = v.olaylar; sonraki = v.sonraki; acikSayisi = v.acik_sayisi; simdi = v.simdi;
      ciz();
    } catch (err) { if (!liste.length) temizle(listeGovde).append(h('div', { class: 'bos-durum' }, h('p', { text: err.message }))); }
  }

  async function dahaFazla() {
    try {
      const v = await api(`/api/olaylar?durum=${filtre}&q=${encodeURIComponent(q)}&onceki=${sonraki}`);
      liste = liste.concat(v.olaylar); sonraki = v.sonraki; ciz();
    } catch (err) { toast(err.message, 'bad'); }
  }

  /* ---------- Ayrinti ---------- */
  let detayVeri = null;
  async function detayYukle() {
    if (!secili) { temizle(detay).append(h('section', { class: 'panel' }, h('div', { class: 'bos-durum' }, h('div', { class: 'ikon' }, icon('alert')), h('h3', { text: 'Bir olay seçin' }), h('p', { text: 'Soldaki listeden bir kesinti dosyası seçerek zaman çizelgesini ve notları görün.' })))); return; }
    try {
      const v = await api(`/api/olaylar/${secili}`);
      if (olu) return;
      detayVeri = v; detayCiz(v);
    } catch (err) {
      temizle(detay).append(h('section', { class: 'panel' }, h('div', { class: 'bos-durum' }, h('h3', { text: 'Olay bulunamadı' }), h('p', { text: err.message }))));
    }
  }

  function detayCiz(v) {
    const o = v.olay, acik = !o.son;
    const sureEl = h('b', { class: 'num', 'data-bas': o.bas, 'data-son': o.son || '', text: sure((o.son || v.simdi) - o.bas) });
    const mudahale = acik && !o.mudahale ? h('button', { class: 'btn primary', type: 'button', text: 'Müdahaleye başladım' }, ) : null;
    if (mudahale) mudahale.addEventListener('click', async () => {
      mudahale.disabled = true;
      try { const j = await api(`/api/olaylar/${o.id}/mudahale`, { yontem: 'POST' }); toast(j.mesaj); detayYukle(); yukle(); } catch (e) { toast(e.message, 'bad'); mudahale.disabled = false; }
    });
    const girdi = h('textarea', { class: 'textarea', maxlength: '4000', placeholder: 'Örn. Servisi yeniden başlattım, disk doluluğunu kontrol ettim.', 'aria-label': 'Yapılan işlem' });
    const kaydet = h('button', { class: 'btn primary', type: 'button', text: 'Bakım notunu kaydet' });
    kaydet.addEventListener('click', async () => {
      const metin = girdi.value.trim();
      if (!metin) { toast('Önce bir not yazın.', 'warn'); return; }
      kaydet.disabled = true;
      try { const j = await api(`/api/olaylar/${o.id}/not`, { yontem: 'POST', govde: { metin } }); toast(j.mesaj); girdi.value = ''; detayYukle(); } catch (e) { toast(e.message, 'bad'); } finally { kaydet.disabled = false; }
    });
    const fact = (e, d) => h('div', { class: 'olcu' }, h('span', { text: e }), h('b', { text: d }));
    const eskiNot = detay.querySelector('textarea');
    const yazilan = eskiNot ? eskiNot.value : '';
    temizle(detay).append(h('section', { class: 'panel' },
      h('div', { class: 'panel-head' }, h('div', {}, h('h2', { text: o.ad }), h('span', { class: 'sub mono', text: `${o.adres}:${o.port} · #${o.id}` })),
        h('div', { class: 'actions' }, olayChip(o), h('a', { class: 'btn sm', href: '#/hedefler/' + o.hedef }, 'Hedefi aç', icon('chevron')))),
      h('div', { class: 'panel-body' },
        h('div', { class: 'gerceklik' }, fact('Başladı', tarihSaat(o.bas)), h('div', { class: 'olcu' }, h('span', { text: 'Süre' }), sureEl),
          fact('İlk müdahale', o.mudahale ? sure(o.mudahale - o.bas) + ' sonra' : 'Kaydedilmedi'), fact('Neden', o.neden || '—')),
        mudahale ? h('div', { class: 'bolum' }, mudahale) : null,
        h('div', { class: 'bolum' }, h('h3', { text: 'Zaman çizelgesi (TSİ)' }),
          h('ol', { class: 'zaman-cizelgesi' }, v.cizelge.map((s) => h('li', { class: s.tur }, h('time', { text: tarihSaat(s.zaman) }), h('p', { text: s.metin }))))),
        h('div', { class: 'bolum' }, h('h3', { text: 'Yapılan işlem' }), girdi, h('div', { class: 'pencere-alt' }, kaydet)))));
    if (yazilan) detay.querySelector('textarea').value = yazilan;
  }

  function param(p) {
    secili = Number(p) || null;
    ciz(); detayYukle();
  }

  yukle(); detayYukle();
  const zaman = setInterval(() => { if (!document.hidden) { yukle(); if (secili && !document.activeElement?.closest('textarea')) detayYukle(); } }, 6000);
  const sureZamani = setInterval(() => {
    detay.querySelectorAll('[data-bas]').forEach((e) => { if (!e.dataset.son) e.textContent = sure(Date.now() / 1000 - Number(e.dataset.bas)); });
  }, 1000);
  const dinleyici = () => { yukle(); if (secili) detayYukle(); };
  document.addEventListener('veri-degisti', dinleyici);
  const nabizDinleyici = (e) => { if (e.detail.yeni.length) dinleyici(); };
  document.addEventListener('nabiz', nabizDinleyici);

  return {
    param,
    destroy() {
      olu = true; clearInterval(zaman); clearInterval(sureZamani);
      document.removeEventListener('veri-degisti', dinleyici); document.removeEventListener('nabiz', nabizDinleyici);
    },
  };
});
