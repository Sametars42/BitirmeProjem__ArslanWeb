import './v-genel.js';
import './v-hedefler.js';
import './v-olaylar.js';
import './v-diger.js';
import './v-guvenlik.js';
import './v-hesap.js';
import './v-sunucu.js';
import './v-ag.js';
import './v-coklu.js';
import './v-loglar.js';
import './v-oturumlar.js';
import { baslat } from './shell.js';
import { tikSesi } from './util.js';

baslat();

document.addEventListener('click', (e) => {
  const b = e.target.closest && e.target.closest('button, .btn, [role="button"]');
  if (b && !b.disabled) tikSesi();
});

/* Kendi fotografin varsa static/img/doga.jpg olarak koy; arka planda otomatik kullanilir */
{
  const foto = new Image();
  foto.onload = () => document.querySelectorAll('#gir-serit img').forEach((r) => { r.src = foto.src; });
  foto.src = '/static/img/doga.jpg';
}
