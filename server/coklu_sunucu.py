"""Arslan Web - Coklu sunucu destegi (hafif, salt okunur ajan mimarisi).

- Ilk sunucu, Arslan Web'in calistigi makinedir ("yerel"): verileri Saglik Merkezi'nden gelir, silinemez.
- Diger Linux sunuculara kucuk bir Python ajani kurulur (yalnizca standart kutuphane). Ajan 15 sn'de bir
  CPU, RAM, disk, uptime, yuk ve ag sayaclarini HTTPS ile panele GONDERIR. Panel ajana komut gondermez;
  ajan sunucuda hicbir degisiklik yapmaz ve yetkisiz bir kullaniciyla (systemd DynamicUser) calisir.
- Her sunucunun kendi erisim jetonu vardir. Jeton panelde DUZ METIN SAKLANMAZ: yalnizca anahtarli ozeti (HMAC)
  tutulur ve jeton yalnizca olusturuldugu/yenilendigi anda bir kez gosterilir. Jeton loglara yazilmaz.
- SSH parolasi ya da ozel anahtar istenmez, saklanmaz.

Tablolar guvenlik.db icine CREATE TABLE IF NOT EXISTS ile eklenir; mevcut tablolara dokunulmaz.
"""
import collections
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import threading
import time
from contextlib import closing

from flask import Blueprint, Response, abort, jsonify, request

import guvenlik as g
import saglik

bp = Blueprint("coklu_sunucu", __name__)

SEMA = """
CREATE TABLE IF NOT EXISTS uzak_sunucular (
    id INTEGER PRIMARY KEY, ad TEXT NOT NULL, aciklama TEXT NOT NULL DEFAULT '', jeton_ozet TEXT NOT NULL UNIQUE,
    olusma INTEGER NOT NULL, ekleyen TEXT, jeton_tarihi INTEGER, son_gorulme INTEGER, son_ip TEXT, surum TEXT,
    bilgi TEXT, olcum TEXT);
CREATE TABLE IF NOT EXISTS uzak_ornekler (
    sunucu INTEGER NOT NULL, an INTEGER NOT NULL, cpu REAL, ram REAL, disk REAL, gelen REAL, giden REAL,
    PRIMARY KEY (sunucu, an));
"""
RAPOR_ARALIGI = 15              # ajan rapor araligi (sn); panel yanitiyla ajana bildirilir
CEVRIMICI_SN = 45               # 3 rapor kacirilmadan cevrimici
GECIKMELI_SN = 120              # 45-120 sn arasi "gecikmeli", sonrasi cevrimdisi
SAKLAMA_GUN = 8
EN_COK_SUNUCU = 100
ARALIKLAR = {"1s": 3600, "6s": 6 * 3600, "24s": 86400, "7g": 7 * 86400}
JETON_RE = re.compile(r"^[A-Za-z0-9_-]{30,100}$")
TABAN_RE = re.compile(r"^https?://[A-Za-z0-9.\-\[\]:]+/?$")
AJAN_DIZIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ajan")

g.DENETIM_TURLERI.setdefault("sunucu_eklendi", "Uzak sunucu eklendi")
g.DENETIM_TURLERI.setdefault("sunucu_guncellendi", "Uzak sunucu bilgileri değiştirildi")
g.DENETIM_TURLERI.setdefault("sunucu_silindi", "Uzak sunucu silindi")
g.DENETIM_TURLERI.setdefault("sunucu_jeton_yenilendi", "Uzak sunucu jetonu yenilendi")
g.DENETIM_TURLERI.setdefault("ajan_reddedildi", "Geçersiz ajan jetonu")
g.KURALLAR.setdefault("uzak_sunucu", dict(
    ad="Uzak sunucu bağlantısı", esik=None, sure=2, onem="yuksek", bekleme=30, esik_ad=None, sure_ad="Rapor gelmeyen süre (dakika)",
    esik_aralik=None, aciklama="Çoklu Sunucu'ya eklenmiş bir sunucunun ajanı bu süre boyunca rapor göndermezse."))

_ayar = {"anahtar": b""}
_kilit = threading.Lock()
_canli = collections.defaultdict(lambda: collections.deque(maxlen=180))   # sunucu -> son 45 dk (15 sn araliklarla)
_red = {}                                                                   # ip -> [zamanlar]  (gecersiz jeton denemeleri)


