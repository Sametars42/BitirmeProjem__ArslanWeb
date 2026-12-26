"""Arslan Web - yonetici hesap guvenligi.

E-posta dogrulamali 2FA, ilk kurulum (kurulum anahtariyla), guvenli e-posta degistirme (eski e-posta onayi),
kurtarma kodlari, SSH kurtarma yardimcilari, SMTP bildirimleri ve oturum gecersiz kilma bu dosyadadir.

Mevcut sistemi yeniden kullanir: guvenlik.py'nin veritabani (guvenlik.db), denetim kaydi, supheli etkinlik ve
giris kaydi islevleri. Yeni tablolar `CREATE TABLE IF NOT EXISTS` ile eklenir; mevcut tablolara dokunulmaz.
Admin hesabi hala .env'deki ADMIN_USER / ADMIN_PASS'tir; e-posta bilgisi yalnizca `hesap` tablosunda tutulur.
"""
import hashlib
import hmac
import html
import os
import re
import secrets
import smtplib
import sqlite3
import ssl
import threading
import time
from contextlib import closing
from datetime import datetime
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

from flask import Blueprint, abort, jsonify, redirect, render_template, request, session, url_for

import guvenlik as g

bp = Blueprint("hesap", __name__)

KOD_OMRU = 300            # giris / dogrulama kodu: 5 dakika
KOD_HAK = 5               # bir kod icin en fazla 5 yanlis deneme
ONAY_OMRU = 600           # eski e-postaya giden onay baglantisi: 10 dakika
ASAMA_OMRU = 1800         # onaydan sonra yeni e-posta tanimlama suresi
DOGRULAMA_OMRU = 900      # yeni e-posta kod asamasi
ON_OTURUM_OMRU = 900      # parola dogru, kod bekleyen yari-oturum
KILIT_SURESI = 900
KURTARMA_ADEDI = 10
KURTARMA_ALFABE = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
ARKA_PLAN = True          # bildirimler arka plan is parcaciginda gider (testler False yapar)
AKTIF_DURUMLAR = ("onay_bekliyor", "onaylandi", "dogrulama")


def _env_int(ad, varsayilan, en_az=1):
    try:
        return max(en_az, int(os.getenv(ad, str(varsayilan))))
    except ValueError:
        return varsayilan


OTURUM_SAAT = _env_int("OTURUM_SURESI_SAAT", 12)

_c = {"anahtar": b"", "admin_user": "admin", "admin_pass": "", "log_ekle": None, "oturumlari_kapat": None, "csrf": lambda: ""}

SEMA = """
CREATE TABLE IF NOT EXISTS hesap (
    id INTEGER PRIMARY KEY CHECK (id = 1), eposta TEXT, dogrulandi INTEGER NOT NULL DEFAULT 0, dogrulama INTEGER,
    son_2fa INTEGER, epok INTEGER NOT NULL DEFAULT 1, kurulum INTEGER);
INSERT OR IGNORE INTO hesap (id) VALUES (1);
CREATE TABLE IF NOT EXISTS dogrulama_kodlari (
    id INTEGER PRIMARY KEY, amac TEXT NOT NULL, tuz TEXT NOT NULL, ozet TEXT NOT NULL, olusma INTEGER NOT NULL,
    bitis INTEGER NOT NULL, kullanildi INTEGER NOT NULL DEFAULT 0, deneme INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS dogrulama_kodlari_amac ON dogrulama_kodlari(amac, kullanildi);
CREATE TABLE IF NOT EXISTS kurtarma_kodlari (
    id INTEGER PRIMARY KEY, tuz TEXT NOT NULL, ozet TEXT NOT NULL, olusma INTEGER NOT NULL,
    kullanildi INTEGER NOT NULL DEFAULT 0, kullanma INTEGER);
CREATE TABLE IF NOT EXISTS eposta_degisimleri (
    id INTEGER PRIMARY KEY, tek INTEGER NOT NULL DEFAULT 1, tur TEXT NOT NULL, durum TEXT NOT NULL, yeni_eposta TEXT,
    token TEXT, olusma INTEGER NOT NULL, bitis INTEGER NOT NULL, ip TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS eposta_degisimi_tek ON eposta_degisimleri(tek)
    WHERE durum IN ('onay_bekliyor', 'onaylandi', 'dogrulama');
CREATE INDEX IF NOT EXISTS eposta_degisimi_token ON eposta_degisimleri(token);
CREATE TABLE IF NOT EXISTS hiz (anahtar TEXT NOT NULL, zaman INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS hiz_anahtar ON hiz(anahtar, zaman);
CREATE TABLE IF NOT EXISTS bilinen_ipler (ip TEXT PRIMARY KEY, ilk INTEGER NOT NULL, son INTEGER NOT NULL);
"""

HESAP_TURLERI = {
    "eposta_tanimlandi": "İlk güvenlik e-postası tanımlandı",
    "eposta_dogrulandi": "E-posta adresi doğrulandı",
    "2fa_basarili": "2FA doğrulaması başarılı",
    "2fa_kod_gonderildi": "Doğrulama kodu gönderildi",
    "2fa_yanlis_kod": "Yanlış doğrulama kodu girildi",
    "hesap_kilitlendi": "Doğrulama geçici olarak kilitlendi",
    "kurulum_reddedildi": "Kurulum anahtarı reddedildi",
    "eposta_degisim_talebi": "E-posta değiştirme talebi oluşturuldu",
    "eposta_degisim_onaylandi": "E-posta değişikliği eski e-postadan onaylandı",
    "eposta_degisim_reddedildi": "E-posta değişikliği reddedildi",
    "eposta_degisim_iptal": "E-posta değiştirme talebi iptal edildi",
    "eposta_degisim_tamamlandi": "Güvenlik e-postası değiştirildi",
    "kurtarma_kodu_kullanildi": "Kurtarma kodu kullanıldı",
    "kurtarma_basladi": "Hesap kurtarma süreci başladı",
    "kurtarma_reddedildi": "Hesap kurtarma denemesi reddedildi",
    "kurtarma_tamamlandi": "Hesap kurtarma tamamlandı",
    "kurtarma_kodlari_yenilendi": "Kurtarma kodları yenilendi",
    "oturumlar_kapatildi": "Tüm yönetici oturumları kapatıldı",
    "eposta_hatasi": "E-posta gönderilemedi",
}
g.DENETIM_TURLERI.update(HESAP_TURLERI)
g.NEDEN_AD.setdefault("hatali_kod", "Hatalı doğrulama kodu")
HESAP_OLAYLARI = tuple(HESAP_TURLERI) + ("giris_basarili", "giris_basarisiz", "cikis")


# --------------------------------------------------------------------------
# Kurulum ve ortak yardimcilar
# --------------------------------------------------------------------------
def sema_hazirla():
    with closing(sqlite3.connect(g._ayar["gdb"], timeout=30)) as c:
        c.executescript(SEMA)
        c.commit()


def anahtar_ayarla(secret_key, admin_user, admin_pass):
    _c.update(anahtar=hashlib.sha256(b"arslan-web-hesap|" + secret_key.encode()).digest(),
              admin_user=admin_user, admin_pass=admin_pass)
    g._ayar["gizliler"] = [x for x in list(g._ayar.get("gizliler", [])) + [os.getenv("SMTP_PASS", ""),
                                                                           os.getenv("KURULUM_ANAHTARI", "")] if x]


def kur(app, *, secret_key, admin_user, admin_pass, log_ekle, oturumlari_kapat, csrf):
    anahtar_ayarla(secret_key, admin_user, admin_pass)
    _c.update(log_ekle=log_ekle, oturumlari_kapat=oturumlari_kapat, csrf=csrf)
    sema_hazirla()
    # IP kontrolunden sonra, CSRF kontrolunden once: gecersiz kilinmis oturumlar hicbir yola erisemesin
    app.before_request_funcs.setdefault(None, []).insert(1, oturum_denetimi)
    app.register_blueprint(bp)


