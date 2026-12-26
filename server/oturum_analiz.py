"""Arslan Web - IP ve Oturum Analiz Merkezi.

- Aktif yonetici oturumlarini listeler: IP, giris zamani, son etkinlik, tarayici. Oturum sonlandirilabilir.
- Basarili/basarisiz girisleri analiz eder; supheli IP'leri ve olagan disi giris denemelerini KURALLA tespit eder
  (her tespitin nedeni yazilir, "dogrulanmis saldiri" denmez). Konum/tehdit istihbarati URETILMEZ.
- IP engelleme ve izin listesi icin mevcut guvenlik modulunun API'si kullanilir (yeni bir engel sistemi yoktur).

Oturumlar guvenlik.db icindeki `oturumlar` tablosunda tutulur (CREATE TABLE IF NOT EXISTS). Oturum kimliginin
kendisi saklanmaz; yalnizca anahtarli ozeti (HMAC) saklanir. Mevcut giris, 2FA ve oturum donemi (epok)
mekanizmalarina dokunulmaz: bu modul yalnizca bir before_request kancasi ekler.
"""
import hashlib
import hmac
import math
import threading
import time
from collections import defaultdict
from contextlib import closing

from flask import Blueprint, abort, jsonify, redirect, request, session, url_for

import guvenlik as g
import hesap

bp = Blueprint("oturum_analiz", __name__)

SEMA = """
CREATE TABLE IF NOT EXISTS oturumlar (
    id INTEGER PRIMARY KEY, ozet TEXT NOT NULL UNIQUE, kullanici TEXT NOT NULL, ilk_ip TEXT, son_ip TEXT, tarayici TEXT,
    giris INTEGER NOT NULL, son INTEGER NOT NULL, ep INTEGER NOT NULL, istek INTEGER NOT NULL DEFAULT 0,
    ip_degisti INTEGER NOT NULL DEFAULT 0, bitis INTEGER, bitis_neden TEXT, bitiren TEXT);
CREATE INDEX IF NOT EXISTS oturumlar_bitis ON oturumlar(bitis, son);
"""
YAZMA_ARALIGI = 60          # ayni oturum icin "son etkinlik" en sik dakikada bir yazilir
BOSTA_SN = 15 * 60          # 15 dk istek yoksa "bosta" gosterilir
BITIS_AD = {"cikis": "Çıkış yaptı", "sonlandirildi": "Yönetici sonlandırdı", "donem": "Tüm oturumlar kapatıldı",
            "sure": "Süresi doldu"}
OLAY_AD = {"oturum_acildi": "Oturum açıldı", "oturum_cikis": "Çıkış", "oturum_sonlandirildi": "Oturum sonlandırıldı",
           "oturum_donem": "Oturum geçersiz kılındı"}

g.DENETIM_TURLERI.setdefault("oturum_sonlandirildi", "Yönetici oturumu sonlandırıldı")

_ayar = {"anahtar": b""}
_kilit = threading.Lock()
_onbellek = {}       # ozet -> {"id", "bitis", "son_yazma", "t"}


def kur(app, *, secret_key):
    _ayar["anahtar"] = hashlib.sha256(b"arslan-web-oturum|" + secret_key.encode()).digest()
    with closing(g.gdb()) as c, c:
        c.executescript(SEMA)
    # IP kontrolu ve oturum donemi denetiminden SONRA, CSRF kontrolunden ONCE calisir:
    # sonlandirilmis bir oturum hicbir yola (POST dahil) erisemez.
    funcs = app.before_request_funcs.setdefault(None, [])
    sira = funcs.index(hesap.oturum_denetimi) + 1 if hesap.oturum_denetimi in funcs else len(funcs)
    funcs.insert(sira, oturum_kancasi)
    app.register_blueprint(bp)


def ozet(oturum_kimligi):
    return hmac.new(_ayar["anahtar"], oturum_kimligi.encode(), hashlib.sha256).hexdigest()


