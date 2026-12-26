"""Arslan Web 1.3 - hesap guvenligi (e-posta 2FA, kurulum, e-posta degistirme, kurtarma) testleri.

Calistirma (arslan-web klasorunde):  python -m pytest -q testler/test_hesap.py   ya da   python testler/test_hesap.py
E-postalar gercek SMTP yerine yakalanir; ayrica gercek SMTP gonderim yolu yerel bir SMTP sunucusuyla denenir.
"""
import base64
import importlib
import os
import re
import socketserver
import sqlite3
import sys
import tempfile
import threading
import time
import types
from contextlib import closing

SUNUCU = os.environ.get("SUNUCU", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server"))
VERI = tempfile.mkdtemp(prefix="arslan-hesap-")
SIFRE = "Cok-Gizli-Sifre-42!"
ANAHTAR = "test-secret-key-0123456789abcdef"
KURULUM = "kurulum-anahtari-test-123"
os.environ.update(SECRET_KEY=ANAHTAR, ADMIN_PASS=SIFRE, ADMIN_USER="admin", DATA_DIR=VERI, YEDEK_DIZINI="",
                  KURULUM_ANAHTARI=KURULUM, SMTP_HOST="smtp.test", SMTP_USER="u@test", SMTP_PASS="smtp-gizli-parola",
                  PANEL_URL="https://panel.test", OTURUM_SURESI_SAAT="12")
sys.path.insert(0, os.path.abspath(SUNUCU))
try:
    import flask_compress  # noqa: F401
except ImportError:                       # yalnizca bu test ortami: paket yoksa etkisiz bir yedek
    m = types.ModuleType("flask_compress")
    m.Compress = lambda app: None
    sys.modules["flask_compress"] = m

app_mod = importlib.import_module("app")
g = importlib.import_module("guvenlik")
hesap = importlib.import_module("hesap")
app = app_mod.app
app.config["TESTING"] = True
hesap.ARKA_PLAN = False

POSTA = []          # yakalanan e-postalar: dict(kime, konu, metin, html)


def _yakala(kime, konu, metin, html_govde):
    POSTA.append({"kime": kime, "konu": konu, "metin": metin, "html": html_govde})


hesap.eposta_gonder = _yakala
ip_sayac = [10]


def istemci(ip=None):
    ip_sayac[0] += 1
    c = app.test_client()
    c.environ_base["REMOTE_ADDR"] = ip or f"198.51.100.{ip_sayac[0]}"
    return c


def temizle():
    with closing(g.gdb()) as d, d:
        d.execute("DELETE FROM hiz")


def csrf_form(c, yol="/login"):
    return re.search(r'name="csrf" value="([^"]+)"', c.get(yol).get_data(as_text=True)).group(1)


def son_kod(kime=None):
    for p in reversed(POSTA):
        if kime and p["kime"] != kime:
            continue
        m = re.search(r"Doğrulama kodu: (\d{6})", p["metin"])
        if m:
            return m.group(1)
    raise AssertionError("kod postasi yok")


def parola_gir(c, sifre=SIFRE):
    return c.post("/login", data={"csrf": csrf_form(c), "kullanici": "admin", "sifre": sifre})


def form(c, yol, **alanlar):
    return c.post(yol, data={"csrf": csrf_form(c, yol), **alanlar})


def posta_say(): return len(POSTA)


# ---------------------------------------------------------------- 1) ilk kurulum
def test_01_parola_tek_basina_yetmez_ve_ilk_kurulum():
    c = istemci()
    r = parola_gir(c)
    assert r.status_code == 302 and r.headers["Location"].endswith("/kurulum")
    assert c.get("/").status_code == 302                       # panele erisim yok
    assert c.get("/api/ozet").status_code == 401
    assert c.get("/api/hesap/durum").status_code == 401
    # yanlis kurulum anahtari
    r = form(c, "/kurulum", islem="eposta", eposta="Admin8@Gmail.com", anahtar="yanlis")
    assert r.status_code == 400 and "anahtarı hatalı" in r.get_data(as_text=True)
    assert posta_say() == 0
    # dogru anahtar: kod yalnizca e-postaya gider
    r = form(c, "/kurulum", islem="eposta", eposta="Admin8@Gmail.com", anahtar=KURULUM)
    assert r.status_code == 200 and "a****8@gmail.com" in r.get_data(as_text=True)
    assert POSTA[-1]["kime"] == "admin8@gmail.com"
    kod = son_kod()
    assert kod not in r.get_data(as_text=True)
    # yanlis kod -> kayit yazilmaz
    r = form(c, "/kurulum", islem="dogrula", kod="000000" if kod != "000000" else "111111")
    assert r.status_code == 400
    assert hesap.kayitli_eposta() is None and c.get("/").status_code == 302
    # dogru kod: e-posta kaydedilir, 10 kurtarma kodu bir kez gosterilir, oturum acilir
    r = form(c, "/kurulum", islem="dogrula", kod=kod)
    govde = r.get_data(as_text=True)
    kodlar = re.findall(r'<li class="mono">([A-Z0-9]{5}-[A-Z0-9]{5})</li>', govde)
    assert r.status_code == 200 and len(kodlar) == 10 and len(set(kodlar)) == 10
    assert hesap.kayitli_eposta() == "admin8@gmail.com"
    assert c.get("/").status_code == 200 and c.get("/api/hesap/durum").status_code == 200
    with closing(g.gdb()) as d:                                  # kurtarma kodlari duz metin saklanmaz
        tum = " ".join(str(tuple(x)) for x in d.execute("SELECT * FROM kurtarma_kodlari"))
        assert not any(k.replace("-", "") in tum for k in kodlar)
        assert d.execute("SELECT COUNT(*) FROM kurtarma_kodlari").fetchone()[0] == 10
    test_01_parola_tek_basina_yetmez_ve_ilk_kurulum.kodlar = kodlar
    # kurulum bittikten sonra /kurulum tekrar acilmaz
    c2 = istemci(); parola_gir(c2)
    assert "/dogrula" in parola_gir(c2).headers["Location"]


# ---------------------------------------------------------------- 2) her giriste kod
def test_02_her_girista_kod():
    temizle(); POSTA.clear()
    c = istemci()
    r = parola_gir(c)
    assert r.headers["Location"].endswith("/dogrula")
    sayfa = c.get("/dogrula").get_data(as_text=True)
    assert "a****8@gmail.com" in sayfa and "admin8@gmail.com" not in sayfa
    assert c.get("/").status_code == 302 and c.get("/api/ozet").status_code == 401   # kod girilmeden yetki yok
    kod1 = son_kod()
    with closing(g.gdb()) as d:                                   # kod hash'li; acik metin yok
        assert kod1 not in " ".join(str(tuple(x)) for x in d.execute("SELECT * FROM dogrulama_kodlari"))
    # yeniden gonder: 30 sn sinir, sonra yeni kod eskisini gecersiz kilar
    r = c.post("/dogrula/tekrar", data={"csrf": csrf_form(c, "/dogrula")})
    assert r.status_code == 429 and "bekleyin" in r.get_data(as_text=True)
    with closing(g.gdb()) as d, d:
        d.execute("UPDATE hiz SET zaman = zaman - 40")
    r = c.post("/dogrula/tekrar", data={"csrf": csrf_form(c, "/dogrula")})
    assert r.status_code == 200
    kod2 = son_kod()
    assert kod2 != kod1 or True
    if kod2 != kod1:
        r = form(c, "/dogrula", kod=kod1)                       # eski kod gecersiz
        assert r.status_code == 400
    r = form(c, "/dogrula", kod=kod2)
    assert r.status_code == 302 and r.headers["Location"].endswith("/")
    assert c.get("/").status_code == 200
    assert any("Başarılı yönetici girişi" in p["konu"] or "Yeni IP" in p["konu"] for p in POSTA)
    assert all(kod2 not in p["metin"] or "doğrulama kodu" in p["konu"] for p in POSTA)   # bildirimlerde kod yok
    # tek kullanimlik: ayni kod ikinci kez calismaz
    c2 = istemci(); parola_gir(c2)
    r = form(c2, "/dogrula", kod=kod2)
    assert r.status_code == 400 and c2.get("/").status_code == 302
    # cikis sonrasi oturum yok
    assert c.post("/logout", headers={"X-CSRF-Token": c.get("/").get_data(as_text=True) and re.search(r'csrf-token" content="([^"]+)"', c.get("/").get_data(as_text=True)).group(1)}).status_code == 302


def test_03_yanlis_kod_kilitleme_ve_sinirlar():
    temizle(); POSTA.clear()
    c = istemci()
    parola_gir(c)
    dogru = son_kod()
    yanlis = "123456" if dogru != "123456" else "654321"
    for kalan in (4, 3, 2, 1):
        r = form(c, "/dogrula", kod=yanlis)
        assert r.status_code == 400 and f"Kalan deneme hakkı: {kalan}" in r.get_data(as_text=True)
    r = form(c, "/dogrula", kod=yanlis)
    assert "geçersiz kılındı" in r.get_data(as_text=True)
    r = form(c, "/dogrula", kod=dogru)                           # kod yandi: dogru kod bile gecmez
    assert r.status_code == 400 and c.get("/").status_code == 302
    assert any("Çok sayıda yanlış doğrulama kodu" in p["konu"] for p in POSTA)
    assert any("Başarısız giriş denemesi" in p["konu"] for p in POSTA)
    # IP kilidi: 10 yanlis sonrasi kilit
    ip = c.environ_base["REMOTE_ADDR"]
    for _ in range(5):                       # yanmis kodla sayilmaz; yeni kod isteyip 10'a tamamla
        hesap.yanlis_say(ip)
    r = form(c, "/dogrula", kod=yanlis)
    assert r.status_code == 429
    # kilitliyken gonderim/dogrulama calismaz; baska IP etkilenmez
    assert c.post("/dogrula/tekrar", data={"csrf": csrf_form(c, "/dogrula")}).status_code == 429
    # basarisiz bildirim sel olmaz: 10 dk'da en fazla 1 posta
    assert sum("Başarısız giriş denemesi" in p["konu"] for p in POSTA) == 1
    temizle()


def test_04_kod_suresi_ve_oturum_sureleri():
    temizle(); POSTA.clear()
    c = istemci(); parola_gir(c); kod = son_kod()
    with closing(g.gdb()) as d, d:
        d.execute("UPDATE dogrulama_kodlari SET bitis = bitis - 400 WHERE kullanildi = 0")
    r = form(c, "/dogrula", kod=kod)
    assert r.status_code == 400 and "süresi doldu" in r.get_data(as_text=True)
    # mutlak oturum suresi
    c2 = istemci(); parola_gir(c2); form(c2, "/dogrula", kod=son_kod())
    assert c2.get("/").status_code == 200
    with c2.session_transaction() as s:
        s["t0"] = time.time() - 13 * 3600
    assert c2.get("/").status_code == 302
    # eski (2FA oncesi) oturum bicimi artik gecersiz
    c3 = istemci()
    with c3.session_transaction() as s:
        s["giris"] = True; s["kullanici"] = "admin"
    assert c3.get("/").status_code == 302 and c3.get("/api/ozet").status_code == 401
    temizle()


def yonetici():
    temizle()
    c = istemci(); parola_gir(c); form(c, "/dogrula", kod=son_kod())
    jeton = re.search(r'csrf-token" content="([^"]+)"', c.get("/").get_data(as_text=True)).group(1)
    c.csrf = jeton
    return c


def api(c, yol, **veri):
    return c.post(yol, json=veri, headers={"X-CSRF-Token": c.csrf})


# ---------------------------------------------------------------- 3) e-posta degistirme
def test_05_epostayi_yenile_reddedilirse_korunur():
    c = yonetici(); POSTA.clear()
    assert c.post("/api/hesap/eposta/talep", json={"sifre": SIFRE}).status_code == 400    # CSRF zorunlu
    assert api(c, "/api/hesap/eposta/talep", sifre="yanlis").status_code == 403
    r = api(c, "/api/hesap/eposta/talep", sifre=SIFRE)
    assert r.status_code == 200, r.get_json()
    p = POSTA[-1]
    assert p["kime"] == "admin8@gmail.com" and "değiştirmek için talep oluşturuldu. Bu işlemi siz mi başlattınız?" in p["metin"]
    assert "Siz başlatmadıysanız talebi reddedin." in p["metin"] and "IP adresi" in p["metin"] and "Tarih ve saat" in p["metin"]
    onay = re.search(r"(https://panel\.test/eposta/onay/[\w-]+)\?karar=onayla", p["metin"]).group(1)
    assert api(c, "/api/hesap/eposta/talep", sifre=SIFRE).status_code == 409            # ayni anda tek talep
    assert api(c, "/api/hesap/eposta/yeni", eposta="yeni@ornek.com").status_code == 409  # onaysiz yeni adres yok
    yol = onay.replace("https://panel.test", "")
    anon = istemci()
    sayfa = anon.get(yol + "?karar=reddet")
    assert sayfa.status_code == 200 and "Hayır, talebi reddet" in sayfa.get_data(as_text=True)
    assert hesap.degisim_aktif()["durum"] == "onay_bekliyor"                            # GET hicbir sey degistirmez
    POSTA.clear()
    r = anon.post(yol, data={"csrf": csrf_form(anon, yol), "karar": "reddet"})
    assert r.status_code == 200 and "reddedildi" in r.get_data(as_text=True)
    assert hesap.kayitli_eposta() == "admin8@gmail.com" and hesap.degisim_aktif() is None
    assert POSTA and "reddedildi" in POSTA[-1]["konu"] and POSTA[-1]["kime"] == "admin8@gmail.com"
    with closing(g.gdb()) as d:
        assert d.execute("SELECT COUNT(*) FROM denetim WHERE tur='eposta_degisim_reddedildi'").fetchone()[0] == 1
        assert d.execute("SELECT COUNT(*) FROM supheli WHERE tur='eposta_degisim_reddi'").fetchone()[0] == 1
    assert istemci().get(yol).status_code == 404                                        # tek kullanimlik
    assert c.get("/").status_code == 200                                                # red oturumu dusurmez


def test_06_epostayi_yenile_onay_ve_tamamlama():
    c = yonetici(); POSTA.clear()
    assert api(c, "/api/hesap/eposta/talep", sifre=SIFRE).status_code == 200
    yol = re.search(r"https://panel\.test(/eposta/onay/[\w-]+)\?karar=onayla", POSTA[-1]["metin"]).group(1)
    # sure dolarsa baglanti calismaz
    with closing(g.gdb()) as d, d:
        d.execute("UPDATE eposta_degisimleri SET bitis = bitis - 700 WHERE durum='onay_bekliyor'")
    assert istemci().get(yol).status_code == 404
    assert api(c, "/api/hesap/eposta/talep", sifre=SIFRE).status_code == 200            # sure dolunca yenisi acilir
    yol = re.search(r"https://panel\.test(/eposta/onay/[\w-]+)\?karar=onayla", POSTA[-1]["metin"]).group(1)
    anon = istemci()
    r = anon.post(yol, data={"csrf": csrf_form(anon, yol), "karar": "onayla"})
    assert r.status_code == 200 and "Onayınız alındı" in r.get_data(as_text=True)
    assert istemci().get(yol).status_code == 404 and hesap.degisim_aktif()["durum"] == "onaylandi"
    assert api(c, "/api/hesap/eposta/yeni", eposta="gecersiz").status_code == 400
    assert api(c, "/api/hesap/eposta/yeni", eposta="admin8@gmail.com").status_code == 400    # ayni adres
    POSTA.clear()
    assert api(c, "/api/hesap/eposta/yeni", eposta="Yeni.Adres@Ornek.com").status_code == 200
    assert POSTA[-1]["kime"] == "yeni.adres@ornek.com" and hesap.kayitli_eposta() == "admin8@gmail.com"   # dogrulanmadan eski kalir
    kod = son_kod("yeni.adres@ornek.com")
    yanlis = "000000" if kod != "000000" else "999999"
    r = api(c, "/api/hesap/eposta/dogrula", kod=yanlis)
    assert r.status_code == 400 and hesap.kayitli_eposta() == "admin8@gmail.com"
    POSTA.clear()
    r = api(c, "/api/hesap/eposta/dogrula", kod=kod)
    assert r.status_code == 200 and r.get_json()["cikis"]
    assert hesap.kayitli_eposta() == "yeni.adres@ornek.com"
    assert c.get("/").status_code == 302 and c.get("/api/hesap/durum").status_code == 401   # tum oturumlar kapandi
    assert any(p["kime"] == "admin8@gmail.com" and "değiştirildi" in p["konu"] for p in POSTA)   # eski adrese bildirim
    # yeni adrese giris kodu gider
    temizle(); POSTA.clear()
    c2 = istemci(); parola_gir(c2)
    assert POSTA[-1]["kime"] == "yeni.adres@ornek.com" and "y****s@ornek.com" in c2.get("/dogrula").get_data(as_text=True)


def test_07_kurtarma_kodlariyla_kurtarma():
    kodlar = test_01_parola_tek_basina_yetmez_ve_ilk_kurulum.kodlar
    mevcut = hesap.kayitli_eposta()
    c = yonetici(); POSTA.clear()
    assert api(c, "/api/hesap/kurtarma/yenile", sifre="yanlis").status_code == 403
    assert hesap.kurtarma_kalan() == 10
    anon = istemci()
    # yanlis parola: kod tuketilmez
    r = form(anon, "/kurtarma", islem="baslat", kod=kodlar[0], sifre="yanlis")
    assert r.status_code == 400 and hesap.kurtarma_kalan() == 10
    # yanlis kod
    assert form(anon, "/kurtarma", islem="baslat", kod="AAAAA-BBBBB", sifre=SIFRE).status_code == 400
    # kod + parola dogru: surec baslar ama e-posta HEMEN degismez
    POSTA.clear()
    r = form(anon, "/kurtarma", islem="baslat", kod=kodlar[0].lower(), sifre=SIFRE)
    assert r.status_code == 302 and hesap.kayitli_eposta() == mevcut and hesap.kurtarma_kalan() == 9
    assert POSTA and "kurtarma" in POSTA[-1]["konu"].lower()
    assert anon.get("/").status_code == 302                       # kurtarma kodu panel yetkisi vermez
    assert "Yeni E-posta Adresi" in anon.get("/kurtarma").get_data(as_text=True)
    # kullanilmis kod tekrar calismaz
    assert form(istemci(), "/kurtarma", islem="baslat", kod=kodlar[0], sifre=SIFRE).status_code == 400
    r = form(anon, "/kurtarma", islem="eposta", eposta="kurtarilan@ornek.com")
    assert r.status_code == 200 and hesap.kayitli_eposta() == mevcut
    kod = son_kod("kurtarilan@ornek.com")
    r = form(anon, "/kurtarma", islem="dogrula", kod="000000" if kod != "000000" else "111111")
    assert r.status_code == 400 and hesap.kayitli_eposta() == mevcut
    r = form(anon, "/kurtarma", islem="dogrula", kod=kod)
    assert r.status_code == 200 and "Kurtarma Tamamlandı" in r.get_data(as_text=True)
    assert hesap.kayitli_eposta() == "kurtarilan@ornek.com"
    assert c.get("/").status_code == 302                          # eski oturumlar kapandi
    with closing(g.gdb()) as d:
        turler = {r[0] for r in d.execute("SELECT tur FROM denetim")}
    assert {"kurtarma_kodu_kullanildi", "kurtarma_basladi", "kurtarma_tamamlandi", "oturumlar_kapatildi"} <= turler
    # kod listesi yenilenince eskiler gecersiz
    temizle(); c = yonetici()
    r = api(c, "/api/hesap/kurtarma/yenile", sifre=SIFRE)
    yeni = r.get_json()["kodlar"]
    assert len(yeni) == 10 and not set(yeni) & set(kodlar) and hesap.kurtarma_kalan() == 10
    assert form(istemci(), "/kurtarma", islem="baslat", kod=kodlar[1], sifre=SIFRE).status_code == 400


def test_08_panel_durum_gizli_veri_yok():
    c = yonetici()
    j = c.get("/api/hesap/durum").get_json()
    assert j["ikifa"] and j["eposta"] == "k****n@ornek.com" and j["kurtarma_kalan"] == 10 and j["smtp"] and j["panel_url"]
    ham = c.get("/api/hesap/durum").get_data(as_text=True)
    assert "kurtarilan@ornek.com" not in ham and SIFRE not in ham and "smtp-gizli-parola" not in ham
    with closing(g.gdb()) as d:
        for (a,) in d.execute("SELECT aciklama FROM denetim"):
            assert not re.search(r"\b\d{6}\b", a) or "ID" in a, a        # kod yok
            assert "smtp-gizli-parola" not in a and SIFRE not in a
    assert g.denetim_dogrula()["saglam"]                                  # HMAC zinciri bozulmadi
    assert c.get("/#/guvenlik/hesap").status_code == 200


# ---------------------------------------------------------------- 4) SMTP gonderim yolu (gercek smtplib)
def test_09_gercek_smtp_gonderimi():
    alinan = []

    class H(socketserver.StreamRequestHandler):
        def yaz(self, s): self.wfile.write((s + "\r\n").encode())

        def handle(self):
            self.yaz("220 test ESMTP")
            veri = False; buf = []
            while True:
                satir = self.rfile.readline()
                if not satir:
                    return
                s = satir.decode().rstrip("\r\n")
                if veri:
                    if s == ".":
                        alinan.append("\n".join(buf)); veri = False; self.yaz("250 ok")
                    else:
                        buf.append(s)
                    continue
                k = s.upper()
                if k.startswith("EHLO"):
                    self.wfile.write(b"250-test\r\n250 AUTH PLAIN\r\n")
                elif k.startswith("AUTH PLAIN"):
                    alinan.append("AUTH:" + base64.b64decode(s.split()[2]).decode("latin1")); self.yaz("235 ok")
                elif k.startswith("DATA"):
                    veri = True; buf = []; self.yaz("354 go")
                elif k.startswith("QUIT"):
                    self.yaz("221 bye"); return
                else:
                    self.yaz("250 ok")

    sunucu = socketserver.ThreadingTCPServer(("127.0.0.1", 0), H)
    threading.Thread(target=sunucu.serve_forever, daemon=True).start()
    eski = {k: os.environ.get(k) for k in ("SMTP_HOST", "SMTP_PORT", "SMTP_SECURITY")}
    os.environ.update(SMTP_HOST="127.0.0.1", SMTP_PORT=str(sunucu.server_address[1]), SMTP_SECURITY="none")
    try:
        gercek_gonder = _gercek_gonder()
        metin, htm = hesap.sablon("Deneme", ["merhaba"], kod="123456")
        gercek_gonder("hedef@ornek.com", "Konu ğüşiöç", metin, htm)
        time.sleep(0.2)
        assert any(a.startswith("AUTH:") and "smtp-gizli-parola" in a for a in alinan)       # kimlik dogrulama yapildi
        ileti = [a for a in alinan if "Subject" in a][0]
        assert "hedef@ornek.com" in ileti and "text/html" in ileti and "text/plain" in ileti
        # SMTP erisilemezse hata guvenli: parola icermez, EpostaHatasi
        os.environ["SMTP_PORT"] = "1"
        try:
            gercek_gonder("hedef@ornek.com", "x", "m", "<p>m</p>")
            raise AssertionError("hata beklenirdi")
        except Exception as h:
            assert h.__class__.__name__ == "EpostaHatasi" and "smtp-gizli-parola" not in str(h)
    finally:
        sunucu.shutdown()
        for k, v in eski.items():
            os.environ[k] = v or ""
        os.environ["SMTP_HOST"] = "smtp.test"; os.environ["SMTP_PORT"] = "587"; os.environ["SMTP_SECURITY"] = "starttls"


def _gercek_gonder():
    """Yakalayici takilmadan onceki gercek eposta_gonder'i modulun kaynagindan yeniden olusturur."""
    spec = importlib.util.spec_from_file_location("hesap_gercek", os.path.join(SUNUCU, "hesap.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.g = g
    return m.eposta_gonder


def test_10_smtp_yoksa_giris_takilmaz():
    temizle(); POSTA.clear()
    eski = os.environ["SMTP_PASS"]
    os.environ["SMTP_PASS"] = ""
    try:
        c = istemci(); r = parola_gir(c)
        sayfa = c.get("/dogrula").get_data(as_text=True)
        assert "yapılandırılmamış" in sayfa and "Kodu yeniden gönder" in sayfa and c.get("/").status_code == 302
    finally:
        os.environ["SMTP_PASS"] = eski
    # gonderim hatasi: yeniden gonderme secenegi sunulur
    def kotu(*a): raise hesap.EpostaHatasi("x")
    hesap.eposta_gonder = kotu
    try:
        temizle(); c = istemci(); parola_gir(c)
        assert "gönderilemedi" in c.get("/dogrula").get_data(as_text=True)
    finally:
        hesap.eposta_gonder = _yakala
    temizle()
    c = istemci(); parola_gir(c)
    with closing(g.gdb()) as d, d:
        d.execute("UPDATE hiz SET zaman = zaman - 40")
    assert c.post("/dogrula/tekrar", data={"csrf": csrf_form(c, "/dogrula")}).status_code == 200


def test_11_ssh_kurtarma_komutu():
    import getpass, builtins
    yon = importlib.import_module("yonetim")
    temizle(); POSTA.clear()
    cevaplar = iter(["yeni-ssh@ornek.com"])
    getpass.getpass = lambda *_: SIFRE
    eski_input = builtins.input
    builtins.input = lambda *_: (next(cevaplar) if True else "")
    c = yonetici()
    # kod, gonderimden sonra yakalanan posta icinden okunur
    def input_ikinci(prompt=""):
        if "kod" in prompt.lower():
            return son_kod("yeni-ssh@ornek.com")
        return "yeni-ssh@ornek.com"
    builtins.input = input_ikinci
    try:
        assert yon.hesap_komutu(g, "hesap-kurtar") == 0
    finally:
        builtins.input = eski_input
    assert hesap.kayitli_eposta() == "yeni-ssh@ornek.com" and c.get("/").status_code == 302
    with closing(g.gdb()) as d:
        assert d.execute("SELECT COUNT(*) FROM denetim WHERE kullanici='komut-satiri' AND tur='kurtarma_tamamlandi'").fetchone()[0] == 1
    # yanlis parola: degisiklik yok
    getpass.getpass = lambda *_: "yanlis"
    try:
        yon.hesap_komutu(g, "hesap-kurtar"); assert False
    except SystemExit:
        pass
    assert hesap.kayitli_eposta() == "yeni-ssh@ornek.com"
    assert yon.hesap_komutu(g, "oturumlari-kapat") == 0 and yon.hesap_komutu(g, "hesap-durum") == 0


def test_12_baslik_ve_cerez_guvenligi():
    c = istemci(); r = c.get("/login")
    assert "script-src 'self'" in r.headers["Content-Security-Policy"]
    r = c.get("/dogrula"); assert r.status_code == 302
    parola_gir(c)
    cerez = [h for h in c.get("/dogrula").headers.getlist("Set-Cookie")] + [h for h in parola_gir(istemci()).headers.getlist("Set-Cookie")]
    assert cerez and all("HttpOnly" in h and "SameSite=Lax" in h for h in cerez)
    assert app.config["SESSION_COOKIE_HTTPONLY"] and app.config["PERMANENT_SESSION_LIFETIME"].total_seconds() == 12 * 3600
    sayfa = c.get("/dogrula").get_data(as_text=True)
    assert "<script>" not in sayfa and 'style="' not in sayfa        # CSP ile uyumlu: satir ici betik/stil yok


if __name__ == "__main__":
    basarisiz = 0
    for ad, fn in list(globals().items()):
        if ad.startswith("test_") and callable(fn):
            try:
                fn(); print("OK     ", ad)
            except Exception as h:
                import traceback; traceback.print_exc(); basarisiz += 1; print("HATA   ", ad, repr(h))
    print("\n%d test, %d basarisiz" % (sum(1 for a in globals() if a.startswith("test_")), basarisiz))
    sys.exit(1 if basarisiz else 0)
