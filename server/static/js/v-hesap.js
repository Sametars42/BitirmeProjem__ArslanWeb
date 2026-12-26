/* Guvenlik > Hesap Guvenligi: 2FA durumu, e-posta yenileme, kurtarma kodlari, son guvenlik islemleri */
import { h, icon, temizle, api, toast, pencere, onayla, tarihSaat, once } from './util.js';
import { ALT } from './v-guvenlik.js';

const panel = (baslik, govde, ek) => h('section', { class: 'panel' }, h('div', { class: 'panel-head' }, h('h2', { text: baslik }), ek || null), h('div', { class: 'panel-body' }, govde));
const kpi = (e, d, a, s) => h('div', { class: 'kpi ' + (s || '') }, h('div', { class: 'etiket', text: e }), h('div', { class: 'deger', text: d }), h('div', { class: 'alt', text: a || '' }));
const zaman = (s) => (s ? tarihSaat(s) : '—');
let n = 0;
const alan = (etiket, girdi) => h('div', { class: 'field' }, h('label', { for: girdi.id, text: etiket }), girdi);
const girdi = (o) => h('input', { class: 'input', id: 'hs-' + (++n), autocomplete: 'off', ...o });

/* Parola yeniden dogrulamasi isteyen pencere; basariliysa fn(sifre) sonucunu dondurur */
function parolaPenceresi(baslik, metin, buton, fn) {
  const sifre = girdi({ type: 'password', autocomplete: 'current-password' });
  const hata = h('div', { class: 'alert bad', role: 'alert', hidden: true });
  const git = h('button', { class: 'btn primary', type: 'submit' }, buton);
  const form = h('form', { novalidate: true }, hata, alan('Yönetici parolası', sifre),
    h('div', { class: 'pencere-alt' }, h('button', { class: 'btn', type: 'button', text: 'Vazgeç', onclick: () => d.close() }), git));
  const d = pencere([h('h2', { text: baslik }), h('p', { class: 'muted', text: metin }), form]);
  form.addEventListener('submit', async (e) => {
    e.preventDefault(); hata.hidden = true; git.disabled = true;
    try { await fn(sifre.value, d); } catch (err) { hata.textContent = err.message; hata.hidden = false; } finally { git.disabled = false; }
  });
  setTimeout(() => sifre.focus(), 30);
}

function kodlariGoster(kodlar) {
  const metin = 'Arslan Web kurtarma kodları (her biri yalnızca bir kez kullanılabilir)\n\n' + kodlar.join('\n') + '\n';
  const indir = () => { const a = h('a', { href: URL.createObjectURL(new Blob([metin], { type: 'text/plain' })), download: 'arslan-web-kurtarma-kodlari.txt' }); document.body.append(a); a.click(); a.remove(); };
  const d = pencere([h('h2', { text: 'Yeni kurtarma kodları' }),
    h('p', { class: 'muted', text: 'Bu kodlar yalnızca şimdi gösterilir. Eski kodların tamamı geçersiz oldu. Güvenli bir yerde saklayın.' }),
    h('ol', { class: 'hs-kodlar' }, kodlar.map((k) => h('li', { text: k }))),
    h('div', { class: 'pencere-alt' }, h('button', { class: 'btn', type: 'button', onclick: indir }, icon('download'), 'İndir'),
      h('button', { class: 'btn', type: 'button', onclick: () => window.print() }, 'Yazdır'), h('button', { class: 'btn primary', type: 'button', text: 'Kaydettim', onclick: () => d.close() }))]);
}

