"""Asama 1 - AWS Sunucu Saglik Merkezi testleri.

API'nin dondurdugu degerler, ayni anda isletim sisteminden (psutil, /proc, /etc/os-release, os.getloadavg)
dogrudan okunan degerlerle karsilastirilir. Calistirma: arslan-web klasorunde
    python -m pytest -q testler/
"""
import multiprocessing
import os
import platform
import time
from contextlib import closing

import psutil

from test_guvenlik import gdb, istemci, yonetici  # ayni uygulama ve gecici veri klasoru

import saglik as s
import guvenlik as g


def _mesgul(sure):
    bitis = time.time() + sure
    while time.time() < bitis:
        pass


def test_s1_gercek_sistem_verileri():
    y = yonetici()
    v = y.get("/api/sunucu/saglik?taze=1").get_json()
    st, a = v["statik"], v["anlik"]
    assert st["cekirdek_mantiksal"] == psutil.cpu_count()
    assert st["kernel"] == platform.release()
    osr = dict(l.rstrip("\n").split("=", 1) for l in open("/etc/os-release") if "=" in l)
    assert st["isletim_sistemi"] == osr["PRETTY_NAME"].strip('"')
    assert st["ram_toplam"] == psutil.virtual_memory().total
    assert st["acilis"] == int(psutil.boot_time())
    assert abs(a["uptime"] - (time.time() - psutil.boot_time())) < 5
    assert a["disk_toplam"] == psutil.disk_usage("/").total
    assert abs(a["ram"] - psutil.virtual_memory().percent) < 5
    yuk = os.getloadavg()
    assert abs(a["yuk1"] - yuk[0]) < 1.5 and abs(a["yuk15"] - yuk[2]) < 1.0
    assert len(a["cekirdekler"]) == psutil.cpu_count() and all(0 <= c <= 100 for c in a["cekirdekler"])
    arayuzler = {i["ad"] for i in a["ag"]["arayuzler"]}
    assert arayuzler == set(psutil.net_io_counters(pernic=True)) - {"lo"}
    for i in a["ag"]["arayuzler"]:
        gercek = psutil.net_io_counters(pernic=True)[i["ad"]]
        assert i["toplam_gelen"] <= gercek.bytes_recv and i["toplam_giden"] <= gercek.bytes_sent
    assert v["diskler"][0]["bolum"] == "/"
    assert abs(a["surec"] - len(psutil.pids())) < 50
    assert st["ec2"]["durum"] in ("ok", "yok")      # bu ortam EC2 degil -> "yok"


def test_s2_cpu_olcumu_gercek_yuke_tepki_veriyor():
    s.olcum()
    time.sleep(1.0)
    bos = s.olcum()["cpu"]
    surecler = [multiprocessing.Process(target=_mesgul, args=(2.5,)) for _ in range(psutil.cpu_count())]
    [p.start() for p in surecler]
    time.sleep(0.4)
    s.olcum()
    time.sleep(1.5)
    yuklu = s.olcum()
    [p.join() for p in surecler]
    assert yuklu["cpu"] >= 70, (bos, yuklu["cpu"])
    assert max(yuklu["cekirdekler"]) >= 70


def test_s3_ag_hizi_gercek_trafikten():
    # lo dahil edilmedigi icin fiziksel arayuz yoksa test anlamsizdir
    fiziksel = [ad for ad in psutil.net_io_counters(pernic=True) if ad != "lo"]
    assert fiziksel, "Ag arayuzu yok"
    s.olcum()
    once = psutil.net_io_counters(pernic=True)
    time.sleep(1)
    o = s.olcum()
    sonra = psutil.net_io_counters(pernic=True)
    beklenen = sum(sonra[ad].bytes_recv - once[ad].bytes_recv for ad in fiziksel if ad in once and not ad.startswith(s.SANAL_ARAYUZ))
    assert o["ag"]["gelen_bps"] is not None and o["ag"]["gelen_bps"] >= 0 and o["ag"]["giden_bps"] >= 0
    assert o["ag"]["gelen_bps"] <= (beklenen + 1) * 3 + 10_000          # gercek sayac farkiyla ayni buyuklukte