def _tarayici_ozeti(ua):
    ua = ua or ""
    tarayici = next((ad for anahtar, ad in (("Edg/", "Edge"), ("OPR/", "Opera"), ("Firefox/", "Firefox"), ("Chrome/", "Chrome"),
                                            ("Safari/", "Safari"), ("curl/", "curl")) if anahtar in ua), "Bilinmeyen tarayıcı")
    sistem = next((ad for anahtar, ad in (("Windows", "Windows"), ("Android", "Android"), ("iPhone", "iOS"), ("iPad", "iPadOS"),
                                          ("Mac OS X", "macOS"), ("Linux", "Linux")) if anahtar in ua), "")
    return f"{tarayici} · {sistem}" if sistem else tarayici


# --------------------------------------------------------------------------
# before_request: oturumu kaydet, son etkinligi guncelle, sonlandirilmissa reddet
# --------------------------------------------------------------------------
def _kayit_al(oz):
    an = time.monotonic()
    with _kilit:
        k = _onbellek.get(oz)
        if k and an - k["t"] < 30:
            return k
    with closing(g.gdb()) as c:
        r = c.execute("SELECT id, bitis FROM oturumlar WHERE ozet = ?", (oz,)).fetchone()
    with _kilit:
        k = _onbellek.get(oz) or {"son_yazma": 0.0}
        k.update(id=r["id"] if r else None, bitis=r["bitis"] if r else None, t=an)
        _onbellek[oz] = k
        if len(_onbellek) > 2000:
            for anahtar in list(_onbellek)[:500]:
                _onbellek.pop(anahtar, None)
        return k


def oturum_kancasi():
    if request.endpoint in (None, "static", "saglik") or not session.get("giris"):
        return None
    ok = session.get("oturum_kimligi")
    if not ok:
        return None
    oz = ozet(ok)
    k = _kayit_al(oz)
    if k["bitis"]:
        session.clear()
        mesaj = "Bu oturum yönetici tarafından sonlandırıldı. Yeniden giriş yapın."
        if request.path.startswith("/api/"):
            return jsonify({"hata": mesaj}), 401
        return redirect(url_for("login"))
    ip = g.istek_ip() or ""
    an = int(time.time())
    if request.endpoint == "logout" and request.method == "POST":
        _bitir(oz, "cikis", session.get("kullanici") or "")
        return None
    if k["id"] is not None and time.monotonic() - k["son_yazma"] < YAZMA_ARALIGI:
        return None
    try:
        with closing(g.gdb()) as c, c:
            if k["id"] is None:
                t0 = session.get("t0")
                giris = int(t0) if isinstance(t0, (int, float)) else an
                ua = g.hassas_temizle(request.headers.get("User-Agent", "")[:300])
                c.execute("""INSERT OR IGNORE INTO oturumlar (ozet, kullanici, ilk_ip, son_ip, tarayici, giris, son, ep, istek)
                             VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)""",
                          (oz, (session.get("kullanici") or "")[:64], ip, ip, ua, giris, an, int(session.get("ep") or 0)))
                r = c.execute("SELECT id FROM oturumlar WHERE ozet = ?", (oz,)).fetchone()
                k["id"] = r["id"] if r else None
            else:
                c.execute("""UPDATE oturumlar SET son = ?, istek = istek + 1, son_ip = ?,
                             ip_degisti = CASE WHEN ilk_ip != ? THEN 1 ELSE ip_degisti END WHERE id = ?""", (an, ip, ip, k["id"]))
        k["son_yazma"] = time.monotonic()
    except Exception:
        g.log().exception("Oturum kaydi yazilamadi")
    return None


def _bitir(oz, neden, bitiren):
    with closing(g.gdb()) as c, c:
        c.execute("UPDATE oturumlar SET bitis = ?, bitis_neden = ?, bitiren = ? WHERE ozet = ? AND bitis IS NULL",
                  (int(time.time()), neden, bitiren[:64], oz))
    with _kilit:
        if oz in _onbellek:
            _onbellek[oz]["bitis"] = int(time.time())


def _durum(r, epok, an):
    """Kayitli oturumun gercek durumu: aktif, bosta ya da (neden ile) kapanmis."""
    if r["bitis"]:
        return "kapandi", BITIS_AD.get(r["bitis_neden"], r["bitis_neden"] or "Kapandı")
    if r["ep"] != epok:
        return "kapandi", BITIS_AD["donem"]
    if an - r["giris"] > hesap.OTURUM_SAAT * 3600:
        return "kapandi", BITIS_AD["sure"]
    if an - r["son"] > BOSTA_SN:
        return "bosta", "Boşta"
    return "aktif", "Aktif"


