/* Grafikler: dogrudan SVG (bagimlilik yok) */
import { svg, h, css, sayi, saat, saatDk, gunAy, temizle } from './util.js';

/* Gunluk erisilebilirlik cubuklari (30 gun) */
export function cubuklar(degerler, { etiketler = [] } = {}) {
  const n = degerler.length || 30, w = 6, bosluk = 2;
  const s = svg('svg', { class: 'bars', viewBox: `0 0 ${n * w} 22`, preserveAspectRatio: 'none', role: 'img', 'aria-label': 'Son 30 günün erişilebilirliği' });
  degerler.forEach((v, i) => {
    const sinif = v === null ? 'b-yok' : v >= 0.999 ? 'b-ok' : v >= 0.95 ? 'b-warn' : 'b-bad';
    const r = svg('rect', { x: i * w, y: 0, width: w - bosluk, height: 22, class: sinif });
    r.append(svg('title', {}, `${etiketler[i] || ''} ${v === null ? 'veri yok' : '%' + sayi(v * 100, v >= 0.99995 ? 0 : 2)}`.trim()));
    s.append(r);
  });
  return s;
}

/* Kucuk cizgi grafigi (null = kesinti, cizgi koparilir) */
export function kucukCizgi(degerler, { w = 96, hh = 28 } = {}) {
  const s = svg('svg', { class: 'spark', width: w, height: hh, viewBox: `0 0 ${w} ${hh}`, 'aria-hidden': 'true' });
  const sayilar = degerler.filter((v) => v !== null);
  if (sayilar.length < 2) return s;
  const mx = Math.max(...sayilar, 1), mn = Math.min(...sayilar, mx - 1);
  const x = (i) => (i / (degerler.length - 1)) * (w - 4) + 2;
  const y = (v) => hh - 3 - ((v - mn) / (mx - mn || 1)) * (hh - 7);
  let d = '', acik = false;
  degerler.forEach((v, i) => { if (v === null) { acik = false; return; } d += (acik ? 'L' : 'M') + x(i).toFixed(1) + ' ' + y(v).toFixed(1); acik = true; });
  s.append(svg('path', { d, class: 'cizgi' }));
  const son = degerler.length - 1;
  if (degerler[son] !== null) s.append(svg('circle', { cx: x(son), cy: y(degerler[son]), r: 2.4, class: 'nokta' }));
  return s;
}

/* Halka gosterge */
export function halka(deger) {
  const r = 34, c = 2 * Math.PI * r;
  const sinif = deger >= 90 ? 'bad' : deger >= 75 ? 'warn' : '';
  const s = svg('svg', { width: 84, height: 84, viewBox: '0 0 84 84', 'aria-hidden': 'true' },
    svg('circle', { cx: 42, cy: 42, r, class: 'iz' }),
    svg('circle', { cx: 42, cy: 42, r, class: 'deger ' + sinif, 'stroke-dasharray': `${(c * Math.min(100, deger)) / 100} ${c}` }));
  return h('div', { class: 'gauge' }, s, h('b', { text: '%' + Math.round(deger) }));
}

