/* Guvenlik > IP ve Oturum Analiz Merkezi: aktif oturumlar, giris analizi, supheli IP'ler, olay akisi */
import { h, icon, temizle, api, toast, onayla, sayi, tarihSaat, once, debounce, saatDk, gunAy } from './util.js';
import { cokluCizgi } from './charts.js';
import { ALT, engelPenceresi } from './v-guvenlik.js';
import { ONEM } from './shell.js';

const kpi = (etiket, deger, alt, sinif) => h('div', { class: 'kpi ' + (sinif || '') }, h('div', { class: 'etiket', text: etiket }), h('div', { class: 'deger', text: deger }), h('div', { class: 'alt', text: alt || '' }));
const panel = (baslik, govde, ek) => h('section', { class: 'panel' }, h('div', { class: 'panel-head' }, typeof baslik === 'string' ? h('h2', { text: baslik }) : baslik, ek || null), govde);
const bos = (ikon, baslik, metin) => h('div', { class: 'bos-durum' }, h('div', { class: 'ikon' }, icon(ikon)), h('h3', { text: baslik }), metin ? h('p', { text: metin }) : null);
const onemChip = (o) => { const [ad, sinif] = ONEM[o] || ONEM.orta; return h('span', { class: 'chip ' + sinif, text: ad }); };
const tarihGirdisi = (etiket) => h('input', { class: 'input', type: 'date', 'aria-label': etiket, title: etiket });
const sorgu = (o) => Object.entries(o).filter(([, v]) => v !== '' && v !== null && v !== undefined).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join('&');
const tablo = (basliklar, satirlar, bosEl) => (satirlar.length ? h('table', { class: 'tbl duz' },
  h('thead', {}, h('tr', {}, basliklar.map((b) => (typeof b === 'string' ? h('th', { text: b }) : h('th', { class: b.sinif || '', text: b.ad }))))), h('tbody', {}, satirlar)) : bosEl);

async function islem(dugme, fn) {
  if (dugme) dugme.disabled = true;
  try { const j = await fn(); if (j && j.mesaj) toast(j.mesaj); return j; } catch (e) { toast(e.message, 'bad'); return null; } finally { if (dugme) dugme.disabled = false; }
}

function sayfalama(sf, git) {
  const toplamSayfa = Math.max(1, Math.ceil(sf.toplam / sf.boy));
  if (sf.toplam <= sf.boy) return h('div', { class: 'sayfalama' }, h('span', { class: 'muted', text: `${sayi(sf.toplam)} kayıt` }));
  return h('div', { class: 'sayfalama' }, h('span', { class: 'muted', text: `${sayi(sf.toplam)} kayıt · Sayfa ${sf.sayfa} / ${toplamSayfa}` }),
    h('div', { class: 'actions' }, h('button', { class: 'btn sm', type: 'button', disabled: sf.sayfa <= 1, onclick: () => git(sf.sayfa - 1) }, 'Önceki'),
      h('button', { class: 'btn sm', type: 'button', disabled: sf.sayfa >= toplamSayfa, onclick: () => git(sf.sayfa + 1) }, 'Sonraki')));
}

const OLAY_SINIF = (t) => (t === 'basarili' || t === 'oturum_acildi' ? 'ok' : t === 'oturum_sonlandirildi' || t === 'engelli_ip' ? 'bad' : t === 'oturum_cikis' ? '' : 'warn');