def test_s4_canli_ve_gecmis_grafik_verisi():
    y = yonetici()
    for _ in range(3):
        s.canli_tik()
        time.sleep(0.2)
    v = y.get("/api/sunucu/saglik").get_json()
    assert len(v["canli"]) >= 3 and all({"an", "cpu", "ram", "disk", "yuk1", "gelen", "giden"} <= set(p) for p in v["canli"])
    s.dakika_tik()
    with closing(gdb()) as d:
        satir = d.execute("SELECT * FROM saglik_ornekleri ORDER BY an DESC LIMIT 1").fetchone()
    assert satir is not None and 0 <= satir["cpu"] <= 100 and satir["disk"] == psutil.disk_usage("/").percent
    for ar in ("1s", "6s", "24s", "7g"):
        gv = y.get(f"/api/sunucu/saglik/gecmis?aralik={ar}").get_json()
        assert gv["noktalar"] and gv["aralik"] == ar
    assert y.get("/api/sunucu/saglik/gecmis?aralik=1y").status_code == 400


def test_s5_esik_uyarilari_ve_alarmlar():
    y = yonetici()
    kurallar = y.get("/api/guvenlik/alarmlar").get_json()["kurallar"]
    assert {"yuk", "servis"} <= {k["kural"] for k in kurallar}
    # Disk esigini gercek doluluğun altina indir -> sayfada uyari
    gercek_disk = psutil.disk_usage("/").percent
    yeni = [dict(k, esik=max(1, int(gercek_disk) - 1)) if k["kural"] == "disk" else k for k in kurallar]
    assert y.put("/api/guvenlik/alarmlar/kurallar", json={"kurallar": yeni}).status_code == 200
    v = y.get("/api/sunucu/saglik?taze=1").get_json()
    assert any(u["kural"] == "disk" for u in v["uyarilar"]) and v["esikler"]["disk"]["esik"] == max(1, int(gercek_disk) - 1)
    yeni = [dict(k, esik=99) if k["kural"] == "disk" else k for k in kurallar]
    y.put("/api/guvenlik/alarmlar/kurallar", json={"kurallar": yeni})
    assert not any(u["kural"] == "disk" for u in y.get("/api/sunucu/saglik").get_json()["uyarilar"])
    # Yuk alarmi: esik ve sure mantigi (ornek degerler enjekte edilerek)
    yeni = [dict(k, esik=50, sure=2) if k["kural"] == "yuk" else k for k in kurallar]
    y.put("/api/guvenlik/alarmlar/kurallar", json={"kurallar": yeni})
    cek = psutil.cpu_count()
    with closing(gdb()) as d, d:
        an = int(time.time()) + 50000
        d.execute("INSERT INTO saglik_ornekleri (an, yuk1) VALUES (?, ?)", (an, cek * 0.8))
        d.execute("INSERT INTO saglik_ornekleri (an, yuk1) VALUES (?, ?)", (an + 60, cek * 0.9))
    s._alarm_kontrol({"yuk1": cek * 0.9, "yuk_yuzde": 90.0})
    assert "sunucu" in g.aktif_alarm_anahtarlari("yuk")
    s._alarm_kontrol({"yuk1": cek * 0.1, "yuk_yuzde": 10.0})
    assert "sunucu" not in g.aktif_alarm_anahtarlari("yuk")
    with closing(gdb()) as d, d:
        d.execute("DELETE FROM saglik_ornekleri WHERE an >= ?", (an,))


