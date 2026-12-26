/* Guvenlik bolumu: sol menulu alt sayfalar (ozet, IP, girisler, denetim kaydi, supheli, port, alarm, yedekleme) */
import { svg, $, h, icon, temizle, api, toast, onayla, pencere, sayi, tarihSaat, once, sure, debounce } from './util.js';
import { kucukCizgi, halka } from './charts.js';
import { sayfaKaydet, GUVENLIK_SAYFALARI, ONEM } from './shell.js';
const logoSembol = () => { const s = svg('svg', { class: 'logo', 'aria-hidden': 'true' }); s.append(svg('use', { href: '#logo' })); return s; };

/* ---------- Ortak parcalar ---------- */
const yukleniyor = () => h('div', { class: 'yukleniyor', text: 'Yükleniyor…' });
const hataKutusu = (m) => h('div', { class: 'bos-durum' }, h('p', { text: m }));
const bos = (ikon, baslik, metin) => h('div', { class: 'bos-durum' }, h('div', { class: 'ikon' }, icon(ikon)), h('h3', { text: baslik }), metin ? h('p', { text: metin }) : null);
const zaman = (s) => (s ? tarihSaat(s) : '—');
const onemChip = (o) => { const [ad, sinif] = ONEM[o] || ONEM.orta; return h('span', { class: 'chip ' + sinif, text: ad }); };
const kpi = (etiket, deger, alt, sinif) => h('div', { class: 'kpi ' + (sinif || '') }, h('div', { class: 'etiket', text: etiket }), h('div', { class: 'deger', text: deger }), h('div', { class: 'alt', text: alt || '' }));
const panel = (baslik, govde, ek, sinif) => h('section', { class: 'panel ' + (sinif || '') }, h('div', { class: 'panel-head' }, typeof baslik === 'string' ? h('h2', { text: baslik }) : baslik, ek || null), govde);
const baslikSatiri = (baslik, alt, ...eylem) => h('div', { class: 'page-head' }, h('div', {}, h('h1', { text: baslik }), alt ? h('p', { text: alt }) : null), eylem.length ? h('div', { class: 'actions' }, eylem) : null);
const boyut = (b) => (b === null || b === undefined ? '—' : b >= 1073741824 ? sayi(b / 1073741824, 1) + ' GB' : b >= 1048576 ? sayi(b / 1048576, 1) + ' MB' : b >= 1024 ? sayi(b / 1024, 0) + ' KB' : b + ' B');
const alan = (etiket, girdi, ipucu) => h('div', { class: 'field' }, h('label', { for: girdi.id, text: etiket }), girdi, ipucu ? h('div', { class: 'hint', text: ipucu }) : null);
let sayac = 0;
const kimlik = (on) => `${on}-${++sayac}`;

function tablo(basliklar, satirlar, bosMesaj) {
  if (!satirlar.length) return bosMesaj || bos('list', 'Kayıt yok');
  return h('table', { class: 'tbl duz' },
    h('thead', {}, h('tr', {}, basliklar.map((b) => (typeof b === 'string' ? h('th', { text: b }) : h('th', { class: b.sinif || '', text: b.ad }))))),
    h('tbody', {}, satirlar));
}

function sayfalama(sf, git) {
  const toplamSayfa = Math.max(1, Math.ceil(sf.toplam / sf.boy));
  if (sf.toplam <= sf.boy) return h('div', { class: 'sayfalama' }, h('span', { class: 'muted', text: `${sayi(sf.toplam)} kayıt` }));
  return h('div', { class: 'sayfalama' },
    h('span', { class: 'muted', text: `${sayi(sf.toplam)} kayıt · Sayfa ${sf.sayfa} / ${toplamSayfa}` }),
    h('div', { class: 'actions' },
      h('button', { class: 'btn sm', type: 'button', disabled: sf.sayfa <= 1, onclick: () => git(1), text: 'İlk' }),
      h('button', { class: 'btn sm', type: 'button', disabled: sf.sayfa <= 1, onclick: () => git(sf.sayfa - 1) }, 'Önceki'),
      h('button', { class: 'btn sm', type: 'button', disabled: sf.sayfa >= toplamSayfa, onclick: () => git(sf.sayfa + 1) }, 'Sonraki'),
      h('button', { class: 'btn sm', type: 'button', disabled: sf.sayfa >= toplamSayfa, onclick: () => git(toplamSayfa), text: 'Son' })));
}

const tarihGirdisi = (etiket) => h('input', { class: 'input', type: 'date', 'aria-label': etiket, title: etiket });
const sorgu = (o) => Object.entries(o).filter(([, v]) => v !== '' && v !== null && v !== undefined).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join('&');

async function islem(dugme, fn) {
  if (dugme) dugme.disabled = true;
  try { const j = await fn(); if (j && j.mesaj) toast(j.mesaj); return j; } catch (e) { toast(e.message, 'bad'); return null; } finally { if (dugme) dugme.disabled = false; }
}

/* IP engelleme penceresi (giris ve supheli sayfalarindan da acilir) */
export function engelPenceresi(ip, nedenOneri, sonra) {
  const ipG = h('input', { class: 'input mono', id: kimlik('e-ip'), value: ip || '', placeholder: '203.0.113.5 veya 203.0.113.0/24', autocomplete: 'off', spellcheck: 'false' });
  const nedenG = h('input', { class: 'input', id: kimlik('e-neden'), maxlength: '300', value: nedenOneri || '', placeholder: 'Örn. Tekrarlanan başarısız giriş denemeleri' });
  const sureG = h('select', { class: 'select', id: kimlik('e-sure') }, [['0', 'Süresiz'], ['60', '1 saat'], ['1440', '24 saat'], ['10080', '7 gün'], ['43200', '30 gün']].map(([v, a]) => h('option', { value: v, text: a })));
  const hata = h('div', { class: 'alert bad', role: 'alert', hidden: true });
  const kaydet = h('button', { class: 'btn danger-solid', type: 'submit' }, icon('ban'), 'Engelle');
  const form = h('form', { novalidate: true }, hata, alan('IP adresi veya ağ', ipG, 'IPv4 ve IPv6 desteklenir. Ağ için CIDR yazın (en geniş IPv4 /16, IPv6 /48).'),
    alan('Engelleme nedeni', nedenG), alan('Süre', sureG),
    h('div', { class: 'pencere-alt' }, h('button', { class: 'btn', type: 'button', text: 'Vazgeç', onclick: () => d.close() }), kaydet));
  const d = pencere([h('h2', { text: 'IP adresini engelle' }), h('p', { class: 'muted', text: 'Engel yalnızca Arslan Web uygulamasına erişimi kapatır; SSH ve sunucunun diğer servisleri etkilenmez.' }), form]);
  form.addEventListener('submit', async (e) => {
    e.preventDefault(); hata.hidden = true; kaydet.disabled = true;
    try { const j = await api('/api/guvenlik/ip/engel', { yontem: 'POST', govde: { ip: ipG.value, neden: nedenG.value, sure: Number(sureG.value) } }); d.close(); toast(j.mesaj); if (sonra) sonra(); }
    catch (err) { hata.textContent = err.message; hata.hidden = false; } finally { kaydet.disabled = false; }
  });
  setTimeout(() => (ip ? nedenG : ipG).focus(), 30);
}

/* ---------- Bolum iskeleti (sol menu) ---------- */
export const ALT = {};

