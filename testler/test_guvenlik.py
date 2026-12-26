"""Arslan Web guvenlik guncellemesi - otomatik testler (Flask test istemcisi + gercek soketler).

Calistirma:  python -m pytest -q testler/test_guvenlik.py   (arslan-web klasorunde)
"""
import importlib
import os
import re
import socket
import sqlite3
import sys
import tempfile
import time
import zipfile
from contextlib import closing

import pytest

SUNUCU = os.environ.get("SUNUCU", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server"))
VERI = tempfile.mkdtemp(prefix="arslan-test-")
SIFRE = "Cok-Gizli-Sifre-42!"
ANAHTAR = "test-secret-key-0123456789abcdef"
os.environ.update(SECRET_KEY=ANAHTAR, ADMIN_PASS=SIFRE, ADMIN_USER="admin", DATA_DIR=VERI, YEDEK_DIZINI="")
sys.path.insert(0, os.path.abspath(SUNUCU))

os.environ.update(SMTP_HOST="smtp.test", SMTP_USER="u@test", SMTP_PASS="x", KURULUM_ANAHTARI="k", PANEL_URL="https://panel.test")
try:
    import flask_compress  # noqa: F401
except ImportError:                       # yalnizca eksik paketli test ortami icin etkisiz yedek
    import types
    _m = types.ModuleType("flask_compress"); _m.Compress = lambda app: None; sys.modules["flask_compress"] = _m

app_mod = importlib.import_module("app")
g = importlib.import_module("guvenlik")
hesap = importlib.import_module("hesap")
app = app_mod.app
app.config["TESTING"] = True
# 1.3: giris artik e-posta kodu ister. Testlerde e-posta yakalanir, kayitli adres dogrudan tanimlanir.
_POSTA = []
hesap.ARKA_PLAN = False
hesap.eposta_gonder = lambda kime, konu, metin, html: _POSTA.append(metin)
with closing(g.gdb()) as _d, _d:
    _d.execute("UPDATE hesap SET eposta = 'test@ornek.com', dogrulandi = 1 WHERE id = 1")

ADMIN_IP = "198.51.100.10"
SALDIRGAN = "203.0.113.9"


def istemci(ip=ADMIN_IP):
    c = app.test_client()
    c.environ_base["REMOTE_ADDR"] = ip
    return c


def csrf_al(c):
    html = c.get("/login").get_data(as_text=True)
    return re.search(r'name="csrf" value="([^"]+)"', html).group(1)


def giris(c, sifre=SIFRE, kullanici="admin"):
    jeton = csrf_al(c)
    r = c.post("/login", data={"csrf": jeton, "kullanici": kullanici, "sifre": sifre})
    if r.status_code == 302 and r.headers["Location"].endswith("/dogrula"):      # 2. adim: e-posta kodu
        kod = re.search(r"Doğrulama kodu: (\d{6})", [m for m in _POSTA if "Doğrulama kodu:" in m][-1]).group(1)
        sayfa = c.get("/dogrula").get_data(as_text=True)
        r = c.post("/dogrula", data={"csrf": re.search(r'name="csrf" value="([^"]+)"', sayfa).group(1), "kod": kod})
        with closing(g.gdb()) as d, d:
            d.execute("DELETE FROM hiz")                                          # test hizi: kod gonderim sinirini sifirla
    return r, jeton


def yonetici():
    c = istemci()
    r, _ = giris(c)
    assert r.status_code == 302
    c.get("/")                     # tarayicidaki gibi: uygulama sayfasi CSRF jetonunu uretir
    with c.session_transaction() as s:
        jeton = s["csrf"]
    c.environ_base["HTTP_X_CSRF_TOKEN"] = jeton
    return c


def gdb():
    conn = sqlite3.connect(os.path.join(VERI, "guvenlik.db"))
    conn.row_factory = sqlite3.Row
    return conn


def dinleyici(adres="127.0.0.1"):
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind((adres, 0))
    s.listen(5)
    return s


# ---------------------------------------------------------------- 1. Giris
def test_01_mevcut_giris_sistemi():
    c = istemci()
    assert c.get("/").status_code == 302                       # girissiz ana sayfa -> login
    r, _ = giris(c, sifre="yanlis")
    assert r.status_code == 200 and "hatalı" in r.get_data(as_text=True)
    r, _ = giris(c)
    assert r.status_code == 302 and r.headers["Location"].endswith("/")
    assert c.get("/").status_code == 200
    # CSRF hala zorunlu
    assert c.post("/api/tara").status_code == 400
    with closing(gdb()) as d:
        assert d.execute("SELECT COUNT(*) FROM giris_denemeleri WHERE ip=? AND basarili=1", (ADMIN_IP,)).fetchone()[0] >= 1


# ---------------------------------------------------------------- 2-3. Dashboard ve sunucu verileri
def test_02_03_dashboard_ve_hedef_verileri():
    c = yonetici()
    s = dinleyici()
    port = s.getsockname()[1]
    r = c.post("/api/hedefler", json={"ad": "Yerel servis", "adres": "127.0.0.1", "port": port})
    assert r.status_code == 201
    hid = r.get_json()["id"]
    t = c.post(f"/api/hedefler/{hid}/test").get_json()
    assert t["basarili"] is True, t
    oz = c.get("/api/ozet").get_json()
    assert {"hedefler", "istatistik", "sunucu", "acik_olaylar"} <= set(oz)
    h = [x for x in oz["hedefler"] if x["id"] == hid][0]
    assert h["durum"] == "calisiyor" and h["adres"] == "127.0.0.1" and h["port"] == port
    assert 0 <= oz["sunucu"]["cpu"] <= 100 and 0 < oz["sunucu"]["ram"] <= 100
    n = c.get("/api/nabiz").get_json()
    assert {"toplam", "calisiyor", "aktif_alarm", "alarm_son", "alarmlar"} <= set(n)
    # Kesinti -> alarm (baglanti kesildi) -> kurtarma -> alarm cozulur
    s.close()
    for _ in range(2):
        c.post(f"/api/hedefler/{hid}/test")
    assert c.get(f"/api/hedefler/{hid}").get_json()["hedef"]["durum"] == "kesinti"
    g.kesinti_alarmlari()
    with closing(gdb()) as d:
        a = d.execute("SELECT * FROM alarmlar WHERE kural='baglanti' AND anahtar=? AND cozulme IS NULL", (f"hedef:{hid}",)).fetchone()
    assert a is not None and a["bildir"] == 0
    s2 = socket.socket(); s2.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s2.bind(("127.0.0.1", port)); s2.listen(1)
    assert c.post(f"/api/hedefler/{hid}/test").get_json()["basarili"] is True
    g.kesinti_alarmlari()
    with closing(gdb()) as d:
        assert d.execute("SELECT cozulme FROM alarmlar WHERE id=?", (a["id"],)).fetchone()[0] is not None
    s2.close()
    # Hedef degisikligi denetim kaydinda
    c.put(f"/api/hedefler/{hid}", json={"ad": "Yerel servis 2", "adres": "127.0.0.1", "port": port})
    with closing(gdb()) as d:
        turler = {r[0] for r in d.execute("SELECT tur FROM denetim")}
    assert {"hedef_eklendi", "hedef_guncellendi"} <= turler


# ---------------------------------------------------------------- 4-5. IP engelleme
def test_04_05_ip_engelleme_ve_kaldirma():
    c = yonetici()
    disaridan = istemci(SALDIRGAN)
    assert disaridan.get("/login").status_code == 200
    r = c.post("/api/guvenlik/ip/engel", json={"ip": SALDIRGAN, "neden": "Test engeli", "sure": 0})
    assert r.status_code == 201, r.get_json()
    eid = r.get_json()["id"]
    g.listeleri_yenile()
    assert disaridan.get("/login").status_code == 403
    assert disaridan.get("/api/ozet").status_code == 403
    assert disaridan.get("/").status_code == 403
    assert disaridan.get("/saglik").status_code == 200           # saglik kontrolu acik kalir
    assert c.get("/api/ozet").status_code == 200                 # yonetici etkilenmez
    g.bekleyen_erisimleri_yaz()
    with closing(gdb()) as d:
        assert d.execute("SELECT SUM(adet) FROM engelli_erisimler WHERE ip=?", (SALDIRGAN,)).fetchone()[0] >= 3
        assert d.execute("SELECT deneme FROM ip_engelleri WHERE id=?", (eid,)).fetchone()[0] >= 3
    # IPv6 ve CIDR
    assert c.post("/api/guvenlik/ip/engel", json={"ip": "2001:db8::/64", "neden": "v6", "sure": 60}).status_code == 201
    g.listeleri_yenile()
    assert istemci("2001:db8::77").get("/login").status_code == 403
    assert istemci("2001:db9::1").get("/login").status_code == 200
    # Dogrulama ve kendini kilitleme korumasi
    hatalar = {
        "999.1.1.1": 400, "abc": 400, "10.0.0.0/8": 400, "127.0.0.1": 400, "::1": 400,
        ADMIN_IP: 400, "198.51.100.0/24": 400,
    }
    for ip, kod in hatalar.items():
        r = c.post("/api/guvenlik/ip/engel", json={"ip": ip, "neden": "x", "sure": 0})
        assert r.status_code == kod, (ip, r.get_json())
    assert "kilitlememeniz" in c.post("/api/guvenlik/ip/engel", json={"ip": ADMIN_IP, "neden": "x"}).get_json()["hata"]
    assert c.post("/api/guvenlik/ip/engel", json={"ip": SALDIRGAN, "neden": "", "sure": 0}).status_code == 400
    # Izin listesi engeli gecersiz kilar ve cakisan engel reddedilir
    assert c.post("/api/guvenlik/ip/izin", json={"ip": "192.0.2.0/28", "aciklama": "ofis"}).status_code == 201
    assert c.post("/api/guvenlik/ip/engel", json={"ip": "192.0.2.5", "neden": "x"}).status_code == 400
    # Engeli kaldir
    assert c.delete(f"/api/guvenlik/ip/engel/{eid}").status_code == 200
    g.listeleri_yenile()
    assert disaridan.get("/login").status_code == 200
    with closing(gdb()) as d:
        turler = [r[0] for r in d.execute("SELECT tur FROM denetim")]
    assert "ip_engellendi" in turler and "ip_engeli_kaldirildi" in turler and "ip_izin_eklendi" in turler
    # Sureli engel suresi dolunca kaldirilir
    r = c.post("/api/guvenlik/ip/engel", json={"ip": "203.0.113.77", "neden": "sureli", "sure": 1})
    with closing(gdb()) as d, d:
        d.execute("UPDATE ip_engelleri SET bitis=? WHERE id=?", (int(time.time()) - 1, r.get_json()["id"]))
    g.listeleri_yenile()
    assert istemci("203.0.113.77").get("/login").status_code == 200
    g.temizlik()
    with closing(gdb()) as d:
        assert d.execute("SELECT COUNT(*) FROM ip_engelleri WHERE ag='203.0.113.77/32'").fetchone()[0] == 0


# ---------------------------------------------------------------- 6. Basarisiz giris kaydi
def test_06_basarisiz_girisler_kaydediliyor_sifre_yazilmiyor():
    c = istemci("192.0.2.200")
    for _ in range(3):
        giris(c, sifre="BuBirSifreDenemesi123")
    giris(c, kullanici="KullaniciAdinaYazilanSifre", sifre="x")
    with closing(gdb()) as d:
        satir = d.execute("SELECT COUNT(*) FROM giris_denemeleri WHERE ip='192.0.2.200' AND basarili=0").fetchone()[0]
    assert satir == 4
    y = yonetici()
    v = y.get("/api/guvenlik/girisler?durum=basarisiz&ip=192.0.2.200").get_json()
    assert v["sayfalama"]["toplam"] == 4 and all(k["basarili"] == 0 for k in v["kayitlar"])
    assert any(k["kullanici"] == "bilinmeyen kullanıcı adı" for k in v["kayitlar"])
    ip = [i for i in v["ipler"] if i["ip"] == "192.0.2.200"][0]
    assert ip["basarisiz"] == 4 and ip["ardisik"] == 4 and ip["supheli"] is True
    assert y.get("/api/guvenlik/girisler?ilk=2020-01-01&son=2020-01-02").get_json()["sayfalama"]["toplam"] == 0
    assert y.get("/api/guvenlik/girisler?ilk=bozuk").status_code == 400
    # Hicbir veritabani dosyasinda sifre ya da gizli anahtar yok
    for ad in os.listdir(VERI):
        yol = os.path.join(VERI, ad)
        if os.path.isfile(yol):
            icerik = open(yol, "rb").read()
            for gizli in (SIFRE, "BuBirSifreDenemesi123", "KullaniciAdinaYazilanSifre", ANAHTAR):
                assert gizli.encode() not in icerik, (ad, gizli)


# ---------------------------------------------------------------- 7. Denetim kaydi
def test_07_denetim_kaydi():
    c = yonetici()
    c.post("/logout", headers={"X-Requested-With": "fetch"})
    c = yonetici()
    v = c.get("/api/guvenlik/olaylar").get_json()
    assert v["kayitlar"][0]["id"] > v["kayitlar"][-1]["id"]          # en yeni ustte
    turler = {k["tur"] for k in v["kayitlar"]} | {r[0] for r in gdb().execute("SELECT tur FROM denetim")}
    assert {"giris_basarili", "giris_basarisiz", "cikis", "ip_engellendi", "hedef_eklendi"} <= turler
    k = v["kayitlar"][0]
    assert {"zaman", "tur", "aciklama", "kullanici", "ip", "basarili"} <= set(k)
    # Filtreler
    f = c.get("/api/guvenlik/olaylar?tur=giris_basarisiz").get_json()
    assert f["kayitlar"] and all(x["tur"] == "giris_basarisiz" and x["basarili"] == 0 for x in f["kayitlar"])
    assert all("192.0.2.200" in (x["ip"] or "") for x in c.get("/api/guvenlik/olaylar?ip=192.0.2.200").get_json()["kayitlar"])
    assert all("admin" in x["kullanici"] for x in c.get("/api/guvenlik/olaylar?kullanici=admin").get_json()["kayitlar"])
    assert c.get("/api/guvenlik/olaylar?tur=yok").status_code == 400
    # Sayfalama
    for i in range(60):
        g.denetim("servis", f"sayfalama testi {i}", kullanici="sistem", ip="")
    s1 = c.get("/api/guvenlik/olaylar?sayfa=1").get_json()
    s2 = c.get("/api/guvenlik/olaylar?sayfa=2").get_json()
    assert len(s1["kayitlar"]) == 50 and s2["kayitlar"] and s1["kayitlar"][-1]["id"] > s2["kayitlar"][0]["id"]
    # Hassas veri temizleme
    g.denetim("servis", f"deneme password={SIFRE} token=abc123 anahtar {ANAHTAR}", kullanici="sistem", ip="")
    son = gdb().execute("SELECT aciklama FROM denetim ORDER BY id DESC LIMIT 1").fetchone()[0]
    assert SIFRE not in son and ANAHTAR not in son and "abc123" not in son
    # Butunluk: saglam -> UPDATE engellenir -> elle bozulursa tespit edilir
    assert c.get("/api/guvenlik/olaylar/dogrula").get_json()["saglam"] is True
    with pytest.raises(sqlite3.DatabaseError):
        with closing(gdb()) as d, d:
            d.execute("UPDATE denetim SET aciklama='degisti' WHERE id=1")
    with pytest.raises(sqlite3.DatabaseError):
        with closing(gdb()) as d, d:
            d.execute("DELETE FROM denetim WHERE id=1")
    with closing(gdb()) as d, d:
        d.execute("DROP TRIGGER denetim_degistirilemez")
        d.execute("UPDATE denetim SET aciklama='sahte' WHERE id=2")
    s = c.get("/api/guvenlik/olaylar/dogrula").get_json()
    assert s["saglam"] is False and 2 in s["bozuk"]


def test_07b_denetim_yeniden_kurulum():
    # Silme tetikleyicisi yuzunden yukaridaki DELETE basarisiz olur; tetikleyicileri yeniden kuralim ve zinciri sifirlayalim
    with closing(gdb()) as d, d:
        d.execute("DROP TRIGGER IF EXISTS denetim_korunur")
        d.execute("DELETE FROM denetim")
    g.veritabani_hazirla()
    g.denetim("servis", "zincir yeniden basladi", kullanici="sistem", ip="")
    assert g.denetim_dogrula()["saglam"] is True


# ---------------------------------------------------------------- 8. Supheli etkinlik
def test_08_supheli_etkinlik():
    c = istemci("203.0.113.50")
    for _ in range(5):
        giris(c, sifre="yanlis")
    with closing(gdb()) as d:
        s = d.execute("SELECT * FROM supheli WHERE anahtar='giris:203.0.113.50'").fetchone()
    assert s is not None and s["onem"] in ("orta", "yuksek") and "doğrulanmış bir saldırı değildir" in s["neden"]
    # Ayni kayit tekrarlanmaz, tekrar sayisi artar
    giris(c, sifre="yanlis")
    with closing(gdb()) as d:
        assert d.execute("SELECT COUNT(*), MAX(tekrar) FROM supheli WHERE anahtar='giris:203.0.113.50'").fetchone()[:] == (1, 2)
    # Kaynak: CPU esigi (1 dakika), ani artis, disk
    y = yonetici()
    kurallar = y.get("/api/guvenlik/alarmlar").get_json()["kurallar"]
    for k in kurallar:
        if k["kural"] == "cpu":
            k.update(esik=50, sure=1)
        if k["kural"] == "disk":
            k.update(esik=1)
    assert y.put("/api/guvenlik/alarmlar/kurallar", json={"kurallar": kurallar}).status_code == 200
    an = int(time.time())
    with closing(gdb()) as d, d:
        for i in range(20):
            d.execute("INSERT OR REPLACE INTO sistem_ornekleri VALUES (?, 5, 30, 40, 20)", (an - 60 * (i + 1),))
    g.kaynak_analizi({"an": an, "cpu": 97.0, "ram": 35.0, "disk": 41.0, "baglanti": 900})
    with closing(gdb()) as d:
        turler = {r[0] for r in d.execute("SELECT tur FROM supheli")}
        alarmlar = {r[0] for r in d.execute("SELECT kural FROM alarmlar WHERE cozulme IS NULL")}
    assert {"cpu_yuksek", "cpu_ani_artis", "disk_kritik", "baglanti_artisi"} <= turler
    assert {"cpu", "disk"} <= alarmlar
    # Engelli IP erisimi
    y.post("/api/guvenlik/ip/engel", json={"ip": "203.0.113.60", "neden": "t"})
    g.listeleri_yenile()
    for _ in range(3):
        istemci("203.0.113.60").get("/")
    g.bekleyen_erisimleri_yaz()
    g.engelli_erisim_analizi()
    with closing(gdb()) as d:
        assert d.execute("SELECT COUNT(*) FROM supheli WHERE tur='engelli_ip_erisimi' AND ip='203.0.113.60'").fetchone()[0] == 1
    # API: filtre + durum degistirme
    v = y.get("/api/guvenlik/supheli?durum=acik").get_json()
    assert v["kayitlar"] and v["dagilim"]
    sid = v["kayitlar"][0]["id"]
    assert y.post(f"/api/guvenlik/supheli/{sid}/durum", json={"durum": "incelendi"}).status_code == 200
    assert y.post(f"/api/guvenlik/supheli/{sid}/durum", json={"durum": "bilinmiyor"}).status_code == 400
    assert all(k["onem"] == "orta" for k in y.get("/api/guvenlik/supheli?onem=orta&durum=").get_json()["kayitlar"])
    # Supheli sayisi alarmi (esik 5, pencere 60 dk)
    with closing(gdb()) as d:
        adet = d.execute("SELECT COUNT(*) FROM supheli WHERE onem != 'bilgi'").fetchone()[0]
    g.supheli_sayisi_kontrol()
    if adet >= 5:
        assert "supheli_etkinlik" in {r[0] for r in gdb().execute("SELECT kural FROM alarmlar WHERE cozulme IS NULL")}
    # Kaynak normale donunce CPU/disk alarmi cozulur
    for k in kurallar:
        if k["kural"] == "disk":
            k.update(esik=99)
    y.put("/api/guvenlik/alarmlar/kurallar", json={"kurallar": kurallar})
    g.kaynak_analizi({"an": an + 60, "cpu": 10.0, "ram": 35.0, "disk": 41.0, "baglanti": 20})
    with closing(gdb()) as d:
        acik = {r[0] for r in d.execute("SELECT kural FROM alarmlar WHERE cozulme IS NULL")}
    assert "cpu" not in acik and "disk" not in acik


# ---------------------------------------------------------------- 9. Port izleme
def test_09_port_izleme():
    s = dinleyici("0.0.0.0")
    port = s.getsockname()[1]
    sonuc = g.port_tara()                     # ilk tarama: taban
    assert sonuc["dinleyen"] >= 1
    y = yonetici()
    v = y.get("/api/guvenlik/portlar").get_json()
    p = [x for x in v["portlar"] if x["port"] == port and x["proto"] == "tcp"][0]
    assert p["pid"] == os.getpid() and p["islem"] and p["durum"] == "taban" and p["adres"] == "0.0.0.0"
    # Yeni port: iki taramada gorulunce acildi + alarm
    yeni = dinleyici("0.0.0.0")
    yport = yeni.getsockname()[1]
    g.port_tara()
    assert not [x for x in y.get("/api/guvenlik/portlar").get_json()["portlar"] if x["port"] == yport]
    g.port_tara()
    v = y.get("/api/guvenlik/portlar").get_json()
    yp = [x for x in v["portlar"] if x["port"] == yport][0]
    assert yp["durum"] == "beklenmeyen"
    assert any(d["port"] == yport and d["olay"] == "acildi" for d in v["degisiklikler"])
    with closing(gdb()) as d:
        assert d.execute("SELECT COUNT(*) FROM alarmlar WHERE kural='port_degisikligi' AND anahtar=? AND cozulme IS NULL", (f"tcp:{yport}",)).fetchone()[0] == 1
        assert d.execute("SELECT onem FROM supheli WHERE anahtar=?", (f"port:tcp:0.0.0.0:{yport}",)).fetchone()[0] == "yuksek"
    # Beklenen olarak isaretle -> alarm cozulur
    assert y.post("/api/guvenlik/portlar/beklenen", json={"proto": "tcp", "port": yport, "beklenen": True, "aciklama": "test"}).status_code == 200
    with closing(gdb()) as d:
        assert d.execute("SELECT COUNT(*) FROM alarmlar WHERE kural='port_degisikligi' AND anahtar=? AND cozulme IS NULL", (f"tcp:{yport}",)).fetchone()[0] == 0
    # Kapanan port: iki taramada yoksa kapandi
    yeni.close()
    g.port_tara(); g.port_tara()
    v = y.get("/api/guvenlik/portlar").get_json()
    assert not [x for x in v["portlar"] if x["port"] == yport]
    assert any(d["port"] == yport and d["olay"] == "kapandi" for d in v["degisiklikler"])
    # Elle tarama API'si ve gecersiz girdi
    assert y.post("/api/guvenlik/portlar/tara").status_code == 200
    assert y.post("/api/guvenlik/portlar/beklenen", json={"proto": "icmp", "port": 1, "beklenen": True}).status_code == 400
    s.close()


# ---------------------------------------------------------------- 10. Alarm esikleri
def test_10_alarm_esikleri():
    y = yonetici()
    v = y.get("/api/guvenlik/alarmlar").get_json()
    kurallar = v["kurallar"]
    assert {k["kural"] for k in kurallar} == set(g.KURALLAR)
    # Dogrulama
    bozuk = [dict(k) for k in kurallar]
    [k for k in bozuk if k["kural"] == "ram"][0]["esik"] = 150
    assert y.put("/api/guvenlik/alarmlar/kurallar", json={"kurallar": bozuk}).status_code == 400
    bozuk = [dict(k) for k in kurallar]
    [k for k in bozuk if k["kural"] == "ram"][0]["onem"] = "felaket"
    assert y.put("/api/guvenlik/alarmlar/kurallar", json={"kurallar": bozuk}).status_code == 400
    # RAM esigi 60, 2 dakika
    for k in kurallar:
        if k["kural"] == "ram":
            k.update(esik=60, sure=2, onem="kritik", bekleme=10)
    assert y.put("/api/guvenlik/alarmlar/kurallar", json={"kurallar": kurallar}).status_code == 200
    assert g.kural_al("ram")["esik"] == 60
    an = int(time.time()) + 10000
    with closing(gdb()) as d, d:
        d.execute("INSERT OR REPLACE INTO sistem_ornekleri VALUES (?, 5, 55, 40, 20)", (an - 60,))
    g.kaynak_analizi({"an": an, "cpu": 5.0, "ram": 70.0, "disk": 40.0, "baglanti": 20})   # tek ornek esik ustu: alarm yok
    assert "ram" not in g.aktif_alarm_anahtarlari("ram") and not g.aktif_alarm_anahtarlari("ram")
    with closing(gdb()) as d, d:
        d.execute("INSERT OR REPLACE INTO sistem_ornekleri VALUES (?, 5, 75, 40, 20)", (an,))
    g.kaynak_analizi({"an": an + 60, "cpu": 5.0, "ram": 72.0, "disk": 40.0, "baglanti": 20})  # 2 dk ust uste
    a = y.get("/api/guvenlik/alarmlar?durum=aktif").get_json()["kayitlar"]
    ram = [x for x in a if x["kural"] == "ram"][0]
    assert ram["onem"] == "kritik" and ram["esik"] == 60
    # Tekrar alarmi uretilmez
    g.kaynak_analizi({"an": an + 120, "cpu": 5.0, "ram": 73.0, "disk": 40.0, "baglanti": 20})
    with closing(gdb()) as d:
        assert d.execute("SELECT COUNT(*), MAX(tekrar) FROM alarmlar WHERE kural='ram'").fetchone()[:] == (1, 2)
    # Nabiz yeni alarmi bildirir
    n = y.get("/api/nabiz?alarm_sonra=0").get_json()
    assert any(x["id"] == ram["id"] for x in n["alarmlar"]) and n["aktif_alarm"] >= 1
    # Elle cozum; bekleme suresi icinde yeniden acilmaz
    assert y.post(f"/api/guvenlik/alarmlar/{ram['id']}/coz").status_code == 200
    assert y.post(f"/api/guvenlik/alarmlar/{ram['id']}/coz").status_code == 409
    g.kaynak_analizi({"an": an + 180, "cpu": 5.0, "ram": 74.0, "disk": 40.0, "baglanti": 20})
    with closing(gdb()) as d:
        assert d.execute("SELECT COUNT(*) FROM alarmlar WHERE kural='ram'").fetchone()[0] == 1
    cozulmus = y.get("/api/guvenlik/alarmlar?durum=cozuldu").get_json()["kayitlar"]
    assert any(x["id"] == ram["id"] and x["cozulme"] for x in cozulmus)
    # Kapali kural alarm uretmez
    for k in kurallar:
        if k["kural"] == "ram":
            k["etkin"] = False
    y.put("/api/guvenlik/alarmlar/kurallar", json={"kurallar": kurallar})
    assert g.alarm_tetikle("ram", "baska", "x", "y") is None
    # Basarisiz giris esigi (IP basina) -> alarm
    for k in kurallar:
        if k["kural"] == "basarisiz_giris":
            k.update(esik=3, sure=10)
    y.put("/api/guvenlik/alarmlar/kurallar", json={"kurallar": kurallar})
    c = istemci("203.0.113.88")
    for _ in range(3):
        giris(c, sifre="yanlis")
    assert "ip:203.0.113.88" in g.aktif_alarm_anahtarlari("basarisiz_giris")
    with closing(gdb()) as d:
        turler = {r[0] for r in d.execute("SELECT tur FROM denetim")}
    assert {"alarm_olusturuldu", "alarm_cozuldu", "ayar_degisti"} <= turler


def test_10b_otomatik_engel():
    y = yonetici()
    assert y.put("/api/guvenlik/ip/otomatik", json={"etkin": True, "esik": 3, "pencere": 10, "sure": 30}).status_code == 200
    c = istemci("203.0.113.99")
    for _ in range(3):
        giris(c, sifre="yanlis")
    g.listeleri_yenile()
    assert c.get("/login").status_code == 403
    with closing(gdb()) as d:
        r = d.execute("SELECT kaynak, bitis FROM ip_engelleri WHERE ag='203.0.113.99/32'").fetchone()
    assert r["kaynak"] == "otomatik" and r["bitis"] > time.time()
    # izinli adres otomatik engellenmez
    y.post("/api/guvenlik/ip/izin", json={"ip": "203.0.113.98"})
    c2 = istemci("203.0.113.98")
    for _ in range(4):
        giris(c2, sifre="yanlis")
    g.listeleri_yenile()
    assert c2.get("/login").status_code in (200, 429)
    y.put("/api/guvenlik/ip/otomatik", json={"etkin": False, "esik": 10, "pencere": 15, "sure": 60})


# ---------------------------------------------------------------- 11-12. Yedekleme
def test_11_12_yedekleme():
    y = yonetici()
    assert y.post("/api/guvenlik/yedekler/baslat").status_code == 202
    for _ in range(100):
        v = y.get("/api/guvenlik/yedekler").get_json()
        if not v["calisiyor"] and v["kayitlar"] and v["kayitlar"][0]["durum"] != "calisiyor":
            break
        time.sleep(0.1)
    son = v["kayitlar"][0]
    assert son["durum"] == "basarili", son
    yol = os.path.join(VERI, "yedekler", son["dosya"])
    assert os.path.isfile(yol) and os.path.getsize(yol) == son["boyut"] > 0
    assert oct(os.stat(yol).st_mode & 0o777) == "0o600"
    with zipfile.ZipFile(yol) as z:
        assert set(z.namelist()) == {"envanter.db", "guvenlik.db", "manifest.json"}
        cikis = tempfile.mkdtemp()
        z.extractall(cikis)
    for ad in ("envanter.db", "guvenlik.db"):
        with closing(sqlite3.connect(os.path.join(cikis, ad))) as d:
            assert d.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    with closing(sqlite3.connect(os.path.join(cikis, "envanter.db"))) as d:
        assert d.execute("SELECT COUNT(*) FROM sunucular").fetchone()[0] >= 1
    # Indirme
    r = y.get(f"/api/guvenlik/yedekler/{son['id']}/indir")
    assert r.status_code == 200 and r.data[:2] == b"PK"
    r.close()
    assert y.get("/api/guvenlik/yedekler/99999/indir").status_code == 404
    # Plan dogrulama ve sonraki zaman
    assert y.put("/api/guvenlik/yedekler/plan", json={"siklik": "haftalik", "saat": "25:00", "gun": 0, "saklama_adet": 3, "saklama_gun": 30}).status_code == 400
    assert y.put("/api/guvenlik/yedekler/plan", json={"siklik": "haftalik", "saat": "04:15", "gun": 2, "saklama_adet": 2, "saklama_gun": 0}).status_code == 200
    v = y.get("/api/guvenlik/yedekler").get_json()
    from datetime import datetime
    sonraki = datetime.fromtimestamp(v["sonraki"], g.TSI)
    assert sonraki.weekday() == 2 and (sonraki.hour, sonraki.minute) == (4, 15) and v["sonraki"] > time.time()
    # Saklama: 2 yedek tutulur
    for _ in range(3):
        g.yedek_al("manuel", "test", "")            # ayni saniyede bile cakismamali
    dosyalar = sorted(f for f in os.listdir(os.path.join(VERI, "yedekler")) if f.endswith(".zip"))
    assert len(dosyalar) == 2
    # Planli yedek: zaman dilimi gecince bir kez calisir
    with closing(gdb()) as d:
        once_say = d.execute("SELECT COUNT(*) FROM yedekler WHERE tur='planli'").fetchone()[0]
    g.ayar_yaz("yedek_son_slot", 0)
    g.planli_yedek_kontrol()
    g.planli_yedek_kontrol()
    with closing(gdb()) as d:
        assert d.execute("SELECT COUNT(*) FROM yedekler WHERE tur='planli'").fetchone()[0] == once_say + 1
    # Basarisiz yedek kaydedilir ve alarm uretir
    os.environ["YEDEK_DIZINI"] = "/proc/arslan-yazilamaz"
    try:
        g.yedek_al("manuel", "test", "")
    finally:
        os.environ["YEDEK_DIZINI"] = ""
    with closing(gdb()) as d:
        r = d.execute("SELECT durum, hata FROM yedekler ORDER BY id DESC LIMIT 1").fetchone()
        assert r["durum"] == "basarisiz" and r["hata"]
        assert d.execute("SELECT COUNT(*) FROM alarmlar WHERE kural='yedekleme' AND cozulme IS NULL").fetchone()[0] == 1
        assert d.execute("SELECT COUNT(*) FROM denetim WHERE tur='yedek_basarisiz'").fetchone()[0] >= 1
    g.yedek_al("manuel", "test", "")
    with closing(gdb()) as d:
        assert d.execute("SELECT COUNT(*) FROM alarmlar WHERE kural='yedekleme' AND cozulme IS NULL").fetchone()[0] == 0
    # Gecmis kalici: yeni baglantiyla (servis yeniden baslamis gibi) okunur; yarim kalan yedek basarisiz sayilir
    with closing(gdb()) as d, d:
        toplam = d.execute("SELECT COUNT(*) FROM yedekler").fetchone()[0]
        d.execute("INSERT INTO yedekler (bas, tur, durum, kullanici) VALUES (?, 'manuel', 'calisiyor', 'x')", (int(time.time()),))
    g._arka_plan_basladi = False
    assert g.arka_plani_baslat() is True
    assert g.arka_plani_baslat() is False                    # ikinci kez baslamaz
    with closing(gdb()) as d:
        assert d.execute("SELECT COUNT(*) FROM yedekler").fetchone()[0] == toplam + 1
        assert d.execute("SELECT COUNT(*) FROM yedekler WHERE durum='calisiyor'").fetchone()[0] == 0


# ---------------------------------------------------------------- 13. Gerileme
def test_13_mevcut_ozellikler_gerileme():
    c = yonetici()
    s = dinleyici()
    hid = c.post("/api/hedefler", json={"ad": "Gerileme", "adres": "127.0.0.1", "port": s.getsockname()[1]}).get_json()["id"]
    assert c.get("/api/hedefler").status_code == 200
    assert c.get(f"/api/hedefler/{hid}?aralik=24s").status_code == 200
    assert c.post(f"/api/hedefler/{hid}/test").get_json()["basarili"] is True
    assert c.post("/api/tara").status_code == 200
    assert c.get("/api/olaylar").status_code == 200
    assert c.get("/api/rapor").status_code == 200
    assert c.post("/api/notlar", json={"hedef": hid, "metin": "not"}).status_code == 201
    assert c.get("/api/notlar").status_code == 200
    assert c.get("/api/gunluk").status_code == 200
    assert c.get("/api/ayar").get_json()["surum"].startswith("web-1.")
    r = c.get("/export")
    assert r.status_code == 200 and "Hedef Adi" in r.get_data(as_text=True)
    assert c.delete(f"/api/hedefler/{hid}").status_code == 200
    assert c.post("/api/gunluk/temizle").status_code == 200
    r = c.get("/")
    assert "Content-Security-Policy" in r.headers and r.headers["X-Frame-Options"] == "DENY"
    assert c.get("/saglik").get_data(as_text=True) == "ok"
    # Tum yeni API'ler girissiz 401
    anonim = istemci("192.0.2.1")
    for yol in ("/api/guvenlik/ozet", "/api/guvenlik/ip", "/api/guvenlik/girisler", "/api/guvenlik/olaylar", "/api/guvenlik/supheli",
                "/api/guvenlik/portlar", "/api/guvenlik/alarmlar", "/api/guvenlik/yedekler", "/api/guvenlik/yedekler/1/indir"):
        assert anonim.get(yol).status_code == 401, yol
    # CSRF olmadan degistiren istekler reddedilir
    c2 = yonetici()
    del c2.environ_base["HTTP_X_CSRF_TOKEN"]
    assert c2.post("/api/guvenlik/ip/engel", json={"ip": "203.0.113.200", "neden": "x"}).status_code == 400
    assert c2.post("/api/guvenlik/yedekler/baslat").status_code == 400
    # Ozet sayfasi
    o = c.get("/api/guvenlik/ozet").get_json()
    assert {"aktif_alarm", "supheli_acik", "giris", "engelli_ip", "port", "yedek", "son_denetim"} <= set(o)
    # Eski (guvenlik oncesi) envanter.db semasina dokunulmadi
    with closing(sqlite3.connect(os.path.join(VERI, "envanter.db"))) as d:
        tablolar = {r[0] for r in d.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert tablolar == {"sunucular", "loglar", "uyarilar", "bakim_notlari", "kesintiler", "kesinti_notu", "gozlem", "olcum", "sqlite_sequence"}
    s.close()


# ---------------------------------------------------------------- Engelli erisim kayitlari (duzeltme regresyon testi)
def test_14_engelli_erisim_kayitlari_yol_bazinda_ve_aninda_gorunur():
    y = yonetici()
    ip = "203.0.113.140"
    r = y.post("/api/guvenlik/ip/engel", json={"ip": ip, "neden": "erisim testi", "sure": 0})
    eid = r.get_json()["id"]
    g.listeleri_yenile()
    d = istemci(ip)
    assert d.post("/login", data={"kullanici": "admin", "sifre": "x"}).status_code == 403
    for _ in range(6):
        assert d.get("/static/app.css").status_code == 403
    for _ in range(2):
        assert d.get("/api/ozet").status_code == 403
    # Arka plan gorevini beklemeden: API okumadan once arabellegi bosaltir
    v = y.get("/api/guvenlik/ip").get_json()
    kayitlar = {(e["yontem"], e["yol"]): 0 for e in v["erisimler"] if e["ip"] == ip}
    for e in v["erisimler"]:
        if e["ip"] == ip:
            kayitlar[(e["yontem"], e["yol"])] += e["adet"]
            assert e["ag"] == f"{ip}/32" and e["zaman"] > 0
    # Her yol kendi sayisiyla: farkli yollar birbirine karismaz
    assert kayitlar == {("POST", "/login"): 1, ("GET", "/static/app.css"): 6, ("GET", "/api/ozet"): 2}, kayitlar
    assert v["erisim_ozet"]["istek"] >= 9
    with closing(gdb()) as dd:
        assert dd.execute("SELECT deneme FROM ip_engelleri WHERE id=?", (eid,)).fetchone()[0] == 9
    # Tekrar okumak sayilari ikiye katlamaz
    v2 = y.get("/api/guvenlik/ip").get_json()
    assert sum(e["adet"] for e in v2["erisimler"] if e["ip"] == ip) == 9
    # Cok sayida farkli yol: IP basina en fazla 50 yol ayri tutulur, gerisi "(diger yollar)"
    for i in range(70):
        d.get(f"/rastgele-{i}")
    v3 = y.get("/api/guvenlik/ip").get_json()
    yeni = [e for e in v3["erisimler"] if e["ip"] == ip and e["yol"].startswith(("/rastgele-", "(diğer"))]
    assert sum(e["adet"] for e in yeni) == 70
    assert any(e["yol"] == "(diğer yollar)" for e in yeni)
    # Engel kaldirilinca istekler artik kaydedilmez
    y.delete(f"/api/guvenlik/ip/engel/{eid}")
    g.listeleri_yenile()
    assert d.get("/login").status_code == 200