def simdi():
    return int(time.time())


def _db():
    return g.gdb()


def _ozet(amac, baglam, tuz, deger):
    return hmac.new(_c["anahtar"], f"{amac}|{baglam}|{tuz}|{deger}".encode(), hashlib.sha256).hexdigest()


def _esit(a, b):
    return hmac.compare_digest(str(a).encode(), str(b).encode())


EPOSTA_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
                       r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")


def eposta_normal(metin):
    """Gecerli e-posta adresini kucuk harfe cevirip dondurur; gecersizse None."""
    e = (metin or "").strip().lower() if isinstance(metin, str) else ""
    if not e or len(e) > 254 or ".." in e or not EPOSTA_RE.match(e):
        return None
    return e


def maske(eposta):
    if not eposta or "@" not in eposta:
        return "—"
    yerel, alan = eposta.rsplit("@", 1)
    return (yerel[0] + "****" + (yerel[-1] if len(yerel) > 2 else "") + "@" + alan)


def hesap_durumu():
    with closing(_db()) as c:
        return dict(c.execute("SELECT * FROM hesap WHERE id = 1").fetchone())


def kayitli_eposta():
    return hesap_durumu()["eposta"]


def _epok():
    return hesap_durumu()["epok"]


def parola_dogru_mu(parola):
    return isinstance(parola, str) and _esit(parola, _c["admin_pass"])


# --------------------------------------------------------------------------
# Hiz sinirlama (veritabaninda; surec yeniden baslasa da korunur)
# --------------------------------------------------------------------------
def hiz_ekle(anahtar):
    with closing(_db()) as c, c:
        c.execute("INSERT INTO hiz (anahtar, zaman) VALUES (?, ?)", (anahtar, simdi()))
        c.execute("DELETE FROM hiz WHERE zaman < ?", (simdi() - 2 * 86400,))


def hiz_say(anahtar, pencere):
    with closing(_db()) as c:
        return c.execute("SELECT COUNT(*) FROM hiz WHERE anahtar = ? AND zaman >= ?", (anahtar, simdi() - pencere)).fetchone()[0]


def hiz_son(anahtar):
    with closing(_db()) as c:
        r = c.execute("SELECT MAX(zaman) FROM hiz WHERE anahtar = ?", (anahtar,)).fetchone()[0]
    return r or 0


KILIT_MESAJI = "Çok fazla hatalı deneme yapıldı. Güvenlik nedeniyle 15 dakika sonra yeniden deneyin."


def kilitli(ip):
    """Yanlis kod / parola / kurulum anahtari denemeleri icin IP ve genel kilit."""
    return hiz_say(f"yk:ip:{ip}", KILIT_SURESI) >= 10 or hiz_say("yk:genel", 3600) >= 30


def yanlis_say(ip):
    hiz_ekle(f"yk:ip:{ip}")
    hiz_ekle("yk:genel")


def gonderim_izni(anahtar):
    """Kod gonderimini sinirlar: ayni oturum icin 30 sn arayla, saatte 5; genelde saatte 15. (izin, mesaj)"""
    bekle = 30 - (simdi() - hiz_son(f"kg:{anahtar}"))
    if bekle > 0:
        return False, f"Yeni kod istemek için {bekle} saniye bekleyin."
    if hiz_say(f"kg:{anahtar}", 3600) >= 5 or hiz_say("kg:genel", 3600) >= 15:
        return False, "Çok fazla kod istendi. Bir süre sonra yeniden deneyin."
    return True, ""


def gonderim_isle(anahtar):
    hiz_ekle(f"kg:{anahtar}")
    hiz_ekle("kg:genel")


def bekleme_kalan(anahtar):
    return max(0, 30 - (simdi() - hiz_son(f"kg:{anahtar}")))


# --------------------------------------------------------------------------
# Kodlar (6 haneli, tek kullanimlik, hash'li)
# --------------------------------------------------------------------------
def kod_uret(amac, baglam):
    """Ayni amacin onceki tum kullanilmamis kodlarini gecersiz kilar, yenisini uretir ve acik halini dondurur."""
    kod = f"{secrets.randbelow(10 ** 6):06d}"
    tuz = secrets.token_hex(8)
    an = simdi()
    with closing(_db()) as c, c:
        c.execute("UPDATE dogrulama_kodlari SET kullanildi = 1 WHERE amac = ? AND kullanildi = 0", (amac,))
        c.execute("INSERT INTO dogrulama_kodlari (amac, tuz, ozet, olusma, bitis) VALUES (?, ?, ?, ?, ?)",
                  (amac, tuz, _ozet(amac, baglam, tuz, kod), an, an + KOD_OMRU))
    return kod


def kod_dogrula(amac, baglam, girilen):
    """('ok'|'yanlis'|'tukendi'|'yok', kalan_hak). Kod yalnizca bir kez gecer; 5 yanlis denemede yanar."""
    girilen = re.sub(r"\D", "", girilen or "")[:6] if isinstance(girilen, str) else ""
    with closing(_db()) as c, c:
        c.execute("BEGIN IMMEDIATE")
        r = c.execute("SELECT * FROM dogrulama_kodlari WHERE amac = ? AND kullanildi = 0 AND bitis > ? ORDER BY id DESC LIMIT 1",
                      (amac, simdi())).fetchone()
        if r is None:
            return "yok", 0
        if len(girilen) == 6 and _esit(_ozet(amac, baglam, r["tuz"], girilen), r["ozet"]):
            c.execute("UPDATE dogrulama_kodlari SET kullanildi = 1 WHERE id = ?", (r["id"],))
            return "ok", KOD_HAK
        deneme = r["deneme"] + 1
        if deneme >= KOD_HAK:
            c.execute("UPDATE dogrulama_kodlari SET kullanildi = 1, deneme = ? WHERE id = ?", (deneme, r["id"]))
            return "tukendi", 0
        c.execute("UPDATE dogrulama_kodlari SET deneme = ? WHERE id = ?", (deneme, r["id"]))
        return "yanlis", KOD_HAK - deneme


def kurtarma_uret():
    """Eski kurtarma kodlarinin tamamini siler, yeni 10 kod uretir. Acik halleri yalnizca bir kez dondurulur."""
    kodlar, an = [], simdi()
    with closing(_db()) as c, c:
        c.execute("DELETE FROM kurtarma_kodlari")
        for _ in range(KURTARMA_ADEDI):
            ham = "".join(secrets.choice(KURTARMA_ALFABE) for _ in range(10))
            tuz = secrets.token_hex(8)
            c.execute("INSERT INTO kurtarma_kodlari (tuz, ozet, olusma) VALUES (?, ?, ?)", (tuz, _ozet("kurtarma", "", tuz, ham), an))
            kodlar.append(f"{ham[:5]}-{ham[5:]}")
    return kodlar


def kurtarma_kalan():
    with closing(_db()) as c:
        return c.execute("SELECT COUNT(*) FROM kurtarma_kodlari WHERE kullanildi = 0").fetchone()[0]


def kurtarma_kodu_tuket(girilen):
    """Gecerli, kullanilmamis kurtarma kodunu atomik olarak tuketir. Dogruysa True."""
    ham = re.sub(r"[^A-Z0-9]", "", (girilen or "").upper()) if isinstance(girilen, str) else ""
    if len(ham) != 10:
        return False
    with closing(_db()) as c, c:
        c.execute("BEGIN IMMEDIATE")
        bulunan = None
        for r in c.execute("SELECT id, tuz, ozet FROM kurtarma_kodlari WHERE kullanildi = 0").fetchall():
            if _esit(_ozet("kurtarma", "", r["tuz"], ham), r["ozet"]):
                bulunan = r["id"]
        if bulunan is None:
            return False
        c.execute("UPDATE kurtarma_kodlari SET kullanildi = 1, kullanma = ? WHERE id = ?", (simdi(), bulunan))
        return True