sayfaKaydet('guvenlik', (kok, ilkAlt) => {
  const linkler = {};
  const menu = h('nav', { class: 'yan-menu', 'aria-label': 'Güvenlik sayfaları' },
    h('div', { class: 'yan-menu-bas' }, logoSembol(), 'Güvenlik'),
    GUVENLIK_SAYFALARI.map((s) => (linkler[s.r] = h('a', { href: '#/guvenlik/' + s.r, 'data-r': s.r }, icon(s.ikon), h('span', { text: s.ad }),
      s.sayac ? h('span', { class: 'sayac', id: 'yan-alarm-sayac', hidden: true }) : null))));
  const icerik = h('div', { class: 'guv-icerik' });
  kok.append(h('div', { class: 'guv-duzen' }, menu, icerik));
  let aktif = null;

  function ac(alt) {
    if (!ALT[alt]) alt = 'ozet';
    Object.entries(linkler).forEach(([r, a]) => (r === alt ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current')));
    if (aktif && aktif.destroy) { try { aktif.destroy(); } catch (e) { /* bos */ } }
    temizle(icerik);
    const s = GUVENLIK_SAYFALARI.find((x) => x.r === alt);
    document.title = `${s ? s.ad : 'Güvenlik'} · Arslan Web`;
    aktif = ALT[alt](icerik) || null;
  }
  const nabiz = (e) => { const n = e.detail.nabiz, s = $('#yan-alarm-sayac'); if (s) { s.hidden = !n.aktif_alarm; s.textContent = n.aktif_alarm; } };
  document.addEventListener('nabiz', nabiz);
  { const ust = $('#alarm-sayac'), yan = $('#yan-alarm-sayac'); if (ust && yan) { yan.hidden = ust.hidden; yan.textContent = ust.textContent; } }
  ac(ilkAlt);
  return { param: (p) => { ac(p); window.scrollTo(0, 0); }, destroy() { document.removeEventListener('nabiz', nabiz); if (aktif && aktif.destroy) aktif.destroy(); } };
});

/* ======================= OZET ======================= */
ALT.ozet = (kok) => {
  let olu = false;
  const govde = h('div', {}, yukleniyor());
  kok.append(baslikSatiri('Güvenlik Özeti', 'Alarmlar, şüpheli etkinlikler, girişler, portlar ve yedeklerin tek bakışta durumu.'), govde);
  async function yukle() {
    try {
      const v = await api('/api/guvenlik/ozet');
      if (olu) return;
      const yd = v.yedek, son = yd.son;
      const yedekMetni = son ? (son.durum === 'basarili' ? 'Başarılı' : 'Başarısız') : 'Henüz yok';
      const kartlar = h('section', { class: 'kpis guv-kpis' },
        kpi('Aktif alarm', sayi(v.aktif_alarm), v.aktif_alarm ? Object.entries(v.alarm).map(([o, n]) => `${n} ${ONEM[o][0].toLocaleLowerCase('tr')}`).join(', ') : 'sorun yok', v.aktif_alarm ? 'bad' : 'ok'),
        kpi('Açık şüpheli etkinlik', sayi(v.supheli_acik), 'incelenmeyi bekliyor', v.supheli_acik ? 'warn' : ''),
        kpi('Başarısız giriş (24 sa)', sayi(v.giris.basarisiz), `${v.giris.ip} farklı IP · ${v.giris.basarili} başarılı`, v.giris.basarisiz >= 10 ? 'warn' : ''),
        kpi('Engelli IP', sayi(v.engelli_ip), `${v.izinli_ip} adres izin listesinde`),
        kpi('Beklenmeyen port', sayi(v.port.beklenmeyen), `${v.port.acik} dinleyen · ${v.port.onaysiz} onaylanmamış`, v.port.beklenmeyen ? 'bad' : ''),
        kpi('Son yedek', yedekMetni, son ? once(son.bas) : (yd.plan.siklik === 'kapali' ? 'plan kapalı' : 'ilk planlı yedek bekleniyor'), son && son.durum !== 'basarili' ? 'bad' : son ? 'ok' : ''));
      const o = v.ornek;
      const sistem = o ? h('div', {},
        h('div', { class: 'gauges' }, ...[['CPU', o.cpu], ['RAM', o.ram], ['Disk', o.disk]].map(([ad, d]) => h('div', {}, halka(d || 0), h('div', { class: 'gauge-ad', text: ad })))),
        h('div', { class: 'guv-seri' }, ...[['CPU %', 'cpu'], ['RAM %', 'ram'], ['TCP bağlantı', 'baglanti']].map(([ad, k]) => h('div', {}, h('small', { class: 'muted', text: ad }), kucukCizgi(v.seri.map((x) => x[k]), { w: 92, hh: 30 }), h('b', { class: 'num', text: o[k] === null ? '—' : sayi(o[k], k === 'baglanti' ? 0 : 1) })))),
        h('p', { class: 'kaynak-not', text: `Son ölçüm ${tarihSaat(o.an)} · dakikada bir ölçülür, 3 saatlik eğilim gösterilir.` }))
        : bos('activity', 'Henüz ölçüm yok', 'Servis başladıktan yaklaşık bir dakika sonra ilk ölçüm görünür.');
      const supheliListe = v.son_supheli.length ? h('ul', { class: 'feed' }, v.son_supheli.map((s) => h('li', {}, h('time', { text: once(s.son) }),
        h('div', { class: 'metin' }, onemChip(s.onem), ' ', h('b', { text: s.baslik }), h('div', { class: 'muted', text: s.neden }))))) : bos('check', 'Şüpheli etkinlik yok');
      const denetimListe = v.son_denetim.length ? h('ul', { class: 'feed' }, v.son_denetim.map((d) => h('li', {}, h('time', { text: once(d.zaman) }),
        h('div', { class: 'metin' }, h('b', { text: v.turler[d.tur] || d.tur }), h('div', { class: 'muted', text: `${d.aciklama} · ${d.kullanici}${d.ip ? ' · ' + d.ip : ''}` }))))) : bos('list', 'Kayıt yok');
      const yedekSatir = h('div', { class: 'panel-body' }, h('p', {}, son ? `Son yedek: ${tarihSaat(son.bas)} · ${son.durum === 'basarili' ? 'başarılı' : 'başarısız'}` : 'Henüz yedek alınmadı.'),
        h('p', { class: 'muted' }, yd.sonraki ? `Sonraki planlı yedek: ${tarihSaat(yd.sonraki)}` : 'Otomatik yedekleme kapalı.'));
      temizle(govde).append(kartlar, h('div', { class: 'cols' },
        h('div', {}, panel('Son şüpheli etkinlikler', supheliListe, h('a', { class: 'btn sm ghost', href: '#/guvenlik/supheli' }, 'Tümü', icon('chevron'))),
          panel('Son güvenlik olayları', denetimListe, h('a', { class: 'btn sm ghost', href: '#/guvenlik/olaylar' }, 'Tümü', icon('chevron')))),
        h('div', {}, panel('Sunucu kaynakları', sistem), panel('Yedekleme', yedekSatir, h('a', { class: 'btn sm ghost', href: '#/guvenlik/yedekler' }, 'Yönet', icon('chevron'))))));
    } catch (err) { if (!olu) temizle(govde).append(hataKutusu(err.message)); }
  }
  yukle();
  const t = setInterval(() => { if (!document.hidden) yukle(); }, 30000);
  return { destroy() { olu = true; clearInterval(t); } };
};

/* ======================= IP GUVENLIGI ======================= */
ALT.ipler = (kok) => {
  let olu = false;
  const ust = h('div', {});
  const engelGovde = h('div', { class: 'panel-body flush' }, yukleniyor());
  const izinGovde = h('div', { class: 'panel-body flush' });
  const erisimGovde = h('div', { class: 'panel-body flush' });
  const otoGovde = h('div', { class: 'panel-body' });
  const erisimBilgi = h('span', { class: 'sub' });
  const yenileDugme = h('button', { class: 'btn sm ghost', type: 'button', title: 'Listeyi şimdi yenile' }, icon('refresh'), 'Yenile');
  yenileDugme.addEventListener('click', () => islem(yenileDugme, yukle));
  const engelDugme = h('button', { class: 'btn primary', type: 'button', onclick: () => engelPenceresi('', '', yukle) }, icon('ban'), 'IP engelle');
  const izinIp = h('input', { class: 'input mono', id: kimlik('iz-ip'), placeholder: '198.51.100.7 veya 198.51.100.0/24', autocomplete: 'off', spellcheck: 'false' });
  const izinAciklama = h('input', { class: 'input', id: kimlik('iz-ac'), maxlength: '200', placeholder: 'Örn. Ofis bağlantısı' });
  const izinEkle = h('button', { class: 'btn', type: 'submit' }, icon('plus'), 'İzin listesine ekle');
  const izinForm = h('form', { class: 'satir-form', novalidate: true }, alan('IP adresi veya ağ', izinIp), alan('Açıklama', izinAciklama), izinEkle);
  izinForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    const j = await islem(izinEkle, () => api('/api/guvenlik/ip/izin', { yontem: 'POST', govde: { ip: izinIp.value, aciklama: izinAciklama.value } }));
    if (j) { izinIp.value = ''; izinAciklama.value = ''; yukle(); }
  });

  kok.append(baslikSatiri('IP Güvenliği', 'Engellenen adresler yalnızca Arslan Web uygulamasına erişemez. SSH ve sunucunun geri kalanı etkilenmez.', engelDugme), ust,
    panel('Engellenen IP adresleri', engelGovde),
    h('div', { class: 'iki-esit' },
      panel('İzin listesi (güvenilir adresler)', h('div', {}, h('div', { class: 'panel-body' }, h('p', { class: 'muted', text: 'Bu listedeki adresler hiçbir zaman engellenmez (elle ya da otomatik). Yerel adresler (127.0.0.1, ::1) her zaman izinlidir.' }), izinForm), izinGovde)),
      panel('Otomatik engelleme', otoGovde)),
    panel(h('h2', {}, 'Engelli adreslerden gelen erişim denemeleri', erisimBilgi), erisimGovde, yenileDugme));

  function otoFormu(o) {
    const sw = h('button', { class: 'switch', type: 'button', role: 'switch', 'aria-checked': String(!!o.etkin), 'aria-label': 'Otomatik engelleme' });
    sw.addEventListener('click', () => sw.setAttribute('aria-checked', String(sw.getAttribute('aria-checked') !== 'true')));
    const sayiG = (id, v, min, max) => h('input', { class: 'input', id: kimlik(id), type: 'number', min, max, value: v });
    const esik = sayiG('o-esik', o.esik, 3, 1000), pen = sayiG('o-pen', o.pencere, 1, 1440), sur = sayiG('o-sur', o.sure, 1, 10080);
    const kaydet = h('button', { class: 'btn primary', type: 'button', text: 'Kaydet' });
    kaydet.addEventListener('click', () => islem(kaydet, () => api('/api/guvenlik/ip/otomatik', { yontem: 'PUT', govde: { etkin: sw.getAttribute('aria-checked') === 'true', esik: Number(esik.value), pencere: Number(pen.value), sure: Number(sur.value) } })));
    return [h('div', { class: 'ayar-satir ic' }, h('div', {}, h('b', { text: 'Tekrarlanan başarısız girişte geçici engel' }), h('small', { text: 'Varsayılan kapalı. İzin listesindeki ve yerel adresler hiçbir zaman otomatik engellenmez.' })), sw),
      h('div', { class: 'form-row' }, alan('Başarısız deneme', esik), alan('Pencere (dk)', pen), alan('Engel süresi (dk)', sur)), kaydet];
  }

  // Her bolum ayri cizilir: birinde hata olursa digerleri (ozellikle erisim denemeleri tablosu) yine gorunur.
  function bolum(govde, ciz) {
    try { ciz(); } catch (err) { console.error(err); temizle(govde).append(hataKutusu('Bu bölüm gösterilemedi: ' + err.message)); }
  }
  let otoCizildi = false, yukleniyorMu = false;

  async function yukle() {
    if (yukleniyorMu) return;
    yukleniyorMu = true;
    let v;
    try { v = await api('/api/guvenlik/ip'); } catch (err) {
      if (!olu) { temizle(engelGovde).append(hataKutusu(err.message)); temizle(erisimGovde).append(hataKutusu(err.message)); }
      return;
    } finally { yukleniyorMu = false; }
    if (olu) return;
    erisimBilgi.textContent = `${sayi(v.erisim_ozet.istek)} istek · ${sayi(v.erisim_ozet.kayit)} kayıt · güncellendi ${new Date().toLocaleTimeString('tr-TR')}`;
    bolum(ust, () => {
      temizle(ust);
      if (v.devre_disi) ust.append(h('div', { class: 'alert warn bosluk', text: 'IP_ENGEL_DEVRE_DISI=1 ortam değişkeni ayarlı: engeller şu anda uygulanmıyor (acil durum modu).' }));
      if (v.vekil_uyari) ust.append(h('div', { class: 'alert warn bosluk', text: 'İstekler bir ters vekil (Caddy/nginx) üzerinden geliyor ama TRUST_PROXY=1 ayarlı değil. Bu durumda uygulama gerçek ziyaretçi IP’sini göremez ve IP engelleme etkisiz kalır.' }));
      const izinDugme = h('button', { class: 'btn sm', type: 'button' }, icon('plus'), 'İzin listesine ekle');
      izinDugme.addEventListener('click', async () => {
        if (await islem(izinDugme, () => api('/api/guvenlik/ip/izin', { yontem: 'POST', govde: { ip: v.benim_ip, aciklama: 'Yönetici adresi' } }))) yukle();
      });
      ust.append(h('section', { class: 'panel bosluk' }, h('div', { class: 'ayar-satir' },
        h('div', {}, h('b', {}, 'Şu anki IP adresiniz: ', h('span', { class: 'mono', text: v.benim_ip || '—' })),
          h('small', { text: v.benim_izinli ? 'Bu adres izinli; yanlışlıkla engellenemez.' : 'Kendinizi kilitlememek için adresinizi izin listesine eklemeniz önerilir. Kendi adresinizi kapsayan bir engel zaten reddedilir.' })),
        v.benim_izinli ? h('span', { class: 'chip ok' }, icon('check'), 'İzinli') : izinDugme)));
    });
    bolum(engelGovde, () => {
      const satirlar = v.engeller.map((e) => {
        const kaldir = h('button', { class: 'btn sm', type: 'button', text: 'Engeli kaldır' });
        kaldir.addEventListener('click', async () => {
          if (await onayla({ baslik: 'Engel kaldırılsın mı?', metin: `${e.ag} yeniden Arslan Web’e erişebilecek.`, buton: 'Engeli kaldır' })) {
            if (await islem(kaldir, () => api(`/api/guvenlik/ip/engel/${e.id}`, { yontem: 'DELETE' }))) yukle();
          }
        });
        return h('tr', {},
          h('td', {}, h('b', { class: 'mono', text: e.ag }), e.aktif ? null : h('small', { class: 'muted', text: ' (süresi doldu)' })),
          h('td', { class: 'kir', text: e.neden }),
          h('td', {}, h('span', { class: 'chip ' + (e.kaynak === 'otomatik' ? 'warn' : ''), text: e.kaynak === 'otomatik' ? 'Otomatik' : e.ekleyen })),
          h('td', { class: 'num', text: zaman(e.olusma) }),
          h('td', { class: 'num', text: e.bitis ? tarihSaat(e.bitis) : 'Süresiz' }),
          h('td', { class: 'sag num', text: sayi(e.deneme) }),
          h('td', { class: 'num muted', text: e.son_deneme ? once(e.son_deneme) : '—' }),
          h('td', { class: 'sag' }, kaldir));
      });
      temizle(engelGovde).append(tablo(['Adres', 'Neden', 'Ekleyen', 'Eklenme', 'Bitiş', { ad: 'Deneme', sinif: 'sag' }, 'Son deneme', ''], satirlar,
        bos('shield', 'Engelli IP yok', 'Bir adresi engellemek için sağ üstteki düğmeyi kullanın.')));
    });
    bolum(izinGovde, () => {
      const satirlar = v.izinler.map((i) => {
        const cikar = h('button', { class: 'icon-sm bad', type: 'button', 'aria-label': i.ag + ' izin listesinden çıkar', title: 'Listeden çıkar' }, icon('trash'));
        cikar.addEventListener('click', async () => {
          if (await onayla({ baslik: 'İzin listesinden çıkarılsın mı?', metin: `${i.ag} artık engellenebilir.`, buton: 'Çıkar', tehlike: true })) {
            if (await islem(cikar, () => api(`/api/guvenlik/ip/izin/${i.id}`, { yontem: 'DELETE' }))) yukle();
          }
        });
        return h('tr', {}, h('td', { class: 'mono', text: i.ag }), h('td', { class: 'kir', text: i.aciklama }),
          h('td', { class: 'num', text: zaman(i.olusma) }), h('td', { class: 'sag' }, cikar));
      });
      temizle(izinGovde).append(tablo(['Adres', 'Açıklama', 'Eklenme', ''], satirlar, h('p', { class: 'muted bos-satir', text: 'İzin listesi boş.' })));
    });
    if (!otoCizildi) bolum(otoGovde, () => { temizle(otoGovde).append(...otoFormu(v.otomatik)); otoCizildi = true; });
    bolum(erisimGovde, () => {
      const satirlar = v.erisimler.map((e) => h('tr', {},
        h('td', { class: 'num nowrap', text: tarihSaat(e.zaman) }),
        h('td', { class: 'mono', text: e.ip }),
        h('td', { class: 'mono muted', text: e.ag || '—' }),
        h('td', { class: 'mono kir' }, h('span', { class: 'chip', text: e.yontem || '?' }), ' ', e.yol || '/'),
        h('td', { class: 'sag num', text: sayi(e.adet) })));
      temizle(erisimGovde).append(tablo(['Zaman', 'IP', 'Eşleşen engel', 'İstek', { ad: 'Adet', sinif: 'sag' }], satirlar,
        h('p', { class: 'muted bos-satir', text: 'Engelli bir adresten erişim denemesi kaydedilmedi.' })));
    });
  }
  yukle();
  const t = setInterval(() => { if (!document.hidden) yukle(); }, 15000);
  return { destroy() { olu = true; clearInterval(t); } };
};