def _oturum_satiri(r, epok, an, benim):
    durum, durum_ad = _durum(r, epok, an)
    return {"id": r["id"], "kullanici": r["kullanici"], "ilk_ip": r["ilk_ip"], "son_ip": r["son_ip"],
            "ip_degisti": bool(r["ip_degisti"]), "tarayici": _tarayici_ozeti(r["tarayici"]), "tarayici_tam": r["tarayici"] or "",
            "giris": r["giris"], "son": r["son"], "istek": r["istek"], "bitis": r["bitis"], "durum": durum, "durum_ad": durum_ad,
            "bitiren": r["bitiren"],
            "benim": r["ozet"] == benim, "engelli": bool(g.engel_bul(r["son_ip"] or "")), "izinli": g.izinli_mi(r["son_ip"] or "")}


def _benim():
    ok = session.get("oturum_kimligi")
    return ozet(ok) if ok else None


# --------------------------------------------------------------------------
# API: oturumlar
# --------------------------------------------------------------------------
@bp.get("/api/oturumlar")
@g.giris_gerekli
def api_oturumlar():
    an = int(time.time())
    epok = hesap._epok()
    benim = _benim()
    with closing(g.gdb()) as c:
        satirlar = c.execute("""SELECT * FROM oturumlar WHERE bitis IS NULL AND giris >= ? ORDER BY son DESC LIMIT 200""",
                             (an - hesap.OTURUM_SAAT * 3600,)).fetchall()
        kapanan = c.execute("""SELECT * FROM oturumlar WHERE bitis IS NOT NULL OR giris < ? OR ep != ?
                               ORDER BY COALESCE(bitis, son) DESC LIMIT 25""", (an - hesap.OTURUM_SAAT * 3600, epok)).fetchall()
    aktif = [_oturum_satiri(r, epok, an, benim) for r in satirlar]
    acik = [o for o in aktif if o["durum"] != "kapandi"]
    gecmis = [o for o in aktif if o["durum"] == "kapandi"] + [_oturum_satiri(r, epok, an, benim) for r in kapanan]
    gorulen, tekil = set(), []
    for o in sorted(gecmis, key=lambda x: -(x["bitis"] or x["son"])):
        if o["id"] not in gorulen:
            gorulen.add(o["id"])
            tekil.append(o)
    return jsonify(aktif=acik, gecmis=tekil[:25], oturum_saat=hesap.OTURUM_SAAT, bosta_dk=BOSTA_SN // 60,
                   ozet={"aktif": sum(1 for o in acik if o["durum"] == "aktif"), "bosta": sum(1 for o in acik if o["durum"] == "bosta"),
                         "farkli_ip": len({o["son_ip"] for o in acik})})


def _sonlandir(r, kullanici):
    _bitir(r["ozet"], "sonlandirildi", kullanici)
    g.denetim("oturum_sonlandirildi", f"Oturum #{r['id']} sonlandırıldı · IP {r['son_ip']} · giriş {time.strftime('%Y-%m-%d %H:%M', time.localtime(r['giris']))}")


@bp.post("/api/oturumlar/<int:oid>/sonlandir")
@g.giris_gerekli
def api_oturum_sonlandir(oid):
    with closing(g.gdb()) as c:
        r = c.execute("SELECT * FROM oturumlar WHERE id = ?", (oid,)).fetchone()
    if r is None:
        abort(404, "Oturum bulunamadı.")
    if r["ozet"] == _benim():
        abort(409, "Bu, şu an kullandığınız oturum. Kapatmak için Çıkış yapın.")
    if r["bitis"]:
        abort(409, "Bu oturum zaten kapanmış.")
    _sonlandir(r, g.istek_kullanici())
    return jsonify(ok=True, mesaj=f"Oturum #{oid} sonlandırıldı. Bu oturum artık hiçbir işlem yapamaz.")


@bp.post("/api/oturumlar/digerlerini-sonlandir")
@g.giris_gerekli
def api_digerlerini_sonlandir():
    benim = _benim()
    an = int(time.time())
    with closing(g.gdb()) as c:
        satirlar = c.execute("SELECT * FROM oturumlar WHERE bitis IS NULL AND giris >= ? AND ozet != ?",
                             (an - hesap.OTURUM_SAAT * 3600, benim or "")).fetchall()
    for r in satirlar:
        _sonlandir(r, g.istek_kullanici())
    return jsonify(ok=True, mesaj=f"{len(satirlar)} oturum sonlandırıldı." if satirlar else "Sonlandırılacak başka oturum yok.")


