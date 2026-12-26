/* Rapor, Notlar, Gunluk, Ayarlar */
import { $, h, icon, temizle, api, toast, onayla, depo, sayi, yuzde, sure, tarihSaat, once, debounce } from './util.js';
import { kisayolPaneli } from './kisayol.js';
import { sayfaKaydet, temaAyarla, yogunlukAyarla, tarayiciBildirimiAcik, kisayolYardimi } from './shell.js';

const yukleniyor = () => h('div', { class: 'yukleniyor', text: 'Yükleniyor…' });
const hataKutusu = (m) => h('div', { class: 'bos-durum' }, h('p', { text: m }));

/* ======================= RAPOR ======================= */
sayfaKaydet('rapor', (kok) => {
  let olu = false;
  const bugun = new Date(new Date().toLocaleString('en-US', { timeZone: 'Europe/Istanbul' }));
  const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  const gunOnce = (n) => { const d = new Date(bugun); d.setDate(d.getDate() - n); return iso(d); };
  let ilk = gunOnce(6), son = iso(bugun);
  const ilkG = h('input', { class: 'input', type: 'date', max: iso(bugun), value: ilk, 'aria-label': 'Başlangıç' });
  const sonG = h('input', { class: 'input', type: 'date', max: iso(bugun), value: son, 'aria-label': 'Bitiş' });
  const hazir = [['Bugün', 0], ['Son 7 gün', 6], ['Son 30 gün', 29]];
  const seg = h('div', { class: 'seg', role: 'group', 'aria-label': 'Hazır dönemler' }, hazir.map(([ad, n]) => h('button', { type: 'button', text: ad, 'data-n': n,
    onclick: () => { ilkG.value = gunOnce(n); sonG.value = iso(bugun); yukle(); } })));
  const ozet = h('section', { class: 'kpis' });
  const govde = h('div', {}, yukleniyor());
  const alt = h('p', { class: 'muted' });
  kok.append(h('div', { class: 'page-head' }, h('div', {}, h('h1', { text: 'Erişilebilirlik raporu' }), alt),
    h('div', { class: 'actions' }, h('a', { class: 'btn', href: '/export', download: '' }, icon('download'), 'CSV indir'))),
    h('section', { class: 'panel arac-cubugu' }, seg, h('div', { class: 'tarih-cifti' }, ilkG, h('span', { class: 'muted', text: '–' }), sonG),
      h('button', { class: 'btn primary', type: 'button', text: 'Uygula', onclick: () => yukle() })),
    ozet, govde,
    h('details', { class: 'muted rapor-not' }, h('summary', { text: 'Yüzde nasıl hesaplanır?' }),
      h('p', { text: 'Yüzde, ölçülen süre üzerinden hesaplanır. Birbirinden en fazla 60 saniye uzaktaki iki kontrolün arası önceki kontrolün durumuna yazılır; daha uzun aralıklar “veri yok” sayılır. Doğrulama aşamasındaki tek seferlik hatalar kesinti sayılmaz.' })));

  async function yukle() {
    temizle(govde).append(yukleniyor());
    try {
      const v = await api(`/api/rapor?ilk=${ilkG.value}&son=${sonG.value}`);
      if (olu) return;
      alt.textContent = `${v.ilk.split('-').reverse().join('.')} – ${v.son.split('-').reverse().join('.')} · Türkiye saati`;
      const olculen = v.hedefler.filter((x) => x.aktif + x.kapali > 0);
      const ort = olculen.length ? olculen.reduce((t, x) => t + (100 * x.aktif) / (x.aktif + x.kapali), 0) / olculen.length : null;
      const kesintiSn = v.hedefler.reduce((t, x) => t + x.kapali, 0), adet = v.hedefler.reduce((t, x) => t + x.adet, 0);
      temizle(ozet).append(...[['Ortalama erişilebilirlik', ort === null ? '—' : '%' + sayi(ort, 2), `${olculen.length} hedef ölçüldü`], ['Toplam kesinti süresi', sure(kesintiSn), 'tüm hedefler'], ['Kesinti sayısı', sayi(adet), 'dönem içinde']]
        .map(([e, d, a]) => h('div', { class: 'kpi' }, h('div', { class: 'etiket', text: e }), h('div', { class: 'deger', text: d }), h('div', { class: 'alt', text: a }))));
      ozet.className = 'kpis uclu';
      temizle(govde);
      if (!v.hedefler.length) { govde.append(h('div', { class: 'panel' }, h('div', { class: 'bos-durum' }, h('div', { class: 'ikon' }, icon('chart')), h('h3', { text: 'İzlenen hedef yok' }), h('p', { text: 'Bir hedef ekleyince rapor burada oluşur.' })))); return; }
      govde.append(h('div', { class: 'rapor-izgara' }, v.hedefler.map((x) => {
        const olc = x.aktif + x.kapali, y = olc ? (100 * x.aktif) / olc : null;
        const sinif = y === null ? '' : y >= 99 ? '' : y >= 95 ? 'warn' : 'bad';
        const dolgu = h('div', { class: 'cubuk-dolgu ' + sinif });
        dolgu.style.setProperty('width', (y === null ? 0 : y) + '%');
        return h('article', { class: 'rapor-kart' },
          h('div', { class: 'ust' }, h('div', {}, h('h3', { text: x.ad }), h('small', { class: 'muted', text: `#${x.id} · dönemde ${x.adet} kesinti` })), h('div', { class: 'yuzde', text: y === null ? '—' : '%' + sayi(y, 2) })),
          h('div', { class: 'cubuk-yolu' }, dolgu),
          h('div', { class: 'alt' }, ...[['Çalıştı', sure(x.aktif)], ['Kesintide', sure(x.kapali)], ['Veri yok', sure(x.veri_yok)], ['Kesinti sayısı', sayi(x.adet)]]
            .map(([e, d]) => h('div', { class: 'olcu' }, h('span', { text: e }), h('b', { text: d })))));
      })));
    } catch (err) { temizle(govde).append(hataKutusu(err.message)); }
  }
  yukle();
  return { destroy() { olu = true; } };
});