/* ======================= GIRIS DENEMELERI ======================= */
ALT.girisler = (kok) => {
  let olu = false, sayfa = 1, durum = 'tum';
  const kartlar = h('section', { class: 'kpis uclu' });
  const ipGovde = h('div', { class: 'panel-body flush' });
  const govde = h('div', { class: 'panel-body flush' }, yukleniyor());
  const alt = h('div', {});
  const ipAra = h('input', { class: 'input', type: 'search', placeholder: 'IP ara', 'aria-label': 'IP ara', autocomplete: 'off' });
  const ilk = tarihGirdisi('Başlangıç'), son = tarihGirdisi('Bitiş');
  const seg = h('div', { class: 'seg', role: 'group', 'aria-label': 'Sonuç' }, [['tum', 'Tümü'], ['basarisiz', 'Başarısız'], ['basarili', 'Başarılı']].map(([k, a]) =>
    h('button', { type: 'button', 'data-k': k, 'aria-pressed': String(k === durum), text: a, onclick: () => { durum = k; seg.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.k === k))); sayfa = 1; yukle(); } })));
  const filtre = h('section', { class: 'panel arac-cubugu' }, seg, h('div', { class: 'search' }, icon('search'), ipAra), h('div', { class: 'tarih-cifti' }, ilk, h('span', { class: 'muted', text: '–' }), son),
    h('button', { class: 'btn', type: 'button', text: 'Temizle', onclick: () => { ipAra.value = ''; ilk.value = ''; son.value = ''; sayfa = 1; yukle(); } }));
  ipAra.addEventListener('input', debounce(() => { sayfa = 1; yukle(); }, 300));
  [ilk, son].forEach((g) => g.addEventListener('change', () => { sayfa = 1; yukle(); }));
  kok.append(baslikSatiri('Giriş Denemeleri', 'Başarılı ve başarısız girişler. Şifreler ve gizli bilgiler hiçbir zaman kaydedilmez.'), kartlar,
    panel(h('h2', {}, 'Tekrar deneyen IP adresleri', h('span', { class: 'sub', text: 'son 24 saat' })), ipGovde), filtre, panel('Giriş kayıtları', h('div', {}, govde, alt)));

  async function yukle() {
    try {
      const v = await api('/api/guvenlik/girisler?' + sorgu({ durum, ip: ipAra.value.trim(), ilk: ilk.value, son: son.value, sayfa }));
      if (olu) return;
      temizle(kartlar).append(kpi('Başarısız (24 sa)', sayi(v.ozet.basarisiz24), 'hatalı, kilitli ya da engelli', v.ozet.basarisiz24 ? 'warn' : ''),
        kpi('Başarılı (24 sa)', sayi(v.ozet.basarili24), 'oturum açıldı', 'ok'), kpi('Şüpheli IP', sayi(v.ozet.supheli_ip), '5+ başarısız ya da art arda 3+', v.ozet.supheli_ip ? 'bad' : ''));
      temizle(ipGovde).append(tablo(['IP', { ad: 'Başarısız', sinif: 'sag' }, { ad: 'Art arda', sinif: 'sag' }, { ad: 'Başarılı', sinif: 'sag' }, 'Son deneme', 'Değerlendirme', ''],
        v.ipler.map((i) => h('tr', {}, h('td', { class: 'mono', text: i.ip }), h('td', { class: 'sag num', text: sayi(i.basarisiz) }), h('td', { class: 'sag num', text: sayi(i.ardisik) }),
          h('td', { class: 'sag num', text: sayi(i.basarili) }), h('td', { class: 'num', text: once(i.son) }),
          h('td', {}, i.engelli ? h('span', { class: 'chip bad' }, icon('ban'), 'Engelli') : i.supheli ? h('span', { class: 'chip warn', title: i.neden }, icon('alert'), 'Şüpheli') : h('span', { class: 'chip', text: 'Normal' }),
            i.izinli ? h('span', { class: 'chip ok', text: 'İzinli' }) : null, i.neden ? h('small', { class: 'muted blok', text: i.neden }) : null),
          h('td', { class: 'sag' }, !i.engelli && !i.izinli ? h('button', { class: 'btn sm danger', type: 'button', onclick: () => engelPenceresi(i.ip, `${i.basarisiz} başarısız giriş denemesi (24 saat)`, yukle) }, icon('ban'), 'Engelle') : null))),
        h('p', { class: 'muted bos-satir', text: 'Son 24 saatte başarısız giriş yok.' })));
      temizle(govde).append(tablo(['Zaman', 'IP', 'Kullanıcı', 'Sonuç', 'Ayrıntı', { ad: 'Tarayıcı', sinif: 'gizle-dar' }],
        v.kayitlar.map((k) => h('tr', {}, h('td', { class: 'num', text: tarihSaat(k.zaman) }), h('td', { class: 'mono', text: k.ip }), h('td', { text: k.kullanici }),
          h('td', {}, k.basarili ? h('span', { class: 'chip ok' }, icon('check'), 'Başarılı') : h('span', { class: 'chip bad' }, icon('x'), 'Başarısız')),
          h('td', { class: 'muted', text: k.neden_ad }), h('td', { class: 'gizle-dar muted kir kisa', text: k.tarayici || '—', title: k.tarayici || '' }))),
        bos('key', 'Kayıt yok', 'Bu filtreyle eşleşen giriş denemesi bulunamadı.')));
      temizle(alt).append(sayfalama(v.sayfalama, (s) => { sayfa = s; yukle(); }));
    } catch (err) { if (!olu) temizle(govde).append(hataKutusu(err.message)); }
  }
  yukle();
  return { destroy() { olu = true; } };
};