def kur(app, *, secret_key):
    _ayar["anahtar"] = hashlib.sha256(b"arslan-web-ajan|" + secret_key.encode()).digest()
    with closing(g.gdb()) as c, c:
        c.executescript(SEMA)
    app.register_blueprint(bp)
    g.gorev_ekle(60, dakika_tik)
    g.gorev_ekle(30, baglanti_kontrol)


def jeton_ozeti(jeton):
    return hmac.new(_ayar["anahtar"], jeton.encode(), hashlib.sha256).hexdigest()


def _json(metin, varsayilan):
    try:
        return json.loads(metin) if metin else varsayilan
    except ValueError:
        return varsayilan


def durum_hesapla(son_gorulme, an=None):
    if not son_gorulme:
        return "bekliyor"
    fark = (an or time.time()) - son_gorulme
    return "cevrimici" if fark <= CEVRIMICI_SN else "gecikmeli" if fark <= GECIKMELI_SN else "cevrimdisi"


# --------------------------------------------------------------------------
# Yerel sunucu (Arslan Web'in calistigi makine)
# --------------------------------------------------------------------------
def yerel_ad():
    return g.ayar_oku("yerel_sunucu", {"ad": "", "aciklama": ""})


def yerel_satir(ayrinti=False):
    son = saglik._durum.get("son")
    if son is None or time.time() - son["an"] > 20:
        son = saglik.olcum()
    st = saglik.statik_bilgi()
    ayar = yerel_ad()
    ag = son["ag"]
    satir = {
        "id": "yerel", "yerel": True, "ad": ayar["ad"] or f"{st['makine_adi']} (bu sunucu)", "aciklama": ayar["aciklama"] or "Arslan Web'in çalıştığı sunucu",
        "durum": "cevrimici", "son_gorulme": int(son["an"]), "hostname": st["makine_adi"], "os": st["isletim_sistemi"],
        "kernel": st["kernel"], "cekirdek": st["cekirdek_mantiksal"], "ram_toplam": st["ram_toplam"], "son_ip": None,
        "cpu": son["cpu"], "ram": son["ram"], "disk": son["disk"], "uptime": son["uptime"],
        "yuk": [son["yuk1"], son["yuk5"], son["yuk15"]], "gelen_bps": ag["gelen_bps"], "giden_bps": ag["giden_bps"],
        "toplam_gelen": ag["toplam_gelen"], "toplam_giden": ag["toplam_giden"], "surum": None, "olusma": None,
    }
    if ayrinti:
        satir["diskler"] = [{"bolum": d["bolum"], "toplam": d["toplam"], "kullanilan": d["kullanilan"], "yuzde": d["yuzde"]} for d in saglik._diskler()]
        satir["arayuzler"] = ag["arayuzler"]
        satir["canli"] = [{"an": o["an"], "cpu": o["cpu"], "ram": o["ram"], "disk": o["disk"], "gelen": o["gelen"], "giden": o["giden"]}
                          for o in list(saglik._canli)]
    return satir


# --------------------------------------------------------------------------
# Uzak sunucular
# --------------------------------------------------------------------------
def uzak_satir(r, ayrinti=False, an=None):
    bilgi, olcum = _json(r["bilgi"], {}), _json(r["olcum"], {})
    durum = durum_hesapla(r["son_gorulme"], an)
    taze = durum in ("cevrimici", "gecikmeli")
    satir = {
        "id": r["id"], "yerel": False, "ad": r["ad"], "aciklama": r["aciklama"], "durum": durum, "son_gorulme": r["son_gorulme"],
        "hostname": bilgi.get("hostname"), "os": bilgi.get("os"), "kernel": bilgi.get("kernel"), "cekirdek": bilgi.get("cekirdek"),
        "ram_toplam": bilgi.get("ram_toplam"), "son_ip": r["son_ip"], "surum": r["surum"], "olusma": r["olusma"],
        "jeton_tarihi": r["jeton_tarihi"],
        # Cevrimdisi sunucunun son degerleri "anlik" gibi gosterilmez: arayuz bunlari son bilinen deger olarak isaretler.
        "cpu": olcum.get("cpu"), "ram": olcum.get("ram"), "disk": olcum.get("disk"), "uptime": olcum.get("uptime"),
        "yuk": olcum.get("yuk") or [None, None, None], "gelen_bps": olcum.get("gelen_bps") if taze else None,
        "giden_bps": olcum.get("giden_bps") if taze else None, "toplam_gelen": olcum.get("toplam_gelen"),
        "toplam_giden": olcum.get("toplam_giden"), "taze": taze,
    }
    if ayrinti:
        satir["diskler"] = olcum.get("diskler") or []
        satir["arayuzler"] = olcum.get("arayuzler") or []
        with _kilit:
            satir["canli"] = list(_canli.get(r["id"], []))
    return satir


