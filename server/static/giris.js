(function () {
  'use strict';

  /* Sifre goster/gizle */
  var b = document.getElementById('goster'), i = document.getElementById('sifre');
  if (b && i) {
    b.addEventListener('click', function () {
      var gizli = i.type === 'password';
      i.type = gizli ? 'text' : 'password';
      b.textContent = gizli ? 'Gizle' : 'Göster';
      b.setAttribute('aria-label', gizli ? 'Şifreyi gizle' : 'Şifreyi göster');
    });
  }

  /* Tik sesi: sayfadaki her butona basildiginda */
  var ac = null;
  function tik() {
    try {
      var C = window.AudioContext || window.webkitAudioContext;
      if (!C) return;
      ac = ac || new C();
      if (ac.state === 'suspended') ac.resume();
      var t = ac.currentTime, o = ac.createOscillator(), g = ac.createGain();
      o.type = 'square';
      o.frequency.setValueAtTime(1500, t);
      o.frequency.exponentialRampToValueAtTime(420, t + 0.03);
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(0.07, t + 0.004);
      g.gain.exponentialRampToValueAtTime(0.0001, t + 0.05);
      o.connect(g); g.connect(ac.destination); o.start(t); o.stop(t + 0.06);
    } catch (e) { /* ses calinamadi */ }
  }
  document.addEventListener('click', function (e) {
    var d = e.target.closest && e.target.closest('button');
    if (d && !d.disabled) tik();
  });

  /* Arka plan: kendi fotografin varsa static/img/doga.jpg olarak koy, otomatik kullanilir */
  var resimler = document.querySelectorAll('#gir-serit img');
  var foto = new Image();
  foto.onload = function () { resimler.forEach(function (r) { r.src = foto.src; }); };
  foto.src = '/static/img/doga.jpg';

  /* Gercek servis durumu: /saglik yanit veriyorsa servis aktiftir */
  var kutu = document.getElementById('gir-durum'), metin = document.getElementById('gir-durum-metin');
  function kontrol() {
    var iptal = window.AbortController ? new AbortController() : null;
    var zaman = setTimeout(function () { if (iptal) iptal.abort(); }, 4000);
    fetch('/saglik', { cache: 'no-store', signal: iptal ? iptal.signal : undefined })
      .then(function (r) { if (!r.ok) throw new Error('hata'); kutu.className = 'gir-durum ok'; metin.textContent = 'İzleme servisi aktif'; })
      .catch(function () { kutu.className = 'gir-durum bad'; metin.textContent = 'İzleme servisine ulaşılamıyor'; })
      .then(function () { clearTimeout(zaman); });
  }
  if (kutu && metin) { kontrol(); setInterval(kontrol, 20000); }
})();