/* ======================= GUVENLIK OLAYLARI (DENETIM) ======================= */
ALT.olaylar = (kok) => {
  let olu = false, sayfa = 1, turler = null;
  const turSec = h('select', { class: 'select', 'aria-label': 'Olay türü' }, h('option', { value: '', text: 'Tüm olay türleri' }));
  const durumSec = h('select', { class: 'select dar', 'aria-label': 'Durum' }, [['', 'Tüm sonuçlar'], ['1', 'Başarılı'], ['0', 'Başarısız']].map(([v, a]) => h('option', { value: v, text: a })));
  const ipAra = h('input', { class: 'input', type: 'search', placeholder: 'IP', 'aria-label': 'IP ara', autocomplete: 'off' });
  const kAra = h('input', { class: 'input', type: 'search', placeholder: 'Kullanıcı', 'aria-label': 'Kullanıcı ara', autocomplete: 'off' });
  const ilk = tarihGirdisi('Başlangıç'), son = tarihGirdisi('Bitiş');
  const govde = h('div', { class: 'panel-body flush' }, yukleniyor());
  const alt = h('div', {});
  const notlar = h('p', { class: 'muted rapor-not' });
  const dogrula = h('button', { class: 'btn', type: 'button' }, icon('shield'), 'Bütünlüğü doğrula');
  dogrula.addEventListener('click', async () => {
    const j = await islem(dogrula, () => api('/api/guvenlik/olaylar/dogrula'));
    if (j) toast(j.saglam ? `${sayi(j.toplam)} kayıt doğrulandı: kayıt zinciri sağlam.` : `Değiştirilmiş görünen kayıtlar: #${j.bozuk.join(', #')}`, j.saglam ? 'ok' : 'bad', 8000);
  });
  const yenile = () => { sayfa = 1; yukle(); };
  [turSec, durumSec, ilk, son].forEach((g) => g.addEventListener('change', yenile));
  [ipAra, kAra].forEach((g) => g.addEventListener('input', debounce(yenile, 300)));
  kok.append(baslikSatiri('Güvenlik Olayları', 'Uygulamadaki önemli işlemlerin merkezi ve değiştirilemez kaydı (işlem geçmişi). En yeni olaylar üstte.', dogrula),
    h('section', { class: 'panel arac-cubugu' }, turSec, durumSec, h('div', { class: 'search' }, icon('search'), ipAra), h('div', { class: 'search' }, icon('user'), kAra),
      h('div', { class: 'tarih-cifti' }, ilk, h('span', { class: 'muted', text: '–' }), son),
      h('button', { class: 'btn', type: 'button', text: 'Temizle', onclick: () => { [turSec, durumSec, ipAra, kAra, ilk, son].forEach((g) => { g.value = ''; }); yenile(); } })),
    panel('Olay kayıtları', h('div', {}, govde, alt)), notlar);

  async function yukle() {
    try {
      const v = await api('/api/guvenlik/olaylar?' + sorgu({ tur: turSec.value, durum: durumSec.value, ip: ipAra.value.trim(), kullanici: kAra.value.trim(), ilk: ilk.value, son: son.value, sayfa }));
      if (olu) return;
      if (!turler) { turler = v.turler; turSec.append(...Object.entries(turler).map(([k, a]) => h('option', { value: k, text: a }))); }
      notlar.textContent = `Kayıtlar ${v.saklama_gun} gün saklanır; bu süre dolmadan silinemez veya değiştirilemez. Her kayıt bir öncekine imzayla bağlıdır; “Bütünlüğü doğrula” veritabanında elle yapılmış bir değişikliği ortaya çıkarır. Parola, SECRET_KEY ve jetonlar kayda yazılmaz.`;
      temizle(govde).append(tablo(['Zaman', 'Olay', 'Açıklama', 'Kullanıcı', 'Kaynak IP', 'Sonuç'],
        v.kayitlar.map((k) => h('tr', {}, h('td', { class: 'num nowrap', text: tarihSaat(k.zaman) }), h('td', {}, h('span', { class: 'chip ' + turSinif(k.tur), text: v.turler[k.tur] || k.tur })),
          h('td', { class: 'kir', text: k.aciklama }), h('td', { text: k.kullanici }), h('td', { class: 'mono', text: k.ip || '—' }),
          h('td', {}, k.basarili ? h('span', { class: 'chip ok', text: 'Başarılı' }) : h('span', { class: 'chip bad', text: 'Başarısız' })))),
        bos('list', 'Kayıt yok', 'Bu filtreyle eşleşen olay bulunamadı.')));
      temizle(alt).append(sayfalama(v.sayfalama, (s) => { sayfa = s; yukle(); }));
    } catch (err) { if (!olu) temizle(govde).append(hataKutusu(err.message)); }
  }
  yukle();
  return { destroy() { olu = true; } };
};
const turSinif = (t) => (/basarisiz|engellendi|supheli_tespit|port_acildi/.test(t) ? 'warn' : /alarm_olus|alarm_tet/.test(t) ? 'bad' : /giris_basarili|tamamlandi|cozuldu|kaldirildi/.test(t) ? 'ok' : /ayar|hedef|yedek|ip_izin/.test(t) ? 'accent' : '');

