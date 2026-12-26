#!/usr/bin/env python3
"""Arslan Web izleme ajani (salt okunur).

Kurulum: panelde Sunucu > Sunucular > "Sunucu ekle" ile uretilen tek satirlik komut bu dosyayi
/opt/arslan-ajan/ajan.py olarak kurar ve yetkisiz bir systemd servisi (DynamicUser) olarak calistirir.

Ne yapar: 15 saniyede bir CPU, RAM, disk, uptime, yuk ortalamasi ve ag sayaclarini /proc'tan okuyup
panele HTTPS ile gonderir. Ne yapmaz: komut calistirmaz, dosya yazmaz, panelden emir almaz.
Yalnizca Python 3 standart kutuphanesini kullanir (pip gerekmez).
"""
import json
import os
import platform
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request

SURUM = "1.4"
PANEL = os.environ.get("ARSLAN_PANEL", "").rstrip("/")
JETON = os.environ.get("ARSLAN_JETON", "")
TLS_DOGRULA = os.environ.get("ARSLAN_TLS_DOGRULAMA", "1") != "0"
SANAL = ("lo", "veth", "docker", "br-", "virbr", "cni", "flannel")
GERCEK_FS = {"ext2", "ext3", "ext4", "xfs", "btrfs", "zfs", "vfat", "exfat", "ntfs", "ntfs3", "f2fs", "jfs", "fuseblk"}
_onceki = {"cpu": None, "ag": None}


def gunluk(mesaj):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), mesaj, flush=True)


def _oku(yol):
    with open(yol, encoding="utf-8", errors="replace") as f:
        return f.read()


def cpu():
    try:
        d = [int(x) for x in _oku("/proc/stat").splitlines()[0].split()[1:]]
    except (OSError, ValueError, IndexError):
        return None
    bos, toplam = d[3] + (d[4] if len(d) > 4 else 0), sum(d[:8])
    onceki, _onceki["cpu"] = _onceki["cpu"], (toplam, bos)
    if not onceki or toplam <= onceki[0]:
        return None
    return round(max(0.0, min(100.0, 100.0 * (1 - (bos - onceki[1]) / (toplam - onceki[0])))), 1)


def bellek():
    b = {}
    try:
        for satir in _oku("/proc/meminfo").splitlines():
            ad, _, deger = satir.partition(":")
            b[ad] = int(deger.split()[0]) * 1024
    except (OSError, ValueError, IndexError):
        return None, None
    toplam = b.get("MemTotal")
    if not toplam:
        return None, None
    return round(100.0 * (toplam - b.get("MemAvailable", b.get("MemFree", 0))) / toplam, 1), toplam


def diskler():
    sonuc, gorulen = [], set()
    try:
        bagli = [s.split() for s in _oku("/proc/mounts").splitlines()]
    except OSError:
        bagli = []
    yollar = ["/"] + [s[1].replace("\\040", " ") for s in bagli if len(s) > 2 and s[2] in GERCEK_FS and not s[1].startswith(("/snap", "/boot/efi"))]
    for yol in yollar:
        try:
            st = os.statvfs(yol)
        except OSError:
            continue
        toplam = st.f_blocks * st.f_frsize
        if toplam <= 0 or (st.f_fsid, toplam) in gorulen:
            continue
        gorulen.add((st.f_fsid, toplam))
        kullanilan = (st.f_blocks - st.f_bfree) * st.f_frsize
        bos = st.f_bavail * st.f_frsize
        sonuc.append({"bolum": yol, "toplam": toplam, "kullanilan": kullanilan,
                      "yuzde": round(100.0 * kullanilan / (kullanilan + bos), 1) if kullanilan + bos else 0.0})
    return sonuc[:16]