ALT.hesap = (kok) => {
  let olu = false;
  const govde = h('div', {}, h('div', { class: 'yukleniyor', text: 'Yükleniyor…' }));
  kok.append(h('div', { class: 'page-head' }, h('div', {}, h('h1', { text: 'Hesap Güvenliği' }), h('p', { text: 'E-posta doğrulamalı iki aşamalı giriş, güvenlik e-postası ve kurtarma kodları.' }))), govde);

  function degisimKutusu(v) {
    const dg = v.degisim;
    const iptal = h('button', { class: 'btn sm danger', type: 'button', onclick: async () => { try { const j = await api('/api/hesap/eposta/iptal', { yontem: 'POST' }); toast(j.mesaj); yukle(); } catch (e) { toast(e.message, 'bad'); } } }, 'Talebi iptal et');
    const kurtar = h('a', { class: 'btn sm ghost', href: '/kurtarma', target: '_blank', rel: 'noopener' }, 'Eski e-postama erişemiyorum');
    if (!dg) {
      return h('div', {}, h('p', { class: 'muted', text: 'Güvenlik e-postasını değiştirmek için mevcut adresinize onay bağlantısı gönderilir; onay verilmeden yeni adres tanımlanamaz.' }),
        h('div', { class: 'actions' }, h('button', { class: 'btn primary', type: 'button', onclick: yenile }, icon('refresh'), 'E-postayı Yenile'), kurtar));
    }
    if (dg.tur !== 'normal') return h('div', { class: 'alert warn', text: 'Bir hesap kurtarma süreci devam ediyor. Bitene kadar yeni talep oluşturulamaz.' });
    if (dg.durum === 'onay_bekliyor') {
      return h('div', {}, h('div', { class: 'hs-adim' }, h('span', { class: 'chip warn', text: '1/3 Onay bekleniyor' }), h('span', { text: `${v.eposta} adresine onay bağlantısı gönderildi. Bağlantıdaki “Evet, ben başlattım” düğmesine basılmalı (10 dk).` })),
        h('div', { class: 'actions' }, h('button', { class: 'btn sm', type: 'button', onclick: yukle }, icon('refresh'), 'Durumu yenile'), iptal, kurtar));
    }
    const yeni = girdi({ type: 'email', autocomplete: 'email', placeholder: 'yeni@ornek.com' });
    const kod = girdi({ inputmode: 'numeric', maxlength: '6', placeholder: '6 haneli kod', autocomplete: 'one-time-code' });
    const gonder = async (e) => { e.preventDefault(); try { const j = await api('/api/hesap/eposta/yeni', { yontem: 'POST', govde: { eposta: yeni.value } }); toast(j.mesaj); yukle(); } catch (er) { toast(er.message, 'bad'); } };
    if (dg.durum === 'onaylandi') {
      return h('form', { novalidate: true, onsubmit: gonder }, h('div', { class: 'hs-adim' }, h('span', { class: 'chip ok', text: '2/3 Eski e-posta onayladı' }), h('span', { text: 'Yeni güvenlik e-postasını girin; adrese doğrulama kodu gönderilecek.' })),
        alan('Yeni e-posta adresi', yeni), h('div', { class: 'actions' }, h('button', { class: 'btn primary', type: 'submit' }, 'Doğrulama kodu gönder'), iptal));
    }
    const dogrula = async (e) => { e.preventDefault(); try { const j = await api('/api/hesap/eposta/dogrula', { yontem: 'POST', govde: { kod: kod.value } }); toast(j.mesaj); setTimeout(() => { location.href = '/login'; }, 1500); } catch (er) { toast(er.message, 'bad'); } };
    const tekrar = async () => { try { const j = await api('/api/hesap/eposta/yeni', { yontem: 'POST', govde: {} }); toast(j.mesaj); yukle(); } catch (er) { toast(er.message, 'bad'); } };
    return h('form', { novalidate: true, onsubmit: dogrula }, h('div', { class: 'hs-adim' }, h('span', { class: 'chip accent', text: '3/3 Yeni adres doğrulanıyor' }), h('span', { text: `${dg.yeni_maske} adresine gönderilen kodu girin (5 dk).` })),
      alan('Doğrulama kodu', kod), h('div', { class: 'actions' }, h('button', { class: 'btn primary', type: 'submit' }, 'Doğrula ve değiştir'),
        h('button', { class: 'btn', type: 'button', onclick: tekrar }, 'Kodu yeniden gönder'),
        h('button', { class: 'btn', type: 'button', onclick: async () => { try { await api('/api/hesap/eposta/geri', { yontem: 'POST' }); yukle(); } catch (er) { toast(er.message, 'bad'); } } }, 'Adresi düzelt'), iptal));
  }

  function yenile() {
    parolaPenceresi('E-postayı yenile', 'Güvenlik için yönetici parolanızı yeniden girin. Mevcut e-postanıza onay bağlantısı gönderilecek; adres şimdi silinmez.', 'Talep oluştur', async (sifre, d) => {
      const j = await api('/api/hesap/eposta/talep', { yontem: 'POST', govde: { sifre } }); d.close(); toast(j.mesaj); yukle();
    });
  }

  function kodYenile() {
    parolaPenceresi('Yeni kurtarma kodları', 'Yeni kodlar üretildiğinde mevcut kodların tamamı geçersiz olur. Devam etmek için parolanızı girin.', 'Yeni kodlar üret', async (sifre, d) => {
      const j = await api('/api/hesap/kurtarma/yenile', { yontem: 'POST', govde: { sifre } }); d.close(); kodlariGoster(j.kodlar); yukle();
    });
  }

  async function yukle() {
    try {
      const v = await api('/api/hesap/durum');
      if (olu) return;
      const uyar = [];
      if (!v.smtp) uyar.push('SMTP ayarları (.env) eksik: doğrulama ve bildirim e-postaları gönderilemez.');
      if (!v.panel_url) uyar.push('PANEL_URL (ya da DOMAIN) tanımlı değil: e-posta değiştirme onay bağlantıları oluşturulamaz.');
      const kpiler = h('section', { class: 'hs-izgara' },
        kpi('2FA durumu', v.ikifa ? 'Aktif' : 'Pasif', 'Her girişte e-posta kodu', v.ikifa ? 'ok' : 'bad'),
        kpi('Güvenlik e-postası', v.eposta || '—', v.dogrulandi ? 'Doğrulanmış' : 'Doğrulanmamış'),
        kpi('Son başarılı doğrulama', v.son_2fa ? once(v.son_2fa) : '—', zaman(v.son_2fa)),
        kpi('Kurtarma kodları', `${v.kurtarma_kalan} / ${v.kurtarma_toplam}`, 'kalan kullanılabilir kod', v.kurtarma_kalan <= 2 ? 'bad' : ''));
      const olaylar = v.olaylar.length ? h('ul', { class: 'feed' }, v.olaylar.map((o) => h('li', {}, h('time', { text: once(o.zaman) }),
        h('div', { class: 'metin' }, h('b', { text: v.turler[o.tur] || (o.tur === 'giris_basarili' ? 'Başarılı giriş' : o.tur === 'giris_basarisiz' ? 'Başarısız giriş' : 'Çıkış') }),
          h('div', { class: 'muted', text: `${o.aciklama}${o.ip ? ' · ' + o.ip : ''}` }))))) : h('p', { class: 'muted', text: 'Kayıt yok.' });
      temizle(govde).append(uyar.length ? h('div', { class: 'alert warn' }, uyar.join(' ')) : null, kpiler,
        panel('Güvenlik e-postası', degisimKutusu(v)),
        panel('Kurtarma kodları', h('div', {}, h('p', { class: 'muted', text: `E-postanıza erişemezseniz hesabı kurtarmak için kullanılır. Her kod bir kez geçerlidir. Kalan: ${v.kurtarma_kalan}.` }),
          h('div', { class: 'actions' }, h('button', { class: 'btn', type: 'button', onclick: kodYenile }, icon('key'), 'Yeni kodlar üret')))),
        panel('Son güvenlik işlemleri', olaylar, h('a', { class: 'btn sm ghost', href: '#/guvenlik/olaylar' }, 'Tüm olaylar', icon('chevron'))));
    } catch (e) { if (!olu) temizle(govde).append(h('div', { class: 'bos-durum' }, h('p', { text: e.message }))); }
  }
  yukle();
  const t = setInterval(() => { if (!document.hidden && !document.querySelector('dialog[open]') && !document.activeElement.matches('input')) yukle(); }, 15000);
  return { destroy() { olu = true; clearInterval(t); } };
};