/* ======================= SUPHELI ETKINLIKLER ======================= */
ALT.supheli = (kok) => {
  let olu = false, sayfa = 1;
  const onemSec = h('select', { class: 'select dar', 'aria-label': 'Önem' }, h('option', { value: '', text: 'Tüm önem dereceleri' }), ...Object.entries(ONEM).map(([k, [a]]) => h('option', { value: k, text: a })));
  const durumSec = h('select', { class: 'select dar', 'aria-label': 'Durum' }, [['acik', 'Açık'], ['incelendi', 'İncelendi'], ['yoksayildi', 'Yok sayıldı'], ['', 'Tümü']].map(([v, a]) => h('option', { value: v, text: a })));
  const dagilim = h('div', { class: 'actions' });
  const liste = h('div', {}, yukleniyor());
  const alt = h('div', {});
  [onemSec, durumSec].forEach((g) => g.addEventListener('change', () => { sayfa = 1; yukle(); }));
  kok.append(baslikSatiri('Şüpheli Etkinlikler', 'Kural tabanlı tespitler. Bir kaydın burada görünmesi doğrulanmış bir saldırı anlamına gelmez; her kaydın tespit nedeni yazılıdır.'),
    h('section', { class: 'panel arac-cubugu' }, onemSec, durumSec, h('div', { class: 'ara-bosluk' }), dagilim),
    panel('Tespitler', h('div', {}, liste, alt)),
    h('details', { class: 'muted rapor-not' }, h('summary', { text: 'Neler tespit edilir?' }),
      h('ul', {}, ['Kısa sürede çok sayıda başarısız giriş (Alarm Yönetimi’ndeki eşik ve pencere)', 'Aynı IP’den 15 dakikada 5+ başarısız giriş', 'Engellenmiş IP’den erişim girişimi',
        'Kurulu TCP bağlantı sayısında olağandışı artış (son ölçümlerin ortancasının 3 katı ve en az +100)', 'Beklenen listesinde olmayan yeni port',
        'CPU/RAM eşiğin üzerinde kalması ya da son 30 dakikaya göre ani yükselme', 'Disk doluluğunun eşiğe ulaşması'].map((m) => h('li', { text: m })))));

  async function durumYap(k, d, b) { if (await islem(b, () => api(`/api/guvenlik/supheli/${k.id}/durum`, { yontem: 'POST', govde: { durum: d } }))) yukle(); }
  async function yukle() {
    try {
      const v = await api('/api/guvenlik/supheli?' + sorgu({ onem: onemSec.value, durum: durumSec.value, sayfa }));
      if (olu) return;
      temizle(dagilim).append(...['kritik', 'yuksek', 'orta', 'dusuk', 'bilgi'].filter((o) => v.dagilim[o]).map((o) => h('span', { class: 'chip ' + ONEM[o][1], text: `${v.dagilim[o]} ${ONEM[o][0].toLocaleLowerCase('tr')}` })));
      temizle(liste);
      if (!v.kayitlar.length) liste.append(bos('check', 'Kayıt yok', durumSec.value === 'acik' ? 'İncelenmeyi bekleyen şüpheli etkinlik yok.' : 'Bu filtreyle eşleşen kayıt yok.'));
      v.kayitlar.forEach((k) => liste.append(h('article', { class: 'supheli-oge' },
        h('div', { class: 'ust' }, onemChip(k.onem), h('b', { text: k.baslik }), h('span', { class: 'chip ' + (k.durum === 'acik' ? 'warn' : ''), text: { acik: 'Açık', incelendi: 'İncelendi', yoksayildi: 'Yok sayıldı' }[k.durum] })),
        h('p', {}, h('span', { class: 'muted', text: 'Tespit nedeni: ' }), k.neden),
        h('div', { class: 'alt' }, h('small', { class: 'muted', text: `İlk: ${tarihSaat(k.ilk)} · Son: ${tarihSaat(k.son)} · ${k.tekrar} kez${k.ip ? ' · IP ' + k.ip : ''}${k.inceleyen ? ` · ${k.inceleyen} tarafından işaretlendi` : ''}` }),
          h('div', { class: 'actions' },
            k.engellenebilir ? h('button', { class: 'btn sm danger', type: 'button', onclick: () => engelPenceresi(k.ip, k.baslik, yukle) }, icon('ban'), 'IP’yi engelle') : null,
            k.engelli ? h('span', { class: 'chip bad' }, icon('ban'), 'IP engelli') : null,
            k.durum !== 'incelendi' ? h('button', { class: 'btn sm', type: 'button', onclick: (e) => durumYap(k, 'incelendi', e.currentTarget) }, icon('check'), 'İncelendi') : null,
            k.durum === 'acik' ? h('button', { class: 'btn sm ghost', type: 'button', onclick: (e) => durumYap(k, 'yoksayildi', e.currentTarget), text: 'Yok say' }) : null,
            k.durum !== 'acik' ? h('button', { class: 'btn sm ghost', type: 'button', onclick: (e) => durumYap(k, 'acik', e.currentTarget), text: 'Yeniden aç' }) : null)))));
      temizle(alt).append(sayfalama(v.sayfalama, (s) => { sayfa = s; yukle(); }));
    } catch (err) { if (!olu) temizle(liste).append(hataKutusu(err.message)); }
  }
  yukle();
  return { destroy() { olu = true; } };
};

