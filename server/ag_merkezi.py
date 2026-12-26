"""Arslan Web - Canli Ag Trafigi Merkezi.

Yeni bir olcum dongusu ACMAZ: Saglik Merkezi'nin zaten 5 saniyede bir aldigi ag sayaclari (psutil) ve uzak
sunucularin ajan raporlari kullanilir. Bu modul yalnizca arayuz bazli canli seriyi bellekte tutar (son 15 dk)
ve istek basina sistemden yeni bir olcum almaz (veri 20 sn'den eskiyse bir kez tazeler).
Deger okunamazsa None dondurulur; arayuz "okunamadi" gosterir, tahmini/sahte deger uretilmez.
"""
import collections
import socket
import threading
import time
from contextlib import closing

import psutil
from flask import Blueprint, abort, jsonify, request

import coklu_sunucu
import guvenlik as g
import saglik

bp = Blueprint("ag_merkezi", __name__)
_kilit = threading.Lock()
_arayuz_canli = collections.defaultdict(lambda: collections.deque(maxlen=180))   # ad -> [(an, gelen, giden)] son 15 dk
_son_an = {"an": None}
_statik = {"t": 0.0, "veri": {}}
ARALIKLAR = {"1s": 3600, "6s": 6 * 3600, "24s": 86400, "7g": 7 * 86400}


def kur(app):
    app.register_blueprint(bp)
    g.gorev_ekle(5, ag_tik)          # saglik.canli_tik'ten sonra eklendigi icin ayni turda, ondan sonra calisir


def ag_tik():
    son = saglik._durum.get("son")
    if not son or son["an"] == _son_an["an"]:
        return
    _son_an["an"] = son["an"]
    an = int(son["an"])
    with _kilit:
        for a in son["ag"]["arayuzler"]:
            if a["gelen_bps"] is not None:
                _arayuz_canli[a["ad"]].append((an, a["gelen_bps"], a["giden_bps"]))


def _arayuz_statik():
    """Baglanti durumu, hiz, MTU ve adresler (60 sn onbellek; ucuz cagrilar)."""
    if time.monotonic() - _statik["t"] < 60:
        return _statik["veri"]
    veri = {}
    try:
        durumlar = psutil.net_if_stats()
    except Exception:
        durumlar = {}
    try:
        adresler = psutil.net_if_addrs()
    except Exception:
        adresler = {}
    for ad in set(durumlar) | set(adresler):
        d = durumlar.get(ad)
        ipler = [a.address.split("%")[0] for a in adresler.get(ad, []) if a.family in (socket.AF_INET, socket.AF_INET6)]
        veri[ad] = {"acik": d.isup if d else None, "hiz_mbit": d.speed if d and d.speed else None, "mtu": d.mtu if d else None,
                    "ipler": ipler[:6]}
    _statik.update(t=time.monotonic(), veri=veri)
    return veri


def _baglanti_sayisi():
    """Guvenlik modulunun dakikada bir kaydettigi kurulu TCP baglanti sayisi (yeni tarama yapilmaz)."""
    try:
        with closing(g.gdb()) as c:
            r = c.execute("SELECT an, baglanti FROM sistem_ornekleri ORDER BY an DESC LIMIT 1").fetchone()
        return {"an": r["an"], "sayi": r["baglanti"]} if r and r["baglanti"] is not None else None
    except Exception:
        return None


def _ozet_seri(seri, alan):
    d = [p[alan] for p in seri if p.get(alan) is not None]
    return {"tepe": max(d) if d else None, "ortalama": sum(d) / len(d) if d else None}


def yerel_ag():
    son = saglik._durum.get("son")
    if son is None or time.time() - son["an"] > 20:
        try:
            son = saglik.olcum()
        except Exception:
            g.log().exception("Ag sayaclari okunamadi")
            return {"durum": "okunamadi", "mesaj": "Ağ sayaçları işletim sisteminden okunamadı."}
    ag = son["ag"]
    statik = _arayuz_statik()
    with _kilit:
        arayuz_seri = {ad: [{"an": a, "gelen": x, "giden": y} for a, x, y in d] for ad, d in _arayuz_canli.items()}
    arayuzler = []
    for a in ag["arayuzler"]:
        arayuzler.append({**a, **statik.get(a["ad"], {}), "seri": arayuz_seri.get(a["ad"], [])})
    canli = [{"an": o["an"], "gelen": o["gelen"], "giden": o["giden"]} for o in list(saglik._canli)]
    return {"durum": "ok" if ag["gelen_bps"] is not None else "hazirlaniyor", "an": son["an"], "gelen_bps": ag["gelen_bps"],
            "giden_bps": ag["giden_bps"], "toplam_gelen": ag["toplam_gelen"], "toplam_giden": ag["toplam_giden"],
            "arayuzler": arayuzler, "canli": canli, "canli_ozet": {"gelen": _ozet_seri(canli, "gelen"), "giden": _ozet_seri(canli, "giden")},
            "acilis": int(psutil.boot_time()), "baglanti": _baglanti_sayisi(), "olcum_araligi": 5}


