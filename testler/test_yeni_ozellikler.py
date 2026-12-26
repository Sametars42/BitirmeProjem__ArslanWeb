"""Arslan Web 1.4 - Ag Trafigi, Log Merkezi, IP ve Oturum Analizi, Coklu Sunucu testleri.

Calistirma:  python -m pytest -q testler/test_yeni_ozellikler.py   (arslan-web klasorunde)
Gecici bir veri klasoruyle calisir; gercek veritabanina dokunmaz.
"""
import importlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import types
from contextlib import closing

import psutil

SUNUCU = os.environ.get("SUNUCU", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "server"))
VERI = tempfile.mkdtemp(prefix="arslan-test-14-")
SIFRE = "Cok-Gizli-Sifre-42!"
ANAHTAR = "test-secret-key-0123456789abcdef"
os.environ.update(SECRET_KEY=ANAHTAR, ADMIN_PASS=SIFRE, ADMIN_USER="admin", DATA_DIR=VERI, YEDEK_DIZINI="",
                  SMTP_HOST="smtp.test", SMTP_USER="u@test", SMTP_PASS="smtp-gizli-parola", KURULUM_ANAHTARI="kurulum-anahtari-x",
                  PANEL_URL="https://panel.test")
sys.path.insert(0, os.path.abspath(SUNUCU))
try:
    import flask_compress  # noqa: F401
except ImportError:
    _m = types.ModuleType("flask_compress"); _m.Compress = lambda app: None; sys.modules["flask_compress"] = _m

app_mod = importlib.import_module("app")
g = importlib.import_module("guvenlik")
hesap = importlib.import_module("hesap")
coklu = importlib.import_module("coklu_sunucu")
logm = importlib.import_module("log_merkezi")
oa = importlib.import_module("oturum_analiz")
saglik = importlib.import_module("saglik")
ag = importlib.import_module("ag_merkezi")
app = app_mod.app
app.config["TESTING"] = True
_POSTA = []
hesap.ARKA_PLAN = False
hesap.eposta_gonder = lambda kime, konu, metin, html: _POSTA.append(metin)
with closing(g.gdb()) as _d, _d:
    _d.execute("UPDATE hesap SET eposta = 'test@ornek.com', dogrulandi = 1 WHERE id = 1")

ADMIN_IP = "198.51.100.10"
IKINCI_IP = "198.51.100.77"
SALDIRGAN = "203.0.113.50"


def istemci(ip=ADMIN_IP):
    c = app.test_client()
    c.environ_base["REMOTE_ADDR"] = ip
    return c


def giris(c, sifre=SIFRE):
    html = c.get("/login").get_data(as_text=True)
    jeton = re.search(r'name="csrf" value="([^"]+)"', html).group(1)
    r = c.post("/login", data={"csrf": jeton, "kullanici": "admin", "sifre": sifre})
    if r.status_code == 302 and r.headers["Location"].endswith("/dogrula"):
        kod = re.search(r"Doğrulama kodu: (\d{6})", [m for m in _POSTA if "Doğrulama kodu:" in m][-1]).group(1)
        sayfa = c.get("/dogrula").get_data(as_text=True)
        r = c.post("/dogrula", data={"csrf": re.search(r'name="csrf" value="([^"]+)"', sayfa).group(1), "kod": kod})
        with closing(g.gdb()) as d, d:
            d.execute("DELETE FROM hiz")
    return r


def yonetici(ip=ADMIN_IP):
    c = istemci(ip)
    assert giris(c).status_code == 302
    c.get("/")
    with c.session_transaction() as s:
        c.environ_base["HTTP_X_CSRF_TOKEN"] = s["csrf"]
    return c


