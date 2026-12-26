/* Sayfa cizilmeden once temayi uygular (beyaz/koyu yanip sonme olmasin). */
(function () {
  var t = null;
  try { t = localStorage.getItem('tema'); } catch (e) { /* depolama yok */ }
  if (t !== 'light' && t !== 'dark') t = window.matchMedia && matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  document.documentElement.dataset.tema = t;
  var y = null;
  try { y = localStorage.getItem('yogunluk'); } catch (e) { /* depolama yok */ }
  if (y === 'siki') document.documentElement.dataset.yogunluk = 'siki';
})();