# --------------------------------------------------------------------------
# SMTP ve e-posta sablonlari
# --------------------------------------------------------------------------
class EpostaHatasi(Exception):
    pass


def smtp_hazir():
    return bool(os.getenv("SMTP_HOST") and os.getenv("SMTP_USER") and os.getenv("SMTP_PASS"))


def panel_url():
    """E-postadaki baglantilar icin taban adres. Host basligina GUVENILMEZ (baglanti sahteciligi); yalnizca ortamdan."""
    url = (os.getenv("PANEL_URL") or "").strip().rstrip("/")
    if not url and os.getenv("DOMAIN"):
        url = "https://" + os.getenv("DOMAIN").strip()
    return url if re.match(r"^https?://[A-Za-z0-9.\-:\[\]]+$", url) else None


def eposta_gonder(kime, konu, metin, html_govde):
    """SMTP ile gonderir. Basarisizlikta EpostaHatasi; hata metni ayrinti/parola icermez."""
    if not smtp_hazir():
        raise EpostaHatasi("SMTP yapılandırılmamış")
    host, kullanici, parola = os.getenv("SMTP_HOST"), os.getenv("SMTP_USER"), os.getenv("SMTP_PASS")
    port = _env_int("SMTP_PORT", 587)
    guvenlik_modu = (os.getenv("SMTP_SECURITY") or "starttls").lower()
    gonderen = os.getenv("SMTP_FROM") or kullanici
    ileti = EmailMessage()
    ileti["Subject"] = konu
    ileti["From"] = formataddr((os.getenv("SMTP_FROM_NAME") or "Arslan Web", gonderen))
    ileti["To"] = kime
    ileti["Date"] = formatdate(localtime=True)
    ileti["Message-ID"] = make_msgid(domain=gonderen.rsplit("@", 1)[-1])
    ileti.set_content(metin)
    ileti.add_alternative(html_govde, subtype="html")
    try:
        baglam = ssl.create_default_context()
        sunucu = smtplib.SMTP_SSL(host, port, timeout=15, context=baglam) if guvenlik_modu == "ssl" else smtplib.SMTP(host, port, timeout=15)
        with sunucu as s:
            s.ehlo()
            if guvenlik_modu == "starttls":
                s.starttls(context=baglam)
                s.ehlo()
            s.login(kullanici, parola)
            s.send_message(ileti)
    except (smtplib.SMTPException, OSError, ssl.SSLError) as h:
        if g.log():
            g.log().warning("SMTP gonderimi basarisiz: %s", h.__class__.__name__)
        raise EpostaHatasi(f"E-posta gönderilemedi ({h.__class__.__name__})") from None


def _tarih():
    from datetime import timedelta, timezone
    return datetime.now(timezone(timedelta(hours=3))).strftime("%d.%m.%Y %H:%M:%S") + " (Türkiye saati)"


def sablon(baslik, paragraflar, kod=None, dugmeler=(), bilgi=(), alt_not=None):
    """(metin, html). Tum degerler kacislanir; kod yalnizca dogrulama e-postalarinda verilir."""
    e = html.escape
    metin = [baslik, ""] + list(paragraflar) + [""]
    if kod:
        metin += [f"Doğrulama kodu: {kod}", f"Kod {KOD_OMRU // 60} dakika geçerlidir ve yalnızca bir kez kullanılabilir.", ""]
    for ad, url, _ in dugmeler:
        metin += [f"{ad}: {url}"]
    metin += [f"{a}: {d}" for a, d in bilgi]
    if alt_not:
        metin += ["", alt_not]
    metin += ["", "Arslan Web · Bulut Bilişim Operatörlüğü"]
    kutu = ""
    if kod:
        kutu = (f'<div style="margin:22px 0;padding:18px;text-align:center;border:1px solid #dbe2f5;border-radius:12px;background:#f4f6ff">'
                f'<div style="font:700 34px/1 Consolas,Menlo,monospace;letter-spacing:10px;color:#1b2a8a">{e(kod)}</div>'
                f'<div style="margin-top:10px;font-size:13px;color:#5b6784">{KOD_OMRU // 60} dakika geçerli · tek kullanımlık</div></div>')
    dugme_html = "".join(
        f'<a href="{e(url)}" style="display:inline-block;margin:6px 8px 6px 0;padding:12px 20px;border-radius:9px;'
        f'background:{renk};color:#fff;text-decoration:none;font-weight:700">{e(ad)}</a>' for ad, url, renk in dugmeler)
    satirlar = "".join(
        f'<tr><td style="padding:7px 0;color:#5b6784;width:130px;vertical-align:top">{e(a)}</td>'
        f'<td style="padding:7px 0;color:#1d2540;font-weight:600">{e(str(d))}</td></tr>' for a, d in bilgi)
    govde = (f'<!doctype html><html lang="tr"><body style="margin:0;background:#eef1f8;padding:24px 12px;font:15px/1.55 -apple-system,Segoe UI,Roboto,Arial,sans-serif;color:#1d2540">'
             f'<div style="max-width:560px;margin:0 auto;border-radius:16px;overflow:hidden;background:#fff;border:1px solid #dbe2f5">'
             f'<div style="padding:20px 28px;background:#2b44d6;color:#fff;font-size:19px;font-weight:800">Arslan <span style="opacity:.8">Web</span></div>'
             f'<div style="padding:28px"><h1 style="margin:0 0 14px;font-size:21px;color:#1b2a8a">{e(baslik)}</h1>'
             + "".join(f'<p style="margin:0 0 12px">{e(p)}</p>' for p in paragraflar) + kutu
             + (f'<div style="margin:18px 0">{dugme_html}</div>' if dugme_html else "")
             + (f'<table style="width:100%;border-collapse:collapse;margin-top:14px;border-top:1px solid #e6eaf6">{satirlar}</table>' if satirlar else "")
             + (f'<p style="margin:18px 0 0;font-size:13px;color:#5b6784">{e(alt_not)}</p>' if alt_not else "")
             + '</div><div style="padding:14px 28px;background:#f6f8fd;font-size:12px;color:#7a86a3">Arslan Web · Bulut Bilişim Operatörlüğü. '
               'Bu e-posta otomatik gönderilmiştir; parolanızı veya doğrulama kodunuzu asla kimseyle paylaşmayın.</div></div></body></html>')
    return "\n".join(metin), govde


def kod_postasi(hedef, kod, amac_metni):
    metin, htm = sablon("Doğrulama kodunuz", [f"{amac_metni} için doğrulama kodunuz aşağıdadır.",
                                              "Bu işlemi siz başlatmadıysanız bu e-postayı yok sayın ve parolanızı değiştirin."], kod=kod)
    eposta_gonder(hedef, "Arslan Web doğrulama kodu", metin, htm)


def bildir(baslik, islem, sonuc, ip, hedef=None, ayrinti=None, dugmeler=()):
    """Kayitli (ya da verilen) adrese guvenlik bildirimi. Tarih, IP, islem, sonuc icerir; kod/parola ICERMEZ."""
    hedef = hedef or kayitli_eposta()
    if not hedef or not smtp_hazir():
        return
    bilgi = [("Tarih ve saat", _tarih()), ("IP adresi", ip or "—"), ("İşlem", islem), ("Sonuç", sonuc)]
    metin, htm = sablon(baslik, [ayrinti] if ayrinti else [], dugmeler=dugmeler, bilgi=bilgi,
                        alt_not="Bu işlemi tanımıyorsanız yönetici parolanızı hemen değiştirin ve Hesap Güvenliği sayfasından kayıtları inceleyin.")

    def gonder():
        try:
            eposta_gonder(hedef, f"Arslan Web · {baslik}", metin, htm)
        except EpostaHatasi as h:
            g.denetim("eposta_hatasi", f"Bildirim gönderilemedi · {baslik} · {h}", basarili=False, kullanici="sistem", ip="")
    if ARKA_PLAN:
        threading.Thread(target=gonder, daemon=True, name="eposta").start()
    else:
        gonder()


