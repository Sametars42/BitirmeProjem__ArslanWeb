/* Sunucu > Sunucular: coklu sunucu listesi, ayrinti, ekleme/duzenleme/silme, jeton yenileme */
import { h, icon, temizle, css, api, toast, onayla, pencere, sayi, tarihSaat, sure, once, depo } from './util.js';
import { cokluCizgi } from './charts.js';
import { SUNUCU_ALT } from './v-sunucu.js';
import { boyutB, hizB } from './v-ag.js';

const kpi = (etiket, deger, alt, sinif) => h('div', { class: 'kpi ' + (sinif || '') }, h('div', { class: 'etiket', text: etiket }), h('div', { class: 'deger', text: deger }), h('div', { class: 'alt', text: alt || '' }));
const panel = (baslik, govde, ek) => h('section', { class: 'panel' }, h('div', { class: 'panel-head' }, typeof baslik === 'string' ? h('h2', { text: baslik }) : baslik, ek || null), govde);
const yuzdeYaz = (v) => (v === null || v === undefined ? '—' : '%' + sayi(v, v % 1 ? 1 : 0));
const seviye = (v, esik) => (v === null || v === undefined || !esik ? '' : v >= esik ? 'bad' : v >= esik * 0.85 ? 'warn' : 'ok');
export const DURUM = { cevrimici: ['Çevrimiçi', 'ok', 'check'], gecikmeli: ['Gecikmeli', 'warn', 'clock'], cevrimdisi: ['Çevrimdışı', 'bad', 'x'],
  bekliyor: ['Kurulum bekleniyor', '', 'clock'], okunamadi: ['Okunamadı', 'bad', 'alert'] };
const durumChip = (d) => { const [ad, s, i] = DURUM[d] || DURUM.okunamadi; return h('span', { class: 'chip ' + s }, icon(i), ad); };
let n = 0;
const alan = (etiket, girdi, ipucu) => h('div', { class: 'field' }, h('label', { for: girdi.id, text: etiket }), girdi, ipucu ? h('div', { class: 'hint', text: ipucu }) : null);
const girdi = (o) => h('input', { class: 'input', id: 'cs-' + (++n), autocomplete: 'off', ...o });

function cubuk(yuzde, sinif) {
  const dolu = h('span', { class: 'dolgu ' + (sinif || '') });
  css(dolu, { width: Math.max(0, Math.min(100, yuzde || 0)) + '%' });
  return h('span', { class: 'cubuk-izi', role: 'img', 'aria-label': yuzdeYaz(yuzde) }, dolu);
}
const kullanim = (v, esik, soluk) => h('div', { class: 'kullanim-hucre' + (soluk ? ' soluk' : '') }, cubuk(v, soluk ? '' : seviye(v, esik)), h('b', { class: 'num', text: yuzdeYaz(v) }));

async function kopyala(metin) {
  try { if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(metin); return true; } } catch (e) { /* asagidaki yontem */ }
  const t = h('textarea', { readonly: true, class: 'gizli-kopya' }, metin);
  document.body.append(t); t.select();
  let ok = false;
  try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
  t.remove();
  return ok;
}