def sunucu_bul(sid):
    with closing(g.gdb()) as c:
        r = c.execute("SELECT * FROM uzak_sunucular WHERE id = ?", (sid,)).fetchone()
    if r is None:
        abort(404, "Bu sunucu artık kayıtlı değil.")
    return r


def taban_url():
    taban = request.host_url
    return taban.rstrip("/") if TABAN_RE.match(taban) else None


def kurulum_komutu(jeton):
    taban = taban_url() or "https://PANEL_ADRESINIZ"
    return f"curl -fsSL {taban}/ajan/kur.sh | sudo bash -s -- {jeton}"


def _metin(veri, anahtar, en_cok, ad, zorunlu=True):
    deger = veri.get(anahtar, "")
    if not isinstance(deger, str):
        abort(400, f"{ad} metin olmalı.")
    deger = " ".join(deger.split())
    if zorunlu and not deger:
        abort(400, f"{ad} boş olamaz.")
    if len(deger) > en_cok:
        abort(400, f"{ad} en fazla {en_cok} karakter olabilir.")
    return deger


@bp.get("/api/sunucular")
@g.giris_gerekli
def api_sunucular():
    an = time.time()
    with closing(g.gdb()) as c:
        uzaklar = [uzak_satir(r, an=an) for r in c.execute("SELECT * FROM uzak_sunucular ORDER BY ad COLLATE NOCASE, id")]
    try:
        yerel = yerel_satir()
    except Exception:
        g.log().exception("Yerel sunucu bilgisi okunamadi")
        yerel = {"id": "yerel", "yerel": True, "ad": "Bu sunucu", "durum": "okunamadi"}
    liste = [yerel] + uzaklar
    sayac = collections.Counter(s["durum"] for s in liste)
    return jsonify(sunucular=liste, ozet={"toplam": len(liste), "cevrimici": sayac["cevrimici"], "gecikmeli": sayac["gecikmeli"],
                                          "cevrimdisi": sayac["cevrimdisi"], "bekliyor": sayac["bekliyor"]},
                   rapor_araligi=RAPOR_ARALIGI, cevrimici_sn=CEVRIMICI_SN, gecikmeli_sn=GECIKMELI_SN, esikler=saglik.esikler())


@bp.post("/api/sunucular")
@g.giris_gerekli
def api_sunucu_ekle():
    veri = g.json_govde()
    ad = _metin(veri, "ad", 60, "Sunucu adı")
    aciklama = _metin(veri, "aciklama", 200, "Açıklama", zorunlu=False)
    jeton = secrets.token_urlsafe(32)
    an = int(time.time())
    with closing(g.gdb()) as c, c:
        if c.execute("SELECT COUNT(*) FROM uzak_sunucular").fetchone()[0] >= EN_COK_SUNUCU:
            abort(409, f"En fazla {EN_COK_SUNUCU} uzak sunucu eklenebilir.")
        sid = c.execute("INSERT INTO uzak_sunucular (ad, aciklama, jeton_ozet, olusma, ekleyen, jeton_tarihi) VALUES (?, ?, ?, ?, ?, ?)",
                        (ad, aciklama, jeton_ozeti(jeton), an, g.istek_kullanici(), an)).lastrowid
    g.denetim("sunucu_eklendi", f"#{sid} {ad} eklendi (ajan kurulumu bekleniyor)")
    return jsonify(ok=True, id=sid, komut=kurulum_komutu(jeton),
                   mesaj=f"“{ad}” eklendi. Kurulum komutu yalnızca şimdi gösterilir; kopyalayıp sunucuda çalıştırın."), 201


@bp.get("/api/sunucular/<sid>")
@g.giris_gerekli
def api_sunucu_detay(sid):
    if sid == "yerel":
        return jsonify(sunucu=yerel_satir(ayrinti=True), esikler=saglik.esikler(), alarmlar=[])
    if not sid.isdigit():
        abort(404, "Sunucu bulunamadı.")
    r = sunucu_bul(int(sid))
    with closing(g.gdb()) as c:
        alarmlar = [dict(a) for a in c.execute("""SELECT id, baslik, ayrinti, onem, olusma, cozulme FROM alarmlar
                                                  WHERE kural = 'uzak_sunucu' AND anahtar = ? ORDER BY id DESC LIMIT 10""", (f"sunucu:{r['id']}",))]
    return jsonify(sunucu=uzak_satir(r, ayrinti=True), esikler=saglik.esikler(), alarmlar=alarmlar)