YENI_UCLAR = [("GET", "/api/ag"), ("GET", "/api/ag/gecmis"), ("GET", "/api/loglar"), ("GET", "/api/oturumlar"),
              ("GET", "/api/oturumlar/analiz"), ("GET", "/api/oturumlar/olaylar"), ("POST", "/api/oturumlar/1/sonlandir"),
              ("POST", "/api/oturumlar/digerlerini-sonlandir"), ("GET", "/api/sunucular"), ("POST", "/api/sunucular"),
              ("GET", "/api/sunucular/yerel"), ("GET", "/api/sunucular/1/gecmis"), ("PUT", "/api/sunucular/1"),
              ("POST", "/api/sunucular/1/jeton"), ("DELETE", "/api/sunucular/1")]


# --------------------------------------------------------------------------
def test_n1_yeni_uclar_yetkisiz_erisime_kapali():
    c = istemci()
    for yontem, yol in YENI_UCLAR:
        r = c.open(yol, method=yontem)
        # GET: oturum yok -> 401. Yazma istekleri: CSRF jetonu yok -> 400 (oturum zaten yok). Hicbiri veri dondurmez.
        assert r.status_code in (400, 401), (yontem, yol, r.status_code)
        assert "hata" in r.get_json(), yol
    yarim = istemci()
    html = yarim.get("/login").get_data(as_text=True)
    jeton = re.search(r'name="csrf" value="([^"]+)"', html).group(1)
    yarim.post("/login", data={"csrf": jeton, "kullanici": "admin", "sifre": SIFRE})   # parola dogru, e-posta kodu girilmedi
    assert yarim.get("/api/loglar").status_code == 401
    assert yarim.get("/api/oturumlar").status_code == 401


def test_n2_ag_trafigi_gercek_sayaclardan():
    c = yonetici()
    saglik.olcum()
    time.sleep(1.2)
    saglik.olcum()
    ag.ag_tik()
    v = c.get("/api/ag").get_json()
    assert v["durum"] == "ok" and v["sunucu"] == "yerel"
    gercek = set(psutil.net_io_counters(pernic=True)) - {"lo"}
    assert {a["ad"] for a in v["arayuzler"]} == gercek
    fiziksel = [n for n, s in psutil.net_io_counters(pernic=True).items() if not n.startswith(saglik.SANAL_ARAYUZ)]
    toplam = sum(psutil.net_io_counters(pernic=True)[n].bytes_recv for n in fiziksel)
    assert abs(v["toplam_gelen"] - toplam) <= max(10_000_000, toplam * 0.05)          # ayni anda okunan sayaclarla ayni buyukluk
    assert v["gelen_bps"] is not None and v["gelen_bps"] >= 0
    assert all("seri" in a and "acik" in a for a in v["arayuzler"])
    assert v["sunucular"][0]["id"] == "yerel"
    gecmis = c.get("/api/ag/gecmis?aralik=1s").get_json()
    assert set(gecmis) >= {"noktalar", "aktarim", "kova"}
    assert c.get("/api/ag/gecmis?aralik=yil").status_code == 400
    assert c.get("/api/ag?sunucu=999").status_code == 404
    assert c.get("/api/ag?sunucu=../x").status_code == 404


def test_n3_ag_veri_yoksa_sahte_deger_uretmez():
    c = yonetici()
    eski = saglik.olcum
    saglik._durum["son"] = None

    def bozuk():
        raise OSError("okunamadi")
    saglik.olcum = bozuk
    try:
        v = c.get("/api/ag").get_json()
    finally:
        saglik.olcum = eski
    assert v["durum"] == "okunamadi" and "okunamadı" in v["mesaj"]
    assert "gelen_bps" not in v


