"""Hedef gecikme olcumu testleri: sunucu tarafi gecikmeleri bilinen yerel sunuculara karsi (80/443 icin root gerekir)."""
import os
import statistics
import sys
import tempfile
import time
import types

AD = os.path.dirname(os.path.abspath(__file__))
os.environ.update(SECRET_KEY="x" * 32, ADMIN_PASS="p", DATA_DIR=tempfile.mkdtemp())
sys.path[:0] = [AD, os.path.join(AD, "..", "server")]
try:
    import flask_compress  # noqa: F401
except ImportError:
    _m = types.ModuleType("flask_compress"); _m.Compress = lambda app: None; sys.modules["flask_compress"] = _m
import app as A
import olcum_sunuculari as S

KOK = os.geteuid() == 0
_sert = S.sertifika() if KOK else None
if KOK:
    S.http_sunucu(80, ms=40)
    S.https_sunucu(443, on_ms=50, ms=30, sert=_sert)
TCP = S.tcp_sunucu(0)
SESSIZ = S.sessiz_sunucu(0)


def ol(port, n=5):
    return [A.tek_kontrol("localhost", port) for _ in range(n)]


def test_o1_tcp_hedefi_yalniz_baglanti_suresi():
    r = ol(TCP.port)
    assert all(x[0] == "Calisiyor" and x[1] < 20 for x in r), r        # sahte/sabit deger yok, yerel baglanti ~0 ms
    assert r[0][4]["tls"] is None and r[0][4]["yanit"] is None and r[0][4]["tcp"] is not None


def test_o2_http_olcumu_gercek_sunucu_gecikmesini_yansitir():
    if not KOK:
        return
    r = ol(80)
    ms = [x[1] for x in r]
    assert all(x[0] == "Calisiyor" for x in r)
    assert all(40 <= m <= 55 for m in ms), ms                         # sunucu 40 ms bekliyor; eski kod ~300 ms veriyordu
    assert statistics.pstdev(ms) < 5, ms                              # art arda olcumler tutarli
    a = r[0][4]
    assert 38 <= a["yanit"] <= 52 and a["tls"] is None and a["dns"] is not None
    assert abs(r[0][1] - (a["tcp"] + a["yanit"])) <= 2                # gecikme = tcp + yanit (DNS dahil degil)


def test_o3_https_asamalari_ayri_ve_toplam_dogru():
    if not KOK:
        return
    r = ol(443)
    ms = [x[1] for x in r]
    assert all(75 <= m <= 100 for m in ms), ms                        # ~50 (TLS) + ~30 (yanit)
    a = r[0][4]
    assert 48 <= a["tls"] <= 70 and 28 <= a["yanit"] <= 45
    assert abs(r[0][1] - (a["tcp"] + a["tls"] + a["yanit"])) <= 3
    assert r[0][2] == A.SSL_DOGRULANAMADI and "doğrulanamadı" in r[0][3]   # kendinden imzali sertifika uyari, kesinti degil


def test_o4_basarisiz_olcum_basarili_gecikme_gibi_gosterilmez():
    r = A.tek_kontrol("localhost", 9)                                  # kapali port
    assert r[0] == "Erisilemiyor" and r[1] == 0 and "TCP" in r[3]
    r = A.tek_kontrol("yok-boyle-bir-alan.invalid", 80)
    assert r[0].startswith("Erisilemiyor") and r[1] == 0 and r[3] == "DNS çözülemedi"


def test_o5_yanit_zaman_asimi_basarisiz_sayilir():
    if not KOK:
        return
    import socket
    S.sessiz_sunucu(8081)                 # baglanti kabul eder, hic yanit vermez
    eski = A.YANIT_ZAMAN_ASIMI
    A.YANIT_ZAMAN_ASIMI = 0.5
    try:                                  # 80 portu mantigiyla olc, adresi sessiz sunucuya yonlendir
        orijinal = A.socket.getaddrinfo
        A.socket.getaddrinfo = lambda h, p, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 8081))]
        t = time.perf_counter()
        r = A.tek_kontrol("localhost", 80)
        gecen = time.perf_counter() - t
    finally:
        A.socket.getaddrinfo = orijinal
        A.YANIT_ZAMAN_ASIMI = eski
    assert r[0] == "Erisilemiyor" and r[1] == 0 and "Zaman aşımı" in r[3] and "sunucu yanıtı" in r[3], r
    assert 0.4 < gecen < 1.5


def test_o6_esli_olcum_birbirini_sisirmez():
    if not KOK:
        return
    from concurrent.futures import ThreadPoolExecutor
    tek = [A.tek_kontrol("localhost", 80)[1] for _ in range(3)]
    with ThreadPoolExecutor(8) as h:
        isler = [h.submit(A.tek_kontrol, "localhost", p) for p in [80, 443, TCP.port] * 6]
        sonuc = [i.result() for i in isler]
    http = [r[1] for r in sonuc[0::3]]
    assert max(http) < 70 and abs(statistics.mean(http) - statistics.mean(tek)) < 10, (http, tek)   # esli yuk ms'i sisirmez


def test_o7_veritabani_ve_api_asamalari_tasir():
    import sqlite3
    c = sqlite3.connect(os.path.join(os.environ["DATA_DIR"], "envanter.db"))
    kolonlar = {r[1] for r in c.execute("PRAGMA table_info(sunucular)")}
    assert "asamalar" in kolonlar


if __name__ == "__main__":
    hata = 0
    for ad, fn in sorted(globals().items()):
        if ad.startswith("test_"):
            try:
                fn(); print("OK    ", ad)
            except Exception as h:
                import traceback; traceback.print_exc(limit=2); hata += 1; print("HATA  ", ad, repr(h)[:200])
    sys.exit(1 if hata else 0)