def ag():
    an = time.time()
    try:
        satirlar = _oku("/proc/net/dev").splitlines()[2:]
    except OSError:
        return None
    sayac = {}
    for satir in satirlar:
        ad, _, veri = satir.partition(":")
        alan = veri.split()
        if len(alan) >= 16:
            sayac[ad.strip()] = [int(x) for x in alan[:16]]
    onceki, _onceki["ag"] = _onceki["ag"], (an, sayac)
    arayuzler = []
    for ad, s in sorted(sayac.items()):
        if ad == "lo":
            continue
        gelen = giden = None
        if onceki and ad in onceki[1] and an > onceki[0]:
            dt = an - onceki[0]
            gelen = max(0.0, (s[0] - onceki[1][ad][0]) / dt)
            giden = max(0.0, (s[8] - onceki[1][ad][8]) / dt)
        arayuzler.append({"ad": ad, "sanal": ad.startswith(SANAL), "gelen_bps": gelen, "giden_bps": giden,
                          "toplam_gelen": s[0], "toplam_giden": s[8], "hata": s[2] + s[10], "dusen": s[3] + s[11]})
    fiziksel = [a for a in arayuzler if not a["sanal"]]
    hiz_var = any(a["gelen_bps"] is not None for a in fiziksel)
    return {"arayuzler": arayuzler,
            "gelen_bps": sum(a["gelen_bps"] or 0 for a in fiziksel) if hiz_var else None,
            "giden_bps": sum(a["giden_bps"] or 0 for a in fiziksel) if hiz_var else None,
            "toplam_gelen": sum(a["toplam_gelen"] for a in fiziksel), "toplam_giden": sum(a["toplam_giden"] for a in fiziksel)}


def bilgi():
    os_adi = platform.platform()
    try:
        for satir in _oku("/etc/os-release").splitlines():
            if satir.startswith("PRETTY_NAME="):
                os_adi = satir.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    try:
        uptime = float(_oku("/proc/uptime").split()[0])
    except (OSError, ValueError, IndexError):
        uptime = None
    _, ram_toplam = bellek()
    return {"hostname": socket.gethostname(), "os": os_adi, "kernel": platform.release(), "mimari": platform.machine(),
            "cekirdek": os.cpu_count(), "ram_toplam": ram_toplam, "acilis": time.time() - uptime if uptime else None}, uptime


def rapor():
    b, uptime = bilgi()
    ram, _ = bellek()
    d = diskler()
    kok = next((x for x in d if x["bolum"] == "/"), None)
    a = ag() or {"arayuzler": [], "gelen_bps": None, "giden_bps": None, "toplam_gelen": None, "toplam_giden": None}
    try:
        yuk = [round(x, 2) for x in os.getloadavg()]
    except OSError:
        yuk = [None, None, None]
    return {"surum": SURUM, "bilgi": b, "olcum": {"cpu": cpu(), "ram": ram, "disk": kok["yuzde"] if kok else None, "uptime": uptime,
                                                 "yuk": yuk, "diskler": d, **a}}


_baglam = ssl.create_default_context()
if not TLS_DOGRULA:
    _baglam.check_hostname = False
    _baglam.verify_mode = ssl.CERT_NONE


def gonder(govde):
    istek = urllib.request.Request(PANEL + "/ajan/rapor", data=json.dumps(govde).encode(), method="POST",
                                   headers={"Content-Type": "application/json", "Authorization": "Bearer " + JETON,
                                            "User-Agent": "ArslanAjan/" + SURUM})
    with urllib.request.urlopen(istek, timeout=15, context=_baglam) as yanit:
        return json.loads(yanit.read().decode() or "{}")


def main():
    if not PANEL or not JETON:
        gunluk("ARSLAN_PANEL ve ARSLAN_JETON tanımlı değil (/etc/arslan-ajan.env).")
        sys.exit(1)
    gunluk(f"Arslan ajanı {SURUM} başladı → {PANEL}")
    cpu()
    ag()
    aralik = 15
    time.sleep(2)
    while True:
        basla = time.monotonic()
        try:
            aralik = max(5, min(int(gonder(rapor()).get("aralik", aralik)), 300))
        except urllib.error.HTTPError as h:
            gunluk(f"Panel HTTP {h.code} döndürdü" + (": jeton geçersiz (sunucu silinmiş ya da jeton yenilenmiş)" if h.code == 401 else ""))
            if h.code in (401, 429):
                time.sleep(300)
                continue
        except Exception as h:
            gunluk(f"Panele ulaşılamadı: {h}")
        time.sleep(max(1.0, aralik - (time.monotonic() - basla)))


if __name__ == "__main__":
    main()
