"""Arslan Web - guvenlik modulu.

IP engelleme ve izin listesi, giris denemesi takibi, denetim kaydi (islem gecmisi), supheli etkinlik
tespiti, port izleme, alarm yonetimi ve yedekleme bu dosyadadir.

Tum veriler ayri bir SQLite dosyasinda (DATA_DIR/guvenlik.db) tutulur; mevcut envanter.db semasina
dokunulmaz, envanter.db yalnizca okunur (kesinti alarmi) ve yedeklenir.

app.py bu modulu `guvenlik.kur(app, ...)` ile baglar. Arka plan gorevleri yalnizca
`arka_plani_baslat()` cagrildiginda ve tek bir surec icin (dosya kilidi) calisir.
"""
import fcntl
import hashlib
import hmac
import ipaddress
import json
import os
import re
import shutil
import socket
import sqlite3
import statistics
import tempfile
import threading
import time
import zipfile
from contextlib import closing
from datetime import datetime, timedelta, timezone
from functools import wraps

import psutil
from flask import Blueprint, abort, has_request_context, jsonify, render_template, request, send_file, session

TSI = timezone(timedelta(hours=3))
bp = Blueprint("guvenlik", __name__)

# kur() tarafindan doldurulur
_ayar = {"data_dir": None, "gdb": None, "ana_db": None, "admin_user": "admin", "gizliler": [], "logger": None,
         "anahtar": b"", "surum": ""}

SAYFA_BOYU = 50
ONEMLER = ["bilgi", "dusuk", "orta", "yuksek", "kritik"]
ONEM_AD = {"bilgi": "Bilgi", "dusuk": "Düşük", "orta": "Orta", "yuksek": "Yüksek", "kritik": "Kritik"}


def _env_int(ad, varsayilan, en_az=1):
    try:
        return max(en_az, int(os.getenv(ad, str(varsayilan))))
    except ValueError:
        return varsayilan


# Saklama sureleri (gun). Ortam degiskeniyle degistirilebilir; tanimlanmazsa bu varsayilanlar gecerlidir.
SAKLA_DENETIM = _env_int("GUVENLIK_DENETIM_SAKLAMA_GUN", 365, 30)
SAKLA_GIRIS = _env_int("GUVENLIK_GIRIS_SAKLAMA_GUN", 90)
SAKLA_DIGER = _env_int("GUVENLIK_KAYIT_SAKLAMA_GUN", 90)

DENETIM_TURLERI = {
    "giris_basarili": "Kullanıcı giriş yaptı",
    "giris_basarisiz": "Başarısız giriş denemesi",
    "cikis": "Kullanıcı çıkış yaptı",
    "ip_engellendi": "IP engellendi",
    "ip_engeli_kaldirildi": "IP engeli kaldırıldı",
    "ip_izin_eklendi": "İzin listesine IP eklendi",
    "ip_izin_kaldirildi": "İzin listesinden IP çıkarıldı",
    "alarm_olusturuldu": "Alarm oluşturuldu",
    "alarm_tetiklendi": "Alarm yeniden tetiklendi",
    "alarm_cozuldu": "Alarm çözüldü",
    "hedef_eklendi": "Sunucu/hedef eklendi",
    "hedef_guncellendi": "Sunucu bilgileri değiştirildi",
    "hedef_silindi": "Sunucu/hedef silindi",
    "ayar_degisti": "Ayarlar değiştirildi",
    "yedek_basladi": "Yedekleme başlatıldı",
    "yedek_tamamlandi": "Yedekleme tamamlandı",
    "yedek_basarisiz": "Yedekleme başarısız oldu",
    "yedek_silindi": "Eski yedek silindi",
    "yedek_indirildi": "Yedek dosyası indirildi",
    "supheli_tespit": "Şüpheli etkinlik tespit edildi",
    "supheli_guncellendi": "Şüpheli etkinlik durumu değişti",
    "port_acildi": "Yeni port açıldı",
    "port_kapandi": "Port kapandı",
    "servis": "Servis / sistem işlemi",
    "terminal_onay": "Terminal için şifre doğrulaması",
    "terminal_acildi": "Terminal oturumu açıldı",
    "terminal_kapandi": "Terminal oturumu kapandı",
    "terminal_komut": "Terminal komutu",
    "terminal_reddedildi": "Terminal bağlantısı reddedildi",
}

KURALLAR = {
    # esik/sure None ise o alan bu kural icin kullanilmaz
    "cpu": dict(ad="CPU kullanımı", esik=90, sure=3, onem="yuksek", bekleme=30, esik_ad="Eşik (%)", sure_ad="Art arda dakika",
                esik_aralik=(1, 100), aciklama="CPU kullanımı eşiğin üzerinde belirtilen dakika boyunca kalırsa."),
    "ram": dict(ad="RAM kullanımı", esik=90, sure=3, onem="yuksek", bekleme=30, esik_ad="Eşik (%)", sure_ad="Art arda dakika",
                esik_aralik=(1, 100), aciklama="Bellek kullanımı eşiğin üzerinde belirtilen dakika boyunca kalırsa."),
    "disk": dict(ad="Disk doluluğu", esik=90, sure=None, onem="yuksek", bekleme=60, esik_ad="Eşik (%)", sure_ad=None,
                 esik_aralik=(1, 100), aciklama="Kök (/) disk bölümünün doluluğu eşiğe ulaşırsa."),
    "basarisiz_giris": dict(ad="Başarısız giriş sayısı", esik=10, sure=10, onem="yuksek", bekleme=30, esik_ad="Deneme sayısı",
                            sure_ad="Pencere (dakika)", esik_aralik=(1, 1000),
                            aciklama="Bir IP'den ya da toplamda pencere içinde bu kadar başarısız giriş olursa."),
    "supheli_etkinlik": dict(ad="Şüpheli etkinlik sayısı", esik=5, sure=60, onem="orta", bekleme=30, esik_ad="Etkinlik sayısı",
                             sure_ad="Pencere (dakika)", esik_aralik=(1, 1000),
                             aciklama="Pencere içinde tespit edilen şüpheli etkinlik sayısı bu değere ulaşırsa."),
    "port_degisikligi": dict(ad="Port değişikliği", esik=None, sure=None, onem="orta", bekleme=60, esik_ad=None, sure_ad=None,
                             esik_aralik=None, aciklama="Beklenen listesinde olmayan yeni bir port dinlemeye başlarsa."),
    "baglanti": dict(ad="Sunucu bağlantısının kesilmesi", esik=None, sure=0, onem="yuksek", bekleme=5, esik_ad=None,
                     sure_ad="Kesinti süresi (dakika)", esik_aralik=None,
                     aciklama="İzlenen bir hedefin kesintisi bu süreyi aşarsa (0 = hemen)."),
    "yuk": dict(ad="Yük ortalaması (load average)", esik=150, sure=5, onem="orta", bekleme=30, esik_ad="Çekirdek başına (%)",
                sure_ad="Art arda dakika", esik_aralik=(10, 2000),
                aciklama="1 dakikalık yük ortalaması çekirdek sayısının bu yüzdesini belirtilen dakika boyunca aşarsa (100 = tüm çekirdekler dolu)."),
    "servis": dict(ad="İzlenen servis durumu", esik=None, sure=None, onem="yuksek", bekleme=10, esik_ad=None, sure_ad=None,
                   esik_aralik=None, aciklama="Sağlık Merkezi'nde izlenen bir systemd servisi çalışmıyorsa (inactive/failed)."),
    "yedekleme": dict(ad="Yedekleme başarısızlığı", esik=None, sure=None, onem="yuksek", bekleme=60, esik_ad=None, sure_ad=None,
                      esik_aralik=None, aciklama="Planlı ya da elle başlatılan bir yedekleme başarısız olursa."),
}

VARSAYILAN_YEDEK_PLANI = {"siklik": "gunluk", "saat": "03:30", "gun": 0, "saklama_adet": 14, "saklama_gun": 30}
VARSAYILAN_OTO_ENGEL = {"etkin": False, "esik": 10, "pencere": 15, "sure": 60}
VARSAYILAN_BEKLENEN = [("tcp", 22, "SSH"), ("tcp", 80, "HTTP (Caddy)"), ("tcp", 443, "HTTPS (Caddy)"),
                       ("tcp", 5000, "Arslan Web")]
YEDEK_ADI = re.compile(r"^arslan-yedek-\d{8}-\d{6}(-\d{1,3})?\.zip$")


# --------------------------------------------------------------------------
# Temel yardimcilar
# --------------------------------------------------------------------------
def simdi():
    return int(time.time())


def log():
    return _ayar["logger"]