/* Kurulum komutu kutusu: jeton yalnizca bu pencerede, bir kez gorunur */
function komutPenceresi(baslik, j, sid, sonra) {
  const kod = h('pre', { class: 'komut-kod' }, j.komut);
  const kop = h('button', { class: 'btn sm', type: 'button' }, icon('download'), 'Kopyala');
  kop.addEventListener('click', async () => toast(await kopyala(j.komut) ? 'Komut panoya kopyalandı.' : 'Kopyalanamadı; komutu seçip elle kopyalayın.', 'ok'));
  const durum = h('div', { class: 'komut-bekle' }, h('span', { class: 'donen' }), h('span', { text: 'Ajanın ilk raporu bekleniyor…' }));
  const d = pencere([h('h2', { text: baslik }),
    h('div', { class: 'alert warn', text: 'Bu komut sunucuya özel bir erişim jetonu içerir ve yalnızca şimdi gösterilir. Panel jetonu saklamaz; kaybederseniz “Jetonu yenile” ile yenisini üretin. Komutu kimseyle paylaşmayın.' }),
    h('ol', { class: 'adimlar' }, h('li', { text: 'İzlenecek Linux sunucusuna SSH ile bağlanın (sudo yetkili kullanıcı).' }),
      h('li', { text: 'Aşağıdaki komutu çalıştırın. Ajan python3 ile çalışır, systemd servisi “arslan-ajan” olarak kurulur.' })),
    h('div', { class: 'komut-kutusu' }, h('div', { class: 'komut-ust' }, h('span', { text: 'sunucu$' }), kop), kod),
    h('p', { class: 'hint', text: 'Ajan salt okunurdur: yalnızca CPU, RAM, disk, uptime ve ağ sayaçlarını 15 saniyede bir bu panele HTTPS ile gönderir. Komut çalıştırmaz, panelden emir almaz ve yetkisiz bir kullanıcıyla çalışır. Sunucunun bu panelin adresine erişebilmesi gerekir.' }),
    durum, h('div', { class: 'pencere-alt' }, h('button', { class: 'btn primary', type: 'button', text: 'Kapat', onclick: () => d.close() }))]);
  const bas = Math.floor(Date.now() / 1000);
  const t = setInterval(async () => {
    try {
      const v = await api(`/api/sunucular/${sid}`);
      if (v.sunucu.son_gorulme && v.sunucu.son_gorulme >= bas - 5) {
        clearInterval(t);
        temizle(durum).append(icon('check'), h('span', { text: `Bağlandı: ${v.sunucu.hostname || ''} · ${v.sunucu.os || ''}` }));
        durum.classList.add('ok');
        if (sonra) sonra();
      }
    } catch (e) { clearInterval(t); }
  }, 3000);
  d.addEventListener('close', () => clearInterval(t));
}

function sunucuFormu(s, sonra) {
  const ad = girdi({ maxlength: '60', value: s ? s.ad : '', placeholder: 'Örn. web-02 veya veritabanı' });
  const aciklama = girdi({ maxlength: '200', value: s ? s.aciklama || '' : '', placeholder: 'İsteğe bağlı: rolü, konumu…' });
  const hata = h('div', { class: 'alert bad', role: 'alert', hidden: true });
  const kaydet = h('button', { class: 'btn primary', type: 'submit', text: s ? 'Kaydet' : 'Ekle ve komut üret' });
  const form = h('form', { novalidate: true }, hata, alan('Sunucu adı', ad), alan('Açıklama', aciklama),
    h('div', { class: 'pencere-alt' }, h('button', { class: 'btn', type: 'button', text: 'Vazgeç', onclick: () => d.close() }), kaydet));
  const d = pencere([h('h2', { text: s ? 'Sunucuyu düzenle' : 'Sunucu ekle' }),
    h('p', { class: 'muted', text: s ? 'Görünen ad ve açıklama değişir; bağlantı bilgileri ve jeton etkilenmez.' : 'Eklenen her sunucunun kendine ait bir erişim jetonu olur. SSH parolası ya da özel anahtar istenmez.' }), form]);
  form.addEventListener('submit', async (e) => {
    e.preventDefault(); hata.hidden = true; kaydet.disabled = true;
    try {
      if (s) { const j = await api(`/api/sunucular/${s.id}`, { yontem: 'PUT', govde: { ad: ad.value, aciklama: aciklama.value } }); d.close(); toast(j.mesaj); if (sonra) sonra(); return; }
      const j = await api('/api/sunucular', { yontem: 'POST', govde: { ad: ad.value, aciklama: aciklama.value } });
      d.close(); if (sonra) sonra(j.id);
      komutPenceresi(`“${ad.value.trim()}” için kurulum komutu`, j, j.id, sonra);
    } catch (err) { hata.textContent = err.message; hata.hidden = false; } finally { kaydet.disabled = false; }
  });
  setTimeout(() => ad.focus(), 30);
}

const ARALIK = [['canli', 'Canlı'], ['1s', '1 saat'], ['6s', '6 saat'], ['24s', '24 saat'], ['7g', '7 gün']];

