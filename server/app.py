"""Arslan Web - tarayicida calisan altyapi izleme konsolu (Flask + JSON API).

Izleme motoru (paralel kontrol, dogrulama esigi, kesinti dosyalari), erisilebilirlik raporu,
bakim notlari ve olay gunlugu bu dosyada. Arayuz static/ altindaki tek sayfalik
uygulamadir; sunucu yalnizca giris sayfasini, uygulama iskeletini ve JSON API'yi sunar.
"""
import csv
import hmac
import io
import json
import ipaddress
import os
import re
import secrets
import socket
import sqlite3
import ssl
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from functools import wraps
from urllib.parse import urlparse

import psutil
import requests
import urllib3
from flask import Flask, Response, abort, jsonify, redirect, render_template, request, session, url_for
from flask_compress import Compress
from werkzeug.exceptions import HTTPException

import ag_merkezi
import coklu_sunucu
import guvenlik
import hesap
import log_merkezi
import oturum_analiz
import saglik as saglik_merkezi

app = Flask(__name__)
app.secret_key = os.environ["SECRET_KEY"]

HTTPS_ONLY = os.getenv("HTTPS_ONLY", "0") == "1"
app.config.update(
    SESSION_COOKIE_SECURE=HTTPS_ONLY,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=hesap.OTURUM_SAAT),
    MAX_CONTENT_LENGTH=64 * 1024,
    TEMPLATES_AUTO_RELOAD=False,
    JSON_AS_ASCII=False,
)
app.config.update(COMPRESS_ALGORITHM=["br", "gzip"], COMPRESS_MIN_SIZE=400)
Compress(app)

if os.getenv("TRUST_PROXY") == "1":
    # Caddy / nginx arkasinda: gercek istemci IP'si ve https semasi icin.
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

DATA_DIR = os.getenv("DATA_DIR") or os.path.join(app.root_path, "data")
os.makedirs(DATA_DIR, exist_ok=True)
DB_NAME = os.path.join(DATA_DIR, "envanter.db")

ADMIN_USER = os.getenv("ADMIN_USER", "admin")
ADMIN_PASS = os.environ["ADMIN_PASS"]

KONTROL_ARALIGI = int(os.getenv("KONTROL_ARALIGI", "15"))   # saniye
KONTROL_ISCI = int(os.getenv("KONTROL_ISCI", "8"))          # es zamanli kontrol
OLCUM_SAKLAMA_GUN = int(os.getenv("OLCUM_SAKLAMA_GUN", "7"))
SURUM = "web-1.4"

TSI = timezone(timedelta(hours=3))  # Turkiye saati (UTC+3, yaz saati yok)
STATIK_SURUM = str(int(time.time()))
BASLANGIC = time.time()


# --------------------------------------------------------------------------
# Yardimcilar
# --------------------------------------------------------------------------
def simdi_tsi():
    return datetime.now(TSI)


def db():
    conn = sqlite3.connect(DB_NAME, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def api_istegi():
    return request.path.startswith(("/api/", "/ajan/"))


def giris_gerekli(gorunum):
    @wraps(gorunum)
    def sarmal(*args, **kwargs):
        if not session.get("giris"):
            if api_istegi():
                return jsonify({"hata": "Oturum süresi doldu. Yeniden giriş yapın."}), 401
            return redirect(url_for("login"))
        return gorunum(*args, **kwargs)
    return sarmal


def csrf_jetonu():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


@app.before_request
def csrf_kontrolu():
    if request.path == "/ajan/rapor":
        return   # izleme ajani: oturum cerezi yok; her rapor sunucuya ozel jetonla dogrulanir (coklu_sunucu.py)
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        beklenen = session.get("csrf")
        gelen = request.form.get("csrf") or request.headers.get("X-CSRF-Token", "")
        if not beklenen or not hmac.compare_digest(beklenen.encode(), gelen.encode()):
            abort(400, "Oturum doğrulaması başarısız. Sayfayı yenileyip tekrar deneyin.")


@app.after_request
def guvenlik_basliklari(yanit_):
    yanit_.headers.setdefault("X-Content-Type-Options", "nosniff")
    yanit_.headers.setdefault("X-Frame-Options", "DENY")
    yanit_.headers.setdefault("Referrer-Policy", "same-origin")
    yanit_.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
        "base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
    )
    if request.endpoint == "static":
        if request.args.get("v"):
            yanit_.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif request.endpoint != "saglik":
        yanit_.headers["Cache-Control"] = "no-store"
    return yanit_


VARSAYILAN_HATALAR = {
    404: "Aradığınız sayfa bulunamadı.",
    405: "Bu işlem desteklenmiyor.",
    413: "Gönderilen veri çok büyük.",
}


@app.errorhandler(HTTPException)
def http_hatasi(hata):
    kod = hata.code or 500
    mesaj = VARSAYILAN_HATALAR.get(kod)
    if mesaj is None:
        aciklama = hata.description or ""
        mesaj = aciklama if kod in (400, 404, 409, 429) and not aciklama.startswith("The ") \
            else "İşlem tamamlanamadı."
    if api_istegi():
        return jsonify({"hata": mesaj}), kod
    return render_template("hata.html", kod=kod, mesaj=mesaj), kod


@app.errorhandler(Exception)
def beklenmeyen_hata(hata):
    app.logger.exception("Beklenmeyen hata")
    mesaj = "Sunucuda beklenmeyen bir hata oluştu. Biraz sonra tekrar deneyin."
    if api_istegi():
        return jsonify({"hata": mesaj}), 500
    return render_template("hata.html", kod=500, mesaj=mesaj), 500


def json_govde():
    veri = request.get_json(silent=True)
    if not isinstance(veri, dict):
        abort(400, "Geçersiz istek gövdesi.")
    return veri


def metin_al(veri, anahtar, en_cok, ad):
    deger = veri.get(anahtar)
    if not isinstance(deger, str) or not 1 <= len(deger.strip()) <= en_cok:
        abort(400, f"{ad} 1–{en_cok} karakter olmalı.")
    return deger.strip()


# --------------------------------------------------------------------------
# Veri tabani
# --------------------------------------------------------------------------
def kolon_ekle(conn, tablo, kolon, tanim):
    mevcut = [r[1] for r in conn.execute(f"PRAGMA table_info({tablo})")]
    if kolon not in mevcut:
        conn.execute(f"ALTER TABLE {tablo} ADD COLUMN {kolon} {tanim}")