# --------------------------------------------------------------------------
# API: giris analizi ve supheli IP tespiti
# --------------------------------------------------------------------------
def _en_yogun_pencere(zamanlar, pencere=900):
    """Sirali zaman listesinde, verilen pencereye sigan en fazla olay sayisi."""
    en, bas = 0, 0
    for son in range(len(zamanlar)):
        while zamanlar[son] - zamanlar[bas] > pencere:
            bas += 1
        en = max(en, son - bas + 1)
    return en


@bp.get("/api/oturumlar/analiz")
@g.giris_gerekli
def api_analiz():
    gun = request.args.get("gun", 7, type=int)
    if gun not in (1, 7, 30):
        abort(400, "Geçersiz dönem.")
    an = int(time.time())
    bas = an - gun * 86400
    with closing(g.gdb()) as c:
        satirlar = c.execute("""SELECT zaman, ip, kullanici, basarili, neden FROM giris_denemeleri
                                WHERE zaman >= ? ORDER BY zaman LIMIT 50000""", (bas,)).fetchall()
        onceden_basarili = {r[0] for r in c.execute(
            "SELECT DISTINCT ip FROM giris_denemeleri WHERE basarili = 1 AND zaman < ?", (bas,))}
    ipler = defaultdict(lambda: {"basarisiz": [], "basarili": [], "bilinmeyen_ad": 0, "nedenler": defaultdict(int)})
    saatlik = defaultdict(lambda: [0, 0])
    for r in satirlar:
        k = ipler[r["ip"]]
        (k["basarili"] if r["basarili"] else k["basarisiz"]).append(r["zaman"])
        if not r["basarili"]:
            k["nedenler"][r["neden"]] += 1
            if r["kullanici"] == "bilinmeyen kullanıcı adı":
                k["bilinmeyen_ad"] += 1
        saatlik[r["zaman"] // 3600][0 if r["basarili"] else 1] += 1

    sonuc = []
    for ip, k in ipler.items():
        nedenler, onem = [], None

        def isaretle(seviye, metin):
            nonlocal onem
            nedenler.append(metin)
            onem = seviye if onem is None else g.onem_buyuk(onem, seviye)
        yogun = _en_yogun_pencere(k["basarisiz"])
        if yogun >= 5:
            isaretle("yuksek", f"15 dakika içinde {yogun} başarısız giriş (yoğun deneme)")
        elif len(k["basarisiz"]) >= 10:
            isaretle("orta", f"Dönem içinde toplam {len(k['basarisiz'])} başarısız giriş")
        if k["bilinmeyen_ad"] >= 3:
            isaretle("orta", f"{k['bilinmeyen_ad']} denemede bilinmeyen kullanıcı adı kullanıldı")
        for t in k["basarili"]:
            once = [x for x in k["basarisiz"] if t - 3600 <= x < t]
            if len(once) >= 3:
                isaretle("yuksek", f"Son 1 saatte {len(once)} başarısız denemeden sonra başarılı giriş")
                break
        if k["basarili"] and ip not in onceden_basarili and onceden_basarili:
            isaretle("bilgi", "Bu IP'den dönem içinde ilk kez başarılı giriş yapıldı (daha önce görülmemiş)")
        if k["nedenler"].get("engelli_ip"):
            isaretle("orta", f"Engelli olduğu halde {k['nedenler']['engelli_ip']} giriş denemesi")
        engel = g.engel_bul(ip)
        sonuc.append({
            "ip": ip, "basarisiz": len(k["basarisiz"]), "basarili": len(k["basarili"]),
            "ilk": min(k["basarisiz"] + k["basarili"]), "son": max(k["basarisiz"] + k["basarili"]),
            "yogun15": yogun, "nedenler": nedenler, "onem": onem, "supheli": onem in ("orta", "yuksek", "kritik"),
            "engel_id": engel[0] if engel else None, "engel_ag": engel[1] if engel else None, "izinli": g.izinli_mi(ip),
            "neden_dagilimi": {g.NEDEN_AD.get(n, n): s for n, s in k["nedenler"].items()},
        })
    sonuc.sort(key=lambda x: (not x["supheli"], -x["basarisiz"], -x["son"]))

    # Olagan disi yogunluk: basarisiz giris sayisi saatlik ortalamanin 3 standart sapma uzerinde ve en az 10 olan saatler
    saat_basi = bas // 3600
    seri = [{"an": (saat_basi + i) * 3600, "basarili": saatlik[saat_basi + i][0], "basarisiz": saatlik[saat_basi + i][1]}
            for i in range(gun * 24 + 1)]
    degerler = [s["basarisiz"] for s in seri]
    ort = sum(degerler) / len(degerler)
    std = math.sqrt(sum((d - ort) ** 2 for d in degerler) / len(degerler))
    yogun_saatler = [{"an": s["an"], "basarisiz": s["basarisiz"]} for s in seri
                     if s["basarisiz"] >= 10 and s["basarisiz"] > ort + 3 * std]
    toplam_basarisiz = sum(len(k["basarisiz"]) for k in ipler.values())
    toplam_basarili = sum(len(k["basarili"]) for k in ipler.values())
    return jsonify(
        gun=gun, ipler=sonuc[:100], ip_toplam=len(sonuc), saatlik=seri, yogun_saatler=yogun_saatler,
        ozet={"basarisiz": toplam_basarisiz, "basarili": toplam_basarili, "farkli_ip": len(ipler),
              "supheli_ip": sum(1 for x in sonuc if x["supheli"]), "engelli_ip": sum(1 for x in sonuc if x["engel_id"]),
              "basari_orani": round(100 * toplam_basarili / (toplam_basarili + toplam_basarisiz), 1) if satirlar else None},
        konum_notu="Konum bilgisi gösterilmez: sunucuda güvenilir bir IP konum veritabanı yok, tahmini konum üretilmez.",
        kesildi=len(satirlar) >= 50000)


@bp.get("/api/oturumlar/olaylar")
@g.giris_gerekli
def api_olaylar():
    """Giris denemeleri + oturum acilis/kapanislari tek akista; IP, tarih, kullanici ve olay turune gore suzulur."""
    bas, bit = g.tarih_araligi()
    tur = request.args.get("tur", "")
    gecerli = set(g.NEDEN_AD) | set(OLAY_AD)
    if tur and tur not in gecerli:
        abort(400, "Geçersiz olay türü.")
    birlesik = """
        SELECT 'g' || id AS anahtar, zaman, neden AS tur, ip, kullanici, basarili, tarayici AS ayrinti FROM giris_denemeleri
        UNION ALL
        SELECT 'a' || id, giris, 'oturum_acildi', ilk_ip, kullanici, 1, tarayici FROM oturumlar
        UNION ALL
        SELECT 'k' || id, bitis, 'oturum_' || CASE bitis_neden WHEN 'cikis' THEN 'cikis' ELSE 'sonlandirildi' END,
               son_ip, kullanici, 1, COALESCE(bitiren, '') FROM oturumlar WHERE bitis IS NOT NULL"""
    kosullar, degerler = [], []
    if tur:
        kosullar.append("tur = ?")
        degerler.append(tur)
    for alan in ("ip", "kullanici"):
        q = request.args.get(alan, "").strip()[:64]
        if q:
            kosullar.append(f"COALESCE({alan}, '') LIKE ?")
            degerler.append(f"%{q}%")
    if bas is not None:
        kosullar.append("zaman >= ?")
        degerler.append(bas)
    if bit is not None:
        kosullar.append("zaman < ?")
        degerler.append(bit)
    with closing(g.gdb()) as c:
        kayitlar, sayfa = g._sayfali(c, f"SELECT * FROM ({birlesik})", kosullar, degerler, sira="zaman DESC, anahtar DESC")
    adlar = {**g.NEDEN_AD, **OLAY_AD}
    for k in kayitlar:
        k["tur_ad"] = adlar.get(k["tur"], k["tur"])
        if k["tur"] == "oturum_acildi" or k["tur"] in g.NEDEN_AD:
            k["ayrinti"] = _tarayici_ozeti(k["ayrinti"]) if k["ayrinti"] else ""
    return jsonify(kayitlar=kayitlar, sayfalama=sayfa, turler=adlar)