/* ======================= PORT IZLEME ======================= */
ALT.portlar = (kok) => {
  let olu = false;
  const tara = h('button', { class: 'btn', type: 'button' }, icon('refresh'), 'Şimdi tara');
  const ust = h('div', {});
  const kartlar = h('section', { class: 'kpis guv-kpis dortlu' });
  const govde = h('div', { class: 'panel-body flush' }, yukleniyor());
  const gecmis = h('div', { class: 'panel-body flush' });
  const beklenen = h('div', { class: 'panel-body' });
  tara.addEventListener('click', async () => { if (await islem(tara, () => api('/api/guvenlik/portlar/tara', { yontem: 'POST' }))) yukle(); });
  kok.append(baslikSatiri('Port İzleme', 'Sunucuda dinleyen TCP ve UDP portları. Salt okunur: panelden port kapatılmaz, firewall değiştirilmez.', tara), ust, kartlar,
    panel('Dinleyen portlar', govde), h('div', { class: 'iki-esit genis-sol' }, panel('Açılan ve kapanan portlar', gecmis), panel('Beklenen portlar', beklenen)));

  const durumChip = (p) => (p.durum === 'beklenen' ? h('span', { class: 'chip ok', title: p.beklenen_aciklama || '' }, icon('check'), 'Beklenen')
    : p.durum === 'taban' ? h('span', { class: 'chip', title: 'İzleme başladığında zaten açıktı; henüz onaylanmadı.' }, 'İlk taramadan')
      : h('span', { class: 'chip bad' }, icon('alert'), 'Beklenmeyen'));
  async function beklenenYap(p, deger, b) {
    let aciklama = '';
    if (deger) aciklama = p.islem || '';
    if (await islem(b, () => api('/api/guvenlik/portlar/beklenen', { yontem: 'POST', govde: { proto: p.proto, port: p.port, beklenen: deger, aciklama } }))) yukle();
  }
  async function yukle() {
    try {
      const v = await api('/api/guvenlik/portlar');
      if (olu) return;
      temizle(ust);
      if (v.yetki_uyari) ust.append(h('div', { class: 'alert warn bosluk', text: 'Uygulama root olmayan bir kullanıcıyla çalıştığı için başka kullanıcılara ait süreçlerin adı ve PID’si okunamıyor (“—”). Port listesi yine de eksiksizdir.' }));
      const dis = v.portlar.filter((p) => !p.yerel);
      temizle(kartlar).append(kpi('Dinleyen port', sayi(v.portlar.length), `${dis.length} tanesi dış ağa açık`),
        kpi('Beklenmeyen', sayi(v.portlar.filter((p) => p.durum === 'beklenmeyen').length), 'izleme başladıktan sonra açılan', v.portlar.some((p) => p.durum === 'beklenmeyen') ? 'bad' : 'ok'),
        kpi('Onay bekleyen', sayi(v.portlar.filter((p) => p.durum === 'taban').length), 'ilk taramada vardı'),
        kpi('Son tarama', v.son_tarama ? once(v.son_tarama) : '—', 'dakikada bir otomatik'));
      temizle(govde).append(tablo(['Durum', 'Protokol', 'Yerel adres', { ad: 'Port', sinif: 'sag' }, 'İşlem', { ad: 'PID', sinif: 'sag' }, 'İlk görülme', ''],
        v.portlar.map((p) => h('tr', {}, h('td', {}, durumChip(p)), h('td', { class: 'mono', text: p.proto.toUpperCase() }),
          h('td', { class: 'mono' }, p.adres, p.yerel ? h('small', { class: 'muted', text: ' (yerel)' }) : null), h('td', { class: 'sag num mono', text: p.port }),
          h('td', { text: p.islem || '—' }), h('td', { class: 'sag num muted', text: p.pid || '—' }), h('td', { class: 'num muted', text: tarihSaat(p.ilk) }),
          h('td', { class: 'sag' }, p.beklenen ? h('button', { class: 'btn sm ghost', type: 'button', onclick: (e) => beklenenYap(p, false, e.currentTarget), text: 'Onayı kaldır' })
            : h('button', { class: 'btn sm', type: 'button', onclick: (e) => beklenenYap(p, true, e.currentTarget) }, icon('check'), 'Beklenen olarak işaretle')))),
        bos('plug', 'Henüz tarama yok', 'Servis başladığında ilk tarama yapılır; “Şimdi tara” ile hemen başlatabilirsiniz.')));
      temizle(gecmis).append(tablo(['Zaman', 'Olay', 'Port', 'İşlem'], v.degisiklikler.map((d) => h('tr', {}, h('td', { class: 'num', text: tarihSaat(d.zaman) }),
        h('td', {}, d.olay === 'acildi' ? h('span', { class: 'chip ' + (d.beklenen ? 'accent' : 'bad'), text: d.beklenen ? 'Açıldı' : 'Açıldı (beklenmeyen)' }) : h('span', { class: 'chip', text: 'Kapandı' })),
        h('td', { class: 'mono', text: `${d.proto.toUpperCase()} ${d.adres}:${d.port}` }), h('td', { class: 'muted', text: d.islem || '—' }))),
      h('p', { class: 'muted bos-satir', text: 'İzleme başladığından beri port değişikliği yok.' })));
      temizle(beklenen).append(h('p', { class: 'muted', text: 'Bu portlar açıldığında alarm üretilmez.' }),
        h('ul', { class: 'mini-liste' }, v.beklenen.map((b) => h('li', {}, h('div', { class: 'satir-ara' }, h('span', {}, h('b', { class: 'mono', text: `${b.proto.toUpperCase()} ${b.port}` }), h('small', { class: 'muted', text: ' · ' + b.aciklama })),
          h('button', { class: 'icon-sm bad', type: 'button', title: 'Listeden çıkar', 'aria-label': `${b.proto} ${b.port} beklenen listesinden çıkar`, onclick: (e) => beklenenYap(b, false, e.currentTarget) }, icon('trash')))))));
    } catch (err) { if (!olu) temizle(govde).append(hataKutusu(err.message)); }
  }
  yukle();
  const t = setInterval(() => { if (!document.hidden) yukle(); }, 60000);
  return { destroy() { olu = true; clearInterval(t); } };
};

