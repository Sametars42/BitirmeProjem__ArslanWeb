(function () {
  'use strict';

  /* Kod alani: yalnizca rakam (kurtarma kodu alaninda harf/tire serbest) */
  var kod = document.getElementById('kod');
  if (kod && kod.inputMode === 'numeric') {
    kod.addEventListener('input', function () { kod.value = kod.value.replace(/\D/g, '').slice(0, 6); });
  }

  /* Yeniden gonderme bekleme sayaci (sunucu da ayrica sinirlar) */
  var t = document.getElementById('tekrar-dugme');
  if (t) {
    var kalan = parseInt(t.getAttribute('data-bekle'), 10) || 0, ad = t.textContent;
    (function say() {
      if (kalan > 0) { t.disabled = true; t.textContent = ad + ' (' + kalan + ' sn)'; kalan -= 1; setTimeout(say, 1000); }
      else { t.disabled = false; t.textContent = ad; }
    })();
  }

  /* Kurtarma kodlari: indir, yazdir, onay kutusu */
  var liste = document.getElementById('kk-liste');
  if (liste) {
    var kodlar = Array.prototype.map.call(liste.querySelectorAll('li'), function (l) { return l.textContent; });
    document.getElementById('kk-indir').addEventListener('click', function () {
      var metin = 'Arslan Web kurtarma kodlari (her biri yalnizca bir kez kullanilabilir)\n\n' + kodlar.join('\n') + '\n';
      var a = document.createElement('a');
      a.href = URL.createObjectURL(new Blob([metin], { type: 'text/plain' }));
      a.download = 'arslan-web-kurtarma-kodlari.txt';
      document.body.appendChild(a); a.click(); a.remove();
    });
    document.getElementById('kk-yazdir').addEventListener('click', function () { window.print(); });
    var onay = document.getElementById('kk-onay'), devam = document.getElementById('kk-devam');
    devam.addEventListener('click', function (e) { if (!onay.checked) e.preventDefault(); });
    onay.addEventListener('change', function () { devam.setAttribute('aria-disabled', onay.checked ? 'false' : 'true'); });
  }
})();