def basarisiz_bildir(ip, neden):
    """Basarisiz giris/kod denemeleri icin bildirim; posta kutusu sel olmasin diye 10 dakikada en fazla bir e-posta."""
    try:
        hiz_ekle("bg")
        if not kayitli_eposta() or hiz_say("bg_posta", 600):
            return
        hiz_ekle("bg_posta")
        adet = hiz_say("bg", 600)
        bildir("Başarısız giriş denemesi", "Yönetici girişi", f"Başarısız: {neden}", ip,
               ayrinti=f"Son 10 dakikada toplam {adet} başarısız giriş/doğrulama denemesi kaydedildi.")
    except Exception:
        g.log().exception("Basarisiz giris bildirimi gonderilemedi")


# --------------------------------------------------------------------------
# Oturum yonetimi
# --------------------------------------------------------------------------
def oturum_gecerli(s):
    """Tam oturum mu? Oturum donemi (epok) degismisse ya da mutlak sure dolmussa gecersizdir."""
    if not s.get("giris"):
        return False
    t0 = s.get("t0")
    return s.get("ep") == _epok() and isinstance(t0, (int, float)) and time.time() - t0 <= OTURUM_SAAT * 3600


def oturum_denetimi():
    if request.endpoint in (None, "static", "saglik"):
        return None
    if session.get("giris") and not oturum_gecerli(session):
        session.clear()
    return None


def tum_oturumlari_kapat(neden, ip=None, kullanici=None):
    """Oturum donemini artirir: imzali cerezler gecerli olsa bile hicbir eski oturum kabul edilmez."""
    with closing(_db()) as c, c:
        c.execute("UPDATE hesap SET epok = epok + 1 WHERE id = 1")
    if _c["oturumlari_kapat"]:
        try:
            _c["oturumlari_kapat"]()
        except Exception:
            g.log().exception("Terminal oturumlari kapatilamadi")
    g.denetim("oturumlar_kapatildi", f"Tüm yönetici oturumları geçersiz kılındı · {neden}", ip=ip, kullanici=kullanici)


def _giris_tamamla(ip, yontem="e-posta kodu"):
    """2FA gecildi: eski oturum tamamen atilir, yeni oturum kimligi/CSRF ile tam yetki verilir."""
    kullanici = _c["admin_user"]
    session.clear()
    session["giris"] = True
    session["kullanici"] = kullanici
    session["oturum_kimligi"] = secrets.token_urlsafe(18)
    session["ep"] = _epok()
    session["t0"] = time.time()
    session.permanent = True
    an = simdi()
    with closing(_db()) as c, c:
        c.execute("UPDATE hesap SET son_2fa = ? WHERE id = 1", (an,))
        ilk_mi = c.execute("SELECT 1 FROM bilinen_ipler WHERE ip = ?", (ip,)).fetchone() is None
        var_mi = c.execute("SELECT 1 FROM bilinen_ipler LIMIT 1").fetchone() is not None
        c.execute("INSERT INTO bilinen_ipler (ip, ilk, son) VALUES (?, ?, ?) ON CONFLICT(ip) DO UPDATE SET son = excluded.son", (ip, an, an))
    if _c["log_ekle"]:
        _c["log_ekle"]("Yönetici sisteme giriş yaptı (e-posta doğrulamalı).")
    g.giris_kaydet(ip, kullanici, True, "basarili")
    g.denetim("2fa_basarili", f"2FA doğrulaması başarılı ({yontem})", kullanici=kullanici, ip=ip)
    if ilk_mi and var_mi:
        bildir("Yeni IP adresinden giriş", "Yönetici girişi", "Başarılı · bu IP adresinden ilk giriş", ip,
               ayrinti="Hesabınıza daha önce kullanılmayan bir IP adresinden giriş yapıldı.")
    else:
        bildir("Başarılı yönetici girişi", "Yönetici girişi", "Başarılı", ip)


def parola_dogru(ip):
    """app.login parola dogruysa cagirir. Tam oturum VERMEZ: e-posta kodu ya da ilk kurulum adimina gecirir."""
    session.clear()
    session["on"] = {"a": "kod" if kayitli_eposta() else "kurulum", "n": secrets.token_urlsafe(16), "t": time.time()}
    if session["on"]["a"] == "kod":
        ok, mesaj = _giris_kodu_gonder(ip)
        if not ok:
            session["hata"] = mesaj
        return redirect(url_for("hesap.dogrula"))
    return redirect(url_for("hesap.kurulum"))


def _on(asama):
    o = session.get("on")
    if isinstance(o, dict) and o.get("a") == asama and time.time() - o.get("t", 0) <= ON_OTURUM_OMRU:
        return o
    return None


def _giris_kodu_gonder(ip):
    o = session["on"]
    eposta = kayitli_eposta()
    izin, mesaj = gonderim_izni(o["n"])
    if not izin:
        return False, mesaj
    if not smtp_hazir():
        return False, "E-posta servisi yapılandırılmamış. Sunucu sahibi .env dosyasındaki SMTP ayarlarını doldurmalı."
    gonderim_isle(o["n"])
    kod = kod_uret("giris", o["n"])
    try:
        kod_postasi(eposta, kod, "Arslan Web yönetici girişi")
    except EpostaHatasi as h:
        g.denetim("eposta_hatasi", f"Giriş doğrulama kodu gönderilemedi · {h}", basarili=False, kullanici="sistem", ip=ip)
        return False, "Doğrulama kodu e-postası gönderilemedi. Birkaç saniye sonra \"Kodu yeniden gönder\" düğmesini deneyin."
    g.denetim("2fa_kod_gonderildi", f"Giriş doğrulama kodu {maske(eposta)} adresine gönderildi", kullanici="anonim", ip=ip)
    return True, ""


def _sayfa(adim, kod=200, **k):
    hata = k.pop("hata", None) or session.pop("hata", None)
    bilgi = k.pop("bilgi", None) or session.pop("bilgi", None)
    return render_template("hesap.html", adim=adim, hata=hata, bilgi=bilgi, csrf=_c["csrf"](), **k), kod


# --------------------------------------------------------------------------
# Giris: e-posta kodu (2FA)
# --------------------------------------------------------------------------
@bp.route("/dogrula", methods=["GET", "POST"])
def dogrula():
    o = _on("kod")
    if not o:
        return redirect(url_for("login"))
    ip = g.istek_ip() or ""
    eposta = kayitli_eposta()
    hata = None
    if request.method == "POST":
        if kilitli(ip):
            return _sayfa("kod", 429, hata=KILIT_MESAJI, **_kod_ctx(o, eposta))
        sonuc, kalan = kod_dogrula("giris", o["n"], request.form.get("kod"))
        if sonuc == "ok":
            return _giris_ve_yonlendir(ip)
        if sonuc == "yok":
            hata = "Kodun süresi doldu ya da kod kullanıldı. Yeni kod isteyin."
        else:
            yanlis_say(ip)
            g.giris_kaydet(ip, _c["admin_user"], False, "hatali_kod")
            g.denetim("2fa_yanlis_kod", f"Yanlış doğrulama kodu · kalan hak {kalan}", basarili=False, kullanici="anonim", ip=ip)
            basarisiz_bildir(ip, "yanlış doğrulama kodu")
            if sonuc == "tukendi":
                g.denetim("hesap_kilitlendi", "Doğrulama kodu 5 yanlış denemeyle geçersiz kılındı", basarili=False, kullanici="anonim", ip=ip)
                bildir("Çok sayıda yanlış doğrulama kodu", "Giriş doğrulaması", "Kod geçersiz kılındı (5 yanlış deneme)", ip)
                hata = "Çok fazla yanlış deneme. Bu kod geçersiz kılındı; yeni kod isteyin."
            else:
                hata = f"Doğrulama kodu hatalı. Kalan deneme hakkı: {kalan}."
        if kilitli(ip):
            hata = KILIT_MESAJI
        return _sayfa("kod", 400, hata=hata, **_kod_ctx(o, eposta))
    return _sayfa("kod", **_kod_ctx(o, eposta))