/* Yanit suresi alan grafigi (hover ipucu ile) */
export function alanGrafik(seri, { genislik = 516, yukseklik = 190, aralik = '1s' } = {}) {
  const kap = h('div', { class: 'grafik' });
  const noktalar = seri.noktalar;
  const sol = 40, sag = 8, ust = 10, alt = 24;
  const w = genislik, hh = yukseklik;
  const s = svg('svg', { viewBox: `0 0 ${w} ${hh}`, role: 'img', 'aria-label': 'Yanıt süresi grafiği' });
  kap.append(s);
  const degerli = noktalar.filter((p) => p.ort !== null);
  if (!noktalar.length || !degerli.length) {
    s.append(svg('text', { x: w / 2, y: hh / 2, 'text-anchor': 'middle', class: 'eksen' }, 'Bu aralıkta ölçüm yok'));
    return kap;
  }
  const tMin = seri.bas, tMax = Math.max(noktalar[noktalar.length - 1].t + seri.kova, tMin + 1);
  const enYuksek = Math.max(...degerli.map((p) => p.max || p.ort));
  const nice = (v) => { const p = Math.pow(10, Math.floor(Math.log10(v))); const k = v / p; return (k <= 1 ? 1 : k <= 2 ? 2 : k <= 5 ? 5 : 10) * p; };
  const yMax = nice(enYuksek * 1.1 || 10);
  const X = (t) => sol + ((t - tMin) / (tMax - tMin)) * (w - sol - sag);
  const Y = (v) => ust + (1 - v / yMax) * (hh - ust - alt);
  for (let i = 0; i <= 4; i++) {
    const v = (yMax / 4) * i, yy = Y(v);
    s.append(svg('line', { x1: sol, x2: w - sag, y1: yy, y2: yy, class: 'izgara' }));
    s.append(svg('text', { x: sol - 6, y: yy + 3.5, 'text-anchor': 'end', class: 'eksen' }, sayi(v) + (i === 4 ? ' ms' : '')));
  }
  const etiket = (t) => (aralik === '7g' ? gunAy(t) : saatDk(t));
  [0, 0.5, 1].forEach((k) => {
    const t = tMin + (tMax - tMin) * k;
    s.append(svg('text', { x: X(t), y: hh - 6, 'text-anchor': k === 0 ? 'start' : k === 1 ? 'end' : 'middle', class: 'eksen' }, etiket(t)));
  });
  let d = '', a = '', acik = false, ilkX = 0, sonX = 0;
  noktalar.forEach((p) => {
    const x = X(p.t + seri.kova / 2);
    if (p.ort === null) { if (acik) { a += `L${sonX.toFixed(1)} ${Y(0)} Z`; } acik = false; return; }
    const y = Y(p.ort);
    if (!acik) { d += `M${x.toFixed(1)} ${y.toFixed(1)}`; a += `M${x.toFixed(1)} ${Y(0)} L${x.toFixed(1)} ${y.toFixed(1)}`; ilkX = x; } else { d += `L${x.toFixed(1)} ${y.toFixed(1)}`; a += `L${x.toFixed(1)} ${y.toFixed(1)}`; }
    acik = true; sonX = x;
  });
  if (acik) a += `L${sonX.toFixed(1)} ${Y(0)} Z`;
  s.append(svg('path', { d: a, class: 'alan' }), svg('path', { d, class: 'cizgi' }));
  noktalar.filter((p) => p.hata > 0).forEach((p) => s.append(svg('rect', { x: X(p.t) , y: hh - alt - 5, width: Math.max(3, (w - sol - sag) * seri.kova / (tMax - tMin) - 1), height: 5, class: 'hata' })));

  const imlec = svg('line', { y1: ust, y2: hh - alt, class: 'imlec' }), nokta = svg('circle', { r: 4, class: 'imlec-nokta' });
  imlec.setAttribute('visibility', 'hidden'); nokta.setAttribute('visibility', 'hidden');
  s.append(imlec, nokta);
  const ipucu = h('div', { class: 'ipucu', hidden: true });
  kap.append(ipucu);
  s.addEventListener('mousemove', (e) => {
    const kutu = s.getBoundingClientRect(), olcek = w / kutu.width;
    const t = tMin + (((e.clientX - kutu.left) * olcek - sol) / (w - sol - sag)) * (tMax - tMin);
    let en = null;
    noktalar.forEach((p) => { if (!en || Math.abs(p.t + seri.kova / 2 - t) < Math.abs(en.t + seri.kova / 2 - t)) en = p; });
    if (!en) return;
    const x = X(en.t + seri.kova / 2);
    imlec.setAttribute('x1', x); imlec.setAttribute('x2', x); imlec.setAttribute('visibility', 'visible');
    if (en.ort !== null) { nokta.setAttribute('cx', x); nokta.setAttribute('cy', Y(en.ort)); nokta.setAttribute('visibility', 'visible'); } else nokta.setAttribute('visibility', 'hidden');
    temizle(ipucu).append(h('b', { text: en.ort !== null ? sayi(en.ort) + ' ms' : 'Erişilemedi' }),
      h('span', { text: `${etiket(en.t)}${aralik === '7g' ? ' ' + saatDk(en.t) : ''} · ${en.adet} ölçüm${en.hata ? ', ' + en.hata + ' hata' : ''}` }));
    ipucu.hidden = false;
    css(ipucu, { left: Math.min(Math.max(x / olcek - 60, 0), kutu.width - 180) + 'px', top: '4px' });
  });
  s.addEventListener('mouseleave', () => { imlec.setAttribute('visibility', 'hidden'); nokta.setAttribute('visibility', 'hidden'); ipucu.hidden = true; });
  return kap;
}