def gdb():
    conn = sqlite3.connect(_ayar["gdb"], timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def ana_db():
    conn = sqlite3.connect(_ayar["ana_db"], timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def onem_buyuk(a, b):
    return a if ONEMLER.index(a) >= ONEMLER.index(b) else b


_HASSAS = re.compile(r"(?i)\b(şifre|sifre|parola|password|passwd|pwd|secret|secret_key|token|csrf|api[_-]?key|authorization|cookie|admin_pass)"
                     r"\s*[:=]\s*\S+")


def hassas_temizle(metin):
    """Kayitlara yazilacak metinden parola, anahtar ve jeton benzeri degerleri cikarir."""
    metin = _HASSAS.sub(lambda m: m.group(1) + "=[gizlendi]", str(metin))
    for gizli in _ayar["gizliler"]:
        if gizli and len(gizli) >= 4:
            metin = metin.replace(gizli, "[gizlendi]")
    return metin


def ip_normal(metin):
    """Metni ipaddress nesnesine cevirir (IPv4-mapped IPv6 -> IPv4). Gecersizse None."""
    try:
        adres = ipaddress.ip_address(str(metin or "").split("%")[0].strip())
    except ValueError:
        return None
    if adres.version == 6 and adres.ipv4_mapped:
        adres = adres.ipv4_mapped
    return adres


def ag_coz(metin, en_genis_v4=16, en_genis_v6=48):
    """'203.0.113.5', '203.0.113.0/24', '2001:db8::1' gibi girdileri dogrular. Hata mesaji ile ValueError verir."""
    metin = (metin or "").strip()
    if not metin or len(metin) > 64 or any(c.isspace() for c in metin) or "%" in metin:
        raise ValueError("Geçerli bir IPv4/IPv6 adresi veya ağ (CIDR) girin.")
    try:
        ag = ipaddress.ip_network(metin, strict=False)
    except ValueError:
        raise ValueError("Geçerli bir IPv4/IPv6 adresi veya ağ (CIDR) girin.") from None
    if ag.version == 6 and ag.prefixlen == 128 and ag.network_address.ipv4_mapped:
        ag = ipaddress.ip_network(str(ag.network_address.ipv4_mapped))
    if (ag.version == 4 and ag.prefixlen < en_genis_v4) or (ag.version == 6 and ag.prefixlen < en_genis_v6):
        sinir = en_genis_v4 if ag.version == 4 else en_genis_v6
        raise ValueError(f"Bu ağ çok geniş. IPv{ag.version} için en geniş /{sinir} kabul edilir.")
    return ag


def istek_ip():
    if not has_request_context():
        return None
    return str(ip_normal(request.remote_addr) or request.remote_addr or "")[:64] or None


def istek_kullanici():
    if not has_request_context():
        return "sistem"
    if session.get("giris"):
        return session.get("kullanici") or _ayar["admin_user"]
    return "anonim"


def ayar_oku(anahtar, varsayilan):
    with closing(gdb()) as c:
        r = c.execute("SELECT deger FROM ayarlar WHERE anahtar = ?", (anahtar,)).fetchone()
    if r is None:
        return json.loads(json.dumps(varsayilan))
    try:
        deger = json.loads(r[0])
    except ValueError:
        return json.loads(json.dumps(varsayilan))
    if isinstance(varsayilan, dict) and isinstance(deger, dict):
        return {**varsayilan, **deger}
    return deger


def ayar_yaz(anahtar, deger, conn=None):
    sorgu = "INSERT INTO ayarlar (anahtar, deger) VALUES (?, ?) ON CONFLICT(anahtar) DO UPDATE SET deger = excluded.deger"
    if conn is not None:
        conn.execute(sorgu, (anahtar, json.dumps(deger, ensure_ascii=False)))
        return
    with closing(gdb()) as c, c:
        c.execute(sorgu, (anahtar, json.dumps(deger, ensure_ascii=False)))


def gun_basi(tarih_metni):
    t = datetime.strptime(tarih_metni, "%Y-%m-%d").date()
    return int(datetime.combine(t, datetime.min.time(), TSI).timestamp())


def tarih_araligi():
    """?ilk=YYYY-MM-DD&son=YYYY-MM-DD -> (bas, bit) epoch; verilmeyenler None."""
    bas = bit = None
    try:
        if request.args.get("ilk"):
            bas = gun_basi(request.args["ilk"])
        if request.args.get("son"):
            bit = gun_basi(request.args["son"]) + 86400
    except ValueError:
        abort(400, "Geçerli bir tarih girin (YYYY-AA-GG).")
    if bas is not None and bit is not None and bas >= bit:
        abort(400, "Başlangıç tarihi bitişten sonra olamaz.")
    return bas, bit


def sayfa_no():
    s = request.args.get("sayfa", 1, type=int) or 1
    return max(1, min(s, 100000))


def json_govde():
    veri = request.get_json(silent=True)
    if not isinstance(veri, dict):
        abort(400, "Geçersiz istek gövdesi.")
    return veri


def giris_gerekli(f):
    @wraps(f)
    def sarmal(*a, **k):
        if not session.get("giris"):
            return jsonify({"hata": "Oturum süresi doldu. Yeniden giriş yapın."}), 401
        return f(*a, **k)
    return sarmal


# --------------------------------------------------------------------------
# Veritabani
# --------------------------------------------------------------------------
SEMA = """
CREATE TABLE IF NOT EXISTS ayarlar (anahtar TEXT PRIMARY KEY, deger TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ip_engelleri (
    id INTEGER PRIMARY KEY, ag TEXT NOT NULL UNIQUE, neden TEXT NOT NULL, ekleyen TEXT NOT NULL,
    kaynak TEXT NOT NULL DEFAULT 'manuel', olusma INTEGER NOT NULL, bitis INTEGER,
    deneme INTEGER NOT NULL DEFAULT 0, son_deneme INTEGER);
CREATE TABLE IF NOT EXISTS ip_izinleri (
    id INTEGER PRIMARY KEY, ag TEXT NOT NULL UNIQUE, aciklama TEXT NOT NULL, ekleyen TEXT NOT NULL, olusma INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS engelli_erisimler (
    id INTEGER PRIMARY KEY, zaman INTEGER NOT NULL, ip TEXT NOT NULL, ag TEXT, yol TEXT, yontem TEXT, adet INTEGER NOT NULL DEFAULT 1);
CREATE INDEX IF NOT EXISTS engelli_erisimler_zaman ON engelli_erisimler(zaman);
CREATE TABLE IF NOT EXISTS giris_denemeleri (
    id INTEGER PRIMARY KEY, zaman INTEGER NOT NULL, ip TEXT NOT NULL, kullanici TEXT NOT NULL,
    basarili INTEGER NOT NULL, neden TEXT NOT NULL, tarayici TEXT);
CREATE INDEX IF NOT EXISTS giris_zaman ON giris_denemeleri(zaman);
CREATE INDEX IF NOT EXISTS giris_ip ON giris_denemeleri(ip, id);
CREATE TABLE IF NOT EXISTS denetim (
    id INTEGER PRIMARY KEY, zaman INTEGER NOT NULL, tur TEXT NOT NULL, aciklama TEXT NOT NULL,
    kullanici TEXT NOT NULL, ip TEXT, basarili INTEGER NOT NULL DEFAULT 1,
    onceki_ozet TEXT NOT NULL, ozet TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS denetim_zaman ON denetim(zaman);
CREATE INDEX IF NOT EXISTS denetim_tur ON denetim(tur, id);
CREATE TRIGGER IF NOT EXISTS denetim_degistirilemez BEFORE UPDATE ON denetim
BEGIN SELECT RAISE(ABORT, 'denetim kaydi degistirilemez'); END;
CREATE TABLE IF NOT EXISTS supheli (
    id INTEGER PRIMARY KEY, ilk INTEGER NOT NULL, son INTEGER NOT NULL, tur TEXT NOT NULL, onem TEXT NOT NULL,
    baslik TEXT NOT NULL, neden TEXT NOT NULL, ip TEXT, anahtar TEXT NOT NULL, tekrar INTEGER NOT NULL DEFAULT 1,
    durum TEXT NOT NULL DEFAULT 'acik', inceleme INTEGER, inceleyen TEXT);
CREATE INDEX IF NOT EXISTS supheli_anahtar ON supheli(anahtar, id);
CREATE INDEX IF NOT EXISTS supheli_son ON supheli(son);
CREATE TABLE IF NOT EXISTS portlar (
    proto TEXT NOT NULL, adres TEXT NOT NULL, port INTEGER NOT NULL, pid INTEGER, islem TEXT,
    ilk INTEGER NOT NULL, son INTEGER NOT NULL, acik INTEGER NOT NULL DEFAULT 1, taban INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (proto, adres, port));
CREATE TABLE IF NOT EXISTS beklenen_portlar (
    proto TEXT NOT NULL, port INTEGER NOT NULL, aciklama TEXT NOT NULL, olusma INTEGER NOT NULL, PRIMARY KEY (proto, port));
CREATE TABLE IF NOT EXISTS port_degisiklikleri (
    id INTEGER PRIMARY KEY, zaman INTEGER NOT NULL, olay TEXT NOT NULL, proto TEXT, adres TEXT, port INTEGER,
    islem TEXT, pid INTEGER, beklenen INTEGER);
CREATE INDEX IF NOT EXISTS port_degisiklikleri_zaman ON port_degisiklikleri(zaman);
CREATE TABLE IF NOT EXISTS alarm_kurallari (
    kural TEXT PRIMARY KEY, etkin INTEGER NOT NULL, esik REAL, sure INTEGER, onem TEXT NOT NULL, bekleme INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS alarmlar (
    id INTEGER PRIMARY KEY, kural TEXT NOT NULL, anahtar TEXT NOT NULL, onem TEXT NOT NULL, baslik TEXT NOT NULL,
    ayrinti TEXT NOT NULL, deger REAL, esik REAL, olusma INTEGER NOT NULL, son_tetik INTEGER NOT NULL,
    tekrar INTEGER NOT NULL DEFAULT 1, cozulme INTEGER, cozum TEXT, bildir INTEGER NOT NULL DEFAULT 1);
CREATE UNIQUE INDEX IF NOT EXISTS alarm_aktif ON alarmlar(kural, anahtar) WHERE cozulme IS NULL;
CREATE INDEX IF NOT EXISTS alarm_anahtar ON alarmlar(kural, anahtar, id);
CREATE TABLE IF NOT EXISTS sistem_ornekleri (an INTEGER PRIMARY KEY, cpu REAL, ram REAL, disk REAL, baglanti INTEGER);
CREATE TABLE IF NOT EXISTS yedekler (
    id INTEGER PRIMARY KEY, bas INTEGER NOT NULL, bit INTEGER, tur TEXT NOT NULL, durum TEXT NOT NULL,
    dizin TEXT, dosya TEXT, boyut INTEGER, sha256 TEXT, hata TEXT, kullanici TEXT NOT NULL,
    silindi INTEGER NOT NULL DEFAULT 0);
"""


def veritabani_hazirla():
    with closing(sqlite3.connect(_ayar["gdb"], timeout=30)) as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SEMA)
        # Denetim kaydi yalnizca saklama suresini asmis satirlar icin silinebilir
        c.execute("DROP TRIGGER IF EXISTS denetim_korunur")
        c.execute(f"""CREATE TRIGGER denetim_korunur BEFORE DELETE ON denetim
            WHEN OLD.zaman > CAST(strftime('%s','now') AS INTEGER) - {SAKLA_DENETIM * 86400}
            BEGIN SELECT RAISE(ABORT, 'saklama suresi dolmamis denetim kaydi silinemez'); END""")
        for kural, k in KURALLAR.items():
            c.execute("INSERT OR IGNORE INTO alarm_kurallari (kural, etkin, esik, sure, onem, bekleme) VALUES (?, 1, ?, ?, ?, ?)",
                      (kural, k["esik"], k["sure"], k["onem"], k["bekleme"]))
        if c.execute("SELECT 1 FROM ayarlar WHERE anahtar = 'beklenen_tohum'").fetchone() is None:
            for proto, port, ad in VARSAYILAN_BEKLENEN:
                c.execute("INSERT OR IGNORE INTO beklenen_portlar VALUES (?, ?, ?, ?)", (proto, port, ad, simdi()))
            c.execute("INSERT INTO ayarlar VALUES ('beklenen_tohum', '1')")
        c.commit()


# --------------------------------------------------------------------------
# Denetim kaydi (islem gecmisi) - HMAC zinciriyle degistirilemez kayit
# --------------------------------------------------------------------------
_denetim_kilidi = threading.Lock()
SIFIR_OZET = "0" * 64


def _denetim_ozeti(onceki, zaman, tur, aciklama, kullanici, ip, basarili):
    govde = json.dumps([onceki, zaman, tur, aciklama, kullanici, ip, int(basarili)], ensure_ascii=False, separators=(",", ":"))
    return hmac.new(_ayar["anahtar"], govde.encode(), hashlib.sha256).hexdigest()


def denetim(tur, aciklama, basarili=True, kullanici=None, ip=None):
    """Merkezi denetim kaydina bir olay yazar. Hata olursa uygulamayi durdurmaz, yalnizca loglar."""
    try:
        if tur not in DENETIM_TURLERI:
            tur = "servis"
        kullanici = (kullanici or istek_kullanicisi_guvenli())[:64]
        ip = (ip if ip is not None else istek_ip()) or None
        aciklama = hassas_temizle(aciklama)[:600]
        zaman = simdi()
        with _denetim_kilidi, closing(gdb()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            r = c.execute("SELECT ozet FROM denetim ORDER BY id DESC LIMIT 1").fetchone()
            onceki = r[0] if r else SIFIR_OZET
            ozet = _denetim_ozeti(onceki, zaman, tur, aciklama, kullanici, ip, basarili)
            c.execute("""INSERT INTO denetim (zaman, tur, aciklama, kullanici, ip, basarili, onceki_ozet, ozet)
                         VALUES (?, ?, ?, ?, ?, ?, ?, ?)""", (zaman, tur, aciklama, kullanici, ip, int(bool(basarili)), onceki, ozet))
    except Exception:
        if log():
            log().exception("Denetim kaydi yazilamadi")


def istek_kullanicisi_guvenli():
    try:
        return istek_kullanici()
    except Exception:
        return "sistem"


def denetim_dogrula():
    """Zinciri bastan sona dogrular. Saklama suresiyle silinen ilk kayitlar kontrol disidir."""
    bozuk = []
    toplam = 0
    onceki = None
    with closing(gdb()) as c:
        for r in c.execute("SELECT * FROM denetim ORDER BY id"):
            toplam += 1
            beklenen = _denetim_ozeti(r["onceki_ozet"], r["zaman"], r["tur"], r["aciklama"], r["kullanici"], r["ip"], r["basarili"])
            if not hmac.compare_digest(beklenen, r["ozet"]) or (onceki is not None and r["onceki_ozet"] != onceki):
                bozuk.append(r["id"])
                if len(bozuk) >= 50:
                    break
            onceki = r["ozet"]
    return {"toplam": toplam, "bozuk": bozuk, "saglam": not bozuk}


# --------------------------------------------------------------------------
# Supheli etkinlik ve alarm cekirdegi
# --------------------------------------------------------------------------
_alarm_kilidi = threading.Lock()


def supheli_kaydet(tur, onem, baslik, neden, anahtar, ip=None, bekleme=3600):
    """Ayni anahtar icin acik bir kayit bekleme suresi icinde varsa tekrar sayisini artirir. (id, yeni_mi) dondurur."""
    an = simdi()
    neden = hassas_temizle(neden)[:600]
    with _alarm_kilidi, closing(gdb()) as c, c:
        c.execute("BEGIN IMMEDIATE")
        r = c.execute("SELECT id, son, onem FROM supheli WHERE anahtar = ? AND durum = 'acik' ORDER BY id DESC LIMIT 1",
                      (anahtar,)).fetchone()
        if r and an - r["son"] < bekleme:
            c.execute("UPDATE supheli SET son = ?, tekrar = tekrar + 1, neden = ?, onem = ? WHERE id = ?",
                      (an, neden, onem_buyuk(r["onem"], onem), r["id"]))
            return r["id"], False
        sid = c.execute("""INSERT INTO supheli (ilk, son, tur, onem, baslik, neden, ip, anahtar)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""", (an, an, tur, onem, baslik[:200], neden, ip, anahtar)).lastrowid
    denetim("supheli_tespit", f"[{ONEM_AD[onem]}] {baslik} · {neden}", basarili=True, kullanici="sistem", ip=ip or "")
    supheli_sayisi_kontrol()
    return sid, True


def kural_al(kural):
    with closing(gdb()) as c:
        r = c.execute("SELECT * FROM alarm_kurallari WHERE kural = ?", (kural,)).fetchone()
    if r is None:
        k = KURALLAR[kural]
        return {"kural": kural, "etkin": 1, "esik": k["esik"], "sure": k["sure"], "onem": k["onem"], "bekleme": k["bekleme"]}
    return dict(r)


def alarm_tetikle(kural, anahtar, baslik, ayrinti, deger=None, esik=None, onem=None, bildir=True):
    """Alarm uretir. Ayni (kural, anahtar) icin aktif alarm varsa yenisi acilmaz, tekrar sayisi artar.
    Cozulmesinin uzerinden 'bekleme' dakikasi gecmeden ayni alarm yeniden acilmaz."""
    k = kural_al(kural)
    if not k["etkin"]:
        return None
    onem = onem or k["onem"]
    bekleme = int(k["bekleme"]) * 60
    an = simdi()
    ayrinti = hassas_temizle(ayrinti)[:500]
    olay = None
    with _alarm_kilidi, closing(gdb()) as c, c:
        c.execute("BEGIN IMMEDIATE")
        aktif = c.execute("SELECT * FROM alarmlar WHERE kural = ? AND anahtar = ? AND cozulme IS NULL", (kural, anahtar)).fetchone()
        if aktif:
            if an - aktif["son_tetik"] >= max(bekleme, 300):
                olay = ("alarm_tetiklendi", aktif["id"])
            c.execute("""UPDATE alarmlar SET son_tetik = ?, tekrar = tekrar + 1, ayrinti = ?, deger = ?, onem = ?
                         WHERE id = ?""", (an, ayrinti, deger, onem_buyuk(aktif["onem"], onem), aktif["id"]))
            aid = aktif["id"]
        else:
            son = c.execute("""SELECT cozulme FROM alarmlar WHERE kural = ? AND anahtar = ? AND cozulme IS NOT NULL
                               ORDER BY id DESC LIMIT 1""", (kural, anahtar)).fetchone()
            if son and an - son[0] < bekleme:
                return None   # yeni cozulmus; bekleme suresi dolmadan tekrar acma
            aid = c.execute("""INSERT INTO alarmlar (kural, anahtar, onem, baslik, ayrinti, deger, esik, olusma, son_tetik, bildir)
                               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                            (kural, anahtar, onem, baslik[:200], ayrinti, deger, esik, an, an, int(bildir))).lastrowid
            olay = ("alarm_olusturuldu", aid)
    if olay:
        denetim(olay[0], f"#{aid} [{ONEM_AD[onem]}] {baslik} · {ayrinti}", basarili=True, kullanici="sistem", ip="")
    return aid


def alarm_coz(kural, anahtar, cozum, kullanici="sistem"):
    an = simdi()
    with _alarm_kilidi, closing(gdb()) as c, c:
        r = c.execute("SELECT id, baslik FROM alarmlar WHERE kural = ? AND anahtar = ? AND cozulme IS NULL", (kural, anahtar)).fetchone()
        if not r:
            return None
        c.execute("UPDATE alarmlar SET cozulme = ?, cozum = ? WHERE id = ?", (an, cozum[:200], r["id"]))
    denetim("alarm_cozuldu", f"#{r['id']} {r['baslik']} · {cozum}", kullanici=kullanici, ip="" if kullanici == "sistem" else None)
    return r["id"]


def aktif_alarm_anahtarlari(kural):
    with closing(gdb()) as c:
        return {r[0] for r in c.execute("SELECT anahtar FROM alarmlar WHERE kural = ? AND cozulme IS NULL", (kural,))}


def supheli_sayisi_kontrol():
    k = kural_al("supheli_etkinlik")
    pencere = max(1, int(k["sure"] or 60)) * 60
    with closing(gdb()) as c:
        adet = c.execute("SELECT COUNT(*) FROM supheli WHERE ilk >= ? AND onem != 'bilgi'", (simdi() - pencere,)).fetchone()[0]
    esik = int(k["esik"] or 5)
    if adet >= esik:
        alarm_tetikle("supheli_etkinlik", "genel", "Şüpheli etkinlik sayısı eşiği aşıldı",
                      f"Son {pencere // 60} dakikada {adet} şüpheli etkinlik (eşik {esik}). Ayrıntılar Şüpheli Etkinlikler sayfasında.",
                      deger=adet, esik=esik)
    elif adet < esik:
        alarm_coz("supheli_etkinlik", "genel", f"Pencere içindeki şüpheli etkinlik sayısı {adet} (eşiğin altında)")


# --------------------------------------------------------------------------
# IP engelleme
# --------------------------------------------------------------------------
_liste_kilidi = threading.Lock()
_liste = {"t": 0.0, "engeller": [], "izinler": []}
# Engelli erisim arabellegi: ip -> {"son": son yazma (monotonic), "eid": engel id, "ag": ag,
#                                    "yollar": {(yontem, yol): adet}}
# Her (yontem, yol) ayri sayilir; boylece farkli adreslere gelen istekler tek bir yolun altinda birlesmez.
_erisim_bekleyen = {}
_erisim_kilidi = threading.Lock()
ERISIM_YAZMA_ARALIGI = 10      # IP basina en sik 10 saniyede bir veritabani yazimi
ERISIM_EN_COK_YOL = 50         # IP basina arabellekte tutulan farkli yol sayisi (fazlasi "(diğer yollar)")


def listeleri_yenile():
    with _liste_kilidi:
        _liste["t"] = 0.0


def _listeler():
    with _liste_kilidi:
        if time.monotonic() - _liste["t"] > 5:
            with closing(gdb()) as c:
                _liste["engeller"] = [(r[0], ipaddress.ip_network(r[1]), r[2]) for r in c.execute("SELECT id, ag, bitis FROM ip_engelleri")]
                _liste["izinler"] = [ipaddress.ip_network(r[0]) for r in c.execute("SELECT ag FROM ip_izinleri")]
            _liste["t"] = time.monotonic()
        return _liste["engeller"], _liste["izinler"]


def izinli_mi(ip):
    adres = ip_normal(ip)
    if adres is None:
        return False
    if adres.is_loopback:
        return True
    _, izinler = _listeler()
    return any(adres.version == n.version and adres in n for n in izinler)


def engel_bul(ip):
    """IP engelliyse (id, ag) dondurur. Loopback ve izin listesindekiler asla engellenmez."""
    adres = ip_normal(ip)
    if adres is None or adres.is_loopback:
        return None
    engeller, izinler = _listeler()
    if any(adres.version == n.version and adres in n for n in izinler):
        return None
    an = simdi()
    for eid, ag, bitis in engeller:
        if (bitis is None or bitis > an) and adres.version == ag.version and adres in ag:
            return eid, str(ag)
    return None


def _ip_arabellegini_al(ip, kayit):
    """Kilit altinda cagrilir: IP'nin bekleyen sayilarini alip arabellegi sifirlar."""
    satirlar = [(ip, kayit["eid"], kayit["ag"], yol, yontem, adet) for (yontem, yol), adet in kayit["yollar"].items() if adet > 0]
    kayit["yollar"] = {}
    kayit["son"] = time.monotonic()
    return satirlar


def _engelli_erisim_not_et(ip, eid, ag, yol, yontem):
    """Engelli IP'nin denemesini kaydeder. Her (yontem, yol) ayri sayilir; veritabanina IP basina
    en fazla ERISIM_YAZMA_ARALIGI saniyede bir yazilir, aradaki istekler sayilarak bir sonraki yazima eklenir."""
    an = time.monotonic()
    yol = (yol or "/")[:200]
    with _erisim_kilidi:
        kayit = _erisim_bekleyen.setdefault(ip, {"son": 0.0, "eid": eid, "ag": ag, "yollar": {}})
        kayit["eid"], kayit["ag"] = eid, ag
        anahtar = (yontem, yol)
        if anahtar not in kayit["yollar"] and len(kayit["yollar"]) >= ERISIM_EN_COK_YOL:
            anahtar = (yontem, "(diğer yollar)")
        kayit["yollar"][anahtar] = kayit["yollar"].get(anahtar, 0) + 1
        if an - kayit["son"] < ERISIM_YAZMA_ARALIGI:
            return
        satirlar = _ip_arabellegini_al(ip, kayit)
    _erisimleri_yaz(satirlar)


def _erisimleri_yaz(satirlar):
    if not satirlar:
        return
    try:
        an = simdi()
        with closing(gdb()) as c, c:
            for ip, eid, ag, yol, yontem, adet in satirlar:
                c.execute("INSERT INTO engelli_erisimler (zaman, ip, ag, yol, yontem, adet) VALUES (?, ?, ?, ?, ?, ?)",
                          (an, ip, ag, yol, yontem, adet))
                c.execute("UPDATE ip_engelleri SET deneme = deneme + ?, son_deneme = ? WHERE id = ?", (adet, an, eid))
    except Exception:
        log().exception("Engelli erisim kaydedilemedi")


def bekleyen_erisimleri_yaz():
    """Arabellekte bekleyen tum sayilari yazar (arka plan gorevi ve IP Guvenligi sayfasi okunmadan once)."""
    satirlar = []
    with _erisim_kilidi:
        for ip, kayit in list(_erisim_bekleyen.items()):
            if kayit["yollar"]:
                satirlar.extend(_ip_arabellegini_al(ip, kayit))
            elif time.monotonic() - kayit["son"] > 600:
                del _erisim_bekleyen[ip]
    _erisimleri_yaz(satirlar)


def ip_kontrolu():
    """before_request: engelli IP'lerin uygulamaya erisimini kapatir (yalnizca bu uygulama; firewall'a dokunulmaz)."""
    if os.getenv("IP_ENGEL_DEVRE_DISI") == "1" or request.endpoint == "saglik":
        return None
    ip = istek_ip() or ""
    bulunan = engel_bul(ip)
    if not bulunan:
        return None
    eid, ag = bulunan
    _engelli_erisim_not_et(ip, eid, ag, request.path, request.method)
    if request.endpoint == "login" and request.method == "POST":
        giris_kaydet(ip, request.form.get("kullanici", ""), False, "engelli_ip")
    mesaj = "Bu IP adresinden erişim engellendi."
    if request.path.startswith("/api/"):
        return jsonify({"hata": mesaj}), 403
    return render_template("hata.html", kod=403, mesaj=mesaj), 403


def otomatik_engel(ip, neden):
    """Ayar acikken tekrarlanan basarisiz girislerde IP'yi gecici olarak engeller."""
    oto = ayar_oku("otomatik_engel", VARSAYILAN_OTO_ENGEL)
    adres = ip_normal(ip)
    if not oto["etkin"] or adres is None or izinli_mi(ip) or engel_bul(ip):
        return False
    ag = str(ipaddress.ip_network(str(adres)))
    bitis = simdi() + int(oto["sure"]) * 60
    with closing(gdb()) as c, c:
        c.execute("""INSERT INTO ip_engelleri (ag, neden, ekleyen, kaynak, olusma, bitis) VALUES (?, ?, 'sistem', 'otomatik', ?, ?)
                     ON CONFLICT(ag) DO UPDATE SET bitis = excluded.bitis, neden = excluded.neden""",
                  (ag, neden[:300], simdi(), bitis))
    listeleri_yenile()
    denetim("ip_engellendi", f"{ag} otomatik olarak {oto['sure']} dakika engellendi · {neden}", kullanici="sistem", ip=str(adres))
    return True


# --------------------------------------------------------------------------
# Giris denemeleri
# --------------------------------------------------------------------------
_giris_gunluk_kilidi = threading.Lock()
_giris_son_yazma = {}   # (ip, neden) -> monotonic; kilitli/engelli girisleri seyreltmek icin
NEDEN_AD = {"basarili": "Başarılı", "hatali_bilgi": "Hatalı kullanıcı adı veya şifre", "gecici_kilit": "Geçici kilit (çok fazla deneme)",
            "engelli_ip": "Engelli IP"}


def giris_kaydet(ip, kullanici_girdisi, basarili, neden):
    """Giris denemesini kaydeder. Sifre ve benzeri gizli bilgiler asla kaydedilmez. Kullanici adi yalnizca
    gercek yonetici adiyla eslesirse yazilir (yanlislikla kullanici adi alanina yazilan sifre kaydedilmesin)."""
    try:
        if neden in ("gecici_kilit", "engelli_ip"):
            with _giris_gunluk_kilidi:
                anahtar = (ip, neden)
                if time.monotonic() - _giris_son_yazma.get(anahtar, 0) < 30:
                    return
                _giris_son_yazma[anahtar] = time.monotonic()
                if len(_giris_son_yazma) > 5000:
                    _giris_son_yazma.clear()
        girdi = str(kullanici_girdisi or "")
        dogru_ad = hmac.compare_digest(girdi.encode(), _ayar["admin_user"].encode())
        kullanici = _ayar["admin_user"] if dogru_ad else ("(boş)" if not girdi else "bilinmeyen kullanıcı adı")
        tarayici = hassas_temizle(request.headers.get("User-Agent", "")[:200]) if has_request_context() else None
        with closing(gdb()) as c, c:
            c.execute("INSERT INTO giris_denemeleri (zaman, ip, kullanici, basarili, neden, tarayici) VALUES (?, ?, ?, ?, ?, ?)",
                      (simdi(), ip, kullanici, int(basarili), neden, tarayici))
        if basarili:
            denetim("giris_basarili", f"{kullanici} giriş yaptı", kullanici=kullanici, ip=ip)
        else:
            denetim("giris_basarisiz", f"Başarısız giriş · {NEDEN_AD.get(neden, neden)} · kullanıcı: {kullanici}",
                    basarili=False, kullanici="anonim", ip=ip)
            basarisiz_giris_analizi(ip)
    except Exception:
        log().exception("Giris denemesi kaydedilemedi")


def basarisiz_giris_analizi(ip):
    k = kural_al("basarisiz_giris")
    pencere = max(1, int(k["sure"] or 10)) * 60
    esik = int(k["esik"] or 10)
    an = simdi()
    with closing(gdb()) as c:
        ip_adet = c.execute("SELECT COUNT(*) FROM giris_denemeleri WHERE ip = ? AND basarili = 0 AND zaman >= ?",
                            (ip, an - 900)).fetchone()[0]
        ip_pencere = c.execute("SELECT COUNT(*) FROM giris_denemeleri WHERE ip = ? AND basarili = 0 AND zaman >= ?",
                               (ip, an - pencere)).fetchone()[0]
        toplam, farkli = c.execute("SELECT COUNT(*), COUNT(DISTINCT ip) FROM giris_denemeleri WHERE basarili = 0 AND zaman >= ?",
                                   (an - pencere,)).fetchone()
    if ip_adet >= 5:
        onem = "yuksek" if ip_pencere >= esik else "orta"
        supheli_kaydet("tekrarlanan_giris", onem, f"Aynı IP'den tekrarlanan başarısız giriş: {ip}",
                       f"{ip} adresinden son 15 dakikada {ip_adet} başarısız giriş denemesi kaydedildi. "
                       "Bu bir şifre deneme girişimi olabilir ya da şifresini unutan bir kullanıcı olabilir; doğrulanmış bir saldırı değildir.",
                       anahtar=f"giris:{ip}", ip=ip)
    if ip_pencere >= esik:
        alarm_tetikle("basarisiz_giris", f"ip:{ip}", f"Başarısız giriş eşiği aşıldı: {ip}",
                      f"{ip} adresinden son {pencere // 60} dakikada {ip_pencere} başarısız giriş (eşik {esik}).",
                      deger=ip_pencere, esik=esik)
        oto = ayar_oku("otomatik_engel", VARSAYILAN_OTO_ENGEL)
        if oto["etkin"]:
            with closing(gdb()) as c:
                oto_adet = c.execute("SELECT COUNT(*) FROM giris_denemeleri WHERE ip = ? AND basarili = 0 AND zaman >= ?",
                                     (ip, an - int(oto["pencere"]) * 60)).fetchone()[0]
            if oto_adet >= int(oto["esik"]):
                otomatik_engel(ip, f"{oto['pencere']} dakikada {oto_adet} başarısız giriş")
    if toplam >= esik and farkli >= 2:
        supheli_kaydet("giris_patlamasi", "yuksek", "Kısa sürede çok sayıda başarısız giriş",
                       f"Son {pencere // 60} dakikada {farkli} farklı IP'den toplam {toplam} başarısız giriş (eşik {esik}).",
                       anahtar="giris:genel")
        alarm_tetikle("basarisiz_giris", "genel", "Toplam başarısız giriş eşiği aşıldı",
                      f"Son {pencere // 60} dakikada {farkli} farklı IP'den {toplam} başarısız giriş (eşik {esik}).",
                      deger=toplam, esik=esik)


def giris_alarmlarini_guncelle():
    """Pencere icindeki sayilar esigin altina indiyse basarisiz giris alarmlarini cozer."""
    k = kural_al("basarisiz_giris")
    pencere = max(1, int(k["sure"] or 10)) * 60
    esik = int(k["esik"] or 10)
    an = simdi()
    with closing(gdb()) as c:
        for anahtar in aktif_alarm_anahtarlari("basarisiz_giris"):
            if anahtar == "genel":
                adet = c.execute("SELECT COUNT(*) FROM giris_denemeleri WHERE basarili = 0 AND zaman >= ?", (an - pencere,)).fetchone()[0]
            else:
                adet = c.execute("SELECT COUNT(*) FROM giris_denemeleri WHERE ip = ? AND basarili = 0 AND zaman >= ?",
                                 (anahtar[3:], an - pencere)).fetchone()[0]
            if adet < esik:
                alarm_coz("basarisiz_giris", anahtar, f"Son {pencere // 60} dakikada başarısız giriş sayısı {adet} (eşiğin altında)")


# --------------------------------------------------------------------------
# Sistem ornekleri, kaynak ve baglanti analizi, port tarama
# --------------------------------------------------------------------------
_cpu_onceki = None


def cpu_yuzdesi():
    """psutil.cpu_percent'in global sayacini kullanmadan (panelin /api/ozet cagrisini bozmamak icin) CPU yuzdesi."""
    global _cpu_onceki
    t = psutil.cpu_times()
    bos = t.idle + getattr(t, "iowait", 0)
    toplam = sum(t)
    if _cpu_onceki is None:
        _cpu_onceki = (bos, toplam)
        return None
    db_, dt = bos - _cpu_onceki[0], toplam - _cpu_onceki[1]
    _cpu_onceki = (bos, toplam)
    if dt <= 0:
        return 0.0
    return round(max(0.0, min(100.0, 100 * (1 - db_ / dt))), 1)


_port_kilidi = threading.Lock()
_port_aday = {}       # anahtar -> art arda goruldugu tarama sayisi (gecici UDP soketlerini elemek icin)
_port_kayip = {}      # anahtar -> art arda gorulmedigi tarama sayisi


def _dinleyenler():
    """(dinleyen portlar {(proto, adres, port): pid}, kurulu TCP baglanti sayisi)"""
    dinleyen, kurulu = {}, 0
    for b in psutil.net_connections(kind="inet"):
        if not b.laddr:
            continue
        if b.type == socket.SOCK_STREAM:
            if b.status == psutil.CONN_ESTABLISHED:
                kurulu += 1
                continue
            if b.status != psutil.CONN_LISTEN:
                continue
            proto = "tcp"
        elif b.type == socket.SOCK_DGRAM:
            if b.raddr:
                continue
            proto = "udp"
        else:
            continue
        dinleyen[(proto, str(b.laddr.ip), int(b.laddr.port))] = b.pid
    return dinleyen, kurulu


def _islem_adi(pid):
    if not pid:
        return None
    try:
        return psutil.Process(pid).name()[:80]
    except (psutil.Error, OSError):
        return None


def _yerel_mi(adres):
    a = ip_normal(adres)
    return a is not None and a.is_loopback


def port_tara(zorla=False):
    """Dinleyen portlari okur, kaydeder ve degisiklikleri bulur. Salt okunurdur: hicbir porta/firewall'a dokunmaz."""
    if not _port_kilidi.acquire(blocking=False):
        return None
    try:
        dinleyen, kurulu = _dinleyenler()
        an = simdi()
        degisenler = []
        with closing(gdb()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            taban_alindi = c.execute("SELECT 1 FROM ayarlar WHERE anahtar = 'port_taban'").fetchone() is not None
            beklenen = {(r[0], r[1]) for r in c.execute("SELECT proto, port FROM beklenen_portlar")}
            acik = {(r["proto"], r["adres"], r["port"]): dict(r) for r in c.execute("SELECT * FROM portlar WHERE acik = 1")}
            for anahtar, pid in dinleyen.items():
                _port_kayip.pop(anahtar, None)
                islem = _islem_adi(pid)
                if anahtar in acik:
                    c.execute("UPDATE portlar SET son = ?, pid = COALESCE(?, pid), islem = COALESCE(?, islem) WHERE proto = ? AND adres = ? AND port = ?",
                              (an, pid, islem, *anahtar))
                    continue
                if taban_alindi and not zorla:
                    _port_aday[anahtar] = _port_aday.get(anahtar, 0) + 1
                    if _port_aday[anahtar] < 2:
                        continue   # ikinci taramada da varsa kaydet
                _port_aday.pop(anahtar, None)
                c.execute("""INSERT INTO portlar (proto, adres, port, pid, islem, ilk, son, acik, taban) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
                             ON CONFLICT(proto, adres, port) DO UPDATE SET pid = excluded.pid, islem = excluded.islem,
                             ilk = excluded.ilk, son = excluded.son, acik = 1""",
                          (*anahtar, pid, islem, an, an, 0 if taban_alindi else 1))
                if taban_alindi:
                    bek = (anahtar[0], anahtar[2]) in beklenen
                    c.execute("INSERT INTO port_degisiklikleri (zaman, olay, proto, adres, port, islem, pid, beklenen) VALUES (?, 'acildi', ?, ?, ?, ?, ?, ?)",
                              (an, *anahtar, islem, pid, int(bek)))
                    degisenler.append(("acildi", anahtar, islem, pid, bek))
            for anahtar in list(_port_aday):
                if anahtar not in dinleyen:
                    del _port_aday[anahtar]
            for anahtar, satir in acik.items():
                if anahtar in dinleyen:
                    continue
                _port_kayip[anahtar] = _port_kayip.get(anahtar, 0) + 1
                if _port_kayip[anahtar] < 2 and not zorla:
                    continue
                _port_kayip.pop(anahtar, None)
                c.execute("UPDATE portlar SET acik = 0, son = ? WHERE proto = ? AND adres = ? AND port = ?", (an, *anahtar))
                bek = (anahtar[0], anahtar[2]) in beklenen
                c.execute("INSERT INTO port_degisiklikleri (zaman, olay, proto, adres, port, islem, pid, beklenen) VALUES (?, 'kapandi', ?, ?, ?, ?, ?, ?)",
                          (an, *anahtar, satir["islem"], satir["pid"], int(bek)))
                degisenler.append(("kapandi", anahtar, satir["islem"], satir["pid"], bek))
            if not taban_alindi:
                c.execute("INSERT INTO ayarlar VALUES ('port_taban', ?)", (json.dumps(an),))
            ayar_yaz("port_son_tarama", an, conn=c)
        for olay, (proto, adres, port), islem, pid, bek in degisenler:
            ad = f"{proto.upper()} {adres}:{port}" + (f" ({islem})" if islem else "")
            if olay == "acildi":
                denetim("port_acildi", f"{ad} dinlemeye başladı" + ("" if bek else " · beklenen listesinde değil"), kullanici="sistem", ip="")
                if not bek:
                    yerel = _yerel_mi(adres)
                    onem = "bilgi" if yerel else "yuksek"
                    neden = (f"{ad} yeni açıldı ve beklenen portlar listesinde yok. "
                             + ("Yalnızca yerel (loopback) adreste dinlediği için dışarıdan erişilemez." if yerel else
                                "Dış ağdan erişilebilir bir adreste dinliyor. Bu portu siz açtıysanız 'Beklenen' olarak işaretleyin."))
                    supheli_kaydet("beklenmeyen_port", onem, f"Beklenmeyen port açıldı: {proto.upper()} {port}", neden,
                                   anahtar=f"port:{proto}:{adres}:{port}")
                    alarm_tetikle("port_degisikligi", f"{proto}:{port}", f"Beklenmeyen port açıldı: {proto.upper()} {port}",
                                  neden, deger=port, onem="dusuk" if yerel else None)
            else:
                denetim("port_kapandi", f"{ad} artık dinlemiyor", kullanici="sistem", ip="")
        return {"dinleyen": len(dinleyen), "kurulu": kurulu, "degisen": len(degisenler)}
    finally:
        _port_kilidi.release()


def sistem_ornegi_al():
    cpu = cpu_yuzdesi()
    ram = psutil.virtual_memory().percent
    disk = psutil.disk_usage("/").percent
    try:
        _, kurulu = _dinleyenler()
    except (psutil.Error, OSError):
        kurulu = None
    an = simdi()
    if cpu is None:
        return None
    with closing(gdb()) as c, c:
        c.execute("INSERT OR REPLACE INTO sistem_ornekleri (an, cpu, ram, disk, baglanti) VALUES (?, ?, ?, ?, ?)",
                  (an, cpu, ram, disk, kurulu))
    return {"an": an, "cpu": cpu, "ram": ram, "disk": disk, "baglanti": kurulu}


def kaynak_analizi(ornek):
    """Eşik, sure ve ani artis kontrolleri. Tespit nedeni metinde acikca yazilir."""
    with closing(gdb()) as c:
        gecmis = [dict(r) for r in c.execute("SELECT * FROM sistem_ornekleri WHERE an < ? ORDER BY an DESC LIMIT 60", (ornek["an"],))]
    for kural, ad, alan in (("cpu", "CPU", "cpu"), ("ram", "RAM", "ram")):
        k = kural_al(kural)
        esik, sure = float(k["esik"]), max(1, int(k["sure"] or 1))
        son = [ornek[alan]] + [g[alan] for g in gecmis[:sure - 1] if g[alan] is not None]
        if len(son) >= sure and all(d >= esik for d in son):
            supheli_kaydet(f"{alan}_yuksek", k["onem"], f"{ad} kullanımı yüksek",
                           f"{ad} kullanımı son {sure} ölçümde (dakikada bir) %{esik:g} eşiğinin üzerinde; şu an %{ornek[alan]:g}.",
                           anahtar=f"kaynak:{alan}", bekleme=1800)
            alarm_tetikle(kural, "sunucu", f"{ad} kullanımı eşiği aştı",
                          f"Son {sure} dakikadır %{esik:g} üzerinde; şu an %{ornek[alan]:g}.", deger=ornek[alan], esik=esik)
        elif ornek[alan] < esik - 5:
            alarm_coz(kural, "sunucu", f"{ad} kullanımı %{ornek[alan]:g} (eşik %{esik:g})")
        # Ani artis: son 30 dakikanin ortalamasina gore
        onceki = [g[alan] for g in gecmis[:30] if g[alan] is not None]
        if len(onceki) >= 10:
            ort = statistics.mean(onceki)
            fark, alt = (40, 70) if alan == "cpu" else (25, 80)
            if ornek[alan] >= alt and ornek[alan] - ort >= fark:
                supheli_kaydet(f"{alan}_ani_artis", "orta", f"{ad} kullanımında olağandışı yükseliş",
                               f"{ad} kullanımı %{ornek[alan]:g}; son 30 dakikanın ortalaması %{ort:.0f}. "
                               "Yoğun bir iş, güncelleme ya da beklenmeyen bir süreç olabilir.",
                               anahtar=f"kaynak:{alan}_ani", bekleme=1800)
    k = kural_al("disk")
    esik = float(k["esik"])
    if ornek["disk"] >= esik:
        onem = "kritik" if ornek["disk"] >= 95 else k["onem"]
        supheli_kaydet("disk_kritik", onem, "Disk kullanımı kritik seviyede",
                       f"Kök disk bölümü %{ornek['disk']:g} dolu (eşik %{esik:g}). Disk dolarsa veritabanı yazılamaz ve yedek alınamaz.",
                       anahtar="kaynak:disk", bekleme=6 * 3600)
        alarm_tetikle("disk", "sunucu", "Disk doluluğu eşiği aştı", f"Kök disk %{ornek['disk']:g} dolu (eşik %{esik:g}).",
                      deger=ornek["disk"], esik=esik, onem=onem)
    elif ornek["disk"] < esik - 2:
        alarm_coz("disk", "sunucu", f"Disk doluluğu %{ornek['disk']:g}")
    # Olagandisi baglanti artisi
    baglantilar = [g["baglanti"] for g in gecmis if g["baglanti"] is not None]
    if ornek["baglanti"] is not None and len(baglantilar) >= 15:
        taban = statistics.median(baglantilar)
        if ornek["baglanti"] >= 100 and ornek["baglanti"] >= max(taban * 3, taban + 100):
            supheli_kaydet("baglanti_artisi", "orta", "Olağandışı bağlantı artışı",
                           f"Kurulu TCP bağlantı sayısı {ornek['baglanti']}; son {len(baglantilar)} ölçümün ortancası {taban:.0f}. "
                           "Yoğun trafik ya da bir tarama/yük denemesi olabilir.", anahtar="ag:baglanti", bekleme=1800)


def engelli_erisim_analizi():
    an = simdi()
    with closing(gdb()) as c:
        satirlar = c.execute("SELECT ip, SUM(adet) FROM engelli_erisimler WHERE zaman >= ? GROUP BY ip", (an - 600,)).fetchall()
    for ip, adet in satirlar:
        supheli_kaydet("engelli_ip_erisimi", "orta" if adet >= 50 else "dusuk", f"Engellenmiş IP'den erişim girişimi: {ip}",
                       f"{ip} engelli olduğu halde son 10 dakikada {adet} istek gönderdi. İstekler reddedildi.",
                       anahtar=f"engelli:{ip}", ip=ip)


def kesinti_alarmlari():
    """envanter.db'deki acik kesinti dosyalarindan 'baglanti kesildi' alarmlari uretir (yalnizca okuma)."""
    k = kural_al("baglanti")
    esik = max(0, int(k["sure"] or 0)) * 60
    an = simdi()
    try:
        with closing(ana_db()) as c:
            acik = c.execute("SELECT id, hedef, ad, adres, port, bas, neden FROM kesintiler WHERE son IS NULL").fetchall()
    except sqlite3.Error:
        return
    acik_anahtar = set()
    for r in acik:
        anahtar = f"hedef:{r['hedef']}"
        acik_anahtar.add(anahtar)
        if an - r["bas"] >= esik:
            dk = (an - r["bas"]) // 60
            alarm_tetikle("baglanti", anahtar, f"Bağlantı kesildi: {r['ad']}",
                          f"{r['adres']}:{r['port']} · {r['neden'] or 'erişilemiyor'} · {dk} dakikadır kesintide (olay #{r['id']}).",
                          deger=dk, bildir=False)   # kesinti bildirimi zaten mevcut sistemden gidiyor
    for anahtar in aktif_alarm_anahtarlari("baglanti") - acik_anahtar:
        alarm_coz("baglanti", anahtar, "Servis yeniden erişilebilir ya da izlemeden çıkarıldı")


# --------------------------------------------------------------------------
# Yedekleme
# --------------------------------------------------------------------------
_yedek_kilidi = threading.Lock()


def yedek_dizini():
    return os.path.abspath(os.getenv("YEDEK_DIZINI") or os.path.join(_ayar["data_dir"], "yedekler"))


def _sha256(yol):
    h = hashlib.sha256()
    with open(yol, "rb") as f:
        for parca in iter(lambda: f.read(1 << 20), b""):
            h.update(parca)
    return h.hexdigest()


def yedek_al(tur="manuel", kullanici="sistem", ip=""):
    """Veritabanlarinin tutarli bir kopyasini (SQLite online backup) ZIP olarak alir.
    Uygulama dosyalarina ve mevcut verilere dokunmaz; yalnizca yedek klasorune yeni dosya yazar."""
    if not _yedek_kilidi.acquire(blocking=False):
        return None
    yid, gecici = None, None
    try:
        bas = simdi()
        dizin = yedek_dizini()
        with closing(gdb()) as c, c:
            yid = c.execute("INSERT INTO yedekler (bas, tur, durum, dizin, kullanici) VALUES (?, ?, 'calisiyor', ?, ?)",
                            (bas, tur, dizin, kullanici)).lastrowid
        denetim("yedek_basladi", f"Yedek #{yid} başlatıldı ({'planlı' if tur == 'planli' else 'elle'})", kullanici=kullanici, ip=ip)
        os.makedirs(dizin, mode=0o700, exist_ok=True)
        kaynaklar = [(p, ad) for p, ad in ((_ayar["ana_db"], "envanter.db"), (_ayar["gdb"], "guvenlik.db")) if os.path.exists(p)]
        gerekli = sum(os.path.getsize(p) for p, _ in kaynaklar) * 2 + 10 * 1024 * 1024
        if shutil.disk_usage(dizin).free < gerekli:
            raise RuntimeError(f"Yedek klasöründe yeterli boş alan yok (en az {gerekli // (1024 * 1024)} MB gerekli).")
        gecici = tempfile.mkdtemp(prefix=".gecici-", dir=dizin)
        manifest = {"uygulama": "Arslan Web", "surum": _ayar["surum"], "olusma": datetime.now(TSI).isoformat(timespec="seconds"),
                    "dosyalar": [], "not": ".env dosyası (şifre ve SECRET_KEY) güvenlik nedeniyle yedeğe dahil edilmez."}
        for kaynak, ad in kaynaklar:
            hedef = os.path.join(gecici, ad)
            with closing(sqlite3.connect(kaynak, timeout=30)) as s, closing(sqlite3.connect(hedef)) as d:
                s.backup(d)
                sonuc = d.execute("PRAGMA integrity_check").fetchone()[0]
            if sonuc != "ok":
                raise RuntimeError(f"{ad} kopyası bütünlük kontrolünden geçemedi: {sonuc}")
            manifest["dosyalar"].append({"ad": ad, "boyut": os.path.getsize(hedef), "sha256": _sha256(hedef)})
        if not manifest["dosyalar"]:
            raise RuntimeError("Yedeklenecek veritabanı bulunamadı.")
        kok = f"arslan-yedek-{datetime.now(TSI):%Y%m%d-%H%M%S}"
        ad = f"{kok}.zip"
        for ek in range(2, 1000):
            if not os.path.exists(os.path.join(dizin, ad)):
                break
            ad = f"{kok}-{ek}.zip"
        zip_gecici = os.path.join(gecici, ad)
        with zipfile.ZipFile(zip_gecici, "w", compression=zipfile.ZIP_DEFLATED) as z:
            for d in manifest["dosyalar"]:
                z.write(os.path.join(gecici, d["ad"]), d["ad"])
            z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        with zipfile.ZipFile(zip_gecici) as z:
            if z.testzip() is not None:
                raise RuntimeError("ZIP dosyası doğrulanamadı.")
        son_yol = os.path.join(dizin, ad)
        if os.path.exists(son_yol):
            raise RuntimeError("Aynı adla bir yedek zaten var; bir saniye sonra yeniden deneyin.")
        os.replace(zip_gecici, son_yol)
        os.chmod(son_yol, 0o600)
        boyut, ozet = os.path.getsize(son_yol), _sha256(son_yol)
        with closing(gdb()) as c, c:
            c.execute("UPDATE yedekler SET durum = 'basarili', bit = ?, dosya = ?, boyut = ?, sha256 = ? WHERE id = ?",
                      (simdi(), ad, boyut, ozet, yid))
        denetim("yedek_tamamlandi", f"Yedek #{yid} tamamlandı · {ad} · {boyut // 1024} KB", kullanici=kullanici, ip=ip)
        alarm_coz("yedekleme", "yedek", f"Yedek #{yid} başarıyla alındı")
        eski_yedekleri_temizle()
        return yid
    except Exception as hata:
        mesaj = hassas_temizle(str(hata))[:300] or hata.__class__.__name__
        log().exception("Yedekleme basarisiz")
        if yid is not None:
            with closing(gdb()) as c, c:
                c.execute("UPDATE yedekler SET durum = 'basarisiz', bit = ?, hata = ? WHERE id = ?", (simdi(), mesaj, yid))
        denetim("yedek_basarisiz", f"Yedek #{yid} başarısız · {mesaj}", basarili=False, kullanici=kullanici, ip=ip)
        alarm_tetikle("yedekleme", "yedek", "Yedekleme başarısız oldu", f"Yedek #{yid}: {mesaj}")
        return yid
    finally:
        if gecici:
            shutil.rmtree(gecici, ignore_errors=True)
        _yedek_kilidi.release()


def yedek_arkada_baslat(tur, kullanici, ip):
    if _yedek_kilidi.locked():
        return False
    threading.Thread(target=yedek_al, args=(tur, kullanici, ip), daemon=True, name="yedek").start()
    return True


def _guvenli_yedek_yolu(dizin, dosya):
    if not dosya or not YEDEK_ADI.match(dosya):
        return None
    yol = os.path.realpath(os.path.join(dizin, dosya))
    if os.path.dirname(yol) != os.path.realpath(dizin):
        return None
    return yol


def eski_yedekleri_temizle():
    """Saklama politikasi: en yeni N basarili yedek tutulur; ayrica X gunden eski olanlar silinir.
    En yeni basarili yedek her zaman korunur. Yalnizca bu uygulamanin olusturdugu yedek dosyalari silinir."""
    plan = ayar_oku("yedek_plani", VARSAYILAN_YEDEK_PLANI)
    adet, gun = int(plan["saklama_adet"]), int(plan["saklama_gun"])
    with closing(gdb()) as c:
        satirlar = c.execute("SELECT id, dizin, dosya, bas FROM yedekler WHERE durum = 'basarili' AND silindi = 0 ORDER BY id DESC").fetchall()
    sinir = simdi() - gun * 86400 if gun > 0 else None
    for i, r in enumerate(satirlar):
        if i == 0:
            continue
        if i < adet and (sinir is None or r["bas"] >= sinir):
            continue
        yol = _guvenli_yedek_yolu(r["dizin"], r["dosya"])
        try:
            if yol and os.path.isfile(yol):
                os.remove(yol)
            with closing(gdb()) as c, c:
                c.execute("UPDATE yedekler SET silindi = 1 WHERE id = ?", (r["id"],))
            denetim("yedek_silindi", f"Saklama politikası: yedek #{r['id']} ({r['dosya']}) silindi", kullanici="sistem", ip="")
        except OSError as hata:
            log().warning("Eski yedek silinemedi: %s", hata)


def _plan_zamanlari(plan, an=None):
    """(onceki planli zaman, sonraki planli zaman) epoch; plan kapaliysa (None, None)."""
    if plan.get("siklik") not in ("gunluk", "haftalik"):
        return None, None
    an = an if an is not None else simdi()
    saat, dakika = (int(x) for x in plan["saat"].split(":"))
    simdi_tsi = datetime.fromtimestamp(an, TSI)
    aday = simdi_tsi.replace(hour=saat, minute=dakika, second=0, microsecond=0)
    if plan["siklik"] == "haftalik":
        aday -= timedelta(days=(aday.weekday() - int(plan["gun"])) % 7)
        adim = timedelta(days=7)
    else:
        adim = timedelta(days=1)
    while aday > simdi_tsi:
        aday -= adim
    return int(aday.timestamp()), int((aday + adim).timestamp())


def planli_yedek_kontrol():
    plan = ayar_oku("yedek_plani", VARSAYILAN_YEDEK_PLANI)
    onceki, _ = _plan_zamanlari(plan)
    if onceki is None:
        return
    son_slot = ayar_oku("yedek_son_slot", None)
    if son_slot is None:
        ayar_yaz("yedek_son_slot", onceki)   # ilk calisma: bir sonraki planli zamani bekle
        return
    if int(son_slot) < onceki:
        ayar_yaz("yedek_son_slot", onceki)   # once isaretle: ayni zaman dilimi iki kez calismasin
        yedek_al("planli", "sistem", "")


# --------------------------------------------------------------------------
# Arka plan gorevleri
# --------------------------------------------------------------------------
_arka_plan_fd = None
_arka_plan_basladi = False


def temizlik():
    an = simdi()
    with closing(gdb()) as c, c:
        c.execute("DELETE FROM giris_denemeleri WHERE zaman < ?", (an - SAKLA_GIRIS * 86400,))
        c.execute("DELETE FROM engelli_erisimler WHERE zaman < ?", (an - SAKLA_DIGER * 86400,))
        c.execute("DELETE FROM port_degisiklikleri WHERE zaman < ?", (an - SAKLA_DIGER * 86400,))
        c.execute("DELETE FROM sistem_ornekleri WHERE an < ?", (an - 7 * 86400,))
        c.execute("DELETE FROM supheli WHERE son < ? AND durum != 'acik'", (an - SAKLA_DIGER * 86400,))
        c.execute("DELETE FROM alarmlar WHERE cozulme IS NOT NULL AND cozulme < ?", (an - 180 * 86400,))
        c.execute("DELETE FROM denetim WHERE zaman < ?", (an - SAKLA_DENETIM * 86400,))
        sona_eren = c.execute("SELECT id, ag FROM ip_engelleri WHERE bitis IS NOT NULL AND bitis <= ?", (an,)).fetchall()
        c.execute("DELETE FROM ip_engelleri WHERE bitis IS NOT NULL AND bitis <= ?", (an,))
    if sona_eren:
        listeleri_yenile()
    for r in sona_eren:
        denetim("ip_engeli_kaldirildi", f"{r['ag']} engelinin süresi doldu", kullanici="sistem", ip="")


def _guvenli(fn, *a):
    try:
        return fn(*a)
    except Exception:
        log().exception("Guvenlik gorevi hatasi: %s", getattr(fn, "__name__", fn))
        return None


EK_GOREVLER = []   # [aralik_sn, fonksiyon, son_calisma] - diger moduller (saglik, terminal) ekler


def gorev_ekle(aralik, fonksiyon):
    """Baska bir modulun periyodik gorevini tek arka plan dongusune ekler (ayri is parcacigi acilmaz)."""
    EK_GOREVLER.append([aralik, fonksiyon, 0.0])


def _dongu():
    baslangic = time.monotonic()
    # ilk sistem ornegi 10 sn sonra (CPU sayacinin olcecek bir araligi olsun); ilk port taramasi 20 sn sonra
    # (web sunucusu kendi portunu acmis olsun, ilk tarama "taban" kabul edilir)
    son = {"ornek": baslangic - 50, "port": baslangic - 40, "analiz": baslangic - 30, "temizlik": 0.0, "yedek": 0.0}
    cpu_yuzdesi()   # sayaci baslat
    while True:
        m = time.monotonic()
        if m - son["ornek"] >= 60:
            son["ornek"] = m
            ornek = _guvenli(sistem_ornegi_al)
            if ornek:
                _guvenli(kaynak_analizi, ornek)
        if m - son["port"] >= 60:
            son["port"] = m
            _guvenli(port_tara)
        if m - son["analiz"] >= 60:
            son["analiz"] = m
            _guvenli(bekleyen_erisimleri_yaz)
            _guvenli(engelli_erisim_analizi)
            _guvenli(giris_alarmlarini_guncelle)
            _guvenli(supheli_sayisi_kontrol)
            _guvenli(kesinti_alarmlari)
        if m - son["yedek"] >= 30:
            son["yedek"] = m
            _guvenli(planli_yedek_kontrol)
        if m - son["temizlik"] >= 3600:
            son["temizlik"] = m
            _guvenli(temizlik)
        for gorev in EK_GOREVLER:
            if m - gorev[2] >= gorev[0]:
                gorev[2] = m
                _guvenli(gorev[1])
        time.sleep(5)


def arka_plani_baslat():
    """Arka plan gorevlerini baslatir. Ayni makinede ikinci bir surec baslatilirsa dosya kilidi nedeniyle calismaz."""
    global _arka_plan_fd, _arka_plan_basladi
    if _arka_plan_basladi:
        return False
    fd = open(os.path.join(_ayar["data_dir"], ".guvenlik-gorevleri.kilit"), "w")
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fd.close()
        log().warning("Guvenlik gorevleri baska bir surecte calisiyor; bu surecte baslatilmadi.")
        return False
    _arka_plan_fd, _arka_plan_basladi = fd, True
    with closing(gdb()) as c, c:
        yarim = c.execute("SELECT id FROM yedekler WHERE durum = 'calisiyor'").fetchall()
        c.execute("""UPDATE yedekler SET durum = 'basarisiz', bit = ?, hata = 'Servis yeniden başladığında yedekleme yarım kalmıştı'
                     WHERE durum = 'calisiyor'""", (simdi(),))
    for r in yarim:
        denetim("yedek_basarisiz", f"Yedek #{r['id']} servis yeniden başladığı için yarım kaldı", basarili=False, kullanici="sistem", ip="")
    denetim("servis", f"Arslan Web servisi başlatıldı (sürüm {_ayar['surum']})", kullanici="sistem", ip="")
    threading.Thread(target=_dongu, daemon=True, name="guvenlik").start()
    return True


# --------------------------------------------------------------------------
# Kurulum
# --------------------------------------------------------------------------
def kur(app, *, data_dir, ana_db_yolu, admin_user, gizliler, anahtar_kaynagi, surum):
    _ayar.update(data_dir=data_dir, gdb=os.path.join(data_dir, "guvenlik.db"), ana_db=ana_db_yolu, admin_user=admin_user,
                 gizliler=[g for g in gizliler if g], logger=app.logger, surum=surum,
                 anahtar=hashlib.sha256(b"arslan-web-denetim|" + anahtar_kaynagi.encode()).digest())
    veritabani_hazirla()
    # IP kontrolu tum diger before_request islemlerinden (CSRF dahil) once calissin
    app.before_request_funcs.setdefault(None, []).insert(0, ip_kontrolu)
    app.register_blueprint(bp)


def nabiz_ek(sonra):
    """Ust cubugun 5 saniyede bir yokladigi /api/nabiz yanitina eklenen alarm bilgisi."""
    with closing(gdb()) as c:
        aktif = c.execute("SELECT COUNT(*) FROM alarmlar WHERE cozulme IS NULL").fetchone()[0]
        son = c.execute("SELECT COALESCE(MAX(id), 0) FROM alarmlar").fetchone()[0]
        yeni = []
        if sonra is not None:
            yeni = [{"id": r["id"], "baslik": r["baslik"], "ayrinti": r["ayrinti"], "onem": r["onem"], "zaman": r["olusma"]}
                    for r in c.execute("SELECT * FROM alarmlar WHERE id > ? AND bildir = 1 ORDER BY id LIMIT 10", (sonra,))]
    return {"aktif_alarm": aktif, "alarm_son": son, "alarmlar": yeni}


# --------------------------------------------------------------------------
# API: ozet
# --------------------------------------------------------------------------
def _sayfali(c, sorgu, kosullar, degerler, sira="id DESC"):
    where = (" WHERE " + " AND ".join(kosullar)) if kosullar else ""
    toplam = c.execute(f"SELECT COUNT(*) FROM ({sorgu}{where})", degerler).fetchone()[0]
    sayfa = sayfa_no()
    satirlar = c.execute(f"{sorgu}{where} ORDER BY {sira} LIMIT ? OFFSET ?", (*degerler, SAYFA_BOYU, (sayfa - 1) * SAYFA_BOYU)).fetchall()
    return [dict(r) for r in satirlar], {"toplam": toplam, "sayfa": sayfa, "boy": SAYFA_BOYU}


def _yedek_durumu():
    plan = ayar_oku("yedek_plani", VARSAYILAN_YEDEK_PLANI)
    _, sonraki = _plan_zamanlari(plan)
    with closing(gdb()) as c:
        son = c.execute("SELECT * FROM yedekler WHERE durum != 'calisiyor' ORDER BY id DESC LIMIT 1").fetchone()
        son_basarili = c.execute("SELECT * FROM yedekler WHERE durum = 'basarili' ORDER BY id DESC LIMIT 1").fetchone()
    return {"plan": plan, "sonraki": sonraki, "son": dict(son) if son else None,
            "son_basarili": dict(son_basarili) if son_basarili else None, "calisiyor": _yedek_kilidi.locked()}


@bp.get("/api/guvenlik/ozet")
@giris_gerekli
def api_ozet():
    an = simdi()
    with closing(gdb()) as c:
        alarm = {r[0]: r[1] for r in c.execute("SELECT onem, COUNT(*) FROM alarmlar WHERE cozulme IS NULL GROUP BY onem")}
        supheli = c.execute("SELECT COUNT(*) FROM supheli WHERE durum = 'acik'").fetchone()[0]
        g = c.execute("SELECT COALESCE(SUM(basarili = 0), 0), COALESCE(SUM(basarili = 1), 0), COUNT(DISTINCT CASE WHEN basarili = 0 THEN ip END) "
                      "FROM giris_denemeleri WHERE zaman >= ?", (an - 86400,)).fetchone()
        engel = c.execute("SELECT COUNT(*) FROM ip_engelleri WHERE bitis IS NULL OR bitis > ?", (an,)).fetchone()[0]
        izin = c.execute("SELECT COUNT(*) FROM ip_izinleri").fetchone()[0]
        portlar = c.execute("""SELECT COUNT(*),
                   COALESCE(SUM(taban = 0 AND NOT EXISTS (SELECT 1 FROM beklenen_portlar b WHERE b.proto = p.proto AND b.port = p.port)), 0),
                   COALESCE(SUM(NOT EXISTS (SELECT 1 FROM beklenen_portlar b WHERE b.proto = p.proto AND b.port = p.port)), 0)
                   FROM portlar p WHERE acik = 1""").fetchone()
        ornek = c.execute("SELECT * FROM sistem_ornekleri ORDER BY an DESC LIMIT 1").fetchone()
        seri = [dict(r) for r in c.execute("SELECT an, cpu, ram, disk, baglanti FROM sistem_ornekleri WHERE an >= ? ORDER BY an", (an - 3 * 3600,))]
        son_supheli = [dict(r) for r in c.execute("SELECT * FROM supheli ORDER BY son DESC LIMIT 6")]
        son_denetim = [dict(r) for r in c.execute("SELECT id, zaman, tur, aciklama, kullanici, ip, basarili FROM denetim ORDER BY id DESC LIMIT 8")]
    return jsonify(alarm=alarm, aktif_alarm=sum(alarm.values()), supheli_acik=supheli,
                   giris={"basarisiz": g[0], "basarili": g[1], "ip": g[2]}, engelli_ip=engel, izinli_ip=izin,
                   port={"acik": portlar[0], "beklenmeyen": portlar[1], "onaysiz": portlar[2]}, ornek=dict(ornek) if ornek else None, seri=seri,
                   yedek=_yedek_durumu(), son_supheli=son_supheli, son_denetim=son_denetim, turler=DENETIM_TURLERI, simdi=an)


# --------------------------------------------------------------------------
# API: IP guvenligi
# --------------------------------------------------------------------------
@bp.get("/api/guvenlik/ip")
@giris_gerekli
def api_ip():
    bekleyen_erisimleri_yaz()   # arabellekte bekleyen denemeler de ekranda gorunsun
    an = simdi()
    with closing(gdb()) as c:
        engeller = [dict(r) for r in c.execute("SELECT * FROM ip_engelleri ORDER BY id DESC")]
        izinler = [dict(r) for r in c.execute("SELECT * FROM ip_izinleri ORDER BY id DESC")]
        erisimler = [dict(r) for r in c.execute(
            "SELECT id, zaman, ip, ag, yol, yontem, adet FROM engelli_erisimler ORDER BY zaman DESC, id DESC LIMIT 100")]
        erisim_ozet = c.execute("SELECT COUNT(*), COALESCE(SUM(adet), 0) FROM engelli_erisimler").fetchone()
    for e in engeller:
        e["aktif"] = e["bitis"] is None or e["bitis"] > an
    benim = istek_ip()
    vekil_uyari = bool(ip_normal(request.remote_addr) and ip_normal(request.remote_addr).is_loopback
                       and request.headers.get("X-Forwarded-For"))
    return jsonify(engeller=engeller, izinler=izinler, erisimler=erisimler,
                   erisim_ozet={"kayit": erisim_ozet[0], "istek": erisim_ozet[1]}, benim_ip=benim, benim_izinli=izinli_mi(benim or ""),
                   vekil_uyari=vekil_uyari, otomatik=ayar_oku("otomatik_engel", VARSAYILAN_OTO_ENGEL),
                   devre_disi=os.getenv("IP_ENGEL_DEVRE_DISI") == "1", simdi=an)


def _metin(veri, anahtar, en_cok, ad, zorunlu=True):
    deger = veri.get(anahtar, "")
    if not isinstance(deger, str):
        abort(400, f"{ad} metin olmalı.")
    deger = deger.strip()
    if zorunlu and not deger:
        abort(400, f"{ad} boş olamaz.")
    if len(deger) > en_cok:
        abort(400, f"{ad} en fazla {en_cok} karakter olabilir.")
    return deger


@bp.post("/api/guvenlik/ip/engel")
@giris_gerekli
def api_ip_engelle():
    veri = json_govde()
    try:
        ag = ag_coz(veri.get("ip") if isinstance(veri.get("ip"), str) else "")
    except ValueError as h:
        abort(400, str(h))
    neden = _metin(veri, "neden", 300, "Engelleme nedeni")
    try:
        sure = int(veri.get("sure", 0) or 0)
    except (TypeError, ValueError):
        abort(400, "Süre geçersiz.")
    if sure < 0 or sure > 525600:
        abort(400, "Süre 0 (süresiz) ile 525600 dakika arasında olmalı.")
    if ag.network_address.is_loopback or ag.is_loopback:
        abort(400, "Yerel (loopback) adresler engellenemez; bunlar acil durum erişimi içindir.")
    benim = ip_normal(istek_ip())
    if benim is not None and benim.version == ag.version and benim in ag:
        abort(400, f"Bu engel sizin şu anki IP adresinizi ({benim}) kapsıyor. Kendinizi kilitlememeniz için işlem reddedildi.")
    _, izinler = _listeler()
    for iz in izinler:
        if iz.version == ag.version and (iz.overlaps(ag)):
            abort(400, f"Bu adres izin listesindeki {iz} ile çakışıyor. Önce izin listesinden çıkarın.")
    an = simdi()
    kullanici = istek_kullanici()
    try:
        with closing(gdb()) as c, c:
            eid = c.execute("INSERT INTO ip_engelleri (ag, neden, ekleyen, olusma, bitis) VALUES (?, ?, ?, ?, ?)",
                            (str(ag), neden, kullanici, an, an + sure * 60 if sure else None)).lastrowid
    except sqlite3.IntegrityError:
        abort(409, f"{ag} zaten engelli listesinde.")
    listeleri_yenile()
    denetim("ip_engellendi", f"{ag} engellendi · neden: {neden} · süre: {str(sure) + ' dk' if sure else 'süresiz'}")
    return jsonify(ok=True, id=eid, mesaj=f"{ag} engellendi. Bu adres artık Arslan Web'e erişemez."), 201


@bp.delete("/api/guvenlik/ip/engel/<int:eid>")
@giris_gerekli
def api_ip_engel_kaldir(eid):
    with closing(gdb()) as c, c:
        r = c.execute("SELECT ag FROM ip_engelleri WHERE id = ?", (eid,)).fetchone()
        if r is None:
            abort(404, "Bu engel bulunamadı.")
        c.execute("DELETE FROM ip_engelleri WHERE id = ?", (eid,))
    listeleri_yenile()
    denetim("ip_engeli_kaldirildi", f"{r['ag']} engeli kaldırıldı")
    return jsonify(ok=True, mesaj=f"{r['ag']} engeli kaldırıldı.")


@bp.post("/api/guvenlik/ip/izin")
@giris_gerekli
def api_ip_izin_ekle():
    veri = json_govde()
    try:
        ag = ag_coz(veri.get("ip") if isinstance(veri.get("ip"), str) else "", en_genis_v4=8, en_genis_v6=32)
    except ValueError as h:
        abort(400, str(h))
    aciklama = _metin(veri, "aciklama", 200, "Açıklama", zorunlu=False) or "Güvenilir adres"
    try:
        with closing(gdb()) as c, c:
            iid = c.execute("INSERT INTO ip_izinleri (ag, aciklama, ekleyen, olusma) VALUES (?, ?, ?, ?)",
                            (str(ag), aciklama, istek_kullanici(), simdi())).lastrowid
    except sqlite3.IntegrityError:
        abort(409, f"{ag} zaten izin listesinde.")
    listeleri_yenile()
    denetim("ip_izin_eklendi", f"{ag} izin listesine eklendi · {aciklama}")
    return jsonify(ok=True, id=iid, mesaj=f"{ag} izin listesine eklendi. Bu adres engellenmez."), 201


@bp.delete("/api/guvenlik/ip/izin/<int:iid>")
@giris_gerekli
def api_ip_izin_kaldir(iid):
    with closing(gdb()) as c, c:
        r = c.execute("SELECT ag FROM ip_izinleri WHERE id = ?", (iid,)).fetchone()
        if r is None:
            abort(404, "Bu kayıt bulunamadı.")
        c.execute("DELETE FROM ip_izinleri WHERE id = ?", (iid,))
    listeleri_yenile()
    denetim("ip_izin_kaldirildi", f"{r['ag']} izin listesinden çıkarıldı")
    return jsonify(ok=True, mesaj=f"{r['ag']} izin listesinden çıkarıldı.")


@bp.put("/api/guvenlik/ip/otomatik")
@giris_gerekli
def api_ip_otomatik():
    veri = json_govde()
    try:
        yeni = {"etkin": bool(veri.get("etkin")), "esik": int(veri.get("esik")), "pencere": int(veri.get("pencere")),
                "sure": int(veri.get("sure"))}
    except (TypeError, ValueError):
        abort(400, "Değerler sayı olmalı.")
    if not (3 <= yeni["esik"] <= 1000 and 1 <= yeni["pencere"] <= 1440 and 1 <= yeni["sure"] <= 10080):
        abort(400, "Eşik 3–1000, pencere 1–1440 dk, süre 1–10080 dk olmalı.")
    ayar_yaz("otomatik_engel", yeni)
    denetim("ayar_degisti", f"Otomatik IP engelleme {'açıldı' if yeni['etkin'] else 'kapatıldı'} · "
                            f"{yeni['pencere']} dk içinde {yeni['esik']} başarısız giriş → {yeni['sure']} dk engel")
    return jsonify(ok=True, mesaj="Otomatik engelleme ayarı kaydedildi.")


# --------------------------------------------------------------------------
# API: giris denemeleri
# --------------------------------------------------------------------------
@bp.get("/api/guvenlik/girisler")
@giris_gerekli
def api_girisler():
    bas, bit = tarih_araligi()
    kosullar, degerler = [], []
    durum = request.args.get("durum", "tum")
    if durum == "basarisiz":
        kosullar.append("basarili = 0")
    elif durum == "basarili":
        kosullar.append("basarili = 1")
    q = request.args.get("ip", "").strip()[:64]
    if q:
        kosullar.append("ip LIKE ?")
        degerler.append(f"%{q}%")
    if bas is not None:
        kosullar.append("zaman >= ?")
        degerler.append(bas)
    if bit is not None:
        kosullar.append("zaman < ?")
        degerler.append(bit)
    an = simdi()
    with closing(gdb()) as c:
        kayitlar, sayfa = _sayfali(c, "SELECT id, zaman, ip, kullanici, basarili, neden, tarayici FROM giris_denemeleri", kosullar, degerler)
        ipler = [dict(r) for r in c.execute("""
            SELECT g.ip, SUM(g.basarili = 0) AS basarisiz, SUM(g.basarili = 1) AS basarili, MAX(g.zaman) AS son,
                   (SELECT COUNT(*) FROM giris_denemeleri x WHERE x.ip = g.ip AND x.basarili = 0 AND x.id >
                       COALESCE((SELECT MAX(y.id) FROM giris_denemeleri y WHERE y.ip = g.ip AND y.basarili = 1), 0)) AS ardisik
            FROM giris_denemeleri g WHERE g.zaman >= ? GROUP BY g.ip HAVING basarisiz > 0
            ORDER BY basarisiz DESC, son DESC LIMIT 30""", (an - 86400,))]
        ozet = c.execute("SELECT COALESCE(SUM(basarili = 0), 0), COALESCE(SUM(basarili = 1), 0) FROM giris_denemeleri WHERE zaman >= ?",
                         (an - 86400,)).fetchone()
    for i in ipler:
        i["supheli"] = i["basarisiz"] >= 5 or i["ardisik"] >= 3
        e = engel_bul(i["ip"])
        i["engelli"] = bool(e)
        i["izinli"] = izinli_mi(i["ip"])
        i["neden"] = ("Son 24 saatte 5 ya da daha fazla başarısız deneme" if i["basarisiz"] >= 5 else
                      f"Başarılı girişten sonra art arda {i['ardisik']} başarısız deneme" if i["ardisik"] >= 3 else "")
    for k in kayitlar:
        k["neden_ad"] = NEDEN_AD.get(k["neden"], k["neden"])
    return jsonify(kayitlar=kayitlar, sayfalama=sayfa, ipler=ipler,
                   ozet={"basarisiz24": ozet[0], "basarili24": ozet[1], "supheli_ip": sum(1 for i in ipler if i["supheli"])})


# --------------------------------------------------------------------------
# API: denetim kaydi (guvenlik olaylari / islem gecmisi)
# --------------------------------------------------------------------------
@bp.get("/api/guvenlik/olaylar")
@giris_gerekli
def api_denetim():
    bas, bit = tarih_araligi()
    kosullar, degerler = [], []
    tur = request.args.get("tur", "")
    if tur:
        if tur not in DENETIM_TURLERI:
            abort(400, "Geçersiz olay türü.")
        kosullar.append("tur = ?")
        degerler.append(tur)
    for alan in ("ip", "kullanici"):
        q = request.args.get(alan, "").strip()[:64]
        if q:
            kosullar.append(f"COALESCE({alan}, '') LIKE ?")
            degerler.append(f"%{q}%")
    durum = request.args.get("durum", "")
    if durum in ("0", "1"):
        kosullar.append("basarili = ?")
        degerler.append(int(durum))
    if bas is not None:
        kosullar.append("zaman >= ?")
        degerler.append(bas)
    if bit is not None:
        kosullar.append("zaman < ?")
        degerler.append(bit)
    with closing(gdb()) as c:
        kayitlar, sayfa = _sayfali(c, "SELECT id, zaman, tur, aciklama, kullanici, ip, basarili FROM denetim", kosullar, degerler)
    return jsonify(kayitlar=kayitlar, sayfalama=sayfa, turler=DENETIM_TURLERI, saklama_gun=SAKLA_DENETIM)


@bp.get("/api/guvenlik/olaylar/dogrula")
@giris_gerekli
def api_denetim_dogrula():
    return jsonify(denetim_dogrula())


# --------------------------------------------------------------------------
# API: supheli etkinlikler
# --------------------------------------------------------------------------
SUPHELI_DURUM = {"acik": "Açık", "incelendi": "İncelendi", "yoksayildi": "Yok sayıldı"}


@bp.get("/api/guvenlik/supheli")
@giris_gerekli
def api_supheli():
    kosullar, degerler = [], []
    onem = request.args.get("onem", "")
    if onem:
        if onem not in ONEMLER:
            abort(400, "Geçersiz önem derecesi.")
        kosullar.append("onem = ?")
        degerler.append(onem)
    durum = request.args.get("durum", "")
    if durum:
        if durum not in SUPHELI_DURUM:
            abort(400, "Geçersiz durum.")
        kosullar.append("durum = ?")
        degerler.append(durum)
    with closing(gdb()) as c:
        kayitlar, sayfa = _sayfali(c, "SELECT * FROM supheli", kosullar, degerler, sira="son DESC, id DESC")
        dagilim = {r[0]: r[1] for r in c.execute("SELECT onem, COUNT(*) FROM supheli WHERE durum = 'acik' GROUP BY onem")}
    for k in kayitlar:
        k["engelli"] = bool(k["ip"] and engel_bul(k["ip"]))
        k["engellenebilir"] = bool(k["ip"]) and not k["engelli"] and not izinli_mi(k["ip"])
    return jsonify(kayitlar=kayitlar, sayfalama=sayfa, dagilim=dagilim)


@bp.post("/api/guvenlik/supheli/<int:sid>/durum")
@giris_gerekli
def api_supheli_durum(sid):
    durum = json_govde().get("durum")
    if durum not in SUPHELI_DURUM:
        abort(400, "Geçersiz durum.")
    with closing(gdb()) as c, c:
        r = c.execute("SELECT baslik FROM supheli WHERE id = ?", (sid,)).fetchone()
        if r is None:
            abort(404, "Kayıt bulunamadı.")
        c.execute("UPDATE supheli SET durum = ?, inceleme = ?, inceleyen = ? WHERE id = ?", (durum, simdi(), istek_kullanici(), sid))
    denetim("supheli_guncellendi", f"#{sid} {r['baslik']} → {SUPHELI_DURUM[durum]}")
    return jsonify(ok=True, mesaj=f"Kayıt “{SUPHELI_DURUM[durum]}” olarak işaretlendi.")


# --------------------------------------------------------------------------
# API: port izleme (salt okunur)
# --------------------------------------------------------------------------
@bp.get("/api/guvenlik/portlar")
@giris_gerekli
def api_portlar():
    with closing(gdb()) as c:
        beklenen = {(r["proto"], r["port"]): r["aciklama"] for r in c.execute("SELECT * FROM beklenen_portlar")}
        portlar = [dict(r) for r in c.execute("SELECT * FROM portlar WHERE acik = 1 ORDER BY port, proto, adres")]
        degisiklikler = [dict(r) for r in c.execute("SELECT * FROM port_degisiklikleri ORDER BY id DESC LIMIT 60")]
    for p in portlar:
        p["beklenen"] = (p["proto"], p["port"]) in beklenen
        p["beklenen_aciklama"] = beklenen.get((p["proto"], p["port"]))
        p["yerel"] = _yerel_mi(p["adres"])
        p["durum"] = "beklenen" if p["beklenen"] else ("taban" if p["taban"] else "beklenmeyen")
    yetki = hasattr(os, "geteuid") and os.geteuid() != 0 and any(p["pid"] is None for p in portlar)
    return jsonify(portlar=portlar, degisiklikler=degisiklikler, son_tarama=ayar_oku("port_son_tarama", None),
                   yetki_uyari=yetki, beklenen=[{"proto": k[0], "port": k[1], "aciklama": v} for k, v in sorted(beklenen.items())])


@bp.post("/api/guvenlik/portlar/tara")
@giris_gerekli
def api_portlar_tara():
    try:
        sonuc = port_tara(zorla=True)
    except (psutil.Error, OSError) as h:
        abort(400, f"Portlar okunamadı: {h}")
    if sonuc is None:
        abort(409, "Bir tarama zaten sürüyor. Birkaç saniye sonra yenileyin.")
    return jsonify(ok=True, mesaj=f"Tarama tamamlandı: {sonuc['dinleyen']} dinleyen port, {sonuc['degisen']} değişiklik.")


@bp.post("/api/guvenlik/portlar/beklenen")
@giris_gerekli
def api_portlar_beklenen():
    veri = json_govde()
    proto = veri.get("proto")
    try:
        port = int(veri.get("port"))
    except (TypeError, ValueError):
        abort(400, "Port bir tam sayı olmalı.")
    if proto not in ("tcp", "udp") or not 1 <= port <= 65535:
        abort(400, "Protokol tcp/udp, port 1–65535 olmalı.")
    if veri.get("beklenen"):
        aciklama = _metin(veri, "aciklama", 80, "Açıklama", zorunlu=False) or "Onaylandı"
        with closing(gdb()) as c, c:
            c.execute("INSERT OR REPLACE INTO beklenen_portlar VALUES (?, ?, ?, ?)", (proto, port, aciklama, simdi()))
        denetim("ayar_degisti", f"{proto.upper()} {port} beklenen portlara eklendi · {aciklama}")
        alarm_coz("port_degisikligi", f"{proto}:{port}", "Port beklenen olarak işaretlendi", kullanici=istek_kullanici())
        return jsonify(ok=True, mesaj=f"{proto.upper()} {port} beklenen olarak işaretlendi.")
    with closing(gdb()) as c, c:
        c.execute("DELETE FROM beklenen_portlar WHERE proto = ? AND port = ?", (proto, port))
    denetim("ayar_degisti", f"{proto.upper()} {port} beklenen portlardan çıkarıldı")
    return jsonify(ok=True, mesaj=f"{proto.upper()} {port} beklenen listesinden çıkarıldı.")


# --------------------------------------------------------------------------
# API: alarmlar
# --------------------------------------------------------------------------
def kurallar_listesi():
    with closing(gdb()) as c:
        kayitli = {r["kural"]: dict(r) for r in c.execute("SELECT * FROM alarm_kurallari")}
    sonuc = []
    for kural, k in KURALLAR.items():
        r = kayitli.get(kural, {})
        sonuc.append({"kural": kural, "ad": k["ad"], "aciklama": k["aciklama"], "esik_ad": k["esik_ad"], "sure_ad": k["sure_ad"],
                      "etkin": bool(r.get("etkin", 1)), "esik": r.get("esik", k["esik"]), "sure": r.get("sure", k["sure"]),
                      "onem": r.get("onem", k["onem"]), "bekleme": r.get("bekleme", k["bekleme"]),
                      "esik_aralik": k["esik_aralik"]})
    return sonuc


@bp.get("/api/guvenlik/alarmlar")
@giris_gerekli
def api_alarmlar():
    durum = request.args.get("durum", "aktif")
    kosul = ["cozulme IS NULL"] if durum == "aktif" else ["cozulme IS NOT NULL"] if durum == "cozuldu" else []
    with closing(gdb()) as c:
        kayitlar, sayfa = _sayfali(c, "SELECT * FROM alarmlar", kosul, [], sira="COALESCE(cozulme, son_tetik) DESC, id DESC")
        aktif = c.execute("SELECT COUNT(*) FROM alarmlar WHERE cozulme IS NULL").fetchone()[0]
    for k in kayitlar:
        k["kural_ad"] = KURALLAR.get(k["kural"], {}).get("ad", k["kural"])
    return jsonify(kayitlar=kayitlar, sayfalama=sayfa, kurallar=kurallar_listesi(), aktif_sayisi=aktif)


@bp.put("/api/guvenlik/alarmlar/kurallar")
@giris_gerekli
def api_alarm_kurallari():
    gelen = json_govde().get("kurallar")
    if not isinstance(gelen, list) or not gelen:
        abort(400, "Kural listesi bekleniyor.")
    yeniler = []
    for g in gelen:
        if not isinstance(g, dict) or g.get("kural") not in KURALLAR:
            abort(400, "Bilinmeyen alarm kuralı.")
        k = KURALLAR[g["kural"]]
        try:
            esik = float(g["esik"]) if k["esik_ad"] else None
            sure = int(g["sure"]) if k["sure_ad"] else None
            bekleme = int(g["bekleme"])
        except (TypeError, ValueError, KeyError):
            abort(400, f"{k['ad']}: değerler sayı olmalı.")
        if esik is not None and not k["esik_aralik"][0] <= esik <= k["esik_aralik"][1]:
            abort(400, f"{k['ad']}: eşik {k['esik_aralik'][0]}–{k['esik_aralik'][1]} arasında olmalı.")
        if sure is not None and not 0 <= sure <= 1440:
            abort(400, f"{k['ad']}: süre 0–1440 dakika arasında olmalı.")
        if g["kural"] in ("cpu", "ram", "yuk", "basarisiz_giris", "supheli_etkinlik") and sure is not None and sure < 1:
            abort(400, f"{k['ad']}: süre en az 1 dakika olmalı.")
        if not 0 <= bekleme <= 1440:
            abort(400, f"{k['ad']}: tekrar bekleme süresi 0–1440 dakika olmalı.")
        if g.get("onem") not in ONEMLER:
            abort(400, f"{k['ad']}: geçersiz önem derecesi.")
        yeniler.append((g["kural"], int(bool(g.get("etkin"))), esik, sure, g["onem"], bekleme))
    eski = {k["kural"]: k for k in kurallar_listesi()}
    degisen = []
    with closing(gdb()) as c, c:
        for kural, etkin, esik, sure, onem, bekleme in yeniler:
            e = eski[kural]
            if (e["etkin"], e["esik"], e["sure"], e["onem"], e["bekleme"]) != (bool(etkin), esik, sure, onem, bekleme):
                degisen.append(f"{KURALLAR[kural]['ad']}: {'açık' if etkin else 'kapalı'}"
                               + (f", eşik {esik:g}" if esik is not None else "") + (f", süre {sure}" if sure is not None else "")
                               + f", önem {ONEM_AD[onem]}, bekleme {bekleme} dk")
            c.execute("INSERT OR REPLACE INTO alarm_kurallari (kural, etkin, esik, sure, onem, bekleme) VALUES (?, ?, ?, ?, ?, ?)",
                      (kural, etkin, esik, sure, onem, bekleme))
    if degisen:
        denetim("ayar_degisti", "Alarm eşikleri güncellendi · " + " | ".join(degisen))
    return jsonify(ok=True, mesaj="Alarm eşikleri kaydedildi." if degisen else "Değişiklik yok.")


@bp.post("/api/guvenlik/alarmlar/<int:aid>/coz")
@giris_gerekli
def api_alarm_coz(aid):
    an = simdi()
    with _alarm_kilidi, closing(gdb()) as c, c:
        r = c.execute("SELECT baslik, cozulme FROM alarmlar WHERE id = ?", (aid,)).fetchone()
        if r is None:
            abort(404, "Alarm bulunamadı.")
        if r["cozulme"] is not None:
            abort(409, "Bu alarm zaten çözülmüş.")
        c.execute("UPDATE alarmlar SET cozulme = ?, cozum = ? WHERE id = ?", (an, f"Elle çözüldü ({istek_kullanici()})", aid))
    denetim("alarm_cozuldu", f"#{aid} {r['baslik']} · elle çözüldü")
    return jsonify(ok=True, mesaj="Alarm çözüldü olarak işaretlendi.")


# --------------------------------------------------------------------------
# API: yedekleme
# --------------------------------------------------------------------------
@bp.get("/api/guvenlik/yedekler")
@giris_gerekli
def api_yedekler():
    with closing(gdb()) as c:
        kayitlar, sayfa = _sayfali(c, "SELECT * FROM yedekler", [], [])
    for k in kayitlar:
        yol = _guvenli_yedek_yolu(k["dizin"] or "", k["dosya"] or "")
        k["mevcut"] = bool(yol and os.path.isfile(yol)) and not k["silindi"]
        k.pop("dizin", None)
    durum = _yedek_durumu()
    try:
        bos = shutil.disk_usage(yedek_dizini() if os.path.isdir(yedek_dizini()) else _ayar["data_dir"]).free
    except OSError:
        bos = None
    return jsonify(kayitlar=kayitlar, sayfalama=sayfa, dizin=yedek_dizini(), bos_alan=bos, **durum)


@bp.put("/api/guvenlik/yedekler/plan")
@giris_gerekli
def api_yedek_plan():
    veri = json_govde()
    siklik = veri.get("siklik")
    if siklik not in ("kapali", "gunluk", "haftalik"):
        abort(400, "Sıklık kapalı, günlük ya da haftalık olmalı.")
    saat = str(veri.get("saat", ""))
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", saat):
        abort(400, "Saat SS:DD biçiminde olmalı (örn. 03:30).")
    try:
        gun, adet, gun_sakla = int(veri.get("gun", 0)), int(veri.get("saklama_adet")), int(veri.get("saklama_gun"))
    except (TypeError, ValueError):
        abort(400, "Değerler sayı olmalı.")
    if not 0 <= gun <= 6 or not 1 <= adet <= 365 or not 0 <= gun_sakla <= 3650:
        abort(400, "Gün 0–6, saklanacak yedek sayısı 1–365, saklama süresi 0–3650 gün olmalı.")
    plan = {"siklik": siklik, "saat": saat, "gun": gun, "saklama_adet": adet, "saklama_gun": gun_sakla}
    ayar_yaz("yedek_plani", plan)
    onceki, _ = _plan_zamanlari(plan)
    if onceki is not None:
        ayar_yaz("yedek_son_slot", onceki)   # yeni plan bir sonraki zamandan itibaren gecerli
    gunler = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
    aciklama = {"kapali": "kapalı", "gunluk": f"her gün {saat}", "haftalik": f"her {gunler[gun]} {saat}"}[siklik]
    denetim("ayar_degisti", f"Yedekleme planı: {aciklama} · en fazla {adet} yedek, {gun_sakla} gün saklama")
    _guvenli(eski_yedekleri_temizle)
    return jsonify(ok=True, mesaj="Yedekleme planı kaydedildi.")


@bp.post("/api/guvenlik/yedekler/baslat")
@giris_gerekli
def api_yedek_baslat():
    if not yedek_arkada_baslat("manuel", istek_kullanici(), istek_ip() or ""):
        abort(409, "Şu anda çalışan bir yedekleme var. Bitince yeniden deneyin.")
    return jsonify(ok=True, mesaj="Yedekleme başlatıldı. Birkaç saniye içinde geçmişte görünecek."), 202


@bp.get("/api/guvenlik/yedekler/<int:yid>/indir")
@giris_gerekli
def api_yedek_indir(yid):
    with closing(gdb()) as c:
        r = c.execute("SELECT * FROM yedekler WHERE id = ? AND durum = 'basarili' AND silindi = 0", (yid,)).fetchone()
    yol = _guvenli_yedek_yolu(r["dizin"], r["dosya"]) if r else None
    if not yol or not os.path.isfile(yol):
        abort(404, "Yedek dosyası bulunamadı.")
    denetim("yedek_indirildi", f"Yedek #{yid} ({r['dosya']}) indirildi")
    return send_file(yol, as_attachment=True, download_name=r["dosya"], mimetype="application/zip", max_age=0)