def test_s6_servis_durumlari():
    y = yonetici()
    # Bu test ortaminda systemd calismiyor: durum durustce "okunamadi" olmali, sahte "calisiyor" degil
    v = y.get("/api/sunucu/saglik?taze=1").get_json()
    if not s.systemd_var():
        assert v["servisler"]["systemd"] is False and all(x["durum"] == "okunamadi" for x in v["servisler"]["izlenen"])
    # Ayristirici ve alarm mantigi: gercek 'systemctl show' cikti bicimindeki bir yanitla
    cikti = ("Id=ssh.service\nDescription=OpenBSD Secure Shell server\nLoadState=loaded\nActiveState=active\nSubState=running\n"
             "MainPID=812\nActiveEnterTimestamp=Mon 2026-12-14 01:00:00 +03\nMemoryCurrent=4194304\nUnitFileState=enabled\n\n"
             "Id=caddy.service\nDescription=Caddy\nLoadState=loaded\nActiveState=failed\nSubState=failed\nMainPID=0\n"
             "ActiveEnterTimestamp=\nMemoryCurrent=[not set]\nUnitFileState=enabled\n\n"
             "Id=cron.service\nDescription=cron\nLoadState=not-found\nActiveState=inactive\nSubState=dead\nMainPID=0\n"
             "ActiveEnterTimestamp=\nMemoryCurrent=[not set]\nUnitFileState=\n")
    liste = "ssh.service loaded active running OpenBSD Secure Shell server\ncaddy.service loaded failed failed Caddy\n"

    class Yanit:
        def __init__(self, metin):
            self.stdout = metin
    eski_var, eski_cmd = s.systemd_var, s._systemctl
    s.systemd_var = lambda: True
    s._systemctl = lambda *a: Yanit(cikti if a[0] == "show" else liste)
    try:
        sd = s.servis_durumlari(taze=True)
        durum = {x["ad"]: x for x in sd["izlenen"]}
        assert durum["ssh.service"]["durum"] == "calisiyor" and durum["ssh.service"]["pid"] == 812 and durum["ssh.service"]["bellek"] == 4194304
        assert durum["caddy.service"]["durum"] == "hatali" and durum["cron.service"]["durum"] == "bulunamadi"
        assert [x["ad"] for x in sd["calisan"]] == ["ssh.service"] and [x["ad"] for x in sd["hatali"]] == ["caddy.service"]
        s._alarm_kontrol({})
        assert "caddy.service" in g.aktif_alarm_anahtarlari("servis") and "cron.service" not in g.aktif_alarm_anahtarlari("servis")
        cikti = cikti.replace("ActiveState=failed\nSubState=failed", "ActiveState=active\nSubState=running")
        s._alarm_kontrol({})
        assert "caddy.service" not in g.aktif_alarm_anahtarlari("servis")
    finally:
        s.systemd_var, s._systemctl = eski_var, eski_cmd
        s._onbellek.pop("servis", None)


def test_s7_servis_listesi_dogrulama_ve_kayit():
    y = yonetici()
    for kotu in (["ssh; rm -rf /"], ["$(id)"], ["a b"], ["-x"], "ssh", ["x"] * 21):
        assert y.put("/api/sunucu/saglik/servisler", json={"servisler": kotu}).status_code == 400, kotu
    assert y.put("/api/sunucu/saglik/servisler", json={"servisler": ["ssh", "caddy", "nginx.service", "getty@tty1"]}).status_code == 200
    assert g.ayar_oku("saglik_servisleri", []) == ["ssh", "caddy", "nginx.service", "getty@tty1"]
    with closing(gdb()) as d:
        assert d.execute("SELECT COUNT(*) FROM denetim WHERE tur='ayar_degisti' AND aciklama LIKE '%izlenen servisler%'").fetchone()[0] >= 1
    y.put("/api/sunucu/saglik/servisler", json={"servisler": ["ssh", "caddy", "cron"]})


def test_s8_ec2_meta_ve_yetki():
    os.environ["EC2_META_KAPALI"] = "1"
    try:
        assert s._ec2_meta() == {"durum": "kapali"}
    finally:
        del os.environ["EC2_META_KAPALI"]
    t = time.time()
    sonuc = s._ec2_meta()
    assert time.time() - t < 5 and sonuc["durum"] in ("ok", "yok")
    anonim = istemci("192.0.2.2")
    for yol in ("/api/sunucu/saglik", "/api/sunucu/saglik/gecmis"):
        assert anonim.get(yol).status_code == 401
    assert anonim.put("/api/sunucu/saglik/servisler", json={"servisler": []}).status_code in (400, 401)