/* ======================= NOTLAR ======================= */
sayfaKaydet('notlar', (kok) => {
  let olu = false, hedef = '', sonraki = null, hedefler = [];
  const sec = h('select', { class: 'select', id: 'n-hedef', 'aria-label': 'Hedef' });
  const metin = h('textarea', { class: 'textarea', maxlength: '4000', placeholder: 'Örn. SSL sertifikasını yeniledim, HTTPS bağlantısını kontrol ettim.', id: 'n-metin' });
  const kaydet = h('button', { class: 'btn primary block', type: 'button', text: 'Notu kaydet' });
  const filtre = h('select', { class: 'select', 'aria-label': 'Hedefe göre filtrele' });
  const liste = h('div', {}, yukleniyor());
  kok.append(h('div', { class: 'page-head' }, h('div', {}, h('h1', { text: 'Bakım notları' }), h('p', { text: 'Yapılan işlemler tarih ve saatiyle (TSİ) saklanır.' }))),
    h('div', { class: 'iki-sutun' },
      h('section', { class: 'panel' }, h('div', { class: 'panel-head' }, h('h2', { text: 'Yeni not' })), h('div', { class: 'panel-body' },
        h('div', { class: 'field' }, h('label', { for: 'n-hedef', text: 'Hedef' }), sec), h('div', { class: 'field' }, h('label', { for: 'n-metin', text: 'Yapılan işlem' }), metin), kaydet)),
      h('section', { class: 'panel' }, h('div', { class: 'panel-head' }, h('h2', { text: 'Geçmiş' }), h('div', { style: null }, filtre)), liste)));

  function seceneker() {
    temizle(sec).append(h('option', { value: '', text: 'Bir hedef seçin' }), ...hedefler.filter((x) => !x.silindi).map((x) => h('option', { value: x.id, text: `${x.ad} · ${x.adres}:${x.port}` })));
    temizle(filtre).append(h('option', { value: '', text: 'Tüm hedefler' }), ...hedefler.map((x) => h('option', { value: x.id, text: `${x.ad}${x.silindi ? ' (silindi)' : ''}` })));
    filtre.value = hedef;
  }
  function oge(n) {
    return h('article', { class: 'not-oge' }, h('header', {}, h('b', { text: n.ad }), h('time', { class: 'muted num', text: tarihSaat(n.zaman) })), h('small', { class: 'muted mono', text: `${n.adres}:${n.port}` }), h('p', { text: n.metin }));
  }
  async function yukle(ekle) {
    try {
      const v = await api(`/api/notlar?hedef=${hedef}${ekle && sonraki ? '&onceki=' + sonraki : ''}`);
      if (olu) return;
      hedefler = v.hedefler; sonraki = v.sonraki;
      if (!ekle) { seceneker(); temizle(liste); }
      else { const d = liste.querySelector('.daha'); if (d) d.remove(); }
      if (!ekle && !v.notlar.length) liste.append(h('div', { class: 'bos-durum' }, h('div', { class: 'ikon' }, icon('note')), h('h3', { text: 'Kayıt yok' }), h('p', { text: 'Bu görünümde kayıtlı bakım notu bulunmuyor.' })));
      v.notlar.forEach((n) => liste.append(oge(n)));
      if (sonraki) liste.append(h('div', { class: 'daha' }, h('button', { class: 'btn', type: 'button', text: 'Daha eski notlar', onclick: () => yukle(true) })));
    } catch (err) { temizle(liste).append(hataKutusu(err.message)); }
  }
  filtre.addEventListener('change', () => { hedef = filtre.value; sonraki = null; yukle(false); });
  kaydet.addEventListener('click', async () => {
    if (!sec.value) { toast('Önce bir hedef seçin.', 'warn'); return; }
    if (!metin.value.trim()) { toast('Önce bir not yazın.', 'warn'); return; }
    kaydet.disabled = true;
    try { const j = await api('/api/notlar', { yontem: 'POST', govde: { hedef: Number(sec.value), metin: metin.value } }); toast(j.mesaj); metin.value = ''; yukle(false); }
    catch (err) { toast(err.message, 'bad'); } finally { kaydet.disabled = false; }
  });
  yukle(false);
  return { destroy() { olu = true; } };
});