ALT.oturumlar = (kok) => {
  let olu = false, gun = 7, sayfa = 1, turler = null;
  const kartlar = h('section', { class: 'kpis guv-kpis' });
  const aktifGovde = h('div', { class: 'panel-body flush' }, h('div', { class: 'yukleniyor', text: 'Yükleniyor…' }));
  const gecmisGovde = h('div', { class: 'panel-body flush' });
  const grafikGovde = h('div', { class: 'panel-body' });
  const ipGovde = h('div', { class: 'panel-body flush' });
  const olayGovde = h('div', { class: 'panel-body flush' });
  const olayAlt = h('div', {});
  const konumNotu = h('p', { class: 'kaynak-not' });
  const aktifBilgi = h('span', { class: 'sub' });
  const digerleri = h('button', { class: 'btn danger', type: 'button' }, icon('logout'), 'Diğer oturumları sonlandır');
  digerleri.addEventListener('click', async () => {
    if (!await onayla({ baslik: 'Diğer tüm oturumlar sonlandırılsın mı?', metin: 'Bu tarayıcıdaki oturumunuz dışındaki tüm yönetici oturumları hemen geçersiz olur.', buton: 'Sonlandır', tehlike: true })) return;
    if (await islem(digerleri, () => api('/api/oturumlar/digerlerini-sonlandir', { yontem: 'POST' }))) oturumYukle();
  });
  const donem = h('div', { class: 'seg', role: 'group', 'aria-label': 'Analiz dönemi' }, [[1, '24 saat'], [7, '7 gün'], [30, '30 gün']].map(([k, a]) =>
    h('button', { type: 'button', 'data-k': String(k), 'aria-pressed': String(k === gun), text: a, onclick: () => { gun = k; donem.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(Number(b.dataset.k) === k))); analizYukle(); } })));
  const turSec = h('select', { class: 'select', 'aria-label': 'Olay türü' }, h('option', { value: '', text: 'Tüm olay türleri' }));
  const ipAra = h('input', { class: 'input', type: 'search', placeholder: 'IP', 'aria-label': 'IP ara', autocomplete: 'off' });
  const kAra = h('input', { class: 'input', type: 'search', placeholder: 'Kullanıcı', 'aria-label': 'Kullanıcı ara', autocomplete: 'off' });
  const ilk = tarihGirdisi('Başlangıç'), son = tarihGirdisi('Bitiş');
  const olayYenile = () => { sayfa = 1; olayYukle(); };
  [turSec, ilk, son].forEach((g) => g.addEventListener('change', olayYenile));
  [ipAra, kAra].forEach((g) => g.addEventListener('input', debounce(olayYenile, 300)));

  kok.append(
    h('div', { class: 'page-head' }, h('div', {}, h('h1', { text: 'IP ve Oturum Analiz Merkezi' }),
      h('p', { text: 'Aktif yönetici oturumları, başarılı/başarısız girişler ve kural tabanlı şüpheli IP tespiti. Engelleme mevcut IP Güvenliği sistemiyle yapılır.' })),
    h('div', { class: 'actions' }, donem, digerleri)),
    kartlar,
    panel(h('h2', {}, 'Aktif oturumlar', aktifBilgi), aktifGovde, h('button', { class: 'btn sm ghost', type: 'button', onclick: () => oturumYukle() }, icon('refresh'), 'Yenile')),
    h('div', { class: 'iki-esit genis-sol' }, panel(h('h2', {}, 'Giriş denemeleri', h('span', { class: 'sub', text: 'saatlik' })), grafikGovde), panel('Kapanan oturumlar', gecmisGovde)),
    panel(h('h2', {}, 'IP adresleri', h('span', { class: 'sub', text: 'şüpheli olanlar üstte' })), h('div', {}, ipGovde, konumNotu)),
    h('section', { class: 'panel arac-cubugu' }, turSec, h('div', { class: 'search' }, icon('search'), ipAra), h('div', { class: 'search' }, icon('user'), kAra),
      h('div', { class: 'tarih-cifti' }, ilk, h('span', { class: 'muted', text: '–' }), son),
      h('button', { class: 'btn', type: 'button', text: 'Temizle', onclick: () => { [turSec, ipAra, kAra, ilk, son].forEach((g) => { g.value = ''; }); olayYenile(); } })),
    panel('Giriş ve oturum olayları', h('div', {}, olayGovde, olayAlt)));

  async function oturumYukle() {
    try {
      const v = await api('/api/oturumlar');
      if (olu) return;
      aktifBilgi.textContent = `${v.ozet.aktif} aktif · ${v.ozet.bosta} boşta (${v.bosta_dk} dk işlem yok) · oturum süresi ${v.oturum_saat} saat`;
      temizle(aktifGovde).append(tablo(['Durum', 'IP adresi', 'Tarayıcı', 'Giriş', 'Son etkinlik', { ad: 'İstek', sinif: 'sag gizle-dar' }, ''],
        v.aktif.map((o) => {
          const bitir = o.benim ? h('span', { class: 'chip accent', text: 'Bu oturum' }) : h('button', { class: 'btn sm danger', type: 'button' }, icon('logout'), 'Sonlandır');
          if (!o.benim) bitir.addEventListener('click', async () => {
            if (!await onayla({ baslik: 'Oturum sonlandırılsın mı?', metin: `${o.son_ip} adresindeki oturum (${o.tarayici}) hemen geçersiz olur.`, buton: 'Sonlandır', tehlike: true })) return;
            if (await islem(bitir, () => api(`/api/oturumlar/${o.id}/sonlandir`, { yontem: 'POST' }))) oturumYukle();
          });
          return h('tr', {}, h('td', {}, h('span', { class: 'chip ' + (o.durum === 'aktif' ? 'ok' : ''), text: o.durum_ad })),
            h('td', {}, h('b', { class: 'mono', text: o.son_ip || '—' }), o.ip_degisti ? h('small', { class: 'warn-metin blok', text: `IP değişti · ilk: ${o.ilk_ip}` }) : null,
              o.engelli ? h('span', { class: 'chip bad', text: 'Engelli' }) : null, o.izinli ? h('span', { class: 'chip ok', text: 'İzinli' }) : null),
            h('td', { class: 'kir', title: o.tarayici_tam, text: o.tarayici }), h('td', { class: 'num nowrap', text: tarihSaat(o.giris) }),
            h('td', { class: 'num nowrap', text: once(o.son) }), h('td', { class: 'sag num gizle-dar', text: sayi(o.istek) }), h('td', { class: 'sag' }, bitir));
        }), bos('users', 'Aktif oturum yok')));
      temizle(gecmisGovde).append(v.gecmis.length ? h('ul', { class: 'feed' }, v.gecmis.slice(0, 12).map((o) => h('li', {}, h('time', { text: once(o.bitis || o.son) }),
        h('div', { class: 'metin' }, h('b', { class: 'mono', text: o.son_ip || '—' }), ' · ', h('span', { text: o.durum_ad }),
          h('div', { class: 'muted', text: `${o.tarayici} · giriş ${tarihSaat(o.giris)}${o.bitiren ? ' · ' + o.bitiren : ''}` })))))
        : h('p', { class: 'muted bos-satir', text: 'Henüz kapanan oturum yok.' }));
    } catch (err) { if (!olu) temizle(aktifGovde).append(h('div', { class: 'bos-durum' }, h('p', { text: err.message }))); }
  }

  function ipEylemleri(i) {
    const eylem = [];
    if (i.engel_id) {
      const kaldir = h('button', { class: 'btn sm', type: 'button', text: 'Engeli kaldır' });
      kaldir.addEventListener('click', async () => {
        if (!await onayla({ baslik: 'Engel kaldırılsın mı?', metin: `${i.engel_ag} yeniden Arslan Web’e erişebilecek.`, buton: 'Engeli kaldır' })) return;
        if (await islem(kaldir, () => api(`/api/guvenlik/ip/engel/${i.engel_id}`, { yontem: 'DELETE' }))) analizYukle();
      });
      eylem.push(kaldir);
    } else if (!i.izinli) {
      eylem.push(h('button', { class: 'btn sm danger', type: 'button', onclick: () => engelPenceresi(i.ip, i.nedenler[0] || `${i.basarisiz} başarısız giriş denemesi`, analizYukle) }, icon('ban'), 'Engelle'));
      const izin = h('button', { class: 'btn sm', type: 'button', title: 'Güvenilir adres: hiçbir zaman engellenmez' }, 'İzin ver');
      izin.addEventListener('click', async () => {
        if (!await onayla({ baslik: 'İzin listesine eklensin mi?', metin: `${i.ip} güvenilir kabul edilir ve hiçbir zaman (elle ya da otomatik) engellenmez.`, buton: 'Ekle' })) return;
        if (await islem(izin, () => api('/api/guvenlik/ip/izin', { yontem: 'POST', govde: { ip: i.ip, aciklama: 'IP ve Oturum Analizi’nden eklendi' } }))) analizYukle();
      });
      eylem.push(izin);
    }
    eylem.push(h('button', { class: 'btn sm ghost', type: 'button', title: 'Bu IP’nin olaylarını aşağıda göster', onclick: () => { ipAra.value = i.ip; olayYenile(); ipAra.scrollIntoView({ behavior: 'smooth', block: 'center' }); } }, icon('list')));
    return h('div', { class: 'actions sag-hiza' }, eylem);
  }

  async function analizYukle() {
    try {
      const v = await api(`/api/oturumlar/analiz?gun=${gun}`);
      if (olu) return;
      const o = v.ozet;
      temizle(kartlar).append(
        kpi('Başarılı giriş', sayi(o.basarili), `son ${gun === 1 ? '24 saat' : gun + ' gün'}`, 'ok'),
        kpi('Başarısız giriş', sayi(o.basarisiz), o.basari_orani === null ? 'kayıt yok' : `başarı oranı %${sayi(o.basari_orani, 1)}`, o.basarisiz ? 'warn' : ''),
        kpi('Farklı IP', sayi(o.farkli_ip), 'giriş deneyen adres'),
        kpi('Şüpheli IP', sayi(o.supheli_ip), 'kural tabanlı tespit', o.supheli_ip ? 'bad' : ''),
        kpi('Engelli IP', sayi(o.engelli_ip), 'bu dönemde deneyenlerden'),
        kpi('Olağan dışı saat', sayi(v.yogun_saatler.length), 'başarısız girişte ani yoğunluk', v.yogun_saatler.length ? 'warn' : ''));
      const etiket = gun === 1 ? saatDk : gunAy;
      temizle(grafikGovde).append(h('div', { class: 'grafik-baslik' }, h('b', { text: 'Saatlik giriş denemesi' }),
        h('span', { class: 'lejant' }, h('span', {}, h('i', { class: 'renk s2' }), 'Başarılı'), h('span', {}, h('i', { class: 'renk s3' }), 'Başarısız'))),
      cokluCizgi(v.saatlik, [{ k: 'basarili', ad: 'Başarılı', sinif: 's2' }, { k: 'basarisiz', ad: 'Başarısız', sinif: 's3' }], { bicim: (x) => sayi(x, x % 1 ? 1 : 0), etiket: 'Saatlik giriş denemeleri', gunlu: gun > 1, yukseklik: 180 }),
      v.yogun_saatler.length ? h('div', { class: 'uyari-listesi' }, v.yogun_saatler.map((s) => h('div', { class: 'uyari-satiri' }, onemChip('orta'),
        h('span', { text: `${tarihSaat(s.an).slice(0, 16)} saatinde ${s.basarisiz} başarısız giriş (dönem ortalamasının 3 standart sapma üzerinde)` }))))
        : h('p', { class: 'kaynak-not', text: `${etiket(Date.now() / 1000)} itibarıyla olağan dışı bir başarısız giriş yoğunluğu yok.` }));
      konumNotu.textContent = v.konum_notu + (v.kesildi ? ' Dönemde çok fazla kayıt var; analiz ilk 50.000 kayıtla sınırlandı.' : '');
      temizle(ipGovde).append(tablo(['IP adresi', { ad: 'Başarısız', sinif: 'sag' }, { ad: 'Başarılı', sinif: 'sag' }, { ad: '15 dk tepe', sinif: 'sag gizle-dar' },
        { ad: 'İlk / son', sinif: 'gizle-dar' }, 'Değerlendirme', ''],
      v.ipler.map((i) => h('tr', {}, h('td', {}, h('b', { class: 'mono', text: i.ip }),
        i.engel_id ? h('span', { class: 'chip bad' }, icon('ban'), 'Engelli') : null, i.izinli ? h('span', { class: 'chip ok', text: 'İzinli' }) : null),
      h('td', { class: 'sag num', text: sayi(i.basarisiz) }), h('td', { class: 'sag num', text: sayi(i.basarili) }), h('td', { class: 'sag num gizle-dar', text: sayi(i.yogun15) }),
      h('td', { class: 'gizle-dar num muted' }, h('span', { class: 'blok', text: tarihSaat(i.ilk).slice(0, 16) }), h('span', { class: 'blok', text: tarihSaat(i.son).slice(0, 16) })),
      h('td', { class: 'kir' }, i.onem ? onemChip(i.onem) : h('span', { class: 'chip', text: 'Normal' }), ...i.nedenler.map((nd) => h('small', { class: 'muted blok', text: nd }))),
      h('td', { class: 'sag' }, ipEylemleri(i)))),
      bos('shield', 'Bu dönemde giriş denemesi yok')));
    } catch (err) { if (!olu) temizle(ipGovde).append(h('div', { class: 'bos-durum' }, h('p', { text: err.message }))); }
  }

  async function olayYukle() {
    try {
      const v = await api('/api/oturumlar/olaylar?' + sorgu({ tur: turSec.value, ip: ipAra.value.trim(), kullanici: kAra.value.trim(), ilk: ilk.value, son: son.value, sayfa }));
      if (olu) return;
      if (!turler) { turler = v.turler; turSec.append(...Object.entries(turler).map(([k, a]) => h('option', { value: k, text: a }))); }
      temizle(olayGovde).append(tablo(['Zaman', 'Olay', 'IP adresi', 'Kullanıcı', { ad: 'Ayrıntı', sinif: 'gizle-dar' }],
        v.kayitlar.map((k) => h('tr', {}, h('td', { class: 'num nowrap', text: tarihSaat(k.zaman) }), h('td', {}, h('span', { class: 'chip ' + OLAY_SINIF(k.tur), text: k.tur_ad })),
          h('td', { class: 'mono', text: k.ip || '—' }), h('td', { text: k.kullanici || '—' }), h('td', { class: 'gizle-dar muted kir', text: k.ayrinti || '' }))),
        bos('list', 'Kayıt yok', 'Bu filtreyle eşleşen olay bulunamadı.')));
      temizle(olayAlt).append(sayfalama(v.sayfalama, (s) => { sayfa = s; olayYukle(); }));
    } catch (err) { if (!olu) temizle(olayGovde).append(h('div', { class: 'bos-durum' }, h('p', { text: err.message }))); }
  }

  oturumYukle(); analizYukle(); olayYukle();
  const t = setInterval(() => { if (!document.hidden && !document.querySelector('dialog[open]')) { oturumYukle(); analizYukle(); } }, 30000);
  return { destroy() { olu = true; clearInterval(t); } };
};