/* Cok serili zaman grafigi (Saglik Merkezi). seriler: [{k, ad, sinif}], noktalar: [{an, ...}] */
export function cokluCizgi(noktalar, seriler, { genislik = 640, yukseklik = 200, yMax = null, birim = '%', bicim = null, esik = null, etiket = 'Grafik', gunlu = false } = {}) {
  const kap = h('div', { class: 'grafik coklu' });
  const sol = 46, sag = 10, ust = 10, alt = 24, w = genislik, hh = yukseklik;
  const s = svg('svg', { viewBox: `0 0 ${w} ${hh}`, role: 'img', 'aria-label': etiket });
  kap.append(s);
  const yaz = bicim || ((v) => sayi(v, v < 10 && v % 1 ? 1 : 0) + birim);
  const degerler = noktalar.flatMap((p) => seriler.map((sr) => p[sr.k])).filter((v) => v !== null && v !== undefined);
  if (noktalar.length < 2 || !degerler.length) {
    s.append(svg('text', { x: w / 2, y: hh / 2, 'text-anchor': 'middle', class: 'eksen' }, 'Henüz yeterli ölçüm yok'));
    return kap;
  }
  const nice = (v) => { const p = Math.pow(10, Math.floor(Math.log10(v))); const k = v / p; return (k <= 1 ? 1 : k <= 2 ? 2 : k <= 5 ? 5 : 10) * p; };
  const tepe = yMax || nice(Math.max(...degerler, esik || 0) * 1.15 || 1);
  const tMin = noktalar[0].an, tMax = Math.max(noktalar[noktalar.length - 1].an, tMin + 1);
  const X = (t) => sol + ((t - tMin) / (tMax - tMin)) * (w - sol - sag);
  const Y = (v) => ust + (1 - Math.min(v, tepe) / tepe) * (hh - ust - alt);
  for (let i = 0; i <= 4; i++) {
    const v = (tepe / 4) * i, yy = Y(v);
    s.append(svg('line', { x1: sol, x2: w - sag, y1: yy, y2: yy, class: 'izgara' }));
    s.append(svg('text', { x: sol - 6, y: yy + 3.5, 'text-anchor': 'end', class: 'eksen' }, yaz(v)));
  }
  const zEtiket = (t) => (gunlu ? gunAy(t) + ' ' : '') + saatDk(t);
  [0, 0.5, 1].forEach((k) => {
    const t = tMin + (tMax - tMin) * k;
    s.append(svg('text', { x: X(t), y: hh - 6, 'text-anchor': k === 0 ? 'start' : k === 1 ? 'end' : 'middle', class: 'eksen' }, zEtiket(t)));
  });
  if (esik !== null && esik <= tepe) s.append(svg('line', { x1: sol, x2: w - sag, y1: Y(esik), y2: Y(esik), class: 'esik-cizgi' }));
  seriler.forEach((sr) => {
    let d = '', acik = false;
    noktalar.forEach((p) => {
      const v = p[sr.k];
      if (v === null || v === undefined) { acik = false; return; }
      d += `${acik ? 'L' : 'M'}${X(p.an).toFixed(1)} ${Y(v).toFixed(1)}`;
      acik = true;
    });
    s.append(svg('path', { d, class: 'cizgi ' + sr.sinif }));
  });
  const imlec = svg('line', { y1: ust, y2: hh - alt, class: 'imlec', visibility: 'hidden' });
  s.append(imlec);
  const ipucu = h('div', { class: 'ipucu', hidden: true });
  kap.append(ipucu);
  s.addEventListener('mousemove', (e) => {
    const kutu = s.getBoundingClientRect(), olcek = w / kutu.width;
    const t = tMin + (((e.clientX - kutu.left) * olcek - sol) / (w - sol - sag)) * (tMax - tMin);
    let en = noktalar[0];
    noktalar.forEach((p) => { if (Math.abs(p.an - t) < Math.abs(en.an - t)) en = p; });
    const x = X(en.an);
    imlec.setAttribute('x1', x); imlec.setAttribute('x2', x); imlec.setAttribute('visibility', 'visible');
    temizle(ipucu).append(h('b', { text: (gunlu ? gunAy(en.an) + ' ' : '') + saat(en.an) }),
      ...seriler.map((sr) => h('span', { class: 'ipucu-satir' }, h('i', { class: 'renk ' + sr.sinif }), `${sr.ad}: ${en[sr.k] === null || en[sr.k] === undefined ? '—' : yaz(en[sr.k])}`)));
    ipucu.hidden = false;
    css(ipucu, { left: Math.min(Math.max(x / olcek + 10, 0), kutu.width - 190) + 'px', top: '4px' });
  });
  s.addEventListener('mouseleave', () => { imlec.setAttribute('visibility', 'hidden'); ipucu.hidden = true; });
  return kap;
}