/* ======================= GUNLUK ======================= */
sayfaKaydet('gunluk', (kok) => {
  let olu = false, q = '', sonraki = null;
  const liste = h('div', {}, yukleniyor());
  const arama = h('input', { class: 'input', type: 'search', placeholder: 'Günlükte ara (KESINTI, KURTARILDI, hedef adı…)', 'aria-label': 'Günlükte ara', autocomplete: 'off' });
  const temizleDugme = h('button', { class: 'btn danger', type: 'button' }, icon('trash'), 'Günlüğü temizle');
  kok.append(h('div', { class: 'page-head' }, h('div', {}, h('h1', { text: 'Olay günlüğü' }), h('p', { text: 'Sistem olayları ve yönetici işlemleri. Saatler Türkiye saatidir.' })), h('div', { class: 'actions' }, temizleDugme)),
    h('section', { class: 'panel' }, h('div', { class: 'panel-head' }, h('div', { class: 'search' }, icon('search'), arama)), liste));
  const tur = (i) => /^(KESINTI|KESİNTİ)/.test(i) ? ['bad', 'Kesinti'] : /^KURTARILDI/.test(i) ? ['ok', 'Kurtarıldı'] : /^Manuel test/.test(i) ? ['accent', 'Test'] : ['', 'Sistem'];
  async function yukle(ekle) {
    try {
      const v = await api(`/api/gunluk?q=${encodeURIComponent(q)}${ekle && sonraki ? '&onceki=' + sonraki : ''}`);
      if (olu) return;
      sonraki = v.sonraki;
      if (!ekle) temizle(liste); else { const d = liste.querySelector('.daha'); if (d) d.remove(); }
      if (!ekle && !v.kayitlar.length) liste.append(h('div', { class: 'bos-durum' }, h('div', { class: 'ikon' }, icon('list')), h('h3', { text: 'Kayıt yok' })));
      v.kayitlar.forEach((k) => { const [s, e] = tur(k.islem); liste.append(h('div', { class: 'gunluk-oge' }, h('time', { text: `${k.tarih.slice(8, 10)}.${k.tarih.slice(5, 7)}.${k.tarih.slice(0, 4)} ${k.tarih.slice(11)}` }), h('span', { class: 'chip ' + s, text: e }), h('span', { class: 'm', text: k.islem }))); });
      if (sonraki) liste.append(h('div', { class: 'daha' }, h('button', { class: 'btn', type: 'button', text: 'Daha eski kayıtlar', onclick: () => yukle(true) })));
    } catch (err) { temizle(liste).append(hataKutusu(err.message)); }
  }
  arama.addEventListener('input', debounce(() => { q = arama.value.trim(); sonraki = null; yukle(false); }, 250));
  temizleDugme.addEventListener('click', async () => {
    const ok = await onayla({ baslik: 'Günlük temizlensin mi?', metin: 'Tüm günlük kayıtları silinecek. Bakım notları ve kesinti dosyaları silinmez.', buton: 'Temizle', tehlike: true });
    if (!ok) return;
    try { const j = await api('/api/gunluk/temizle', { yontem: 'POST' }); toast(j.mesaj); yukle(false); } catch (err) { toast(err.message, 'bad'); }
  });
  yukle(false);
  return { destroy() { olu = true; } };
});