def _giris_ve_yonlendir(ip):
    _giris_tamamla(ip)
    return redirect(url_for("uygulama"))


def _kod_ctx(o, eposta, tekrar="hesap.dogrula_tekrar", eylem="hesap.dogrula", baslik="E-posta Doğrulaması", **ek):
    return dict(baslik=baslik, maske=maske(eposta), eylem=url_for(eylem), tekrar=url_for(tekrar), bekle=bekleme_kalan(o["n"]),
                kurtarma=True, **ek)


@bp.post("/dogrula/tekrar")
def dogrula_tekrar():
    o = _on("kod")
    if not o:
        return redirect(url_for("login"))
    ip = g.istek_ip() or ""
    if kilitli(ip):
        return _sayfa("kod", 429, hata=KILIT_MESAJI, **_kod_ctx(o, kayitli_eposta()))
    ok, mesaj = _giris_kodu_gonder(ip)
    if ok:
        return _sayfa("kod", bilgi="Yeni doğrulama kodu gönderildi. Önceki kod geçersiz oldu.", **_kod_ctx(o, kayitli_eposta()))
    return _sayfa("kod", 429, hata=mesaj, **_kod_ctx(o, kayitli_eposta()))


# --------------------------------------------------------------------------
# Ilk kurulum: e-posta tanimlama (kurulum anahtari + e-posta dogrulamasi)
# --------------------------------------------------------------------------
def _kurulum_ctx(o):
    e = o.get("e")
    return dict(baslik="Güvenlik E-postası Tanımla", kurulum=True, anahtar_var=bool(os.getenv("KURULUM_ANAHTARI")),
                smtp=smtp_hazir(), maske=maske(e) if e else None, eylem=url_for("hesap.kurulum"), tekrar=url_for("hesap.kurulum"),
                bekle=bekleme_kalan("ku:" + o["n"]))


@bp.route("/kurulum", methods=["GET", "POST"])
def kurulum():
    o = _on("kurulum")
    if not o or kayitli_eposta():
        return redirect(url_for("login"))
    ip = g.istek_ip() or ""
    adim = "kod" if o.get("e") else "kurulum"
    if request.method == "GET":
        return _sayfa(adim, **_kurulum_ctx(o))
    if kilitli(ip):
        return _sayfa(adim, 429, hata=KILIT_MESAJI, **_kurulum_ctx(o))
    islem = request.form.get("islem", "")
    hata = None
    if islem == "geri":
        o.pop("e", None)
        session["on"] = o
        return redirect(url_for("hesap.kurulum"))
    if islem in ("eposta", "tekrar"):
        if islem == "eposta":
            anahtar = os.getenv("KURULUM_ANAHTARI") or ""
            eposta = eposta_normal(request.form.get("eposta"))
            if not anahtar:
                hata = "Sunucuda KURULUM_ANAHTARI tanımlı değil. .env dosyasına ekleyin ya da SSH kurulum komutunu kullanın."
            elif not _esit(request.form.get("anahtar", ""), anahtar):
                yanlis_say(ip)
                g.denetim("kurulum_reddedildi", "İlk kurulum için girilen kurulum anahtarı hatalı", basarili=False, kullanici="anonim", ip=ip)
                hata = "Kurulum anahtarı hatalı."
            elif not eposta:
                hata = "Geçerli bir e-posta adresi girin."
            else:
                o["e"] = eposta
        else:
            eposta = o.get("e")
        if not hata:
            izin, mesaj = gonderim_izni("ku:" + o["n"])
            if not izin:
                hata = mesaj
            elif not smtp_hazir():
                hata = "E-posta servisi yapılandırılmamış (.env içindeki SMTP ayarları)."
            else:
                gonderim_isle("ku:" + o["n"])
                kod = kod_uret("kurulum", f"{o['n']}|{eposta}")
                try:
                    kod_postasi(eposta, kod, "Arslan Web güvenlik e-postası tanımlama")
                    g.denetim("2fa_kod_gonderildi", f"Kurulum doğrulama kodu {maske(eposta)} adresine gönderildi", kullanici="anonim", ip=ip)
                    session["on"] = o
                    return _sayfa("kod", bilgi="Doğrulama kodu gönderildi.", **_kurulum_ctx(o))
                except EpostaHatasi as h:
                    g.denetim("eposta_hatasi", f"Kurulum kodu gönderilemedi · {h}", basarili=False, kullanici="sistem", ip=ip)
                    o.pop("e", None)
                    hata = "Doğrulama kodu gönderilemedi. SMTP ayarlarını ve adresi kontrol edip tekrar deneyin."
        session["on"] = o if o.get("e") else {k: v for k, v in o.items() if k != "e"}
        return _sayfa("kod" if o.get("e") else "kurulum", 400, hata=hata, **_kurulum_ctx(session["on"]))
    if islem == "dogrula" and o.get("e"):
        sonuc, kalan = kod_dogrula("kurulum", f"{o['n']}|{o['e']}", request.form.get("kod"))
        if sonuc == "ok":
            return _kurulum_bitir(o["e"], ip)
        if sonuc != "yok":
            yanlis_say(ip)
            g.denetim("2fa_yanlis_kod", f"Kurulum doğrulama kodu yanlış · kalan hak {kalan}", basarili=False, kullanici="anonim", ip=ip)
        hata = ("Kodun süresi doldu. Yeni kod isteyin." if sonuc == "yok" else
                "Bu kodun deneme hakkı bitti. Yeni kod isteyin." if sonuc == "tukendi" else f"Doğrulama kodu hatalı. Kalan deneme hakkı: {kalan}.")
        return _sayfa("kod", 400, hata=hata, **_kurulum_ctx(o))
    return redirect(url_for("hesap.kurulum"))


def _kurulum_bitir(eposta, ip):
    an = simdi()
    with closing(_db()) as c, c:
        c.execute("UPDATE hesap SET eposta = ?, dogrulandi = 1, dogrulama = ?, kurulum = ? WHERE id = 1 AND eposta IS NULL", (eposta, an, an))
    g.denetim("eposta_tanimlandi", f"Güvenlik e-postası tanımlandı: {maske(eposta)}", kullanici=_c["admin_user"], ip=ip)
    g.denetim("eposta_dogrulandi", f"{maske(eposta)} adresi doğrulandı", kullanici=_c["admin_user"], ip=ip)
    kodlar = kurtarma_uret()
    g.denetim("kurtarma_kodlari_yenilendi", f"{len(kodlar)} kurtarma kodu üretildi (ilk kurulum)", kullanici=_c["admin_user"], ip=ip)
    with closing(_db()) as c, c:
        c.execute("UPDATE hesap SET epok = epok + 1 WHERE id = 1")
    _giris_tamamla(ip, "ilk kurulum")
    return _sayfa("kodlar", kodlar=kodlar, baslik="Kurtarma Kodlarınız")