def test_n4_log_merkezi_kaynaklar_filtreler_sayfalama():
    c = yonetici()
    for i in range(70):
        app_mod.log_ekle(f"Test kaydı {i}")
    app_mod.log_ekle("KESINTI: Ornek site -> Zaman aşımı")
    g.denetim("ip_engellendi", "203.0.113.7 engellendi · neden: test")
    v = c.get("/api/loglar?kaynak=uygulama").get_json()
    assert len(v["kayitlar"]) == 50 and v["sonraki"] is not None
    assert v["kayitlar"][0]["kaynak"] == "uygulama"
    v2 = c.get(f"/api/loglar?kaynak=uygulama&once={v['sonraki']}").get_json()
    ids1, ids2 = {k["id"] for k in v["kayitlar"]}, {k["id"] for k in v2["kayitlar"]}
    assert not ids1 & ids2 and len(ids2) > 0
    hata = c.get("/api/loglar?kaynak=uygulama&onem=hata").get_json()["kayitlar"]
    assert hata and all(k["onem"] == "hata" and k["mesaj"].startswith("KESINTI") for k in hata)
    q = c.get("/api/loglar?kaynak=uygulama&q=kaydı 69").get_json()["kayitlar"]
    assert len(q) == 1 and q[0]["mesaj"] == "Test kaydı 69"
    guv = c.get("/api/loglar?kaynak=guvenlik&tur=ip_engellendi").get_json()["kayitlar"]
    assert guv and guv[0]["onem"] == "uyari" and dict(guv[0]["ayrinti"])["Olay türü"] == "IP engellendi"
    tum = c.get("/api/loglar").get_json()
    assert {k["kaynak"] for k in tum["kayitlar"]} >= {"uygulama", "guvenlik"}
    assert [k["zaman"] for k in tum["kayitlar"]] == sorted((k["zaman"] for k in tum["kayitlar"]), reverse=True)
    bugun = time.strftime("%Y-%m-%d")
    assert c.get(f"/api/loglar?kaynak=uygulama&ilk={bugun}&son={bugun}").get_json()["kayitlar"]
    assert c.get("/api/loglar?kaynak=uygulama&ilk=2000-01-01&son=2000-01-02").get_json()["kayitlar"] == []
    for kotu in ("kaynak=hepsi", "onem=felaket", "ilk=dun"):
        assert c.get("/api/loglar?" + kotu).status_code == 400
    assert c.get("/api/loglar?kaynak=sistem").status_code == 200     # journal yok/izinsizse bile cokmez


def test_n5_loglarda_gizli_bilgiler_maskelenir():
    c = yonetici()
    app_mod.log_ekle(f"Hatalı yapılandırma: password=Gizli123 ADMIN_PASS={SIFRE} token=abcdefgh12345678")
    app_mod.log_ekle("İstek: Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U")
    app_mod.log_ekle("AWS AKIAIOSFODNN7EXAMPLE ve /ajan/kur.sh?t=COKGIZLIJETON123456789 ve smtp-gizli-parola")
    metin = json.dumps(c.get("/api/loglar?kaynak=uygulama&limit=10").get_json(), ensure_ascii=False)
    for gizli in ("Gizli123", SIFRE, "abcdefgh12345678", "eyJhbGciOiJIUzI1NiJ9", "AKIAIOSFODNN7EXAMPLE", "COKGIZLIJETON123456789", "smtp-gizli-parola"):
        assert gizli not in metin, gizli
    assert "[gizlendi]" in metin
    assert logm.maskele("-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n-----END OPENSSH PRIVATE KEY-----") == "[özel anahtar gizlendi]"