/* ======================= ALARM YONETIMI ======================= */
ALT.alarmlar = (kok) => {
  let olu = false, sayfa = 1, durum = 'aktif', kurallarCizildi = false;
  const seg = h('div', { class: 'seg', role: 'group', 'aria-label': 'Alarm durumu' }, [['aktif', 'Aktif'], ['cozuldu', 'Çözülmüş'], ['tum', 'Tüm geçmiş']].map(([k, a]) =>
    h('button', { type: 'button', 'data-k': k, 'aria-pressed': String(k === durum), text: a, onclick: () => { durum = k; seg.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.k === k))); sayfa = 1; yukle(); } })));
  const govde = h('div', { class: 'panel-body flush' }, yukleniyor());
  const alt = h('div', {});
  const kuralGovde = h('div', { class: 'panel-body flush' });
  const kaydet = h('button', { class: 'btn primary', type: 'button', text: 'Eşikleri kaydet' });
  kok.append(baslikSatiri('Alarm Yönetimi', 'Alarmlar uygulama içinde ve sağ üstteki zil menüsünde görünür; izin verdiyseniz tarayıcı bildirimi de gönderilir.'),
    panel(h('h2', {}, 'Alarmlar'), h('div', {}, govde, alt), seg),
    panel('Alarm eşikleri', kuralGovde, kaydet),
    h('p', { class: 'muted rapor-not', text: 'Aynı olay için alarm tekrar tekrar açılmaz: aktif bir alarm varken yeni tetiklenmeler aynı kaydın tekrar sayısını artırır. Bir alarm çözüldükten sonra “Tekrar bekleme” süresi dolmadan aynı alarm yeniden açılmaz. CPU, RAM, disk, giriş ve bağlantı alarmları durum düzelince kendiliğinden çözülür. Tarayıcı bildirimlerini Ayarlar sayfasından açabilirsiniz.' }));

  const girdiler = {};
  function kurallariCiz(kurallar) {
    const satirlar = kurallar.map((k) => {
      const sw = h('button', { class: 'switch', type: 'button', role: 'switch', 'aria-checked': String(k.etkin), 'aria-label': k.ad + ' alarmı' });
      sw.addEventListener('click', () => sw.setAttribute('aria-checked', String(sw.getAttribute('aria-checked') !== 'true')));
      const esik = k.esik_ad ? h('input', { class: 'input kucuk', type: 'number', step: 'any', min: k.esik_aralik[0], max: k.esik_aralik[1], value: k.esik, 'aria-label': `${k.ad}: ${k.esik_ad}` }) : null;
      const sureG = k.sure_ad ? h('input', { class: 'input kucuk', type: 'number', min: 0, max: 1440, value: k.sure, 'aria-label': `${k.ad}: ${k.sure_ad}` }) : null;
      const onem = h('select', { class: 'select kucuk', 'aria-label': `${k.ad}: önem` }, Object.entries(ONEM).map(([o, [a]]) => h('option', { value: o, text: a, selected: o === k.onem })));
      const bekleme = h('input', { class: 'input kucuk', type: 'number', min: 0, max: 1440, value: k.bekleme, 'aria-label': `${k.ad}: tekrar bekleme (dakika)` });
      girdiler[k.kural] = { sw, esik, sureG, onem, bekleme };
      const hucre = (etiket, girdi) => h('td', {}, girdi ? h('div', { class: 'etiketli' }, h('small', { class: 'muted', text: etiket }), girdi) : h('span', { class: 'muted', text: '—' }));
      return h('tr', {}, h('td', {}, h('b', { text: k.ad }), h('small', { class: 'muted blok', text: k.aciklama })), h('td', {}, sw),
        hucre(k.esik_ad, esik), hucre(k.sure_ad, sureG), hucre('Önem', onem), hucre('Tekrar bekleme (dk)', bekleme));
    });
    temizle(kuralGovde).append(tablo(['Kural', 'Açık', 'Eşik', 'Süre / pencere', 'Önem', 'Bekleme'], satirlar));
  }
  kaydet.addEventListener('click', async () => {
    const kurallar = Object.entries(girdiler).map(([kural, g]) => ({ kural, etkin: g.sw.getAttribute('aria-checked') === 'true', esik: g.esik ? Number(g.esik.value) : null,
      sure: g.sureG ? Number(g.sureG.value) : null, onem: g.onem.value, bekleme: Number(g.bekleme.value) }));
    if (await islem(kaydet, () => api('/api/guvenlik/alarmlar/kurallar', { yontem: 'PUT', govde: { kurallar } }))) { kurallarCizildi = false; yukle(); }
  });

  async function yukle() {
    try {
      const v = await api('/api/guvenlik/alarmlar?' + sorgu({ durum, sayfa }));
      if (olu) return;
      if (!kurallarCizildi) { kurallariCiz(v.kurallar); kurallarCizildi = true; }
      temizle(govde).append(tablo(['Önem', 'Alarm', 'Kural', 'Oluşma', 'Son tetiklenme', { ad: 'Tekrar', sinif: 'sag' }, 'Çözülme', ''],
        v.kayitlar.map((a) => h('tr', { class: a.cozulme ? 'soluk' : '' }, h('td', {}, onemChip(a.onem)),
          h('td', {}, h('b', { text: a.baslik }), h('small', { class: 'muted blok', text: a.ayrinti })), h('td', { class: 'muted', text: a.kural_ad }),
          h('td', { class: 'num nowrap', text: tarihSaat(a.olusma) }), h('td', { class: 'num muted', text: once(a.son_tetik) }), h('td', { class: 'sag num', text: sayi(a.tekrar) }),
          h('td', {}, a.cozulme ? h('div', {}, h('span', { class: 'num', text: tarihSaat(a.cozulme) }), h('small', { class: 'muted blok', text: `${a.cozum || ''} · ${sure(a.cozulme - a.olusma)} sürdü` })) : h('span', { class: 'chip bad', text: 'Aktif' })),
          h('td', { class: 'sag' }, !a.cozulme ? h('button', { class: 'btn sm', type: 'button', onclick: async (e) => { if (await islem(e.currentTarget, () => api(`/api/guvenlik/alarmlar/${a.id}/coz`, { yontem: 'POST' }))) yukle(); } }, icon('check'), 'Çözüldü') : null))),
        bos(durum === 'aktif' ? 'check' : 'bell', durum === 'aktif' ? 'Aktif alarm yok' : 'Kayıt yok', durum === 'aktif' ? 'Tüm eşikler normal.' : '')));
      temizle(alt).append(sayfalama(v.sayfalama, (s) => { sayfa = s; yukle(); }));
    } catch (err) { if (!olu) temizle(govde).append(hataKutusu(err.message)); }
  }
  yukle();
  const t = setInterval(() => { if (!document.hidden) yukle(); }, 30000);
  return { destroy() { olu = true; clearInterval(t); } };
};