SUNUCU_ALT.sunucular = (kok) => {
  let olu = false, liste = null, secili = depo.al('coklu-secili', 'yerel'), detay = null, aralik = 'canli', gecmis = null;
  const kartlar = h('section', { class: 'kpis guv-kpis dortlu' });
  const listeGovde = h('div', { class: 'panel-body flush' }, h('div', { class: 'yukleniyor', text: 'Yükleniyor…' }));
  const detayKok = h('div', {});
  const ekle = h('button', { class: 'btn primary', type: 'button', onclick: () => sunucuFormu(null, (id) => { if (id) { secili = String(id); depo.yaz('coklu-secili', secili); } yukle(); }) }, icon('plus'), 'Sunucu ekle');
  kok.append(h('div', { class: 'page-head' }, h('div', {}, h('h1', { text: 'Sunucular' }),
    h('p', { text: 'Tek panelden birden fazla Linux sunucusu. İlk sunucu Arslan Web’in çalıştığı makinedir; diğerleri hafif, salt okunur bir ajanla bağlanır.' })),
  h('div', { class: 'actions' }, ekle)), kartlar, panel('Sunucu listesi', listeGovde), detayKok);

  function listeCiz() {
    const e = liste.esikler;
    const o = liste.ozet;
    temizle(kartlar).append(kpi('Toplam sunucu', sayi(o.toplam), 'bu sunucu dahil'), kpi('Çevrimiçi', sayi(o.cevrimici), `son ${liste.cevrimici_sn} sn içinde rapor`, 'ok'),
      kpi('Gecikmeli / çevrimdışı', `${sayi(o.gecikmeli)} / ${sayi(o.cevrimdisi)}`, `${liste.gecikmeli_sn} sn sonra çevrimdışı`, o.cevrimdisi ? 'bad' : o.gecikmeli ? 'warn' : ''),
      kpi('Kurulum bekleyen', sayi(o.bekliyor), 'ajan henüz bağlanmadı', o.bekliyor ? 'warn' : ''));
    temizle(listeGovde).append(h('table', { class: 'tbl duz secilebilir' },
      h('thead', {}, h('tr', {}, ['Sunucu', 'Durum', 'CPU', 'RAM', 'Disk (/)'].map((b) => h('th', { text: b })), h('th', { class: 'gizle-dar', text: 'Uptime' }), h('th', { class: 'gizle-dar', text: 'Ağ ↓ / ↑' }))),
      h('tbody', {}, liste.sunucular.map((s) => {
        const soluk = !s.yerel && !s.taze;
        return h('tr', { class: String(s.id) === secili ? 'secili' : '', tabindex: '0', onclick: () => sec(String(s.id)), onkeydown: (ev) => { if (ev.key === 'Enter') sec(String(s.id)); } },
          h('td', {}, h('b', { text: s.ad }), s.yerel ? h('span', { class: 'chip accent', text: 'Bu sunucu' }) : null,
            h('small', { class: 'muted blok mono', text: s.hostname ? `${s.hostname}${s.son_ip ? ' · ' + s.son_ip : ''}` : (s.aciklama || '—') })),
          h('td', {}, durumChip(s.durum), s.durum !== 'cevrimici' && s.son_gorulme ? h('small', { class: 'muted blok', text: `son rapor ${once(s.son_gorulme)}` }) : null),
          h('td', {}, s.durum === 'bekliyor' ? '—' : kullanim(s.cpu, e.cpu.esik, soluk)),
          h('td', {}, s.durum === 'bekliyor' ? '—' : kullanim(s.ram, e.ram.esik, soluk)),
          h('td', {}, s.durum === 'bekliyor' ? '—' : kullanim(s.disk, e.disk.esik, soluk)),
          h('td', { class: 'gizle-dar num', text: s.uptime ? sure(s.uptime) : '—' }),
          h('td', { class: 'gizle-dar num', text: s.gelen_bps === null || s.gelen_bps === undefined ? '—' : `${hizB(s.gelen_bps)} / ${hizB(s.giden_bps)}` }));
      }))),
    h('p', { class: 'kaynak-not', text: 'Çevrimdışı sunucuların değerleri son bilinen değerlerdir ve soluk gösterilir; anlık hız gösterilmez.' }));
  }

  function sec(id) {
    secili = id; depo.yaz('coklu-secili', id); gecmis = null;
    if (liste) listeCiz();
    detayYukle(true);
  }

  async function gecmisAl() {
    try { gecmis = { ...(await api(`/api/sunucular/${secili}/gecmis?aralik=${aralik}`)), sid: secili }; } catch (e) { gecmis = null; toast(e.message, 'bad'); }
  }

  async function detayCiz(kaydir) {
    const v = detay, s = v.sunucu, e = v.esikler;
    const sira = liste ? liste.sunucular.map((x) => String(x.id)) : [String(s.id)];
    const i = sira.indexOf(String(s.id));
    const secici = h('select', { class: 'select', 'aria-label': 'Sunucu seç' }, (liste ? liste.sunucular : [s]).map((x) => h('option', { value: String(x.id), text: x.ad, selected: String(x.id) === String(s.id) })));
    secici.addEventListener('change', () => sec(secici.value));
    const onceki = h('button', { class: 'btn sm', type: 'button', 'aria-label': 'Önceki sunucu', disabled: i <= 0, onclick: () => sec(sira[i - 1]) }, '‹');
    const sonraki = h('button', { class: 'btn sm', type: 'button', 'aria-label': 'Sonraki sunucu', disabled: i < 0 || i >= sira.length - 1, onclick: () => sec(sira[i + 1]) }, '›');
    const eylemler = [h('button', { class: 'btn sm', type: 'button', onclick: () => sunucuFormu(s, yukle) }, icon('edit'), 'Düzenle')];
    if (s.yerel) eylemler.push(h('a', { class: 'btn sm', href: '#/sunucu/saglik' }, icon('activity'), 'Sağlık Merkezi'));
    eylemler.push(h('button', { class: 'btn sm', type: 'button', disabled: s.durum === 'bekliyor', onclick: () => { depo.yaz('ag-sunucu', String(s.id)); location.hash = '#/sunucu/ag'; } }, icon('network'), 'Ağ trafiği'));
    if (!s.yerel) {
      eylemler.push(h('button', { class: 'btn sm', type: 'button', onclick: async () => {
        if (!await onayla({ baslik: 'Jeton yenilensin mi?', metin: `“${s.ad}” üzerindeki ajan, yeni komut çalıştırılana kadar rapor gönderemez.`, buton: 'Yenile', tehlike: true })) return;
        try { const j = await api(`/api/sunucular/${s.id}/jeton`, { yontem: 'POST' }); toast(j.mesaj, 'warn', 7000); komutPenceresi(`“${s.ad}” için yeni kurulum komutu`, j, s.id, yukle); } catch (err) { toast(err.message, 'bad'); }
      } }, icon('key'), 'Jetonu yenile'));
      eylemler.push(h('button', { class: 'btn sm danger', type: 'button', onclick: async () => {
        if (!await onayla({ baslik: 'Sunucu silinsin mi?', metin: `“${s.ad}” ve ölçüm geçmişi silinir, jetonu geçersiz olur. Ajanı sunucudan kaldırmak için: sudo systemctl disable --now arslan-ajan`, buton: 'Sil', tehlike: true })) return;
        try { const j = await api(`/api/sunucular/${s.id}`, { yontem: 'DELETE' }); toast(j.mesaj, 'ok', 7000); secili = 'yerel'; depo.yaz('coklu-secili', 'yerel'); yukle(); } catch (err) { toast(err.message, 'bad'); }
      } }, icon('trash'), 'Sil'));
    }
    const grafikKutu = h('div', { class: 'panel-body' });
    const seg = h('div', { class: 'seg', role: 'group', 'aria-label': 'Grafik aralığı' }, ARALIK.map(([k, a]) => h('button', { type: 'button', 'aria-pressed': String(k === aralik), text: a,
      onclick: async () => { aralik = k; gecmis = null; detayCiz(false); } })));
    const bilgi = (ad, deger, mono) => [h('dt', { text: ad }), h('dd', { class: mono ? 'mono' : '', text: deger === null || deger === undefined || deger === '' ? '—' : String(deger) })];
    const soluk = !s.yerel && !s.taze;
    const govde = [];
    if (s.durum === 'bekliyor') {
      govde.push(h('div', { class: 'alert warn bosluk' }, 'Bu sunucunun ajanı henüz rapor göndermedi. Kurulum komutunu sunucuda çalıştırdıysanız ',
        h('span', { class: 'mono', text: 'sudo journalctl -u arslan-ajan -n 30' }), ' ile ajan günlüğüne bakın. Komutu kaybettiyseniz “Jetonu yenile” ile yeni bir komut üretin.'));
    } else {
      if (s.durum === 'cevrimdisi' || s.durum === 'gecikmeli') {
        govde.push(h('div', { class: 'alert ' + (s.durum === 'cevrimdisi' ? 'bad' : 'warn') + ' bosluk', text: `Bu sunucudan ${once(s.son_gorulme)} beri rapor gelmiyor. Aşağıdaki değerler son bilinen değerlerdir.` }));
      }
      govde.push(h('section', { class: 'kpis guv-kpis' + (soluk ? ' soluk' : '') },
        kpi('CPU', yuzdeYaz(s.cpu), `${s.cekirdek || '—'} çekirdek`, soluk ? '' : seviye(s.cpu, e.cpu.esik)),
        kpi('RAM', yuzdeYaz(s.ram), s.ram_toplam ? `toplam ${boyutB(s.ram_toplam)}` : '', soluk ? '' : seviye(s.ram, e.ram.esik)),
        kpi('Disk (/)', yuzdeYaz(s.disk), `eşik %${e.disk.esik}`, soluk ? '' : seviye(s.disk, e.disk.esik)),
        kpi('Yük ortalaması', s.yuk[0] === null || s.yuk[0] === undefined ? '—' : sayi(s.yuk[0], 2), s.yuk[1] === null || s.yuk[1] === undefined ? '' : `5 dk ${sayi(s.yuk[1], 2)} · 15 dk ${sayi(s.yuk[2], 2)}`),
        kpi('Çalışma süresi', s.uptime ? sure(s.uptime) : '—', s.son_gorulme ? `ölçüm ${tarihSaat(s.son_gorulme).slice(11, 16)}` : ''),
        kpi('Ağ ↓ / ↑', s.gelen_bps === null || s.gelen_bps === undefined ? '—' : hizB(s.gelen_bps), s.giden_bps === null || s.giden_bps === undefined ? (soluk ? 'çevrimdışı' : '') : `yükleme ${hizB(s.giden_bps)}`)));
      govde.push(h('div', { class: 'iki-esit genis-sol' }, panel('Kaynak kullanımı', grafikKutu, seg),
        panel('Sistem bilgileri', h('div', { class: 'panel-body' }, h('dl', { class: 'bilgi-listesi' },
          ...bilgi('Makine adı', s.hostname, true), ...bilgi('İşletim sistemi', s.os), ...bilgi('Kernel', s.kernel, true),
          ...bilgi('Çekirdek', s.cekirdek), ...bilgi('Toplam RAM', s.ram_toplam ? boyutB(s.ram_toplam) : null),
          ...bilgi('Toplam ağ ↓ / ↑', s.toplam_gelen === null || s.toplam_gelen === undefined ? null : `${boyutB(s.toplam_gelen)} / ${boyutB(s.toplam_giden)}`),
          ...(s.yerel ? bilgi('Veri kaynağı', 'Sağlık Merkezi (5 sn’de bir yerel ölçüm)') : [
            ...bilgi('Rapor gönderen IP', s.son_ip, true), ...bilgi('Ajan sürümü', s.surum), ...bilgi('Eklenme', s.olusma ? tarihSaat(s.olusma) : null),
            ...bilgi('Jeton tarihi', s.jeton_tarihi ? tarihSaat(s.jeton_tarihi) : null), ...bilgi('Kimlik doğrulama', 'Sunucuya özel jeton (panelde yalnızca özeti saklanır)')]))))));
      govde.push(panel('Diskler', h('div', { class: 'panel-body flush' }, s.diskler && s.diskler.length ? h('table', { class: 'tbl duz' },
        h('thead', {}, h('tr', {}, ['Bölüm', 'Kullanım', 'Kullanılan', 'Toplam'].map((b) => h('th', { text: b })))),
        h('tbody', {}, s.diskler.map((d) => h('tr', {}, h('td', { class: 'mono', text: d.bolum }), h('td', {}, kullanim(d.yuzde, e.disk.esik, soluk)),
          h('td', { class: 'num', text: boyutB(d.kullanilan) }), h('td', { class: 'num', text: boyutB(d.toplam) }))))) : h('p', { class: 'muted bos-satir', text: 'Disk bilgisi yok.' }))));
    }
    if (v.alarmlar && v.alarmlar.length) {
      govde.push(panel('Bağlantı alarmları', h('ul', { class: 'feed' }, v.alarmlar.map((a) => h('li', {}, h('time', { text: once(a.olusma) }),
        h('div', { class: 'metin' }, h('span', { class: 'chip ' + (a.cozulme ? 'ok' : 'bad'), text: a.cozulme ? 'Çözüldü' : 'Aktif' }), ' ', h('b', { text: a.baslik }), h('div', { class: 'muted', text: a.ayrinti })))))));
    }
    temizle(detayKok).append(h('section', { class: 'panel coklu-detay-bas' }, h('div', { class: 'coklu-bas' },
      h('div', { class: 'coklu-ad' }, h('h2', { text: s.ad }), durumChip(s.durum), h('small', { class: 'muted blok', text: s.aciklama || '' })),
      h('div', { class: 'actions' }, onceki, secici, sonraki), h('div', { class: 'actions' }, eylemler))), ...govde);
    if (kaydir) detayKok.scrollIntoView({ behavior: 'smooth', block: 'start' });
    if (s.durum === 'bekliyor') return;
    let noktalar = s.canli || [];
    if (aralik !== 'canli') {
      if (!gecmis || gecmis.sid !== secili || gecmis.aralik !== aralik) await gecmisAl();
      if (olu) return;
      noktalar = gecmis ? gecmis.noktalar : [];
    }
    const lj = (l) => h('span', { class: 'lejant' }, l.map(([a, c]) => h('span', {}, h('i', { class: 'renk ' + c }), a)));
    temizle(grafikKutu).append(h('div', { class: 'grafik-baslik' }, h('b', { text: 'CPU · RAM · Disk (%)' }), lj([['CPU', 's1'], ['RAM', 's2'], ['Disk', 's4']])),
      cokluCizgi(noktalar, [{ k: 'cpu', ad: 'CPU', sinif: 's1' }, { k: 'ram', ad: 'RAM', sinif: 's2' }, { k: 'disk', ad: 'Disk', sinif: 's4' }], { yMax: 100, etiket: 'Kaynak kullanımı', gunlu: aralik === '7g', yukseklik: 180 }),
      h('div', { class: 'grafik-baslik' }, h('b', { text: 'Ağ' }), lj([['İndirme', 's2'], ['Yükleme', 's1']])),
      cokluCizgi(noktalar, [{ k: 'gelen', ad: 'İndirme', sinif: 's2' }, { k: 'giden', ad: 'Yükleme', sinif: 's1' }], { bicim: hizB, etiket: 'Ağ trafiği', gunlu: aralik === '7g', yukseklik: 150 }),
      h('p', { class: 'kaynak-not', text: aralik === 'canli' ? (s.yerel ? 'Canlı: 5 saniyede bir, son 15 dakika.' : 'Canlı: her ajan raporu (15 sn), son 45 dakika; panel yeniden başlarsa sıfırlanır.') : 'Geçmiş: dakikalık ortalamalar (8 gün saklanır).' }));
  }

  async function detayYukle(kaydir) {
    try {
      detay = await api(`/api/sunucular/${encodeURIComponent(secili)}`);
      if (!olu) await detayCiz(kaydir);
    } catch (err) {
      if (err.kod === 404 && secili !== 'yerel') { secili = 'yerel'; depo.yaz('coklu-secili', 'yerel'); detayYukle(false); return; }
      if (!olu) temizle(detayKok).append(h('div', { class: 'bos-durum' }, h('p', { text: err.message })));
    }
  }

  async function yukle() {
    try {
      liste = await api('/api/sunucular');
      if (olu) return;
      if (!liste.sunucular.some((s) => String(s.id) === secili)) { secili = 'yerel'; depo.yaz('coklu-secili', 'yerel'); }
      listeCiz();
      const aktif = document.activeElement;
      if (!(aktif && detayKok.contains(aktif) && aktif.tagName === 'SELECT')) await detayYukle(false);
    } catch (err) { if (!olu && !liste) temizle(listeGovde).append(h('div', { class: 'bos-durum' }, h('p', { text: err.message }))); }
  }
  yukle();
  const zaman = setInterval(() => { if (!document.hidden && !document.querySelector('dialog[open]')) yukle(); }, 15000);
  return { destroy() { olu = true; clearInterval(zaman); } };
};