def test_n6_sistem_logu_journal_ayristirma_ve_yetki_mesaji(monkeypatch=None):
    c = yonetici()
    satirlar = [
        {"__REALTIME_TIMESTAMP": str(int((time.time() - 5) * 1e6)), "PRIORITY": "3", "MESSAGE": "Failed password for root from 203.0.113.5 port 22",
         "SYSLOG_IDENTIFIER": "sshd", "_SYSTEMD_UNIT": "ssh.service", "_PID": "812", "SYSLOG_FACILITY": "10", "_HOSTNAME": "ip-10-0-0-1"},
        {"__REALTIME_TIMESTAMP": str(int((time.time() - 9) * 1e6)), "PRIORITY": "6", "MESSAGE": "Started cron job token=GIZLIJETON999",
         "SYSLOG_IDENTIFIER": "CRON", "_PID": "900", "SYSLOG_FACILITY": "9"},
    ]
    cagrilar = []

    def sahte_run(arg, **k):
        cagrilar.append(arg)
        return subprocess.CompletedProcess(arg, 0, ("\n".join(json.dumps(s) for s in satirlar) + "\n").encode(), b"")
    eski_run, eski_which = logm.subprocess.run, logm.shutil.which
    logm.subprocess.run, logm.shutil.which = sahte_run, (lambda ad, path=None: "/usr/bin/journalctl")
    try:
        v = c.get("/api/loglar?kaynak=sistem&tur=kimlik&onem=hata&q=Failed").get_json()
        assert v["kayitlar"][0]["onem"] == "hata" and v["kayitlar"][0]["tur"] == "kimlik"
        assert dict(v["kayitlar"][0]["ayrinti"])["Program"] == "sshd"
        assert "GIZLIJETON999" not in json.dumps(v)
        arg = cagrilar[-1]
        assert "SYSLOG_FACILITY=4" in arg and ["-p", "3..3"] == arg[arg.index("-p"):arg.index("-p") + 2] and "-g" in arg
        logm.subprocess.run = lambda arg, **k: subprocess.CompletedProcess(arg, 1, b"", b"No journal files were opened due to insufficient permissions.")
        v = c.get("/api/loglar?kaynak=sistem").get_json()
        assert v["kayitlar"] == [] and "systemd-journal" in v["uyarilar"]["sistem"]
    finally:
        logm.subprocess.run, logm.shutil.which = eski_run, eski_which


def test_n7_oturumlar_listelenir_ve_sonlandirilir():
    a = yonetici(ADMIN_IP)
    b = yonetici(IKINCI_IP)
    assert b.get("/api/hedefler").status_code == 200
    v = a.get("/api/oturumlar").get_json()
    ipler = {o["son_ip"] for o in v["aktif"]}
    assert {ADMIN_IP, IKINCI_IP} <= ipler
    benim = [o for o in v["aktif"] if o["benim"]]
    assert len(benim) == 1 and benim[0]["son_ip"] == ADMIN_IP and benim[0]["giris"] and benim[0]["son"]
    assert a.post(f"/api/oturumlar/{benim[0]['id']}/sonlandir").status_code == 409
    diger = next(o for o in v["aktif"] if o["son_ip"] == IKINCI_IP and not o["benim"])
    r = a.post(f"/api/oturumlar/{diger['id']}/sonlandir")
    assert r.status_code == 200
    r = b.get("/api/hedefler")
    assert r.status_code == 401 and "sonlandırıldı" in r.get_json()["hata"]
    assert b.get("/").status_code == 302                                       # sayfa istegi giris ekranina doner
    assert b.post("/api/hedefler", json={"ad": "x", "adres": "1.1.1.1", "port": 80}).status_code in (400, 401)
    assert a.get("/api/hedefler").status_code == 200                           # kendi oturumu etkilenmez
    assert a.post(f"/api/oturumlar/{diger['id']}/sonlandir").status_code == 409
    with closing(g.gdb()) as d:
        assert d.execute("SELECT COUNT(*) FROM denetim WHERE tur = 'oturum_sonlandirildi'").fetchone()[0] >= 1
        satir = d.execute("SELECT * FROM oturumlar WHERE id = ?", (diger["id"],)).fetchone()
        assert satir["bitis_neden"] == "sonlandirildi"
    with a.session_transaction() as s:                                         # oturum kimligi duz metin saklanmaz
        ham = s["oturum_kimligi"]
    with open(os.path.join(VERI, "guvenlik.db"), "rb") as f:
        assert ham.encode() not in f.read()