# --------------------------------------------------------------------------
# E-posta degistirme (ortak mantik)
# --------------------------------------------------------------------------
def degisim_aktif():
    """Suresi dolanlari kapatir; aktif talebi (varsa) dondurur."""
    an = simdi()
    with closing(_db()) as c, c:
        c.execute(f"UPDATE eposta_degisimleri SET durum = 'suresi_doldu' WHERE durum IN {AKTIF_DURUMLAR!r} AND bitis < ?", (an,))
        r = c.execute(f"SELECT * FROM eposta_degisimleri WHERE durum IN {AKTIF_DURUMLAR!r} ORDER BY id DESC LIMIT 1").fetchone()
    return dict(r) if r else None


def _degisim_guncelle(did, **alanlar):
    kolonlar = ", ".join(f"{k} = ?" for k in alanlar)
    with closing(_db()) as c, c:
        c.execute(f"UPDATE eposta_degisimleri SET {kolonlar} WHERE id = ?", (*alanlar.values(), did))


def _degisim_olustur(tur, durum, omur, ip, token=None):
    with closing(_db()) as c, c:
        return c.execute("INSERT INTO eposta_degisimleri (tur, durum, token, olusma, bitis, ip) VALUES (?, ?, ?, ?, ?, ?)",
                         (tur, durum, token, simdi(), simdi() + omur, ip)).lastrowid


def yeni_eposta_gonder(d, eposta, ip):
    """Onaylanmis bir talepte yeni adrese kod yollar. Hata mesaji ya da None dondurur."""
    yeni = eposta_normal(eposta)
    if not yeni:
        return "Geçerli bir e-posta adresi girin."
    if yeni == kayitli_eposta():
        return "Yeni adres mevcut adresle aynı olamaz."
    if d["durum"] not in ("onaylandi", "dogrulama") or d["bitis"] < simdi():
        return "Bu talebin süresi doldu ya da henüz onaylanmadı."
    izin, mesaj = gonderim_izni(f"ye:{d['id']}")
    if not izin:
        return mesaj
    if not smtp_hazir():
        return "E-posta servisi yapılandırılmamış."
    gonderim_isle(f"ye:{d['id']}")
    kod = kod_uret("yeni_eposta", f"{d['id']}|{yeni}")
    try:
        kod_postasi(yeni, kod, "Arslan Web yeni güvenlik e-postası doğrulama")
    except EpostaHatasi as h:
        g.denetim("eposta_hatasi", f"Yeni e-posta kodu gönderilemedi · {h}", basarili=False, ip=ip)
        return "Doğrulama kodu gönderilemedi. Adresi kontrol edip tekrar deneyin."
    _degisim_guncelle(d["id"], durum="dogrulama", yeni_eposta=yeni, bitis=simdi() + DOGRULAMA_OMRU)
    g.denetim("2fa_kod_gonderildi", f"Yeni e-posta doğrulama kodu {maske(yeni)} adresine gönderildi", ip=ip)
    return None


def yeni_eposta_dogrula(d, kod, ip):
    """(tamam_mi, mesaj). Basariliysa e-posta degistirilir, tum oturumlar kapanir."""
    if d["durum"] != "dogrulama" or not d["yeni_eposta"]:
        return False, "Önce yeni e-posta adresini girin."
    if kilitli(ip):
        return False, KILIT_MESAJI
    sonuc, kalan = kod_dogrula("yeni_eposta", f"{d['id']}|{d['yeni_eposta']}", kod)
    if sonuc == "ok":
        eposta_ata(d, ip)
        return True, "E-posta adresi doğrulandı ve değiştirildi."
    if sonuc == "yok":
        return False, "Kodun süresi doldu. Yeni kod isteyin."
    yanlis_say(ip)
    g.denetim("2fa_yanlis_kod", f"Yeni e-posta doğrulama kodu yanlış · kalan hak {kalan}", basarili=False, ip=ip)
    if sonuc == "tukendi":
        g.denetim("hesap_kilitlendi", "Yeni e-posta kodu 5 yanlış denemeyle geçersiz kılındı", basarili=False, ip=ip)
        bildir("Çok sayıda yanlış doğrulama kodu", "Yeni e-posta doğrulaması", "Kod geçersiz kılındı (5 yanlış deneme)", ip)
        return False, "Bu kodun deneme hakkı bitti. Yeni kod isteyin."
    return False, f"Doğrulama kodu hatalı. Kalan deneme hakkı: {kalan}."


def eposta_ata(d, ip, kullanici=None):
    """Yeni adres dogrulandiktan sonra eskinin yerine yazilir; oturumlar kapatilir; eski adrese bildirim gider."""
    eski, yeni = kayitli_eposta(), d["yeni_eposta"]
    an = simdi()
    with closing(_db()) as c, c:
        c.execute("UPDATE hesap SET eposta = ?, dogrulandi = 1, dogrulama = ? WHERE id = 1", (yeni, an))
        c.execute("UPDATE eposta_degisimleri SET durum = 'tamamlandi' WHERE id = ?", (d["id"],))
        c.execute("UPDATE dogrulama_kodlari SET kullanildi = 1 WHERE kullanildi = 0")
    kisi = kullanici or _c["admin_user"]
    tur = "kurtarma_tamamlandi" if d["tur"] != "normal" else "eposta_degisim_tamamlandi"
    g.denetim("eposta_dogrulandi", f"{maske(yeni)} adresi doğrulandı", kullanici=kisi, ip=ip)
    g.denetim(tur, f"Güvenlik e-postası {maske(eski)} → {maske(yeni)} olarak değiştirildi ({'kurtarma' if d['tur'] != 'normal' else 'normal'})",
              kullanici=kisi, ip=ip)
    tum_oturumlari_kapat("e-posta değişikliği", ip=ip, kullanici=kisi)
    if eski:
        bildir("Güvenlik e-postası değiştirildi", "E-posta değişikliği", "Tamamlandı", ip, hedef=eski,
               ayrinti=f"Yönetici hesabının güvenlik e-postası {maske(yeni)} olarak değiştirildi. Tüm oturumlar kapatıldı.")


def _degisim_ozet(d):
    if not d:
        return None
    return {"id": d["id"], "tur": d["tur"], "durum": d["durum"], "bitis": d["bitis"],
            "yeni_maske": maske(d["yeni_eposta"]) if d["yeni_eposta"] else None,
            "bekle": bekleme_kalan(f"ye:{d['id']}")}


# ---- eski e-postadaki onay / red baglantisi (giris gerektirmez; baglantinin kendisi tek kullanimlik anahtardir) ----
def _token_ozeti(token):
    return hashlib.sha256(b"eposta-onay|" + _c["anahtar"] + token.encode()).hexdigest()


def _token_satiri(token):
    if not isinstance(token, str) or not 20 <= len(token) <= 80:
        return None
    degisim_aktif()
    with closing(_db()) as c:
        r = c.execute("SELECT * FROM eposta_degisimleri WHERE token = ? AND durum = 'onay_bekliyor' AND bitis >= ?",
                      (_token_ozeti(token), simdi())).fetchone()
    return dict(r) if r else None