def init_db():
    conn = sqlite3.connect(DB_NAME, timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    tablolar = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "mobil_uyarilar" in tablolar and "uyarilar" not in tablolar:
        conn.execute("ALTER TABLE mobil_uyarilar RENAME TO uyarilar")   # eski surumden gelen veritabani
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS sunucular (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sunucu_adi TEXT NOT NULL,
            ip_adresi TEXT NOT NULL,
            port INTEGER DEFAULT 80,
            durum TEXT DEFAULT 'Bilinmiyor',
            gecikme INTEGER DEFAULT 0,
            son_kontrol TEXT,
            toplam_kontrol INTEGER DEFAULT 0,
            basarili_kontrol INTEGER DEFAULT 0,
            ssl_gun INTEGER DEFAULT -1
        );
        CREATE TABLE IF NOT EXISTS loglar (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            islem TEXT NOT NULL,
            tarih TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS uyarilar (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            baslik TEXT NOT NULL, ayrinti TEXT NOT NULL, zaman TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS bakim_notlari (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sunucu_id INTEGER NOT NULL,
            sunucu_adi TEXT NOT NULL,
            adres TEXT NOT NULL,
            port INTEGER NOT NULL,
            not_metni TEXT NOT NULL,
            kayit_zamani TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS bakim_notlari_sunucu ON bakim_notlari (sunucu_id, id);
        CREATE TABLE IF NOT EXISTS kesintiler (
            id INTEGER PRIMARY KEY, hedef INTEGER NOT NULL, ad TEXT NOT NULL,
            adres TEXT NOT NULL, port INTEGER NOT NULL, bas INTEGER NOT NULL,
            mudahale INTEGER, son INTEGER, sonuc TEXT
        );
        CREATE UNIQUE INDEX IF NOT EXISTS acik_kesinti ON kesintiler(hedef) WHERE son IS NULL;
        CREATE TABLE IF NOT EXISTS kesinti_notu (not_id INTEGER PRIMARY KEY, olay INTEGER NOT NULL);
        CREATE INDEX IF NOT EXISTS olay_notlari ON kesinti_notu(olay);
        CREATE TABLE IF NOT EXISTS gozlem (
            id INTEGER PRIMARY KEY, hedef INTEGER NOT NULL, ad TEXT NOT NULL,
            aktif INTEGER NOT NULL, bas INTEGER NOT NULL, son INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS gozlem_hedef ON gozlem(hedef,id);
        CREATE TABLE IF NOT EXISTS olcum (
            id INTEGER PRIMARY KEY AUTOINCREMENT, hedef INTEGER NOT NULL, an INTEGER NOT NULL,
            ok INTEGER NOT NULL, gecikme INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS olcum_hedef ON olcum(hedef, id);
        CREATE INDEX IF NOT EXISTS olcum_an ON olcum(an);
    """)
    kolon_ekle(conn, "sunucular", "toplam_kontrol", "INTEGER DEFAULT 0")
    kolon_ekle(conn, "sunucular", "basarili_kontrol", "INTEGER DEFAULT 0")
    kolon_ekle(conn, "sunucular", "ssl_gun", "INTEGER DEFAULT -1")
    kolon_ekle(conn, "sunucular", "ardisik_hata", "INTEGER DEFAULT 0")
    kolon_ekle(conn, "sunucular", "ayrinti", "TEXT")
    kolon_ekle(conn, "sunucular", "asamalar", "TEXT")
    kolon_ekle(conn, "uyarilar", "olay_id", "INTEGER")
    kolon_ekle(conn, "kesintiler", "neden", "TEXT")
    conn.commit()
    conn.close()


def log_ekle(mesaj):
    with closing(db()) as conn, conn:
        conn.execute("INSERT INTO loglar (islem, tarih) VALUES (?, ?)",
                     (mesaj, simdi_tsi().strftime("%Y-%m-%d %H:%M:%S")))


# --------------------------------------------------------------------------
# Hedef dogrulama ve kontrol
# --------------------------------------------------------------------------
def hedefi_temizle(hedef):
    hedef = hedef.strip()
    if not hedef:
        return ""
    try:
        return str(ipaddress.ip_address(hedef))
    except ValueError:
        pass
    try:
        parsed = urlparse(hedef if "://" in hedef else "//" + hedef)
        if parsed.scheme not in ("", "http", "https") or parsed.username is not None:
            return ""
        if parsed.port is not None and parsed.port == 0:
            return ""
        return parsed.hostname or ""
    except ValueError:
        return ""


def hedef_dogrula(veri):
    """JSON govdesinden (ad, adres, port) cikarir; gecersizse 400 verir."""
    ad = metin_al(veri, "ad", 80, "Ad")
    adres = hedefi_temizle(str(veri.get("adres", "")))
    try:
        port = int(veri.get("port", 443))
    except (TypeError, ValueError):
        abort(400, "Port bir tam sayı olmalı.")
    if not adres or any(c.isspace() for c in adres):
        abort(400, "Geçerli bir IP adresi veya alan adı girin.")
    if not 1 <= port <= 65535:
        abort(400, "Port 1 ile 65535 arasında olmalı.")
    return ad, adres, port


SSL_YOK = -1          # sertifika okunamadi / bu port icin SSL kontrolu yapilmaz
SSL_DOGRULANAMADI = -2  # HTTPS var ama sertifika gecersiz (suresi dolmus, alan adi uyusmuyor, zincir eksik)


def ssl_kalan_gun_hesapla(hedef, port=443):
    """Sertifikanin bitisine kalan gun. Izlenen port 80 ise (web sitesi) HTTPS sertifikasi 443'ten okunur."""
    if port not in (80, 443):
        return SSL_YOK
    try:
        context = ssl.create_default_context()
        with socket.create_connection((hedef, 443), timeout=4.0) as sock:
            with context.wrap_socket(sock, server_hostname=hedef) as ssock:
                bitis = ssl.cert_time_to_seconds(ssock.getpeercert()["notAfter"])
                return max(0, int((bitis - time.time()) // 86400))
    except ssl.SSLCertVerificationError:
        return SSL_DOGRULANAMADI
    except Exception:
        return SSL_YOK


HATA_ESIGI = max(1, int(os.getenv("HATA_ESIGI", "2")))   # kesinti ilan etmek icin ust uste basarisiz kontrol
DENEME_SAYISI = 2                                          # tek kontrol icinde yeniden deneme
# Zaman asimlari OLCUM ARALIGINDAN (KONTROL_ARALIGI) bagimsizdir: aralik kontrollerin ne siklikla baslatildigini,
# zaman asimi tek bir kontrolun en fazla ne kadar bekleyecegini belirler.
BAGLANTI_ZAMAN_ASIMI = float(os.getenv("OLCUM_BAGLANTI_ZAMAN_ASIMI", "5"))   # TCP baglantisi ve TLS el sikismasi (sn)
YANIT_ZAMAN_ASIMI = float(os.getenv("OLCUM_YANIT_ZAMAN_ASIMI", "10"))        # istekten ilk yanit baytina (sn)
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

TARAYICI_BASLIGI = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


def baglanti_nedeni(hata):
    """Hata ne oldugunu insanin anlayacagi bir cumleye cevirir (panelde ve bildirimde gorunur)."""
    if isinstance(hata, (requests.exceptions.Timeout, socket.timeout, TimeoutError)):
        return "Zaman aşımı (site geç yanıt veriyor ya da bu sunucunun IP'sini engelliyor)"
    mesaj = str(hata).lower()
    if "refused" in mesaj:
        return "Bağlantı reddedildi (servis kapalı olabilir)"
    if any(k in mesaj for k in ("reset", "aborted", "remotedisconnected", "closed connection")):
        return "Bağlantı kesildi (site bu sunucunun IP'sini engelliyor olabilir)"
    if any(k in mesaj for k in ("name or service", "nodename", "getaddrinfo")):
        return "DNS çözülemedi"
    if "unreachable" in mesaj:
        return "Ağa ulaşılamıyor"
    return "Bağlantı kurulamadı"


def http_sonucu(kod, gecikme, ssl_gun):
    if kod < 400:
        return "Calisiyor", gecikme, ssl_gun, ""
    if kod < 500:
        # 401/403/404/429...: sunucu cevap veriyor, yani ayakta (genelde giris istiyor ya da bot korumasi var)
        return "Calisiyor", gecikme, ssl_gun, f"HTTP {kod}: site yanıt veriyor"
    return f"Hata ({kod})", gecikme, ssl_gun, f"HTTP {kod} sunucu hatası"


def _ms(sn):
    """Saniyeyi ms'ye cevirir; 10 ms altinda bir ondalik (yerel hedefler 0 ms gorunmesin), ustunde tam sayi."""
    ms = sn * 1000
    return round(ms, 1) if ms < 10 else int(round(ms))


def _tcp_baglan(adresler):
    """Ilk BASARILI TCP baglantisini kurar: (soket, tcp_sn). Basarisiz adres denemeleri gecikmeye eklenmez."""
    son = None
    for aile, tur, proto, _, sa in adresler[:4]:
        s = socket.socket(aile, tur, proto)
        s.settimeout(BAGLANTI_ZAMAN_ASIMI)
        t = time.perf_counter()
        try:
            s.connect(sa)
        except OSError as hata:
            s.close()
            son = hata
            continue
        return s, time.perf_counter() - t
    raise son or OSError("Bağlantı kurulamadı")


_tls_baglamlari = {}


def _tls_baglami(dogrula):
    """Onbellekli TLS baglami: CA deposunu her kontrolde yeniden yuklemek hem yavas hem baglanti bosken sure harcar."""
    if dogrula not in _tls_baglamlari:
        ctx = ssl.create_default_context()
        if not dogrula:
            ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        _tls_baglamlari[dogrula] = ctx
    return _tls_baglamlari[dogrula]


def _tls_baglan(s, hedef, dogrula):
    ctx = _tls_baglami(dogrula)
    t = time.perf_counter()
    ss = ctx.wrap_socket(s, server_hostname=hedef)
    return ss, time.perf_counter() - t


def _sertifika_gun(ss):
    try:
        return max(0, int((ssl.cert_time_to_seconds(ss.getpeercert()["notAfter"]) - time.time()) // 86400))
    except (KeyError, ValueError, TypeError):
        return SSL_YOK


def tek_kontrol(hedef, port):
    """(durum, gecikme_ms, ssl_gun, ayrinti, asamalar) dondurur.

    Her asama time.perf_counter() ile (monoton, yuksek cozunurluklu) AYRI olculur ve ayni baglanti uzerinde yapilir:
      dns   : adres cozumleme (gecikmeye DAHIL DEGIL; onbellege bagli oldugu icin ayri gosterilir)
      tcp   : TCP el sikismasi        tls : TLS el sikismasi (yalniz 443)
      yanit : istek gonderildikten sonra ilk yanit baytina kadar (sunucu islem suresi + ag)
    Gecikme = tcp + tls + yanit. Ek sertifika baglantisi, yonlendirme takibi, yeniden deneme ya da bekleme sureleri
    gecikmeye girmez. Basarisiz/zaman asimina ugrayan olcumde gecikme 0'dir ve basarili sayilmaz."""
    pc = time.perf_counter
    a = {"dns": None, "tcp": None, "tls": None, "yanit": None}
    try:
        ip_hedef = bool(ipaddress.ip_address(hedef))
    except ValueError:
        ip_hedef = False
    t = pc()
    try:
        adresler = socket.getaddrinfo(hedef, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError, ValueError):
        return "Erisilemiyor (DNS Hatasi)", 0, -1, "DNS çözülemedi", a
    if not ip_hedef:
        a["dns"] = _ms(pc() - t)

    asama, s, ssl_gun = "TCP bağlantısı", None, SSL_YOK
    try:
        s, tcp = _tcp_baglan(adresler)
        a["tcp"], toplam = _ms(tcp), tcp
        if port not in (80, 443):
            return "Calisiyor", _ms(toplam), SSL_YOK, "", a
        if port == 443:
            asama = "TLS el sıkışması"
            try:
                s, tls = _tls_baglan(s, hedef, True)
                ssl_gun = _sertifika_gun(s)
            except ssl.SSLCertVerificationError:
                # Tarayicilarin tolere ettigi zincir sorunlari: site yanit veriyorsa kesinti sayilmaz, uyari olarak not edilir.
                s.close()
                s, tcp = _tcp_baglan(adresler)
                a["tcp"], toplam = _ms(tcp), tcp
                s, tls = _tls_baglan(s, hedef, False)
                ssl_gun = SSL_DOGRULANAMADI
            a["tls"] = _ms(tls)
            toplam += tls
        asama = "sunucu yanıtı"
        s.settimeout(YANIT_ZAMAN_ASIMI)
        adres = f"[{hedef}]" if ":" in hedef else hedef
        istek = (f"GET / HTTP/1.1\r\nHost: {adres}\r\nUser-Agent: {TARAYICI_BASLIGI['User-Agent']}\r\n"
                 f"Accept: {TARAYICI_BASLIGI['Accept']}\r\nAccept-Encoding: identity\r\nConnection: close\r\n\r\n").encode()
        t = pc()
        s.sendall(istek)
        tampon = s.recv(2048)                      # ilk yanit baytinin geldigi an
        yanit = pc() - t
        while b"\r\n" not in tampon and len(tampon) < 8192:
            parca = s.recv(2048)
            if not parca:
                break
            tampon += parca
        a["yanit"], toplam = _ms(yanit), toplam + yanit
    except (OSError, ssl.SSLError, ValueError) as hata:
        nedeni = baglanti_nedeni(hata)
        return "Erisilemiyor", 0, ssl_gun if ssl_gun >= 0 else -1, f"{nedeni} · aşama: {asama}", a
    finally:
        if s is not None:
            s.close()
    kod = re.match(rb"HTTP/\d(?:\.\d)? (\d{3})", tampon)
    if not kod:
        return "Erisilemiyor", 0, ssl_gun if ssl_gun >= 0 else -1, "Geçersiz HTTP yanıtı (aşama: sunucu yanıtı)", a
    if port == 80:
        ssl_gun = ssl_kalan_gun_hesapla(hedef, port)   # HTTPS sertifikasi ayrica okunur; gecikmeye EKLENMEZ
    durum, gecikme, ssl_gun, ayrinti = http_sonucu(int(kod.group(1)), _ms(toplam), ssl_gun)
    if ssl_gun == SSL_DOGRULANAMADI and durum == "Calisiyor":
        ayrinti = "SSL sertifikası doğrulanamadı (site yanıt veriyor)" + (f" · {ayrinti}" if ayrinti else "")
    return durum, gecikme, ssl_gun, ayrinti, a


def ping_server(hedef, port):
    """(durum, gecikme_ms, ssl_gun, ayrinti, asamalar). Basarisiz olursa bir kez daha dener; bekleme gecikmeye girmez
    (her deneme kendi sayacini baslatir)."""
    hedef = hedefi_temizle(hedef or "")
    bos = {"dns": None, "tcp": None, "tls": None, "yanit": None}
    if not hedef or not isinstance(port, int) or not 1 <= port <= 65535:
        return "Erisilemiyor (Gecersiz hedef)", 0, -1, "Geçersiz adres veya port", bos
    sonuc = None
    for deneme in range(DENEME_SAYISI):
        sonuc = tek_kontrol(hedef, port)
        if sonuc[0] == "Calisiyor":
            return sonuc
        if deneme + 1 < DENEME_SAYISI:
            time.sleep(1.5)
    return sonuc


# --------------------------------------------------------------------------
# Gozlem / kesinti mantigi
# --------------------------------------------------------------------------
def gozlem_kaydet(conn, hedef, ad, adres, port, aktif, an, neden=None):
    once = conn.execute("SELECT id, aktif, son FROM gozlem WHERE hedef=? ORDER BY id DESC LIMIT 1",
                        (hedef,)).fetchone()
    surekli = once and once[1] >= 0 and 0 <= an - once[2] <= 60
    if surekli:
        conn.execute("UPDATE gozlem SET son=? WHERE id=?", (an, once[0]))
    if not surekli or once[1] != aktif:
        conn.execute("INSERT INTO gozlem(hedef,ad,aktif,bas,son) VALUES(?,?,?,?,?)",
                     (hedef, ad, aktif, an, an))
    olay = conn.execute("SELECT id FROM kesintiler WHERE hedef=? AND son IS NULL", (hedef,)).fetchone()
    if aktif and olay:
        conn.execute("UPDATE kesintiler SET son=?, sonuc='Servis geri geldi' WHERE id=?", (an, olay[0]))
    elif not aktif and not olay:
        return conn.execute("INSERT INTO kesintiler(hedef,ad,adres,port,bas,neden) VALUES(?,?,?,?,?,?)",
                            (hedef, ad, adres, port, an, neden)).lastrowid
    return olay[0] if aktif and olay else None


def izlemeyi_bitir(conn, hedef, an):
    conn.execute("UPDATE kesintiler SET son=?, sonuc='İzleme sonlandırıldı' WHERE hedef=? AND son IS NULL",
                 (an, hedef))
    conn.execute("""INSERT INTO gozlem(hedef,ad,aktif,bas,son)
                    SELECT id,sunucu_adi,-1,?,? FROM sunucular WHERE id=?""", (an, an, hedef))


def olay_uyarisi(conn, olay_id, ad, hedef, port, durum, gecikme, tarih, neden=None):
    """Kesinti/kurtarma olayini gunluge ve uyari akisina yazar (tarayici bildirimleri bu akistan beslenir)."""
    if durum == "Calisiyor":
        gunluk = f"KURTARILDI: {ad} -> {durum} ({gecikme} ms)"
    else:
        gunluk = f"KESINTI: {ad} -> {neden or durum}"
    conn.execute("INSERT INTO loglar (islem, tarih) VALUES (?, ?)", (gunluk, tarih))
    baslik = f"{'Servis geri geldi' if durum == 'Calisiyor' else 'Servis kesintisi'} · {ad}"
    ayrinti = f"{hedef}:{port} · {durum if durum == 'Calisiyor' else (neden or durum)}"
    zaman = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return conn.execute(
        "INSERT INTO uyarilar (baslik, ayrinti, zaman, olay_id) VALUES (?, ?, ?, ?)",
        (baslik, ayrinti, zaman, olay_id),
    ).lastrowid


def kontrol_et(s_id, hedef, port, manuel=False):
    """Hedefi kontrol eder. (ad, durum, gecikme, dogrulaniyor, ayrinti) dondurur.

    Yanlis alarmi onlemek icin ayakta olan bir hedefin ilk basarisiz kontrolu kesinti sayilmaz:
    HATA_ESIGI kadar ust uste basarisiz kontrol olursa kesinti dosyasi acilir."""
    durum, gecikme, ssl_gun, ayrinti, asamalar = ping_server(hedef, port)
    simdi = simdi_tsi()
    tarih = simdi.strftime("%Y-%m-%d %H:%M:%S")
    saat = simdi.strftime("%H:%M:%S")
    dogrulaniyor = False
    with closing(db()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        kayit = conn.execute("""
            SELECT sunucu_adi, durum, COALESCE(ardisik_hata, 0) FROM sunucular
            WHERE id = ? AND ip_adresi = ? AND port = ?
        """, (s_id, hedef, port)).fetchone()
        if kayit is None:
            return None
        ad, eski_durum, ardisik = kayit
        ayakta = durum == "Calisiyor"
        yeni_ardisik = 0 if ayakta else ardisik + 1
        an = int(time.time())
        conn.execute("INSERT INTO olcum (hedef, an, ok, gecikme) VALUES (?, ?, ?, ?)",
                     (s_id, an, int(ayakta), gecikme if ayakta else 0))

        if not ayakta and yeni_ardisik < HATA_ESIGI and eski_durum in ("Calisiyor", "Bilinmiyor"):
            dogrulaniyor = True
            if eski_durum == "Calisiyor":
                gozlem_kaydet(conn, s_id, ad, hedef, port, 1, an)   # olcum surekliligi bozulmasin
            conn.execute("UPDATE sunucular SET ardisik_hata = ?, ayrinti = ?, son_kontrol = ? WHERE id = ?",
                         (yeni_ardisik, ayrinti, saat, s_id))
            if manuel:
                conn.execute("INSERT INTO loglar (islem, tarih) VALUES (?, ?)",
                             (f"Manuel test: {ad} -> başarısız, doğrulanıyor ({ayrinti})", tarih))
        else:
            olay_id = gozlem_kaydet(conn, s_id, ad, hedef, port, int(ayakta), an, None if ayakta else ayrinti)
            conn.execute("""
                UPDATE sunucular SET durum = ?, gecikme = ?, son_kontrol = ?, ssl_gun = ?,
                    ardisik_hata = ?, ayrinti = ?, asamalar = ?,
                    toplam_kontrol = COALESCE(toplam_kontrol, 0) + 1,
                    basarili_kontrol = COALESCE(basarili_kontrol, 0) + ?
                WHERE id = ?
            """, (durum, gecikme, saat, ssl_gun, yeni_ardisik, ayrinti, json.dumps(asamalar), int(ayakta), s_id))
            if manuel:
                conn.execute("INSERT INTO loglar (islem, tarih) VALUES (?, ?)",
                             (f"Manuel test: {ad} -> {durum} ({gecikme} ms)", tarih))
            if olay_id is not None:
                olay_uyarisi(conn, olay_id, ad, hedef, port, durum, gecikme, tarih, ayrinti)
    return ad, durum, gecikme, dogrulaniyor, ayrinti


def kayitli_hedefler():
    with closing(db()) as conn:
        return [tuple(r) for r in conn.execute("SELECT id, ip_adresi, port FROM sunucular").fetchall()]


# Kontroller bir havuzda paralel calisir: yavas ya da kapali bir hedef digerlerinin
# kontrolunu geciktirmez ve her hedefin olcum araligi duzenli kalir.
_havuz = ThreadPoolExecutor(max_workers=KONTROL_ISCI, thread_name_prefix="kontrol")
_calisan = set()
_kilit = threading.Lock()


def kontrolu_planla(s_id, hedef, port):
    with _kilit:
        if s_id in _calisan:
            return False
        _calisan.add(s_id)

    def is_():
        try:
            kontrol_et(s_id, hedef, port)
        except Exception:
            app.logger.exception("Hedef kontrol edilemedi (ID %s)", s_id)
        finally:
            with _kilit:
                _calisan.discard(s_id)

    _havuz.submit(is_)
    return True


def eski_olcumleri_sil():
    sinir = int(time.time()) - OLCUM_SAKLAMA_GUN * 86400
    with closing(db()) as conn, conn:
        conn.execute("DELETE FROM olcum WHERE an < ?", (sinir,))


def otomatik_kontrol_dongusu():
    son_temizlik = 0.0
    while True:
        try:
            for s_id, hedef, port in kayitli_hedefler():
                kontrolu_planla(s_id, hedef, port)
            if time.time() - son_temizlik > 3600:
                eski_olcumleri_sil()
                son_temizlik = time.time()
        except Exception:
            app.logger.exception("Otomatik tarama hatasi")
        time.sleep(KONTROL_ARALIGI)


# --------------------------------------------------------------------------
# Oturum ve sayfalar
# --------------------------------------------------------------------------
_giris_hatalari = {}
_giris_kilidi = threading.Lock()
GIRIS_HAKKI = 5
GIRIS_PENCERESI = 600  # saniye


def giris_engeli(ip):
    simdi = time.time()
    with _giris_kilidi:
        denemeler = [t for t in _giris_hatalari.get(ip, []) if simdi - t < GIRIS_PENCERESI]
        _giris_hatalari[ip] = denemeler
        if len(denemeler) >= GIRIS_HAKKI:
            return int(GIRIS_PENCERESI - (simdi - denemeler[0])) // 60 + 1
    return 0


def giris_hatasi_kaydet(ip):
    with _giris_kilidi:
        _giris_hatalari.setdefault(ip, []).append(time.time())


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("giris") and request.method == "GET":
        return redirect(url_for("uygulama"))
    hata = None
    if request.method == "POST":
        ip = guvenlik.istek_ip() or request.remote_addr or "?"
        bekleme = giris_engeli(ip)
        if bekleme:
            guvenlik.giris_kaydet(ip, request.form.get("kullanici", ""), False, "gecici_kilit")
            return render_template("login.html", csrf=csrf_jetonu(),
                                   hata=f"Çok fazla hatalı deneme. Yaklaşık {bekleme} dakika sonra tekrar deneyin."), 429
        kullanici_ok = hmac.compare_digest(request.form.get("kullanici", "").encode(), ADMIN_USER.encode())
        sifre_ok = hmac.compare_digest(request.form.get("sifre", "").encode(), ADMIN_PASS.encode())
        if kullanici_ok and sifre_ok:
            # Parola dogru: tam oturum VERILMEZ; e-posta kodu (2FA) ya da ilk kurulum adimina gecilir.
            return hesap.parola_dogru(ip)
        giris_hatasi_kaydet(ip)
        guvenlik.giris_kaydet(ip, request.form.get("kullanici", ""), False, "hatali_bilgi")
        hesap.basarisiz_bildir(ip, "hatalı kullanıcı adı veya şifre")
        hata = "Kullanıcı adı veya şifre hatalı."
    return render_template("login.html", csrf=csrf_jetonu(), hata=hata)


@app.post("/logout")
def logout():
    if session.get("giris"):
        kullanici = session.get("kullanici") or ADMIN_USER
        session.clear()
        log_ekle("Yönetici çıkış yaptı.")
        guvenlik.denetim("cikis", f"{kullanici} çıkış yaptı", kullanici=kullanici)
    if request.headers.get("X-Requested-With") == "fetch":
        return jsonify(ok=True)
    return redirect(url_for("login"))


@app.get("/favicon.ico")
def favicon():
    return app.send_static_file("img/marka/favicon.ico")


@app.get("/saglik")
def saglik():
    return "ok", 200, {"Content-Type": "text/plain; charset=utf-8"}


@app.get("/")
@giris_gerekli
def uygulama():
    return render_template("index.html", csrf=csrf_jetonu(), surum=STATIK_SURUM, kullanici=ADMIN_USER)


# --------------------------------------------------------------------------
# JSON API: yardimcilar
# --------------------------------------------------------------------------
ARALIKLAR = {"1s": (3600, 60), "24s": (86400, 900), "7g": (7 * 86400, 7200)}   # (kapsam sn, kova sn)


def epoch(iso):
    try:
        return int(datetime.fromisoformat(iso).timestamp())
    except (TypeError, ValueError):
        return 0


def gun_basi(tarih):
    return int(datetime.combine(tarih, datetime.min.time(), TSI).timestamp())


def araliklar_hesapla(conn, ids, bas, bit):
    """{hedef: [ayakta_sn, kesinti_sn]} - [bas, bit] araligindaki olcumlerden."""
    sonuc = {i: [0, 0] for i in ids}
    if not ids or bit <= bas:
        return sonuc
    yer = ",".join("?" * len(ids))
    for hedef, aktif, sn in conn.execute(f"""
        SELECT hedef, aktif, SUM(MIN(son, ?) - MAX(bas, ?)) FROM gozlem
        WHERE son > ? AND bas < ? AND aktif >= 0 AND hedef IN ({yer}) GROUP BY hedef, aktif
    """, (bit, bas, bas, bit, *ids)):
        sonuc[hedef][0 if aktif == 1 else 1] += sn or 0
    return sonuc


def gunluk_cubuklar(conn, ids, gun=30):
    """{hedef: {"cubuk": [gun basina 0..1 | None], "yuzde": toplam erisilebilirlik | None}}"""
    if not ids:
        return {}
    simdi = int(time.time())
    bugun0 = gun_basi(simdi_tsi().date())
    baslar = [bugun0 - (gun - 1 - i) * 86400 for i in range(gun)]
    yer = ",".join("?" * len(ids))
    kova = {i: [[0, 0] for _ in range(gun)] for i in ids}
    for hedef, aktif, bas, son in conn.execute(
            f"SELECT hedef, aktif, bas, son FROM gozlem WHERE aktif >= 0 AND son > ? AND hedef IN ({yer})",
            (baslar[0], *ids)):
        for k in range(gun):
            b0, b1 = baslar[k], min(baslar[k] + 86400, simdi)
            kesisim = min(son, b1) - max(bas, b0)
            if kesisim > 0:
                kova[hedef][k][0 if aktif == 1 else 1] += kesisim
    sonuc = {}
    for hedef, kovalar in kova.items():
        ust = sum(k[0] for k in kovalar)
        alt = sum(k[1] for k in kovalar)
        sonuc[hedef] = {
            "cubuk": [round(u / (u + d), 4) if u + d > 0 else None for u, d in kovalar],
            "yuzde": round(100 * ust / (ust + alt), 2) if ust + alt > 0 else None,
        }
    return sonuc


def olcum_son(conn, hedef, n=30):
    satirlar = conn.execute("SELECT ok, gecikme FROM olcum WHERE hedef = ? ORDER BY id DESC LIMIT ?",
                            (hedef, n)).fetchall()
    return [g if ok else None for ok, g in reversed(satirlar)]


def olcum_serisi(conn, hedef, aralik):
    sure, kova = ARALIKLAR[aralik]
    bas = int(time.time()) - sure
    satirlar = conn.execute("""
        SELECT an / ? AS k,
               AVG(CASE WHEN ok = 1 THEN gecikme END), MIN(CASE WHEN ok = 1 THEN gecikme END),
               MAX(CASE WHEN ok = 1 THEN gecikme END), SUM(CASE WHEN ok = 0 THEN 1 ELSE 0 END), COUNT(*)
        FROM olcum WHERE hedef = ? AND an >= ? GROUP BY k ORDER BY k
    """, (kova, hedef, bas)).fetchall()
    return {
        "bas": bas, "kova": kova,
        "noktalar": [{"t": r[0] * kova, "ort": round(r[1]) if r[1] is not None else None,
                      "min": r[2], "max": r[3], "hata": r[4], "adet": r[5]} for r in satirlar],
    }


def hedef_satirlari(conn, tek=None):
    sorgu = """SELECT id, sunucu_adi, ip_adresi, port, durum, gecikme, son_kontrol, ssl_gun,
                      COALESCE(ardisik_hata, 0) AS ardisik, COALESCE(ayrinti, '') AS ayrinti, asamalar
               FROM sunucular"""
    if tek is not None:
        rows = conn.execute(sorgu + " WHERE id = ?", (tek,)).fetchall()
    else:
        rows = conn.execute(sorgu + " ORDER BY sunucu_adi COLLATE NOCASE, id").fetchall()
    ids = [r["id"] for r in rows]
    acik = {r[0]: r[1] for r in conn.execute("SELECT hedef, id FROM kesintiler WHERE son IS NULL")}
    gun = gunluk_cubuklar(conn, ids)
    sonuc = []
    for r in rows:
        g = gun.get(r["id"], {"cubuk": [], "yuzde": None})
        dogrulaniyor = r["ardisik"] > 0 and r["durum"] in ("Calisiyor", "Bilinmiyor")
        if dogrulaniyor:
            durum = "dogrulaniyor"
        elif r["durum"] == "Calisiyor":
            durum = "calisiyor"
        elif r["durum"] == "Bilinmiyor":
            durum = "olculuyor"
        else:
            durum = "kesinti"
        sonuc.append({
            "id": r["id"], "ad": r["sunucu_adi"], "adres": r["ip_adresi"], "port": r["port"],
            "durum": durum, "ham_durum": r["durum"], "gecikme": r["gecikme"] or 0,
            "son_kontrol": r["son_kontrol"] or "", "ssl_gun": r["ssl_gun"] if r["ssl_gun"] is not None else -1,
            "ayrinti": r["ayrinti"], "asamalar": json.loads(r["asamalar"]) if r["asamalar"] else None, "olay_id": acik.get(r["id"]),
            "cubuk": g["cubuk"], "erisim30": g["yuzde"], "seri": olcum_son(conn, r["id"]),
        })
    return sonuc


def uyari_satiri(r):
    tur = "kurtarma" if r["baslik"].startswith("Servis geri geldi") else "kesinti"
    return {"id": r["id"], "baslik": r["baslik"], "ayrinti": r["ayrinti"], "zaman": epoch(r["zaman"]),
            "olay_id": r["olay_id"], "tur": tur}


def olay_satiri(r):
    return {"id": r["id"], "hedef": r["hedef"], "ad": r["ad"], "adres": r["adres"], "port": r["port"],
            "bas": r["bas"], "mudahale": r["mudahale"], "son": r["son"], "sonuc": r["sonuc"],
            "neden": r["neden"] or ""}


def istatistik(hedefler):
    toplam = len(hedefler)
    sayi = lambda d: sum(1 for h in hedefler if h["durum"] == d)
    return {"toplam": toplam, "calisiyor": sayi("calisiyor"), "kesinti": sayi("kesinti"),
            "dogrulaniyor": sayi("dogrulaniyor"), "olculuyor": sayi("olculuyor")}


def hedef_bul(conn, id):
    r = conn.execute("SELECT id, sunucu_adi, ip_adresi, port FROM sunucular WHERE id = ?", (id,)).fetchone()
    if r is None:
        abort(404, "Bu hedef artık izleme listesinde yok.")
    return r


# --------------------------------------------------------------------------
# JSON API: genel bakis
# --------------------------------------------------------------------------
@app.get("/api/nabiz")
@giris_gerekli
def api_nabiz():
    """Hafif durum: ust cubuk, sekme basligi ve tarayici bildirimleri bunu surekli yoklar."""
    sonra = request.args.get("sonra", type=int)
    with closing(db()) as conn:
        durumlar = conn.execute("""SELECT durum, COALESCE(ardisik_hata, 0) FROM sunucular""").fetchall()
        acik = conn.execute("SELECT COUNT(*) FROM kesintiler WHERE son IS NULL").fetchone()[0]
        son_uyari = conn.execute("SELECT COALESCE(MAX(id), 0) FROM uyarilar").fetchone()[0]
        yeni = []
        if sonra is not None:
            yeni = [uyari_satiri(r) for r in conn.execute(
                "SELECT id, baslik, ayrinti, zaman, olay_id FROM uyarilar WHERE id > ? ORDER BY id LIMIT 20", (sonra,))]
    calisan = sum(1 for d, a in durumlar if d == "Calisiyor" and a == 0)
    kesinti = sum(1 for d, a in durumlar if d not in ("Calisiyor", "Bilinmiyor"))
    return jsonify(zaman=simdi_tsi().strftime("%H:%M:%S"), toplam=len(durumlar), calisiyor=calisan,
                   kesinti=kesinti, acik_olay=acik, son_uyari=son_uyari, uyarilar=yeni,
                   **guvenlik.nabiz_ek(request.args.get("alarm_sonra", type=int)))


@app.get("/api/ozet")
@giris_gerekli
def api_ozet():
    with closing(db()) as conn:
        hedefler = hedef_satirlari(conn)
        acik = [olay_satiri(r) for r in conn.execute("SELECT * FROM kesintiler WHERE son IS NULL ORDER BY bas")]
        etkinlik = [{"islem": r["islem"], "tarih": r["tarih"]} for r in conn.execute(
            "SELECT islem, tarih FROM loglar ORDER BY id DESC LIMIT 8")]
        uyarilar = [uyari_satiri(r) for r in conn.execute(
            "SELECT id, baslik, ayrinti, zaman, olay_id FROM uyarilar ORDER BY id DESC LIMIT 8")]
    yuzdeler = [h["erisim30"] for h in hedefler if h["erisim30"] is not None]
    gecikmeler = [h["gecikme"] for h in hedefler if h["durum"] in ("calisiyor", "dogrulaniyor")]
    return jsonify(
        zaman=simdi_tsi().strftime("%H:%M:%S"), hedefler=hedefler, istatistik=istatistik(hedefler),
        acik_olaylar=acik, etkinlik=etkinlik, uyarilar=uyarilar,
        ortalama={"erisim30": round(sum(yuzdeler) / len(yuzdeler), 2) if yuzdeler else None,
                  "gecikme": round(sum(gecikmeler) / len(gecikmeler)) if gecikmeler else None},
        sunucu={"cpu": psutil.cpu_percent(interval=None), "ram": psutil.virtual_memory().percent,
                "disk": psutil.disk_usage("/").percent, "acik_sure": int(time.time() - BASLANGIC)},
    )


@app.get("/api/ayar")
@giris_gerekli
def api_ayar():
    return jsonify(kontrol_araligi=KONTROL_ARALIGI, hata_esigi=HATA_ESIGI, olcum_saklama_gun=OLCUM_SAKLAMA_GUN,
                   surum=SURUM, kullanici=ADMIN_USER, saat=simdi_tsi().strftime("%d.%m.%Y %H:%M:%S"))


# --------------------------------------------------------------------------
# JSON API: hedefler
# --------------------------------------------------------------------------
@app.get("/api/hedefler")
@giris_gerekli
def api_hedefler():
    with closing(db()) as conn:
        hedefler = hedef_satirlari(conn)
    return jsonify(hedefler=hedefler, istatistik=istatistik(hedefler))


@app.post("/api/hedefler")
@giris_gerekli
def api_hedef_ekle():
    ad, adres, port = hedef_dogrula(json_govde())
    with closing(db()) as conn, conn:
        s_id = conn.execute("INSERT INTO sunucular (sunucu_adi, ip_adresi, port) VALUES (?, ?, ?)",
                            (ad, adres, port)).lastrowid
    log_ekle(f"Yeni hedef eklendi: {ad} ({adres}:{port})")
    guvenlik.denetim("hedef_eklendi", f"#{s_id} {ad} ({adres}:{port}) izlemeye eklendi")
    kontrolu_planla(s_id, adres, port)  # ilk olcum arka planda
    return jsonify(ok=True, id=s_id, mesaj=f"“{ad}” izlemeye eklendi. İlk kontrol birkaç saniye içinde görünecek."), 201


@app.get("/api/hedefler/<int:id>")
@giris_gerekli
def api_hedef_detay(id):
    aralik = request.args.get("aralik", "1s")
    if aralik not in ARALIKLAR:
        abort(400, "Geçersiz zaman aralığı.")
    simdi = int(time.time())
    with closing(db()) as conn:
        hedef_bul(conn, id)
        satir = hedef_satirlari(conn, id)[0]
        pencere = {}
        for ad, sn in (("24s", 86400), ("7g", 7 * 86400), ("30g", 30 * 86400)):
            ust, alt = araliklar_hesapla(conn, [id], simdi - sn, simdi)[id]
            pencere[ad] = round(100 * ust / (ust + alt), 2) if ust + alt > 0 else None
        ort = conn.execute("SELECT AVG(gecikme), MAX(gecikme), MIN(gecikme) FROM olcum WHERE hedef = ? AND ok = 1 AND an >= ?",
                           (id, simdi - 86400)).fetchone()
        olaylar = [olay_satiri(r) for r in conn.execute(
            "SELECT * FROM kesintiler WHERE hedef = ? ORDER BY id DESC LIMIT 8", (id,))]
        notlar = [{"id": r["id"], "metin": r["not_metni"], "zaman": epoch(r["kayit_zamani"])} for r in conn.execute(
            "SELECT id, not_metni, kayit_zamani FROM bakim_notlari WHERE sunucu_id = ? ORDER BY id DESC LIMIT 8", (id,))]
        seri = olcum_serisi(conn, id, aralik)
    return jsonify(hedef=satir, erisim=pencere, seri=seri, aralik=aralik,
                   gecikme24={"ort": round(ort[0]) if ort[0] is not None else None, "max": ort[1], "min": ort[2]},
                   olaylar=olaylar, notlar=notlar)


@app.put("/api/hedefler/<int:id>")
@giris_gerekli
def api_hedef_guncelle(id):
    yeni_ad, yeni_adres, yeni_port = hedef_dogrula(json_govde())
    with closing(db()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        eski = hedef_bul(conn, id)
        degisti = conn.execute("""
            UPDATE sunucular SET durum = 'Bilinmiyor', gecikme = 0, son_kontrol = NULL,
                toplam_kontrol = 0, basarili_kontrol = 0, ssl_gun = -1, ardisik_hata = 0, ayrinti = NULL
            WHERE id = ? AND (ip_adresi IS NOT ? OR port IS NOT ?)
        """, (id, yeni_adres, yeni_port)).rowcount
        if degisti:
            izlemeyi_bitir(conn, id, int(time.time()))
        conn.execute("UPDATE sunucular SET sunucu_adi = ?, ip_adresi = ?, port = ? WHERE id = ?",
                     (yeni_ad, yeni_adres, yeni_port, id))
    log_ekle(f"Hedef güncellendi (ID: {id}): {yeni_ad}")
    guvenlik.denetim("hedef_guncellendi", f"#{id} {eski['sunucu_adi']} ({eski['ip_adresi']}:{eski['port']}) → "
                                          f"{yeni_ad} ({yeni_adres}:{yeni_port})")
    if degisti:
        kontrolu_planla(id, yeni_adres, yeni_port)
    return jsonify(ok=True, mesaj=f"“{yeni_ad}” güncellendi.")


@app.delete("/api/hedefler/<int:id>")
@giris_gerekli
def api_hedef_sil(id):
    with closing(db()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        kayit = hedef_bul(conn, id)
        izlemeyi_bitir(conn, id, int(time.time()))
        conn.execute("DELETE FROM sunucular WHERE id = ?", (id,))
    log_ekle(f"Hedef silindi (ID: {id}): {kayit['sunucu_adi']}")
    guvenlik.denetim("hedef_silindi", f"#{id} {kayit['sunucu_adi']} ({kayit['ip_adresi']}:{kayit['port']}) izlemeden çıkarıldı")
    return jsonify(ok=True, mesaj=f"“{kayit['sunucu_adi']}” izleme listesinden çıkarıldı.")


@app.post("/api/hedefler/<int:id>/test")
@giris_gerekli
def api_hedef_test(id):
    with closing(db()) as conn:
        hedef = hedef_bul(conn, id)
    sonuc = kontrol_et(hedef["id"], hedef["ip_adresi"], hedef["port"], manuel=True)
    if sonuc is None:
        abort(404, "Bu hedefin adresi test sırasında değişti. Listeyi yenileyin.")
    ad, durum, gecikme, dogrulaniyor, ayrinti = sonuc
    if durum == "Calisiyor":
        return jsonify(ok=True, basarili=True, mesaj=f"{ad}: çalışıyor ({gecikme} ms)" + (f" · {ayrinti}" if ayrinti else ""))
    if dogrulaniyor:
        return jsonify(ok=True, basarili=False, dogrulaniyor=True,
                       mesaj=f"{ad}: kontrol başarısız ({ayrinti}). Kesinti ilan etmeden önce yeniden denenecek.")
    return jsonify(ok=True, basarili=False, mesaj=f"{ad}: erişilemiyor · {ayrinti}")


@app.post("/api/tara")
@giris_gerekli
def api_tara():
    hedefler = kayitli_hedefler()
    if not hedefler:
        abort(400, "Taranacak hedef yok. Önce bir hedef ekleyin.")
    for s_id, adres, port in hedefler:
        kontrolu_planla(s_id, adres, port)
    log_ekle("Tüm hedefler manuel olarak tarandı.")
    guvenlik.denetim("servis", f"Tüm hedefler elle tarandı ({len(hedefler)} hedef)")
    return jsonify(ok=True, taranan=len(hedefler), mesaj=f"{len(hedefler)} hedef taranıyor. Sonuçlar birkaç saniye içinde güncellenir.")


# --------------------------------------------------------------------------
# JSON API: olaylar (kesinti dosyalari)
# --------------------------------------------------------------------------
@app.get("/api/olaylar")
@giris_gerekli
def api_olaylar():
    durum = request.args.get("durum", "tum")
    onceki = request.args.get("onceki", type=int)
    q = request.args.get("q", "").strip()[:80]
    kosullar, deger = [], []
    if durum == "acik":
        kosullar.append("son IS NULL")
    elif durum == "kapali":
        kosullar.append("son IS NOT NULL")
    if onceki is not None:
        kosullar.append("id < ?")
        deger.append(onceki)
    if q:
        kosullar.append("(ad LIKE ? OR adres LIKE ? OR COALESCE(neden, '') LIKE ?)")
        deger += [f"%{q}%"] * 3
    where = ("WHERE " + " AND ".join(kosullar)) if kosullar else ""
    with closing(db()) as conn:
        rows = conn.execute(f"SELECT * FROM kesintiler {where} ORDER BY id DESC LIMIT 41", deger).fetchall()
        acik_sayisi = conn.execute("SELECT COUNT(*) FROM kesintiler WHERE son IS NULL").fetchone()[0]
    sonraki = rows[39]["id"] if len(rows) == 41 else None
    return jsonify(olaylar=[olay_satiri(r) for r in rows[:40]], sonraki=sonraki, acik_sayisi=acik_sayisi,
                   simdi=int(time.time()))


def olay_bul(conn, id):
    olay = conn.execute("SELECT * FROM kesintiler WHERE id = ?", (id,)).fetchone()
    if olay is None:
        abort(404, "Bu kesinti dosyası bulunamadı.")
    return olay


@app.get("/api/olaylar/<int:id>")
@giris_gerekli
def api_olay_detay(id):
    with closing(db()) as conn:
        olay = olay_bul(conn, id)
        notlar = conn.execute("""SELECT n.not_metni, n.kayit_zamani FROM bakim_notlari n
            JOIN kesinti_notu k ON k.not_id = n.id WHERE k.olay = ? ORDER BY n.id""", (id,)).fetchall()
    cizelge = [{"zaman": olay["bas"], "metin": "Kesinti tespit edildi" + (f" · {olay['neden']}" if olay["neden"] else ""),
                "tur": "bas"}]
    if olay["mudahale"]:
        cizelge.append({"zaman": olay["mudahale"], "metin": "Müdahale başladı", "tur": "mudahale"})
    for metin, zaman in notlar:
        cizelge.append({"zaman": epoch(zaman), "metin": metin, "tur": "not"})
    if olay["son"]:
        cizelge.append({"zaman": olay["son"], "metin": olay["sonuc"] or "Kapandı", "tur": "son"})
    cizelge.sort(key=lambda s: s["zaman"])
    return jsonify(olay=olay_satiri(olay), cizelge=cizelge, simdi=int(time.time()))


@app.post("/api/olaylar/<int:id>/mudahale")
@giris_gerekli
def api_olay_mudahale(id):
    with closing(db()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        olay_bul(conn, id)
        degisti = conn.execute("UPDATE kesintiler SET mudahale = ? WHERE id = ? AND mudahale IS NULL AND son IS NULL",
                               (int(time.time()), id)).rowcount
    if not degisti:
        abort(409, "Bu olay için müdahale zaten kaydedilmiş ya da olay kapanmış.")
    return jsonify(ok=True, mesaj="İlk müdahale saati kaydedildi.")


@app.post("/api/olaylar/<int:id>/not")
@giris_gerekli
def api_olay_not(id):
    metin = metin_al(json_govde(), "metin", 4000, "Not")
    with closing(db()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        olay = olay_bul(conn, id)
        not_id = conn.execute("""
            INSERT INTO bakim_notlari(sunucu_id, sunucu_adi, adres, port, not_metni, kayit_zamani)
            VALUES(?, ?, ?, ?, ?, ?)
        """, (olay["hedef"], olay["ad"], olay["adres"], olay["port"], metin,
              datetime.now(timezone.utc).isoformat(timespec="seconds"))).lastrowid
        conn.execute("INSERT INTO kesinti_notu VALUES(?, ?)", (not_id, id))
    return jsonify(ok=True, mesaj="Bakım notu kaydedildi."), 201


# --------------------------------------------------------------------------
# JSON API: notlar, gunluk
# --------------------------------------------------------------------------
@app.get("/api/notlar")
@giris_gerekli
def api_notlar():
    hedef = request.args.get("hedef", type=int)
    onceki = request.args.get("onceki", type=int)
    with closing(db()) as conn:
        hedefler = [{"id": r["id"], "ad": r["sunucu_adi"], "adres": r["ip_adresi"], "port": r["port"], "silindi": False}
                    for r in conn.execute("SELECT id, sunucu_adi, ip_adresi, port FROM sunucular ORDER BY sunucu_adi COLLATE NOCASE, id")]
        hedefler += [{"id": r[0], "ad": r[1], "adres": r[2], "port": r[3], "silindi": True} for r in conn.execute("""
            SELECT n.sunucu_id, n.sunucu_adi, n.adres, n.port FROM bakim_notlari n
            JOIN (SELECT sunucu_id, MAX(id) AS son_id FROM bakim_notlari GROUP BY sunucu_id) son ON son.son_id = n.id
            WHERE NOT EXISTS (SELECT 1 FROM sunucular s WHERE s.id = n.sunucu_id) ORDER BY n.sunucu_adi""")]
        rows = conn.execute("""
            SELECT id, sunucu_id, sunucu_adi, adres, port, not_metni, kayit_zamani FROM bakim_notlari
            WHERE (? IS NULL OR sunucu_id = ?) AND (? IS NULL OR id < ?) ORDER BY id DESC LIMIT 31
        """, (hedef, hedef, onceki, onceki)).fetchall()
    sonraki = rows[29]["id"] if len(rows) == 31 else None
    return jsonify(hedefler=hedefler, sonraki=sonraki, notlar=[
        {"id": r["id"], "hedef": r["sunucu_id"], "ad": r["sunucu_adi"], "adres": r["adres"], "port": r["port"],
         "metin": r["not_metni"], "zaman": epoch(r["kayit_zamani"])} for r in rows[:30]])


@app.post("/api/notlar")
@giris_gerekli
def api_not_ekle():
    veri = json_govde()
    try:
        hedef = int(veri.get("hedef"))
    except (TypeError, ValueError):
        abort(400, "Bir hedef seçin.")
    metin = metin_al(veri, "metin", 4000, "Not")
    with closing(db()) as conn, conn:
        kayit = conn.execute("""
            INSERT INTO bakim_notlari (sunucu_id, sunucu_adi, adres, port, not_metni, kayit_zamani)
            SELECT id, sunucu_adi, ip_adresi, port, ?, ? FROM sunucular WHERE id = ?
        """, (metin, datetime.now(timezone.utc).isoformat(timespec="seconds"), hedef))
        if kayit.rowcount == 0:
            abort(404, "Bu hedef artık izleme listesinde bulunmuyor.")
    return jsonify(ok=True, mesaj="Bakım notu kaydedildi."), 201


@app.get("/api/gunluk")
@giris_gerekli
def api_gunluk():
    onceki = request.args.get("onceki", type=int)
    q = request.args.get("q", "").strip()[:80]
    kosullar, deger = [], []
    if onceki is not None:
        kosullar.append("id < ?")
        deger.append(onceki)
    if q:
        kosullar.append("islem LIKE ?")
        deger.append(f"%{q}%")
    where = ("WHERE " + " AND ".join(kosullar)) if kosullar else ""
    with closing(db()) as conn:
        rows = conn.execute(f"SELECT id, islem, tarih FROM loglar {where} ORDER BY id DESC LIMIT 81", deger).fetchall()
    sonraki = rows[79]["id"] if len(rows) == 81 else None
    return jsonify(kayitlar=[{"id": r["id"], "islem": r["islem"], "tarih": r["tarih"]} for r in rows[:80]], sonraki=sonraki)


@app.post("/api/gunluk/temizle")
@giris_gerekli
def api_gunluk_temizle():
    with closing(db()) as conn, conn:
        conn.execute("DELETE FROM loglar")
    guvenlik.denetim("ayar_degisti", "Olay günlüğü (Günlük sayfası) temizlendi")
    return jsonify(ok=True, mesaj="Olay günlüğü temizlendi.")


# --------------------------------------------------------------------------
# JSON API: erisilebilirlik raporu, CSV
# --------------------------------------------------------------------------
@app.get("/api/rapor")
@giris_gerekli
def api_rapor():
    bugun = simdi_tsi().date()
    try:
        ilk = datetime.strptime(request.args.get("ilk", str(bugun - timedelta(days=6))), "%Y-%m-%d").date()
        son = datetime.strptime(request.args.get("son", str(bugun)), "%Y-%m-%d").date()
    except ValueError:
        abort(400, "Geçerli bir tarih girin.")
    if ilk.year < 1970 or not ilk <= son <= bugun:
        abort(400, "Başlangıç ve bitiş tarihlerini kontrol edin.")
    bas = gun_basi(ilk)
    bit = min(gun_basi(son + timedelta(days=1)), int(time.time()))
    with closing(db()) as c:
        rows = c.execute("""
            WITH hedefler AS (
                SELECT id, sunucu_adi FROM sunucular
                UNION ALL SELECT g.hedef, g.ad FROM gozlem g JOIN
                (SELECT hedef, MAX(id) AS id FROM gozlem GROUP BY hedef) son ON son.id = g.id
                WHERE NOT EXISTS (SELECT 1 FROM sunucular s WHERE s.id = g.hedef)
            ), zaman AS (
                SELECT hedef, aktif, SUM(MIN(son, ?) - MAX(bas, ?)) AS sn FROM gozlem
                WHERE son > ? AND bas < ? AND aktif >= 0 GROUP BY hedef, aktif
            ), sayilar AS (
                SELECT hedef, COUNT(*) AS adet FROM kesintiler WHERE bas >= ? AND bas < ? GROUP BY hedef
            )
            SELECT h.sunucu_adi, h.id, COALESCE(a.sn, 0), COALESCE(k.sn, 0), COALESCE(s.adet, 0)
            FROM hedefler h LEFT JOIN zaman a ON a.hedef = h.id AND a.aktif = 1
            LEFT JOIN zaman k ON k.hedef = h.id AND k.aktif = 0
            LEFT JOIN sayilar s ON s.hedef = h.id ORDER BY h.sunucu_adi COLLATE NOCASE, h.id
        """, (bit, bas, bas, bit, bas, bit)).fetchall()
    toplam = max(0, bit - bas)
    return jsonify(ilk=str(ilk), son=str(son), bugun=str(bugun), toplam_sn=toplam, hedefler=[
        {"ad": r[0], "id": r[1], "aktif": r[2], "kapali": r[3], "adet": r[4], "veri_yok": max(0, toplam - r[2] - r[3])}
        for r in rows])


@app.get("/export")
@giris_gerekli
def export():
    with closing(db()) as conn:
        hedefler = hedef_satirlari(conn)
    cikti = io.StringIO()
    yaz = csv.writer(cikti)
    yaz.writerow(["Hedef Adi", "Adres", "Port", "Durum", "Gecikme (ms)", "Erisilebilirlik 30 gun (%)",
                  "SSL Kalan Gun", "Son Kontrol"])
    for h in hedefler:
        guvenli = ["'" + x if x and x.lstrip().startswith(("=", "+", "-", "@")) else x
                   for x in (h["ad"], h["adres"], h["ayrinti"] or h["ham_durum"], h["son_kontrol"])]
        yaz.writerow([guvenli[0], guvenli[1], h["port"], guvenli[2], h["gecikme"] if h["durum"] != "kesinti" else "",
                      h["erisim30"] if h["erisim30"] is not None else "",
                      h["ssl_gun"] if h["ssl_gun"] >= 0 else "", guvenli[3]])
    dosya = f"altyapi_sla_raporu_{simdi_tsi().strftime('%Y%m%d_%H%M')}.csv"
    return Response("\ufeff" + cikti.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={dosya}"})


init_db()
guvenlik.kur(app, data_dir=DATA_DIR, ana_db_yolu=DB_NAME, admin_user=ADMIN_USER,
             gizliler=[ADMIN_PASS, app.secret_key], anahtar_kaynagi=app.secret_key, surum=SURUM)
hesap.kur(app, secret_key=app.secret_key, admin_user=ADMIN_USER, admin_pass=ADMIN_PASS, log_ekle=log_ekle, csrf=csrf_jetonu,
          oturumlari_kapat=None)
saglik_merkezi.kur(app)
coklu_sunucu.kur(app, secret_key=app.secret_key)
ag_merkezi.kur(app)
log_merkezi.kur(app, ana_db_yolu=DB_NAME)
oturum_analiz.kur(app, secret_key=app.secret_key)
psutil.cpu_percent(interval=None)  # ilk cagri 0 dondurur; sayaci baslat

if __name__ == "__main__":
    from waitress import serve
    threading.Thread(target=otomatik_kontrol_dongusu, daemon=True, name="izleme").start()
    guvenlik.arka_plani_baslat()
    # waitress 3, X-Forwarded-* basliklarini varsayilan olarak siler; o zaman Caddy arkasinda her ziyaretci
    # 127.0.0.1 gorunur (giris kilidi herkesi kilitler, IP engelleme calismaz). TRUST_PROXY=1 iken basliklari
    # ProxyFix'e birak (yukarida yalnizca 1 vekil atlamasina guvenilir).
    serve(app, host="0.0.0.0", port=5000, threads=8,
          clear_untrusted_proxy_headers=os.getenv("TRUST_PROXY") != "1")