def test_n8_digerlerini_sonlandir_ve_cikis():
    a = yonetici(ADMIN_IP)
    b = yonetici(IKINCI_IP)
    b.get("/api/hedefler")
    assert a.post("/api/oturumlar/digerlerini-sonlandir").status_code == 200
    assert b.get("/api/hedefler").status_code == 401
    assert a.get("/api/hedefler").status_code == 200
    a.post("/logout")
    with closing(g.gdb()) as d:
        assert d.execute("SELECT COUNT(*) FROM oturumlar WHERE bitis_neden = 'cikis'").fetchone()[0] >= 1


def test_n9_giris_analizi_supheli_ip_ve_filtreler():
    c = yonetici()
    s = istemci(SALDIRGAN)
    for _ in range(6):
        html = s.get("/login").get_data(as_text=True)
        s.post("/login", data={"csrf": re.search(r'name="csrf" value="([^"]+)"', html).group(1), "kullanici": "root", "sifre": "x"})
    v = c.get("/api/oturumlar/analiz?gun=1").get_json()
    sald = next(i for i in v["ipler"] if i["ip"] == SALDIRGAN)
    assert sald["supheli"] and sald["basarisiz"] >= 5 and sald["yogun15"] >= 5
    assert any("15 dakika" in n for n in sald["nedenler"]) and any("bilinmeyen kullanıcı adı" in n for n in sald["nedenler"])
    assert v["ozet"]["supheli_ip"] >= 1 and len(v["saatlik"]) == 25
    assert "konum" in v["konum_notu"].lower() and "konum" not in json.dumps(sald).lower()
    assert c.get("/api/oturumlar/analiz?gun=3").status_code == 400
    # mevcut IP engelleme sistemiyle entegrasyon: engelle -> analizde engel kimligi -> kaldir
    r = c.post("/api/guvenlik/ip/engel", json={"ip": SALDIRGAN, "neden": "test", "sure": 60})
    assert r.status_code == 201
    sald = next(i for i in c.get("/api/oturumlar/analiz?gun=1").get_json()["ipler"] if i["ip"] == SALDIRGAN)
    assert sald["engel_id"] and s.get("/login").status_code == 403
    assert c.delete(f"/api/guvenlik/ip/engel/{sald['engel_id']}").status_code == 200
    assert s.get("/login").status_code == 200
    olay = c.get(f"/api/oturumlar/olaylar?ip={SALDIRGAN}&tur=hatali_bilgi").get_json()
    assert olay["kayitlar"] and all(k["ip"] == SALDIRGAN and k["tur"] == "hatali_bilgi" for k in olay["kayitlar"])
    acilan = c.get("/api/oturumlar/olaylar?tur=oturum_acildi").get_json()["kayitlar"]
    assert acilan and all(k["tur"] == "oturum_acildi" for k in acilan)
    assert c.get("/api/oturumlar/olaylar?tur=uydurma").status_code == 400