@bp.route("/eposta/onay/<token>", methods=["GET", "POST"])
def eposta_onay(token):
    ip = g.istek_ip() or ""
    if hiz_say(f"tk:{ip}", 600) >= 20:
        return _sayfa("mesaj", 429, baslik="Çok fazla istek", metin="Bir süre sonra yeniden deneyin.", durum="bad")
    hiz_ekle(f"tk:{ip}")
    d = _token_satiri(token)
    if not d:
        return _sayfa("mesaj", 404, baslik="Bağlantı geçersiz", metin="Bu bağlantı geçersiz, süresi dolmuş ya da daha önce kullanılmış.", durum="bad")
    if request.method == "GET":
        karar = request.args.get("karar") if request.args.get("karar") in ("onayla", "reddet") else None
        return _sayfa("onay", baslik="E-posta Değişikliği Onayı", token=token, karar=karar, maske=maske(kayitli_eposta()),
                      eylem=url_for("hesap.eposta_onay", token=token))
    karar = request.form.get("karar")
    if karar not in ("onayla", "reddet"):
        abort(400)
    yeni_durum = "onaylandi" if karar == "onayla" else "reddedildi"
    with closing(_db()) as c, c:
        c.execute("BEGIN IMMEDIATE")
        # tek kullanimlik: yalnizca hala bekleyen talep guncellenir
        etkilenen = c.execute("UPDATE eposta_degisimleri SET durum = ?, token = NULL, bitis = ? WHERE id = ? AND durum = 'onay_bekliyor' AND bitis >= ?",
                              (yeni_durum, simdi() + ASAMA_OMRU if karar == "onayla" else simdi(), d["id"], simdi())).rowcount
    if not etkilenen:
        return _sayfa("mesaj", 409, baslik="Bağlantı kullanılmış", metin="Bu talep için karar zaten verilmiş.", durum="bad")
    if karar == "onayla":
        g.denetim("eposta_degisim_onaylandi", "E-posta değişikliği eski e-posta sahibi tarafından onaylandı", kullanici="eski e-posta", ip=ip)
        bildir("E-posta değişikliği onaylandı", "E-posta değişikliği", "Onaylandı · yeni adres tanımlama aşaması başladı", ip,
               ayrinti="Yönetici paneline dönerek yeni e-posta adresini 30 dakika içinde tanımlayabilirsiniz.")
        return _sayfa("mesaj", baslik="Onayınız alındı", durum="ok",
                      metin="Yönetici paneline dönün: Hesap Güvenliği sayfasında yeni e-posta adresini tanımlayabilirsiniz (30 dakika geçerli).")
    g.denetim("eposta_degisim_reddedildi", "E-posta değişikliği eski e-posta sahibi tarafından REDDEDİLDİ", basarili=False, kullanici="eski e-posta", ip=ip)
    g.supheli_kaydet("eposta_degisim_reddi", "yuksek", "E-posta değiştirme talebi reddedildi",
                     "Kayıtlı e-posta sahibi, yönetici hesabının güvenlik e-postasını değiştirme talebini reddetti. Talebi başlatan oturum şüpheli olabilir.",
                     anahtar=f"eposta_red:{d['id']}", ip=d.get("ip"))
    bildir("E-posta değişikliği reddedildi", "E-posta değişikliği", "Reddedildi · mevcut e-posta korunuyor", ip,
           ayrinti="Talep iptal edildi. Bu talebi siz başlatmadıysanız yönetici parolanızı hemen değiştirin.")
    return _sayfa("mesaj", baslik="Talep reddedildi", durum="ok",
                  metin="E-posta değişikliği iptal edildi, mevcut e-posta adresi korunuyor. Bu talebi siz başlatmadıysanız yönetici parolanızı değiştirmenizi öneririz.")


# --------------------------------------------------------------------------
# Kurtarma: eski e-postaya erisilemiyorsa (kurtarma kodu + parola + yeni e-posta dogrulamasi)
# --------------------------------------------------------------------------
def _kurtarma_durum():
    k = session.get("kurtarma")
    if not isinstance(k, dict):
        return None
    d = degisim_aktif()
    if d and d["id"] == k.get("d") and d["tur"] == "kurtarma":
        return d
    return None


def _kurtarma_ctx(d=None):
    yeni = d["yeni_eposta"] if d else None
    return dict(baslik="Hesap Kurtarma", eylem=url_for("hesap.kurtarma"), tekrar=url_for("hesap.kurtarma"),
                maske=maske(yeni) if yeni else None, bekle=bekleme_kalan(f"ye:{d['id']}") if d else 0, kurtarma=False,
                eski=maske(kayitli_eposta()))


@bp.route("/kurtarma", methods=["GET", "POST"])
def kurtarma():
    if not kayitli_eposta():
        return redirect(url_for("login"))
    ip = g.istek_ip() or ""
    d = _kurtarma_durum()
    adim = "kurtarma_basla" if not d else ("kurtarma_eposta" if d["durum"] == "onaylandi" else "kod")
    if request.method == "GET":
        return _sayfa(adim, **_kurtarma_ctx(d))
    if kilitli(ip):
        return _sayfa(adim, 429, hata=KILIT_MESAJI, **_kurtarma_ctx(d))
    islem = request.form.get("islem", "")
    if not d:
        if islem != "baslat":
            return redirect(url_for("hesap.kurtarma"))
        # Parola VE kurtarma kodu birlikte dogrulanir; parola yanlissa kod tuketilmez.
        if not parola_dogru_mu(request.form.get("sifre")) or not kurtarma_kodu_tuket(request.form.get("kod")):
            yanlis_say(ip)
            g.denetim("kurtarma_reddedildi", "Hesap kurtarma denemesi reddedildi (kurtarma kodu ya da parola hatalı)", basarili=False, kullanici="anonim", ip=ip)
            basarisiz_bildir(ip, "hatalı kurtarma denemesi")
            return _sayfa("kurtarma_basla", 400, hata="Kurtarma kodu veya parola hatalı.", **_kurtarma_ctx())
        eski_aktif = degisim_aktif()
        if eski_aktif:
            _degisim_guncelle(eski_aktif["id"], durum="iptal")
            g.denetim("eposta_degisim_iptal", f"Kurtarma süreci başladığı için bekleyen e-posta değiştirme talebi #{eski_aktif['id']} iptal edildi", ip=ip)
        did = _degisim_olustur("kurtarma", "onaylandi", ASAMA_OMRU, ip)
        session.clear()
        session["kurtarma"] = {"d": did, "t": time.time()}
        g.denetim("kurtarma_kodu_kullanildi", f"Bir kurtarma kodu kullanıldı · kalan {kurtarma_kalan()}", kullanici="anonim", ip=ip)
        g.denetim("kurtarma_basladi", "Hesap kurtarma süreci başladı (parola yeniden doğrulandı)", kullanici="anonim", ip=ip)
        bildir("Hesap kurtarma işlemi başlatıldı", "Hesap kurtarma", "Başladı · kurtarma kodu ve parola doğrulandı", ip,
               ayrinti="Eski e-postanıza erişilemediği için kurtarma kodu ile hesap kurtarma başlatıldı. Siz yapmadıysanız yönetici parolanızı hemen değiştirin.")
        return redirect(url_for("hesap.kurtarma"))
    if islem == "eposta" and d["durum"] in ("onaylandi", "dogrulama"):
        hata = yeni_eposta_gonder(d, request.form.get("eposta"), ip)
        d = _kurtarma_durum()
        return _sayfa("kod" if not hata else adim, 400 if hata else 200, hata=hata, bilgi=None if hata else "Doğrulama kodu yeni adrese gönderildi.",
                      **_kurtarma_ctx(d))
    if islem == "tekrar" and d["durum"] == "dogrulama":
        hata = yeni_eposta_gonder(d, d["yeni_eposta"], ip)
        return _sayfa("kod", 429 if hata else 200, hata=hata, bilgi=None if hata else "Yeni doğrulama kodu gönderildi.", **_kurtarma_ctx(_kurtarma_durum()))
    if islem == "geri" and d["durum"] == "dogrulama":
        _degisim_guncelle(d["id"], durum="onaylandi", yeni_eposta=None)
        return redirect(url_for("hesap.kurtarma"))
    if islem == "dogrula" and d["durum"] == "dogrulama":
        tamam, mesaj = yeni_eposta_dogrula(d, request.form.get("kod"), ip)
        if tamam:
            yeni = d["yeni_eposta"]
            session.clear()
            return _sayfa("kurtarma_bitti", maske=maske(yeni), baslik="Kurtarma Tamamlandı")
        return _sayfa("kod", 400, hata=mesaj, **_kurtarma_ctx(_kurtarma_durum() or d))
    return redirect(url_for("hesap.kurtarma"))