@bp.get("/api/sunucular/<sid>/gecmis")
@g.giris_gerekli
def api_sunucu_gecmis(sid):
    aralik = request.args.get("aralik", "6s")
    if aralik not in ARALIKLAR:
        abort(400, "Geçersiz aralık.")
    sure = ARALIKLAR[aralik]
    kova = max(60, sure // 360)
    bas = int(time.time()) - sure
    with closing(g.gdb()) as c:
        if sid == "yerel":
            satirlar = c.execute(f"""SELECT (an / {kova}) * {kova} AS an, AVG(cpu) AS cpu, AVG(ram) AS ram, AVG(disk) AS disk,
                                     AVG(ag_gelen) AS gelen, AVG(ag_giden) AS giden FROM saglik_ornekleri WHERE an >= ?
                                     GROUP BY an / {kova} ORDER BY 1""", (bas,)).fetchall()
        elif sid.isdigit():
            sunucu_bul(int(sid))
            satirlar = c.execute(f"""SELECT (an / {kova}) * {kova} AS an, AVG(cpu) AS cpu, AVG(ram) AS ram, AVG(disk) AS disk,
                                     AVG(gelen) AS gelen, AVG(giden) AS giden FROM uzak_ornekler WHERE sunucu = ? AND an >= ?
                                     GROUP BY an / {kova} ORDER BY 1""", (int(sid), bas)).fetchall()
        else:
            abort(404, "Sunucu bulunamadı.")
    return jsonify(noktalar=[dict(r) for r in satirlar], aralik=aralik, kova=kova, bas=bas)


@bp.put("/api/sunucular/<sid>")
@g.giris_gerekli
def api_sunucu_guncelle(sid):
    veri = g.json_govde()
    ad = _metin(veri, "ad", 60, "Sunucu adı")
    aciklama = _metin(veri, "aciklama", 200, "Açıklama", zorunlu=False)
    if sid == "yerel":
        g.ayar_yaz("yerel_sunucu", {"ad": ad, "aciklama": aciklama})
        g.denetim("sunucu_guncellendi", f"Bu sunucunun görünen adı “{ad}” olarak değiştirildi")
        return jsonify(ok=True, mesaj="Sunucu bilgileri kaydedildi.")
    if not sid.isdigit():
        abort(404, "Sunucu bulunamadı.")
    r = sunucu_bul(int(sid))
    with closing(g.gdb()) as c, c:
        c.execute("UPDATE uzak_sunucular SET ad = ?, aciklama = ? WHERE id = ?", (ad, aciklama, r["id"]))
    g.denetim("sunucu_guncellendi", f"#{r['id']} {r['ad']} → {ad}" + (f" · açıklama: {aciklama}" if aciklama != r["aciklama"] else ""))
    return jsonify(ok=True, mesaj="Sunucu bilgileri kaydedildi.")


@bp.post("/api/sunucular/<int:sid>/jeton")
@g.giris_gerekli
def api_sunucu_jeton(sid):
    r = sunucu_bul(sid)
    jeton = secrets.token_urlsafe(32)
    with closing(g.gdb()) as c, c:
        c.execute("UPDATE uzak_sunucular SET jeton_ozet = ?, jeton_tarihi = ? WHERE id = ?", (jeton_ozeti(jeton), int(time.time()), sid))
    g.denetim("sunucu_jeton_yenilendi", f"#{sid} {r['ad']} için yeni jeton üretildi; eski jeton geçersiz")
    return jsonify(ok=True, komut=kurulum_komutu(jeton),
                   mesaj="Yeni jeton üretildi; eski jeton artık çalışmaz. Komutu sunucuda yeniden çalıştırın.")


@bp.delete("/api/sunucular/<int:sid>")
@g.giris_gerekli
def api_sunucu_sil(sid):
    r = sunucu_bul(sid)
    with closing(g.gdb()) as c, c:
        c.execute("DELETE FROM uzak_sunucular WHERE id = ?", (sid,))
        c.execute("DELETE FROM uzak_ornekler WHERE sunucu = ?", (sid,))
    with _kilit:
        _canli.pop(sid, None)
    g.alarm_coz("uzak_sunucu", f"sunucu:{sid}", "Sunucu panelden silindi", kullanici=g.istek_kullanici())
    g.denetim("sunucu_silindi", f"#{sid} {r['ad']} silindi (ölçüm geçmişi dahil)")
    return jsonify(ok=True, mesaj=f"“{r['ad']}” silindi. Ajanı sunucudan kaldırmak için: sudo systemctl disable --now arslan-ajan")


# --------------------------------------------------------------------------
# Ajan uclari (oturum yok; her istek sunucuya ozel jetonla dogrulanir)
# --------------------------------------------------------------------------
def _ajan_dosyasi(ad):
    with open(os.path.join(AJAN_DIZIN, ad), encoding="utf-8") as f:
        return f.read()


@bp.get("/ajan/kur.sh")
def ajan_kur():
    taban = taban_url()
    if not taban:
        abort(400, "Panel adresi belirlenemedi.")
    return Response(_ajan_dosyasi("kur.sh").replace("__PANEL__", taban), mimetype="text/x-shellscript",
                    headers={"Cache-Control": "no-store"})


@bp.get("/ajan/ajan.py")
def ajan_kaynak():
    return Response(_ajan_dosyasi("ajan.py"), mimetype="text/x-python", headers={"Cache-Control": "no-store"})


def _red_say(ip):
    an = time.time()
    with _kilit:
        liste = [t for t in _red.get(ip, []) if an - t < 600]
        liste.append(an)
        _red[ip] = liste
        if len(_red) > 5000:
            _red.clear()
        return len(liste)


def _red_var(ip):
    with _kilit:
        return len([t for t in _red.get(ip, []) if time.time() - t < 600]) >= 10


def _sayi(v, en_az=0.0, en_cok=1e18):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    if math.isnan(v) or math.isinf(v):
        return None
    return max(en_az, min(en_cok, v))


def _kirp(v, n):
    return str(v)[:n] if v is not None else None


@bp.post("/ajan/rapor")
def ajan_rapor():
    ip = g.istek_ip() or ""
    if _red_var(ip):
        return jsonify({"hata": "Çok fazla geçersiz jeton denemesi. 10 dakika sonra tekrar deneyin."}), 429
    baslik = request.headers.get("Authorization", "")
    jeton = baslik[7:].strip() if baslik.startswith("Bearer ") else ""
    r = None
    if JETON_RE.match(jeton):
        with closing(g.gdb()) as c:
            r = c.execute("SELECT * FROM uzak_sunucular WHERE jeton_ozet = ?", (jeton_ozeti(jeton),)).fetchone()
    if r is None:
        adet = _red_say(ip)
        if adet in (1, 10):
            g.denetim("ajan_reddedildi", f"Geçersiz ajan jetonuyla rapor denemesi ({adet}. deneme / 10 dk)", basarili=False, kullanici="ajan", ip=ip)
        if adet == 10:
            g.supheli_kaydet("ajan_jetonu", "orta", f"Tekrarlanan geçersiz ajan jetonu: {ip}",
                             f"{ip} adresinden 10 dakikada 10 geçersiz jetonlu ajan raporu geldi. Silinmiş bir sunucunun ajanı çalışmaya devam ediyor olabilir.",
                             anahtar=f"ajan:{ip}", ip=ip)
        return jsonify({"hata": "Geçersiz ajan jetonu."}), 401
    veri = request.get_json(silent=True)
    if not isinstance(veri, dict):
        abort(400, "Geçersiz rapor.")
    an = int(time.time())
    b = veri.get("bilgi") if isinstance(veri.get("bilgi"), dict) else {}
    bilgi = {"hostname": _kirp(b.get("hostname"), 120), "os": _kirp(b.get("os"), 120), "kernel": _kirp(b.get("kernel"), 80),
             "mimari": _kirp(b.get("mimari"), 20), "cekirdek": int(_sayi(b.get("cekirdek"), 0, 4096) or 0) or None,
             "ram_toplam": _sayi(b.get("ram_toplam")), "acilis": _sayi(b.get("acilis"))}
    o = veri.get("olcum") if isinstance(veri.get("olcum"), dict) else {}
    diskler = [{"bolum": _kirp(d.get("bolum"), 120), "toplam": _sayi(d.get("toplam")), "kullanilan": _sayi(d.get("kullanilan")),
                "yuzde": _sayi(d.get("yuzde"), 0, 100)} for d in (o.get("diskler") or [])[:16] if isinstance(d, dict)]
    arayuzler = [{"ad": _kirp(a.get("ad"), 40), "sanal": bool(a.get("sanal")), "gelen_bps": _sayi(a.get("gelen_bps")),
                  "giden_bps": _sayi(a.get("giden_bps")), "toplam_gelen": _sayi(a.get("toplam_gelen")),
                  "toplam_giden": _sayi(a.get("toplam_giden")), "hata": _sayi(a.get("hata")), "dusen": _sayi(a.get("dusen"))}
                 for a in (o.get("arayuzler") or [])[:24] if isinstance(a, dict)]
    olcum = {"cpu": _sayi(o.get("cpu"), 0, 100), "ram": _sayi(o.get("ram"), 0, 100), "disk": _sayi(o.get("disk"), 0, 100),
             "uptime": _sayi(o.get("uptime")), "yuk": [_sayi(x) for x in (o.get("yuk") or [])[:3]],
             "gelen_bps": _sayi(o.get("gelen_bps")), "giden_bps": _sayi(o.get("giden_bps")),
             "toplam_gelen": _sayi(o.get("toplam_gelen")), "toplam_giden": _sayi(o.get("toplam_giden")),
             "diskler": diskler, "arayuzler": arayuzler}
    with closing(g.gdb()) as c, c:
        c.execute("UPDATE uzak_sunucular SET son_gorulme = ?, son_ip = ?, surum = ?, bilgi = ?, olcum = ? WHERE id = ?",
                  (an, ip[:64], _kirp(veri.get("surum"), 20), json.dumps(bilgi), json.dumps(olcum), r["id"]))
    with _kilit:
        _canli[r["id"]].append({"an": an, "cpu": olcum["cpu"], "ram": olcum["ram"], "disk": olcum["disk"],
                                "gelen": olcum["gelen_bps"], "giden": olcum["giden_bps"],
                                "arayuzler": {a["ad"]: (a["gelen_bps"], a["giden_bps"]) for a in arayuzler}})
    if r["son_gorulme"] is None:
        g.denetim("servis", f"Uzak sunucu #{r['id']} {r['ad']} ilk kez bağlandı ({bilgi['hostname']})", kullanici="ajan", ip=ip)
    return jsonify(ok=True, aralik=RAPOR_ARALIGI)


# --------------------------------------------------------------------------
# Arka plan gorevleri (guvenlik modulunun tek dongusunde calisir)
# --------------------------------------------------------------------------
def dakika_tik():
    an = int(time.time())
    satirlar = []
    with _kilit:
        for sid, halka in _canli.items():
            son = [x for x in halka if x["an"] > an - 60]
            if not son:
                continue

            def ort(k):
                d = [x[k] for x in son if x[k] is not None]
                return round(sum(d) / len(d), 2) if d else None
            satirlar.append((sid, an, ort("cpu"), ort("ram"), ort("disk"), ort("gelen"), ort("giden")))
    with closing(g.gdb()) as c, c:
        mevcut = {r[0] for r in c.execute("SELECT id FROM uzak_sunucular")}
        c.executemany("INSERT OR REPLACE INTO uzak_ornekler VALUES (?, ?, ?, ?, ?, ?, ?)", [s for s in satirlar if s[0] in mevcut])
        if an % 3600 < 60:
            c.execute("DELETE FROM uzak_ornekler WHERE an < ?", (an - SAKLAMA_GUN * 86400,))


def baglanti_kontrol():
    """Bir kez baglanmis ama kural suresince rapor gondermeyen sunucular icin alarm; gelince otomatik cozum."""
    k = g.kural_al("uzak_sunucu")
    sinir = max(1, int(k["sure"] or 2)) * 60
    an = time.time()
    aktif = g.aktif_alarm_anahtarlari("uzak_sunucu")
    with closing(g.gdb()) as c:
        satirlar = c.execute("SELECT id, ad, son_gorulme, son_ip FROM uzak_sunucular WHERE son_gorulme IS NOT NULL").fetchall()
    for r in satirlar:
        anahtar = f"sunucu:{r['id']}"
        if an - r["son_gorulme"] > sinir:
            g.alarm_tetikle("uzak_sunucu", anahtar, f"Sunucu erişilemiyor: {r['ad']}",
                            f"{r['ad']} ({r['son_ip'] or '?'}) {int((an - r['son_gorulme']) // 60)} dakikadır rapor göndermiyor.")
        elif anahtar in aktif:
            g.alarm_coz("uzak_sunucu", anahtar, "Sunucu yeniden rapor göndermeye başladı")


def canli_ag(sid):
    """Ag Trafigi Merkezi icin: uzak sunucunun canli toplam ve arayuz bazli serisi."""
    with _kilit:
        return list(_canli.get(sid, []))