def test_n10_coklu_sunucu_ekleme_jeton_rapor_ve_silme():
    c = yonetici()
    liste = c.get("/api/sunucular").get_json()
    assert liste["sunucular"][0]["id"] == "yerel" and liste["sunucular"][0]["durum"] == "cevrimici"
    assert liste["sunucular"][0]["cpu"] is not None and liste["sunucular"][0]["uptime"] > 0
    r = c.post("/api/sunucular", json={"ad": "web-02", "aciklama": "Test sunucusu"})
    assert r.status_code == 201
    j = r.get_json()
    jeton = j["komut"].split()[-1]
    assert re.match(r"^[A-Za-z0-9_-]{40,}$", jeton) and "| sudo bash -s --" in j["komut"] and "?t=" not in j["komut"]
    sid = j["id"]
    with open(os.path.join(VERI, "guvenlik.db"), "rb") as f:
        assert jeton.encode() not in f.read()                                 # jeton duz metin saklanmaz
    detay = c.get(f"/api/sunucular/{sid}").get_json()
    assert jeton not in json.dumps(detay) and detay["sunucu"]["durum"] == "bekliyor"
    ajan = istemci("192.0.2.44")                                               # oturumsuz, CSRF'siz ajan istegi
    rapor = {"surum": "1.4", "bilgi": {"hostname": "web02", "os": "Ubuntu 24.04", "kernel": "6.8", "cekirdek": 2, "ram_toplam": 2e9},
             "olcum": {"cpu": 12.5, "ram": 40, "disk": 55, "uptime": 3600, "yuk": [0.1, 0.2, 0.3], "gelen_bps": 2048, "giden_bps": 1024,
                       "toplam_gelen": 1e9, "toplam_giden": 5e8, "diskler": [{"bolum": "/", "toplam": 1e10, "kullanilan": 5.5e9, "yuzde": 55}],
                       "arayuzler": [{"ad": "ens5", "gelen_bps": 2048, "giden_bps": 1024, "toplam_gelen": 1e9, "toplam_giden": 5e8}]}}
    assert ajan.post("/ajan/rapor", json=rapor, headers={"Authorization": "Bearer " + "x" * 43}).status_code == 401
    assert ajan.post("/ajan/rapor", json=rapor).status_code == 401
    r = ajan.post("/ajan/rapor", json=rapor, headers={"Authorization": "Bearer " + jeton})
    assert r.status_code == 200 and r.get_json()["aralik"] == coklu.RAPOR_ARALIGI
    s = c.get(f"/api/sunucular/{sid}").get_json()["sunucu"]
    assert s["durum"] == "cevrimici" and s["hostname"] == "web02" and s["cpu"] == 12.5 and s["son_ip"] == "192.0.2.44"
    v = c.get(f"/api/ag?sunucu={sid}").get_json()
    assert v["durum"] == "ok" and v["arayuzler"][0]["ad"] == "ens5" and v["gelen_bps"] == 2048
    coklu.dakika_tik()
    assert c.get(f"/api/sunucular/{sid}/gecmis?aralik=1s").get_json()["noktalar"]
    assert c.put(f"/api/sunucular/{sid}", json={"ad": "web-02-yeni", "aciklama": ""}).status_code == 200
    assert c.put("/api/sunucular/yerel", json={"ad": "ana-sunucu", "aciklama": "panel"}).status_code == 200
    assert c.get("/api/sunucular").get_json()["sunucular"][0]["ad"] == "ana-sunucu"
    assert c.put(f"/api/sunucular/{sid}", json={"ad": "  "}).status_code == 400
    yeni = c.post(f"/api/sunucular/{sid}/jeton").get_json()["komut"].split()[-1]
    assert ajan.post("/ajan/rapor", json=rapor, headers={"Authorization": "Bearer " + jeton}).status_code == 401
    assert ajan.post("/ajan/rapor", json=rapor, headers={"Authorization": "Bearer " + yeni}).status_code == 200
    with closing(g.gdb()) as d:
        tum = " ".join(r[0] for r in d.execute("SELECT aciklama FROM denetim"))
    assert jeton not in tum and yeni not in tum and "sunucu_eklendi" not in tum
    assert c.delete(f"/api/sunucular/{sid}").status_code == 200
    assert ajan.post("/ajan/rapor", json=rapor, headers={"Authorization": "Bearer " + yeni}).status_code == 401
    assert c.get(f"/api/sunucular/{sid}").status_code == 404