/* ======================= AYARLAR ======================= */
sayfaKaydet('ayarlar', (kok) => {
  let olu = false;
  const secenekGrubu = (secenekler, simdiki, degisti) => {
    const g = h('div', { class: 'seg', role: 'group' }, secenekler.map(([k, ad]) => h('button', { type: 'button', 'data-k': k, 'aria-pressed': String(k === simdiki), text: ad,
      onclick: () => { g.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.k === k))); degisti(k); } })));
    return g;
  };
  const anahtar = (acik, degisti, etiket) => {
    const s = h('button', { class: 'switch', type: 'button', role: 'switch', 'aria-checked': String(acik), 'aria-label': etiket });
    s.addEventListener('click', () => { const yeni = s.getAttribute('aria-checked') !== 'true'; s.setAttribute('aria-checked', String(yeni)); degisti(yeni, s); });
    return s;
  };
  const satir = (b, a, denetim) => h('div', { class: 'ayar-satir' }, h('div', {}, h('b', { text: b }), h('small', { text: a })), denetim);
  const panel = (baslik, ...govde) => h('section', { class: 'panel' }, h('div', { class: 'panel-head' }, h('h2', { text: baslik })), h('div', { class: 'panel-body flush' }, ...govde));

  const izinDurumu = () => !('Notification' in window) ? 'Bu tarayıcı bildirimleri desteklemiyor.' : Notification.permission === 'denied' ? 'Tarayıcı ayarlarından engellenmiş. Adres çubuğundaki kilit simgesinden izin verin.' : 'Kesinti ve kurtarma olduğunda masaüstü bildirimi gösterir.';
  const bildirimAnahtari = anahtar(tarayiciBildirimiAcik(), async (acik, dugme) => {
    if (!acik) { depo.yaz('tarayici-bildirim', 'kapali'); return; }
    if (!('Notification' in window)) { dugme.setAttribute('aria-checked', 'false'); toast('Bu tarayıcı bildirimleri desteklemiyor.', 'warn'); return; }
    let izin = Notification.permission;
    if (izin === 'default') izin = await Notification.requestPermission();
    if (izin === 'granted') { depo.yaz('tarayici-bildirim', 'acik'); toast('Tarayıcı bildirimleri açıldı.'); } else { dugme.setAttribute('aria-checked', 'false'); depo.yaz('tarayici-bildirim', 'kapali'); toast('Bildirim izni verilmedi.', 'warn'); }
    aciklama.textContent = izinDurumu();
  }, 'Tarayıcı bildirimleri');
  const aciklama = h('small', { text: izinDurumu() });
  const sesAnahtari = anahtar(depo.al('ses', 'acik') === 'acik', (acik) => depo.yaz('ses', acik ? 'acik' : 'kapali'), 'Uyarı sesi');
  const bilgi = h('dl', { class: 'ayar-bilgi' }, h('dt', { text: 'Yükleniyor…' }), h('dd'));

  kok.append(h('div', { class: 'page-head' }, h('div', {}, h('h1', { text: 'Ayarlar' }), h('p', { text: 'Görünüm ve bildirim tercihleri bu tarayıcıda saklanır.' }))),
    h('div', { class: 'iki-sutun ayar-kolon' }, h('div', {},
      panel('Görünüm',
        satir('Tema', 'Açık, koyu ya da cihazınızın ayarını izleyin.', secenekGrubu([['sistem', 'Sistem'], ['light', 'Açık'], ['dark', 'Koyu']], depo.al('tema', 'sistem'), temaAyarla)),
        satir('Yoğunluk', 'Tablolarda satır yüksekliği.', secenekGrubu([['rahat', 'Rahat'], ['siki', 'Sıkı']], depo.al('yogunluk', 'rahat'), yogunlukAyarla))),
      panel('Bildirimler',
        h('div', { class: 'ayar-satir' }, h('div', {}, h('b', { text: 'Tarayıcı bildirimleri' }), aciklama), bildirimAnahtari),
        satir('Uyarı sesi', 'Kesinti ve kurtarma anında kısa bir ses çalar.', h('div', { class: 'actions' }, h('button', { class: 'btn sm', type: 'button', text: 'Dene', onclick: async () => { const { bip } = await import('./util.js'); bip('kesinti'); } }), sesAnahtari)),
        satir('Deneme bildirimi', 'Ayarların çalıştığını görmek için bir bildirim gönderir.', h('button', { class: 'btn sm', type: 'button', text: 'Gönder', onclick: () => {
          toast('Deneme bildirimi: ayarlar çalışıyor.', 'ok');
          if (tarayiciBildirimiAcik()) new Notification('Arslan Web', { body: 'Deneme bildirimi: ayarlar çalışıyor.' });
        } })))),
      h('div', {}, panel('Sistem', bilgi), kisayolPaneli(),
        panel('Klavye ve hesap',
          satir('Kısayol listesi', 'Güncel kısayolları görüntüler (değiştirmek için yukarıdaki bölüm).', h('button', { class: 'btn sm', type: 'button', text: 'Göster', onclick: kisayolYardimi })),
          satir('Oturum', 'Bu tarayıcıdaki oturumu kapatır.', h('button', { class: 'btn sm danger', type: 'button', text: 'Çıkış yap', onclick: async () => {
            try { await fetch('/logout', { method: 'POST', credentials: 'same-origin', headers: { 'X-CSRF-Token': $('meta[name="csrf-token"]').content, 'X-Requested-With': 'fetch' } }); } catch (e) { /* bos */ }
            location.href = '/login';
          } }))))));
  (async () => {
    try {
      const a = await api('/api/ayar');
      if (olu) return;
      const sat = [['Sürüm', a.surum], ['Kullanıcı', a.kullanici], ['Sunucu saati (TSİ)', a.saat], ['Kontrol aralığı', `${a.kontrol_araligi} saniye`],
        ['Kesinti doğrulama eşiği', `${a.hata_esigi} ardışık başarısız kontrol`], ['Ölçüm geçmişi', `${a.olcum_saklama_gun} gün`]];
      temizle(bilgi).append(...sat.flatMap(([k, d]) => [h('dt', { text: k }), h('dd', { text: d })]));
    } catch (err) { temizle(bilgi).append(h('dt', { text: 'Hata' }), h('dd', { text: err.message })); }
  })();
  return { destroy() { olu = true; } };
});
