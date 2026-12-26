/* Birden fazla sayfada kullanilan hedef islemleri: ekle/duzenle formu, test, silme, toplu tarama */
import { h, icon, pencere, api, toast, onayla } from './util.js';

const HAZIR_PORTLAR = [[80, 'HTTP'], [443, 'HTTPS'], [22, 'SSH'], [3306, 'MySQL'], [5432, 'PostgreSQL'], [25565, 'Minecraft']];

function otomatikPort(deger) {
  const v = deger.trim().toLowerCase();
  if (!v) return '';
  try {
    const acik = /^https?:\/\//i.test(v);
    const p = new URL(acik ? v : 'http://' + v);
    if (p.port || acik) return p.port || (p.protocol === 'https:' ? 443 : 80);
  } catch (e) { /* adres daha yazilirken */ }
  if (/mc\.|minecraft|craft|hypixel/.test(v)) return 25565;
  if (/ssh\.|vpn\./.test(v)) return 22;
  if (/mysql|sql|db\./.test(v)) return 3306;
  if (v === '8.8.8.8' || v === '1.1.1.1' || v.includes('dns')) return 53;
  return 443;
}

export function hedefFormu(hedef, sonra) {
  const duzenle = !!hedef;
  const ad = h('input', { class: 'input', id: 'f-ad', maxlength: '80', placeholder: 'Örn. Okul web sitesi', value: duzenle ? hedef.ad : '', autocomplete: 'off', required: true });
  const adres = h('input', { class: 'input', id: 'f-adres', placeholder: 'google.com veya 203.0.113.10', value: duzenle ? hedef.adres : '', autocomplete: 'off', autocapitalize: 'none', spellcheck: 'false', required: true });
  const port = h('input', { class: 'input', id: 'f-port', type: 'number', min: '1', max: '65535', value: duzenle ? hedef.port : '', placeholder: 'Adres girince otomatik gelir' });
  let elle = duzenle;
  adres.addEventListener('input', () => { if (!elle) port.value = otomatikPort(adres.value); });
  port.addEventListener('input', () => { elle = true; });
  const hata = h('div', { class: 'alert bad', role: 'alert', hidden: true });
  const kaydet = h('button', { class: 'btn primary', type: 'submit', text: duzenle ? 'Güncelle' : 'Hedef ekle' });
  const alan = (etiket, girdi, ek) => h('div', { class: 'field' }, h('label', { for: girdi.id, text: etiket }), girdi, ek);
  const secimler = h('div', { class: 'port-sec', 'aria-label': 'Hazır portlar' }, HAZIR_PORTLAR.map(([p, ad2]) =>
    h('button', { type: 'button', text: `${p} ${ad2}`, onclick: () => { port.value = p; elle = true; } })));
  const form = h('form', { novalidate: true }, hata, alan('Ad', ad), alan('Adres (IP veya alan adı)', adres), alan('Port', port, secimler),
    h('div', { class: 'pencere-alt' }, h('button', { class: 'btn', type: 'button', text: 'Vazgeç', onclick: () => d.close() }), kaydet));
  const d = pencere([h('h2', { text: duzenle ? 'Hedefi düzenle' : 'Yeni hedef ekle' }),
    h('p', { class: 'muted', text: 'Sunucu, web sitesi veya herhangi bir servis. Her 15 saniyede bir kontrol edilir.' }), form]);
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    kaydet.disabled = true; hata.hidden = true;
    try {
      const j = await api(duzenle ? `/api/hedefler/${hedef.id}` : '/api/hedefler', { yontem: duzenle ? 'PUT' : 'POST', govde: { ad: ad.value, adres: adres.value, port: Number(port.value || otomatikPort(adres.value)) } });
      d.close(); toast(j.mesaj); if (sonra) sonra(j);
    } catch (err) { hata.textContent = err.message; hata.hidden = false; } finally { kaydet.disabled = false; }
  });
  setTimeout(() => ad.focus(), 30);
}

export async function hedefTest(hedef, dugme, sonra) {
  if (dugme) dugme.disabled = true;
  try {
    const j = await api(`/api/hedefler/${hedef.id}/test`, { yontem: 'POST' });
    toast(j.mesaj, j.basarili ? 'ok' : j.dogrulaniyor ? 'warn' : 'bad');
    if (sonra) sonra();
  } catch (err) { toast(err.message, 'bad'); } finally { if (dugme) dugme.disabled = false; }
}

export async function hedefSil(hedef, sonra) {
  const ok = await onayla({ baslik: 'Hedef silinsin mi?', metin: `“${hedef.ad}” izleme listesinden çıkarılır. Geçmiş bakım notları ve kesinti dosyaları korunur.`, buton: 'Sil', tehlike: true });
  if (!ok) return;
  try { const j = await api(`/api/hedefler/${hedef.id}`, { yontem: 'DELETE' }); toast(j.mesaj); if (sonra) sonra(); } catch (err) { toast(err.message, 'bad'); }
}

export async function hepsiniTara(dugme, sonra) {
  if (dugme) dugme.disabled = true;
  try {
    const j = await api('/api/tara', { yontem: 'POST' });
    toast(j.mesaj);
    if (sonra) { setTimeout(sonra, 3500); setTimeout(sonra, 9000); }
  } catch (err) { toast(err.message, 'bad'); } finally { if (dugme) dugme.disabled = false; }
}

export const bosHedefDurumu = (ekle) => h('div', { class: 'bos-durum' },
  h('div', { class: 'ikon' }, icon('server')), h('h3', { text: 'Henüz izlenen hedef yok' }),
  h('p', { text: 'Bir sunucu veya web sitesi ekleyin; kesinti olduğunda burada ve bildirimlerde görürsünüz.' }),
  h('button', { class: 'btn primary', type: 'button', onclick: ekle }, icon('plus'), 'İlk hedefi ekle'));