def test_n11_cevrimdisi_sunucu_alarm_ve_cozum():
    c = yonetici()
    j = c.post("/api/sunucular", json={"ad": "db-01"}).get_json()
    jeton, sid = j["komut"].split()[-1], j["id"]
    ajan = istemci("192.0.2.45")
    assert ajan.post("/ajan/rapor", json={"bilgi": {}, "olcum": {"cpu": 5}}, headers={"Authorization": "Bearer " + jeton}).status_code == 200
    with closing(g.gdb()) as d, d:
        d.execute("UPDATE uzak_sunucular SET son_gorulme = ? WHERE id = ?", (int(time.time()) - 600, sid))
    coklu.baglanti_kontrol()
    s = c.get(f"/api/sunucular/{sid}").get_json()
    assert s["sunucu"]["durum"] == "cevrimdisi" and s["alarmlar"] and s["alarmlar"][0]["cozulme"] is None
    assert s["sunucu"]["gelen_bps"] is None                                    # cevrimdisi sunucunun eski hizi anlik gibi gosterilmez
    ajan.post("/ajan/rapor", json={"bilgi": {}, "olcum": {"cpu": 5}}, headers={"Authorization": "Bearer " + jeton})
    coklu.baglanti_kontrol()
    assert c.get(f"/api/sunucular/{sid}").get_json()["alarmlar"][0]["cozulme"] is not None
    assert "uzak_sunucu" in {k["kural"] for k in c.get("/api/guvenlik/alarmlar").get_json()["kurallar"]}


def test_n12_gecersiz_jeton_sinirlamasi_ve_ajan_dosyalari():
    s = istemci("192.0.2.99")
    for _ in range(10):
        s.post("/ajan/rapor", json={}, headers={"Authorization": "Bearer " + "y" * 43})
    assert s.post("/ajan/rapor", json={}, headers={"Authorization": "Bearer " + "y" * 43}).status_code == 429
    with closing(g.gdb()) as d:
        assert d.execute("SELECT COUNT(*) FROM supheli WHERE anahtar = 'ajan:192.0.2.99'").fetchone()[0] == 1
    k = s.get("/ajan/kur.sh", base_url="https://panel.ornek.com")
    assert k.status_code == 200 and 'PANEL="https://panel.ornek.com"' in k.get_data(as_text=True)
    assert "DynamicUser=yes" in k.get_data(as_text=True)
    p = s.get("/ajan/ajan.py")
    assert p.status_code == 200
    compile(p.get_data(as_text=True), "ajan.py", "exec")
    assert subprocess.run(["bash", "-n", os.path.join(SUNUCU, "ajan", "kur.sh")]).returncode == 0


def test_n13_ajan_gercek_olcum_uretir():
    sys.path.insert(0, os.path.join(SUNUCU, "ajan"))
    ajan = importlib.import_module("ajan")
    ajan.cpu(); ajan.ag()
    time.sleep(1)
    r = ajan.rapor()
    o = r["olcum"]
    assert 0 <= o["cpu"] <= 100 and abs(o["ram"] - psutil.virtual_memory().percent) < 10
    assert abs(o["disk"] - psutil.disk_usage("/").percent) < 2
    assert r["bilgi"]["cekirdek"] == os.cpu_count() and o["uptime"] > 0
    assert {a["ad"] for a in o["arayuzler"]} == set(psutil.net_io_counters(pernic=True)) - {"lo"}


def test_n14_mevcut_ozellikler_bozulmadi():
    c = yonetici()
    assert c.get("/api/ayar").get_json()["surum"] == "web-1.4"
    for yol in ("/api/ozet", "/api/hedefler", "/api/gunluk", "/api/guvenlik/ozet", "/api/guvenlik/girisler", "/api/guvenlik/olaylar",
                "/api/sunucu/saglik", "/api/hesap/durum", "/api/nabiz"):
        assert c.get(yol).status_code == 200, yol
    r = c.post("/api/hedefler", json={"ad": "x", "adres": "1.1.1.1", "port": 80}, headers={"X-CSRF-Token": "yanlis"})
    assert r.status_code == 400                                                # CSRF korumasi yerinde
    with closing(sqlite3.connect(os.path.join(VERI, "envanter.db"))) as d:
        tablolar = {r[0] for r in d.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert not tablolar & {"oturumlar", "uzak_sunucular", "uzak_ornekler"}  # envanter.db'ye yeni tablo eklenmez