# --------------------------------------------------------------------------
# Panel API (Hesap Guvenligi sayfasi): oturum + CSRF + gerektiginde parola yeniden dogrulamasi
# --------------------------------------------------------------------------
def _gerekli(f):
    from functools import wraps

    @wraps(f)
    def sarmal(*a, **k):
        if not session.get("giris"):
            return jsonify({"hata": "Oturum süresi doldu. Yeniden giriş yapın."}), 401
        return f(*a, **k)
    return sarmal


def _json():
    v = request.get_json(silent=True)
    return v if isinstance(v, dict) else abort(400, "Geçersiz istek gövdesi.")


def _parola_iste(veri, ip):
    if kilitli(ip):
        abort(429, KILIT_MESAJI)
    if not parola_dogru_mu(veri.get("sifre")):
        yanlis_say(ip)
        g.giris_kaydet(ip, _c["admin_user"], False, "hatali_bilgi")
        abort(403, "Parola hatalı.")


@bp.get("/api/hesap/durum")
@_gerekli
def api_durum():
    h = hesap_durumu()
    with closing(_db()) as c:
        olaylar = [dict(r) for r in c.execute(
            f"SELECT id, zaman, tur, aciklama, ip, basarili FROM denetim WHERE tur IN ({','.join('?' * len(HESAP_OLAYLARI))}) ORDER BY id DESC LIMIT 15",
            HESAP_OLAYLARI)]
    return jsonify(ikifa=bool(h["eposta"] and h["dogrulandi"]), eposta=maske(h["eposta"]) if h["eposta"] else None, dogrulandi=bool(h["dogrulandi"]),
                   dogrulama_zamani=h["dogrulama"], son_2fa=h["son_2fa"], kurtarma_kalan=kurtarma_kalan(), kurtarma_toplam=KURTARMA_ADEDI,
                   smtp=smtp_hazir(), panel_url=bool(panel_url()), oturum_saat=OTURUM_SAAT, degisim=_degisim_ozet(degisim_aktif()),
                   olaylar=olaylar, turler=HESAP_TURLERI, simdi=simdi())


@bp.post("/api/hesap/eposta/talep")
@_gerekli
def api_talep():
    veri, ip = _json(), g.istek_ip() or ""
    eski = kayitli_eposta()
    if not eski:
        abort(400, "Kayıtlı bir güvenlik e-postası yok.")
    _parola_iste(veri, ip)
    if degisim_aktif():
        abort(409, "Zaten devam eden bir e-posta değiştirme talebi var. Önce onu tamamlayın ya da iptal edin.")
    taban = panel_url()
    if not smtp_hazir() or not taban:
        abort(400, "E-posta servisi ya da PANEL_URL/DOMAIN ayarı eksik; onay bağlantısı gönderilemez.")
    token = secrets.token_urlsafe(32)
    try:
        did = _degisim_olustur("normal", "onay_bekliyor", ONAY_OMRU, ip, token=_token_ozeti(token))
    except sqlite3.IntegrityError:
        abort(409, "Zaten devam eden bir e-posta değiştirme talebi var.")
    onay, red = f"{taban}/eposta/onay/{token}?karar=onayla", f"{taban}/eposta/onay/{token}?karar=reddet"
    metin, htm = sablon("E-posta değiştirme talebi", [
        "Arslan Web yönetici hesabınızın güvenlik e-posta adresini değiştirmek için talep oluşturuldu. Bu işlemi siz mi başlattınız? "
        "Onaylamanız durumunda yeni e-posta adresinizi doğrulayabileceksiniz. Siz başlatmadıysanız talebi reddedin."],
        dugmeler=[("Evet, ben başlattım", onay, "#16a34a"), ("Hayır, talebi reddet", red, "#dc2626")],
        bilgi=[("Tarih ve saat", _tarih()), ("IP adresi", ip or "—"), ("İşlem", "Güvenlik e-postası değiştirme talebi"),
               ("Sonuç", "Onayınız bekleniyor")],
        alt_not="Bağlantılar 10 dakika geçerlidir ve yalnızca bir kez kullanılabilir.")
    try:
        eposta_gonder(eski, "Arslan Web · E-posta değiştirme talebi", metin, htm)
    except EpostaHatasi as h:
        _degisim_guncelle(did, durum="iptal")
        g.denetim("eposta_hatasi", f"E-posta değiştirme bildirimi gönderilemedi · {h}", basarili=False, ip=ip)
        abort(502, "Onay e-postası gönderilemedi, talep iptal edildi. SMTP ayarlarını kontrol edip tekrar deneyin.")
    g.denetim("eposta_degisim_talebi", f"E-posta değiştirme talebi oluşturuldu · onay bağlantısı {maske(eski)} adresine gönderildi", ip=ip)
    return jsonify(ok=True, mesaj=f"Onay bağlantısı {maske(eski)} adresine gönderildi (10 dakika geçerli).")


def _normal_degisim():
    d = degisim_aktif()
    if not d or d["tur"] != "normal":
        abort(409, "Aktif bir e-posta değiştirme talebi yok.")
    return d


@bp.post("/api/hesap/eposta/yeni")
@_gerekli
def api_yeni():
    d, ip = _normal_degisim(), g.istek_ip() or ""
    if d["durum"] == "onay_bekliyor":
        abort(409, "Önce eski e-posta adresinden onay verilmeli.")
    hata = yeni_eposta_gonder(d, _json().get("eposta") or d["yeni_eposta"], ip)
    if hata:
        abort(400, hata)
    return jsonify(ok=True, mesaj="Doğrulama kodu yeni adrese gönderildi (5 dakika geçerli).")


@bp.post("/api/hesap/eposta/dogrula")
@_gerekli
def api_dogrula():
    d, ip = _normal_degisim(), g.istek_ip() or ""
    tamam, mesaj = yeni_eposta_dogrula(d, _json().get("kod"), ip)
    if not tamam:
        abort(400, mesaj)
    return jsonify(ok=True, mesaj="E-posta değiştirildi. Güvenlik için tüm oturumlar kapatıldı; yeniden giriş yapın.", cikis=True)


@bp.post("/api/hesap/eposta/geri")
@_gerekli
def api_geri():
    d = _normal_degisim()
    if d["durum"] == "dogrulama":
        _degisim_guncelle(d["id"], durum="onaylandi", yeni_eposta=None)
    return jsonify(ok=True)


@bp.post("/api/hesap/eposta/iptal")
@_gerekli
def api_iptal():
    d = _normal_degisim()
    _degisim_guncelle(d["id"], durum="iptal", token=None)
    g.denetim("eposta_degisim_iptal", f"E-posta değiştirme talebi #{d['id']} yönetici tarafından iptal edildi")
    return jsonify(ok=True, mesaj="Talep iptal edildi. Mevcut e-posta adresi korunuyor.")


@bp.post("/api/hesap/kurtarma/yenile")
@_gerekli
def api_kurtarma_yenile():
    veri, ip = _json(), g.istek_ip() or ""
    if not kayitli_eposta():
        abort(400, "Önce güvenlik e-postası tanımlanmalı.")
    _parola_iste(veri, ip)
    kodlar = kurtarma_uret()
    g.denetim("kurtarma_kodlari_yenilendi", f"{len(kodlar)} yeni kurtarma kodu üretildi; eski kodların tamamı geçersiz oldu", ip=ip)
    bildir("Kurtarma kodları yenilendi", "Kurtarma kodları", "Yeni kodlar üretildi, eskileri geçersiz", ip)
    return jsonify(ok=True, kodlar=kodlar, mesaj="Yeni kurtarma kodları üretildi. Eski kodlar artık geçerli değil.")