def uzak_ag(sid):
    r = coklu_sunucu.sunucu_bul(sid)
    s = coklu_sunucu.uzak_satir(r, ayrinti=True)
    canli_ham = coklu_sunucu.canli_ag(sid)
    canli = [{"an": x["an"], "gelen": x["gelen"], "giden": x["giden"]} for x in canli_ham]
    arayuzler = []
    for a in s["arayuzler"]:
        seri = [{"an": x["an"], "gelen": x["arayuzler"].get(a["ad"], (None, None))[0], "giden": x["arayuzler"].get(a["ad"], (None, None))[1]}
                for x in canli_ham if a["ad"] in x.get("arayuzler", {})]
        arayuzler.append({**a, "seri": seri, "gelen_bps": a["gelen_bps"] if s["taze"] else None, "giden_bps": a["giden_bps"] if s["taze"] else None})
    if s["durum"] == "bekliyor":
        return {"durum": "bekliyor", "mesaj": "Bu sunucunun ajanı henüz rapor göndermedi."}
    mesaj = None if s["taze"] else "Sunucu şu anda rapor göndermiyor; anlık hız gösterilmiyor. Toplamlar son rapora aittir."
    return {"durum": "ok" if s["taze"] else "cevrimdisi", "mesaj": mesaj, "an": s["son_gorulme"], "gelen_bps": s["gelen_bps"],
            "giden_bps": s["giden_bps"], "toplam_gelen": s["toplam_gelen"], "toplam_giden": s["toplam_giden"], "arayuzler": arayuzler,
            "canli": canli, "canli_ozet": {"gelen": _ozet_seri(canli, "gelen"), "giden": _ozet_seri(canli, "giden")},
            "acilis": int(time.time() - s["uptime"]) if s.get("uptime") else None, "baglanti": None,
            "olcum_araligi": coklu_sunucu.RAPOR_ARALIGI}


def _secenekler():
    with closing(g.gdb()) as c:
        uzak = [{"id": r["id"], "ad": r["ad"], "durum": coklu_sunucu.durum_hesapla(r["son_gorulme"])}
                for r in c.execute("SELECT id, ad, son_gorulme FROM uzak_sunucular ORDER BY ad COLLATE NOCASE, id")]
    return [{"id": "yerel", "ad": coklu_sunucu.yerel_ad()["ad"] or f"{socket.gethostname()} (bu sunucu)", "durum": "cevrimici"}] + uzak


@bp.get("/api/ag")
@g.giris_gerekli
def api_ag():
    sid = request.args.get("sunucu", "yerel")
    if sid == "yerel":
        veri = yerel_ag()
    elif sid.isdigit():
        veri = uzak_ag(int(sid))
    else:
        abort(404, "Sunucu bulunamadı.")
    return jsonify(sunucu=sid, sunucular=_secenekler(), simdi=time.time(), **veri)


@bp.get("/api/ag/gecmis")
@g.giris_gerekli
def api_ag_gecmis():
    sid = request.args.get("sunucu", "yerel")
    aralik = request.args.get("aralik", "1s")
    if aralik not in ARALIKLAR:
        abort(400, "Geçersiz aralık.")
    sure = ARALIKLAR[aralik]
    kova = max(60, sure // 360)
    bas = int(time.time()) - sure
    with closing(g.gdb()) as c:
        if sid == "yerel":
            satirlar = c.execute(f"""SELECT (an / {kova}) * {kova} AS an, AVG(ag_gelen) AS gelen, AVG(ag_giden) AS giden,
                                     MAX(ag_gelen) AS gelen_tepe, MAX(ag_giden) AS giden_tepe
                                     FROM saglik_ornekleri WHERE an >= ? GROUP BY an / {kova} ORDER BY 1""", (bas,)).fetchall()
        elif sid.isdigit():
            coklu_sunucu.sunucu_bul(int(sid))
            satirlar = c.execute(f"""SELECT (an / {kova}) * {kova} AS an, AVG(gelen) AS gelen, AVG(giden) AS giden,
                                     MAX(gelen) AS gelen_tepe, MAX(giden) AS giden_tepe
                                     FROM uzak_ornekler WHERE sunucu = ? AND an >= ? GROUP BY an / {kova} ORDER BY 1""",
                                  (int(sid), bas)).fetchall()
        else:
            abort(404, "Sunucu bulunamadı.")
    noktalar = [dict(r) for r in satirlar]
    # Donem boyunca aktarilan YAKLASIK veri: kayitli her dakikanin ortalama hizi x 60 sn
    with closing(g.gdb()) as c:
        if sid == "yerel":
            dakika = c.execute("SELECT COUNT(*), COALESCE(SUM(ag_gelen), 0), COALESCE(SUM(ag_giden), 0) FROM saglik_ornekleri WHERE an >= ?",
                               (bas,)).fetchone()
        else:
            dakika = c.execute("SELECT COUNT(*), COALESCE(SUM(gelen), 0), COALESCE(SUM(giden), 0) FROM uzak_ornekler WHERE sunucu = ? AND an >= ?",
                               (int(sid), bas)).fetchone()
    toplam = {"gelen": dakika[1] * 60 if dakika[0] else None, "giden": dakika[2] * 60 if dakika[0] else None, "dakika": dakika[0]}
    return jsonify(noktalar=noktalar, aralik=aralik, kova=kova, bas=bas, aktarim=toplam)