/* ======================= YEDEKLEME ======================= */
ALT.yedekler = (kok) => {
  let olu = false, sayfa = 1, izle = null, planCizildi = false;
  const baslat = h('button', { class: 'btn primary', type: 'button' }, icon('archive'), 'Şimdi yedekle');
  const kartlar = h('section', { class: 'kpis guv-kpis dortlu' });
  const planGovde = h('div', { class: 'panel-body' });
  const govde = h('div', { class: 'panel-body flush' }, yukleniyor());
  const alt = h('div', {});
  baslat.addEventListener('click', async () => { if (await islem(baslat, () => api('/api/guvenlik/yedekler/baslat', { yontem: 'POST' }))) { setTimeout(yukle, 800); } });
  kok.append(baslikSatiri('Yedekleme Yönetimi', 'Veritabanlarının tutarlı bir kopyası ZIP olarak alınır. Uygulama dosyalarına ve mevcut verilere dokunulmaz.', baslat), kartlar,
    h('div', { class: 'iki-sutun' }, panel('Yedekleme planı', planGovde), panel('Yedekleme geçmişi', h('div', {}, govde, alt))));

  function planCiz(v) {
    const p = v.plan;
    const siklik = h('select', { class: 'select', id: kimlik('y-siklik') }, [['kapali', 'Kapalı'], ['gunluk', 'Günlük'], ['haftalik', 'Haftalık']].map(([k, a]) => h('option', { value: k, text: a, selected: k === p.siklik })));
    const saat = h('input', { class: 'input', id: kimlik('y-saat'), type: 'time', value: p.saat });
    const gun = h('select', { class: 'select', id: kimlik('y-gun') }, ['Pazartesi', 'Salı', 'Çarşamba', 'Perşembe', 'Cuma', 'Cumartesi', 'Pazar'].map((a, i) => h('option', { value: i, text: a, selected: i === Number(p.gun) })));
    const adet = h('input', { class: 'input', id: kimlik('y-adet'), type: 'number', min: 1, max: 365, value: p.saklama_adet });
    const gunS = h('input', { class: 'input', id: kimlik('y-gunsakla'), type: 'number', min: 0, max: 3650, value: p.saklama_gun });
    const gunAlan = alan('Gün', gun);
    const kaydet = h('button', { class: 'btn primary block', type: 'button', text: 'Planı kaydet' });
    const goster = () => { gunAlan.hidden = siklik.value !== 'haftalik'; };
    siklik.addEventListener('change', goster); goster();
    kaydet.addEventListener('click', async () => {
      if (await islem(kaydet, () => api('/api/guvenlik/yedekler/plan', { yontem: 'PUT', govde: { siklik: siklik.value, saat: saat.value, gun: Number(gun.value), saklama_adet: Number(adet.value), saklama_gun: Number(gunS.value) } }))) yukle();
    });
    temizle(planGovde).append(h('div', { class: 'form-row' }, alan('Sıklık', siklik), alan('Saat (TSİ)', saat)), gunAlan,
      h('div', { class: 'form-row' }, alan('Saklanacak yedek sayısı', adet), alan('Saklama süresi (gün)', gunS, '0 = süre sınırı yok')), kaydet,
      h('p', { class: 'hint' }, 'Yedek klasörü: ', h('span', { class: 'mono kir', text: v.dizin })),
      h('p', { class: 'hint', text: 'En yeni başarılı yedek her zaman korunur. Yalnızca bu uygulamanın oluşturduğu yedek dosyaları silinir. .env dosyası (şifre ve SECRET_KEY) güvenlik nedeniyle yedeğe dahil edilmez.' }));
  }

  async function yukle() {
    try {
      const v = await api('/api/guvenlik/yedekler?' + sorgu({ sayfa }));
      if (olu) return;
      if (!planCizildi) { planCiz(v); planCizildi = true; }
      const s = v.son, sb = v.son_basarili;
      temizle(kartlar).append(
        kpi('Durum', v.calisiyor ? 'Çalışıyor' : s ? (s.durum === 'basarili' ? 'Başarılı' : 'Başarısız') : 'Yedek yok', v.calisiyor ? 'yedek alınıyor…' : s ? `son deneme ${once(s.bas)}` : '', v.calisiyor ? '' : s ? (s.durum === 'basarili' ? 'ok' : 'bad') : ''),
        kpi('Son başarılı yedek', sb ? once(sb.bas) : '—', sb ? tarihSaat(sb.bas) : 'henüz yok'),
        kpi('Sonraki yedek', v.sonraki ? tarihSaat(v.sonraki).slice(0, 16) : 'Plan kapalı', v.plan.siklik === 'haftalik' ? 'haftalık' : v.plan.siklik === 'gunluk' ? 'günlük' : 'otomatik yedek yok', v.sonraki ? '' : 'warn'),
        kpi('Boş disk alanı', v.bos_alan === null ? '—' : boyut(v.bos_alan), 'yedek klasöründe'));
      baslat.disabled = v.calisiyor;
      temizle(govde).append(tablo(['#', 'Başlama', 'Tür', 'Durum', 'Dosya', { ad: 'Boyut', sinif: 'sag' }, 'Süre', ''],
        v.kayitlar.map((y) => h('tr', {}, h('td', { class: 'num muted', text: y.id }), h('td', { class: 'num nowrap', text: tarihSaat(y.bas) }),
          h('td', { text: y.tur === 'planli' ? 'Planlı' : 'Elle' }),
          h('td', {}, y.durum === 'basarili' ? h('span', { class: 'chip ok' }, icon('check'), 'Başarılı') : y.durum === 'calisiyor' ? h('span', { class: 'chip warn' }, icon('clock'), 'Çalışıyor') : h('span', { class: 'chip bad' }, icon('x'), 'Başarısız'),
            y.hata ? h('small', { class: 'blok hata-metin', text: y.hata }) : null),
          h('td', {}, y.dosya ? h('span', { class: 'mono kir', text: y.dosya, title: y.sha256 ? 'SHA-256: ' + y.sha256 : '' }) : '—', y.silindi ? h('small', { class: 'muted blok', text: 'saklama politikasıyla silindi' }) : null),
          h('td', { class: 'sag num', text: boyut(y.boyut) }), h('td', { class: 'num muted', text: y.bit ? sure(y.bit - y.bas) : '—' }),
          h('td', { class: 'sag' }, y.mevcut ? h('a', { class: 'btn sm', href: `/api/guvenlik/yedekler/${y.id}/indir`, download: '' }, icon('download'), 'İndir') : null))),
        bos('archive', 'Henüz yedek yok', '“Şimdi yedekle” ile ilk yedeği alın ya da planlı yedeği bekleyin.')));
      temizle(alt).append(sayfalama(v.sayfalama, (sf) => { sayfa = sf; yukle(); }));
      clearTimeout(izle);
      if (v.calisiyor || v.kayitlar.some((y) => y.durum === 'calisiyor')) izle = setTimeout(yukle, 1500);
    } catch (err) { if (!olu) temizle(govde).append(hataKutusu(err.message)); }
  }
  yukle();
  return { destroy() { olu = true; clearTimeout(izle); } };
};
