"""Arslan Web - AWS Sunucu Saglik Merkezi.

Uygulamanin calistigi sunucunun GERCEK isletim sistemi verilerini toplar ve sunar: CPU (toplam ve cekirdek
basina), RAM/swap, diskler, ag trafigi, uptime, yuk ortalamasi, cekirdek sayisi, Ubuntu/kernel surumu,
systemd servis durumlari ve (sunucu EC2 ise) EC2 ornek bilgileri. Ornek ya da sahte veri uretilmez:
bir deger okunamazsa "okunamadi" olarak dondurulur.

Veriler guvenlik.db icindeki `saglik_ornekleri` tablosuna dakikada bir yazilir (CREATE TABLE IF NOT EXISTS;
mevcut tablolara dokunulmaz). Canli (5 sn) veriler bellekte tutulur.
"""
import collections
import os
import platform
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from contextlib import closing

import psutil
from flask import Blueprint, abort, jsonify, request

import guvenlik as g

bp = Blueprint("saglik", __name__)

SEMA = """
CREATE TABLE IF NOT EXISTS saglik_ornekleri (
    an INTEGER PRIMARY KEY, cpu REAL, ram REAL, swap REAL, disk REAL,
    yuk1 REAL, yuk5 REAL, yuk15 REAL, ag_gelen REAL, ag_giden REAL);
"""
VARSAYILAN_SERVISLER = ["ssh", "caddy", "cron"]
SERVIS_ADI = re.compile(r"^[A-Za-z0-9][A-Za-z0-9@._:\-]{0,99}$")
SANAL_ARAYUZ = ("lo", "veth", "docker", "br-", "virbr", "cni", "flannel")
ARALIKLAR = {"1s": 3600, "6s": 6 * 3600, "24s": 86400, "7g": 7 * 86400}
SAKLAMA_GUN = 8

_kilit = threading.Lock()
_canli = collections.deque(maxlen=180)          # 5 saniyede bir -> son 15 dakika
_durum = {"cpu": None, "cekirdek": None, "ag": None, "son": None}
_onbellek = {}


def _onbellekli(anahtar, sure, uret):
    kayit = _onbellek.get(anahtar)
    if kayit and time.monotonic() - kayit[0] < sure:
        return kayit[1]
    deger = uret()
    _onbellek[anahtar] = (time.monotonic(), deger)
    return deger


# --------------------------------------------------------------------------
# Olcumler
# --------------------------------------------------------------------------
def _cpu_yuzde(onceki, simdiki):
    bos = (simdiki.idle + getattr(simdiki, "iowait", 0)) - (onceki.idle + getattr(onceki, "iowait", 0))
    toplam = sum(simdiki) - sum(onceki)
    if toplam <= 0:
        return 0.0
    return round(max(0.0, min(100.0, 100.0 * (1 - bos / toplam))), 1)


def _cpu_olc():
    """Panelin diger CPU olcumlerini etkilememek icin kendi sayac farkini kullanir."""
    toplam, cekirdek = psutil.cpu_times(), psutil.cpu_times(percpu=True)
    onceki, onceki_c = _durum["cpu"], _durum["cekirdek"]
    _durum["cpu"], _durum["cekirdek"] = toplam, cekirdek
    if onceki is None or onceki_c is None or len(onceki_c) != len(cekirdek):
        return None, None
    return _cpu_yuzde(onceki, toplam), [_cpu_yuzde(a, b) for a, b in zip(onceki_c, cekirdek)]


def _ag_olc(an):
    sayaclar = psutil.net_io_counters(pernic=True)
    onceki = _durum["ag"]
    _durum["ag"] = (an, sayaclar)
    arayuzler = []
    for ad, s in sorted(sayaclar.items()):
        if ad == "lo":
            continue
        gelen = giden = None
        if onceki and ad in onceki[1] and an > onceki[0]:
            dt = an - onceki[0]
            gelen = max(0.0, (s.bytes_recv - onceki[1][ad].bytes_recv) / dt)
            giden = max(0.0, (s.bytes_sent - onceki[1][ad].bytes_sent) / dt)
        arayuzler.append({"ad": ad, "sanal": ad.startswith(SANAL_ARAYUZ), "gelen_bps": gelen, "giden_bps": giden,
                          "toplam_gelen": s.bytes_recv, "toplam_giden": s.bytes_sent,
                          "hata": s.errin + s.errout, "dusen": s.dropin + s.dropout})
    fiziksel = [a for a in arayuzler if not a["sanal"]]
    hiz_var = any(a["gelen_bps"] is not None for a in fiziksel)
    return {
        "arayuzler": arayuzler,
        "gelen_bps": sum(a["gelen_bps"] or 0 for a in fiziksel) if hiz_var else None,
        "giden_bps": sum(a["giden_bps"] or 0 for a in fiziksel) if hiz_var else None,
        "toplam_gelen": sum(a["toplam_gelen"] for a in fiziksel),
        "toplam_giden": sum(a["toplam_giden"] for a in fiziksel),
    }


def _diskler():
    sonuc, gorulen = [], set()
    for b in psutil.disk_partitions(all=False):
        if b.fstype in ("squashfs", "tmpfs", "devtmpfs", "overlay", "iso9660") or b.mountpoint.startswith(("/snap", "/boot/efi")):
            continue
        if b.device in gorulen:
            continue
        try:
            k = psutil.disk_usage(b.mountpoint)
        except OSError:
            continue
        gorulen.add(b.device)
        sonuc.append({"bolum": b.mountpoint, "aygit": b.device, "tur": b.fstype, "toplam": k.total, "kullanilan": k.used,
                      "bos": k.free, "yuzde": k.percent})
    if not any(d["bolum"] == "/" for d in sonuc):
        k = psutil.disk_usage("/")
        sonuc.insert(0, {"bolum": "/", "aygit": "—", "tur": "—", "toplam": k.total, "kullanilan": k.used, "bos": k.free, "yuzde": k.percent})
    return sorted(sonuc, key=lambda d: (d["bolum"] != "/", d["bolum"]))


def olcum():
    """Anlik tam olcum. Ilk cagrida CPU icin 0,25 sn'lik bir olcum araligi kullanilir."""
    with _kilit:
        cpu, cekirdekler = _cpu_olc()
        if cpu is None:
            time.sleep(0.25)
            cpu, cekirdekler = _cpu_olc()
        an = time.time()
        vm, sw, kok = psutil.virtual_memory(), psutil.swap_memory(), psutil.disk_usage("/")
        try:
            yuk = [round(x, 2) for x in os.getloadavg()]
        except OSError:
            yuk = [None, None, None]
        ag = _ag_olc(an)
        cekirdek_sayisi = psutil.cpu_count() or 1
        ornek = {
            "an": an, "cpu": cpu, "cekirdekler": cekirdekler,
            "ram": vm.percent, "ram_kullanilan": vm.total - vm.available, "ram_toplam": vm.total, "ram_onbellek": getattr(vm, "cached", 0) + getattr(vm, "buffers", 0),
            "swap": sw.percent, "swap_kullanilan": sw.used, "swap_toplam": sw.total,
            "disk": kok.percent, "disk_kullanilan": kok.used, "disk_toplam": kok.total,
            "yuk1": yuk[0], "yuk5": yuk[1], "yuk15": yuk[2],
            "yuk_yuzde": round(100 * yuk[0] / cekirdek_sayisi, 1) if yuk[0] is not None else None,
            "ag": ag, "uptime": int(an - psutil.boot_time()), "surec": len(psutil.pids()),
        }
        _durum["son"] = ornek
        _canli.append({"an": int(an), "cpu": cpu, "ram": vm.percent, "swap": sw.percent, "disk": kok.percent, "yuk1": yuk[0],
                       "gelen": ag["gelen_bps"], "giden": ag["giden_bps"]})
        return ornek


# --------------------------------------------------------------------------
# Sabit bilgiler: isletim sistemi, kernel, donanim, EC2
# --------------------------------------------------------------------------
def _os_release():
    bilgi = {}
    try:
        with open("/etc/os-release", encoding="utf-8") as f:
            for satir in f:
                if "=" in satir:
                    k, v = satir.rstrip("\n").split("=", 1)
                    bilgi[k] = v.strip('"')
    except OSError:
        pass
    return bilgi


def _cpu_modeli():
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as f:
            for satir in f:
                if satir.lower().startswith("model name"):
                    return satir.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or None


def _dmi(ad):
    try:
        with open(f"/sys/devices/virtual/dmi/id/{ad}", encoding="utf-8") as f:
            return f.read().strip() or None
    except OSError:
        return None


def _ec2_meta():
    """EC2 Instance Metadata Service (IMDSv2) uzerinden ornek bilgisi. Yalnizca kimlik/tur/bolge okunur;
    IAM kimlik bilgileri gibi gizli alanlar okunmaz. EC2 disinda kisa zaman asimiyla 'yok' doner."""
    if os.getenv("EC2_META_KAPALI") == "1":
        return {"durum": "kapali"}
    acici = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # vekil sunucuya gitmesin
    taban = "http://169.254.169.254/latest"
    try:
        jeton = acici.open(urllib.request.Request(f"{taban}/api/token", method="PUT",
                                                  headers={"X-aws-ec2-metadata-token-ttl-seconds": "60"}), timeout=0.8).read().decode()

        def oku(yol):
            try:
                return acici.open(urllib.request.Request(f"{taban}/meta-data/{yol}", headers={"X-aws-ec2-metadata-token": jeton}),
                                  timeout=0.8).read().decode()[:120]
            except Exception:
                return None
        return {"durum": "ok", "ornek_kimligi": oku("instance-id"), "ornek_turu": oku("instance-type"),
                "bolge": oku("placement/region"), "erisilebilirlik_bolgesi": oku("placement/availability-zone"),
                "ami": oku("ami-id"), "ozel_ip": oku("local-ipv4"), "genel_ip": oku("public-ipv4")}
    except Exception:
        return {"durum": "yok"}


def ec2_iam_rolu_var():
    """EC2 ornegine IAM rolu atanmis mi? Yalnizca varligi kontrol edilir (iam/info); kimlik bilgileri OKUNMAZ.
    Sonuc: True / False / None (EC2 degil ya da IMDS erisilemiyor)."""
    def uret():
        if os.getenv("EC2_META_KAPALI") == "1":
            return None
        acici = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        taban = "http://169.254.169.254/latest"
        try:
            jeton = acici.open(urllib.request.Request(f"{taban}/api/token", method="PUT",
                                                      headers={"X-aws-ec2-metadata-token-ttl-seconds": "60"}), timeout=0.8).read().decode()
        except Exception:
            return None
        try:
            acici.open(urllib.request.Request(f"{taban}/meta-data/iam/info", headers={"X-aws-ec2-metadata-token": jeton}), timeout=0.8)
            return True
        except urllib.error.HTTPError as h:
            return False if h.code == 404 else None
        except Exception:
            return None
    return _onbellekli("iam", 600, uret)


def statik_bilgi():
    def uret():
        osr = _os_release()
        return {
            "makine_adi": socket.gethostname(),
            "isletim_sistemi": osr.get("PRETTY_NAME") or platform.platform(),
            "dagitim_surumu": osr.get("VERSION_ID"), "kod_adi": osr.get("VERSION_CODENAME"),
            "kernel": platform.release(), "kernel_derleme": platform.version(), "mimari": platform.machine(),
            "cpu_modeli": _cpu_modeli(), "cekirdek_mantiksal": psutil.cpu_count(), "cekirdek_fiziksel": psutil.cpu_count(logical=False),
            "ram_toplam": psutil.virtual_memory().total, "acilis": int(psutil.boot_time()),
            "sanallastirma": _dmi("sys_vendor"), "urun": _dmi("product_name"),
            "python": platform.python_version(), "ec2": _ec2_meta(),
        }
    return _onbellekli("statik", 600, uret)


# --------------------------------------------------------------------------
# systemd servisleri
# --------------------------------------------------------------------------
def systemd_var():
    return os.path.isdir("/run/systemd/system") and shutil.which("systemctl") is not None


def _systemctl(*argumanlar):
    ortam = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C", "SYSTEMD_PAGER": "", "SYSTEMD_COLORS": "0"}
    return subprocess.run(["systemctl", "--no-pager", *argumanlar], capture_output=True, text=True, timeout=6, env=ortam)


def kendi_servisim():
    """Bu surecin bagli oldugu systemd servisinin adi (/proc/self/cgroup)."""
    try:
        with open("/proc/self/cgroup", encoding="utf-8") as f:
            for satir in f:
                m = re.search(r"/([^/]+\.service)(?:/|$)", satir.strip())
                if m:
                    return m.group(1)
    except OSError:
        pass
    return None


def izlenen_servisler():
    liste = g.ayar_oku("saglik_servisleri", VARSAYILAN_SERVISLER)
    kendi = kendi_servisim()
    birlesik = []
    for ad in ([kendi] if kendi else []) + list(liste):
        ad = ad if "." in ad else ad + ".service"
        if ad not in birlesik:
            birlesik.append(ad)
    return birlesik, kendi


def servis_durumlari(taze=False):
    def uret():
        izlenen, kendi = izlenen_servisler()
        if not systemd_var():
            return {"systemd": False, "mesaj": "Bu sistemde systemd çalışmıyor (ör. konteyner); servis durumları okunamadı.",
                    "izlenen": [{"ad": a, "durum": "okunamadi"} for a in izlenen], "calisan": [], "hatali": [], "kendi": kendi}
        ozellikler = "Id,Description,LoadState,ActiveState,SubState,MainPID,ActiveEnterTimestamp,MemoryCurrent,UnitFileState"
        try:
            cikti = _systemctl("show", f"--property={ozellikler}", "--", *izlenen).stdout
        except (subprocess.SubprocessError, OSError) as h:
            return {"systemd": True, "mesaj": f"systemctl çalıştırılamadı: {h}", "izlenen": [], "calisan": [], "hatali": [], "kendi": kendi}
        bloklar = [b for b in cikti.strip().split("\n\n") if b.strip()]
        sonuc = []
        for ad, blok in zip(izlenen, bloklar):
            o = dict(satir.split("=", 1) for satir in blok.splitlines() if "=" in satir)
            bellek = o.get("MemoryCurrent", "")
            sonuc.append({"ad": o.get("Id") or ad, "aciklama": o.get("Description", ""), "yuklu": o.get("LoadState"),
                          "aktif": o.get("ActiveState"), "alt": o.get("SubState"), "pid": int(o.get("MainPID") or 0) or None,
                          "baslama": o.get("ActiveEnterTimestamp") or None, "acilista": o.get("UnitFileState") or None,
                          "bellek": int(bellek) if bellek.isdigit() else None, "kendi": (o.get("Id") or ad) == kendi,
                          "durum": "bulunamadi" if o.get("LoadState") == "not-found" else
                          ("calisiyor" if o.get("ActiveState") == "active" else
                           "basliyor" if o.get("ActiveState") in ("activating", "reloading") else
                           "hatali" if o.get("ActiveState") == "failed" else "durdu")})
        calisan, hatali = [], []
        try:
            for satir in _systemctl("list-units", "--type=service", "--all", "--no-legend", "--plain").stdout.splitlines():
                p = satir.split(None, 4)
                if len(p) < 4:
                    continue
                kayit = {"ad": p[0], "yuklu": p[1], "aktif": p[2], "alt": p[3], "aciklama": p[4] if len(p) > 4 else ""}
                if p[2] == "active" and p[3] == "running":
                    calisan.append(kayit)
                elif p[2] == "failed":
                    hatali.append(kayit)
        except (subprocess.SubprocessError, OSError):
            pass
        return {"systemd": True, "mesaj": None, "izlenen": sonuc, "calisan": calisan, "hatali": hatali, "kendi": kendi}
    if taze:
        _onbellek.pop("servis", None)
    return _onbellekli("servis", 10, uret)


# --------------------------------------------------------------------------
# Esikler, uyarilar ve alarmlar
# --------------------------------------------------------------------------
ESIK_KURALLARI = ("cpu", "ram", "disk", "yuk")


def esikler():
    return {k: g.kural_al(k) for k in ESIK_KURALLARI}


def uyarilar(ornek, servisler, diskler=()):
    """Sayfada gosterilen anlik uyarilar (Alarm Yonetimi'ndeki esiklerle)."""
    liste = []
    e = esikler()
    if e["disk"]["etkin"] and e["disk"]["esik"] is not None:
        for d in diskler:
            if d["bolum"] != "/" and d["yuzde"] >= e["disk"]["esik"]:
                liste.append({"kural": "disk", "onem": "orta",
                              "metin": f"{d['bolum']} bölümü %{d['yuzde']:g} dolu (eşik %{e['disk']['esik']:g}, {d['bos'] // 1048576} MB boş)"})
    for kural, ad, alan in (("cpu", "CPU kullanımı", "cpu"), ("ram", "RAM kullanımı", "ram"), ("disk", "Kök disk doluluğu", "disk"),
                            ("yuk", "Yük ortalaması (çekirdek başına)", "yuk_yuzde")):
        deger, k = ornek.get(alan), e[kural]
        if deger is None or not k["etkin"] or k["esik"] is None:
            continue
        if deger >= k["esik"]:
            liste.append({"kural": kural, "onem": "kritik" if kural == "disk" and deger >= 95 else k["onem"],
                          "metin": f"{ad} %{deger:g} — eşik %{k['esik']:g}"})
        elif deger >= k["esik"] * 0.85:
            liste.append({"kural": kural, "onem": "dusuk", "metin": f"{ad} %{deger:g} — eşiğe yaklaşıyor (%{k['esik']:g})"})
    for s in servisler.get("izlenen", []):
        if s["durum"] in ("durdu", "hatali"):
            liste.append({"kural": "servis", "onem": "yuksek", "metin": f"{s['ad']} çalışmıyor ({s['aktif']}/{s['alt']})"})
    if ornek.get("swap") and ornek["swap"] >= 50:
        liste.append({"kural": "swap", "onem": "orta", "metin": f"Swap kullanımı %{ornek['swap']:g}: bellek yetersiz olabilir"})
    return liste


def _alarm_kontrol(ornek):
    # Yuk ortalamasi: art arda 'sure' dakika esigin uzerinde
    k = g.kural_al("yuk")
    if ornek.get("yuk_yuzde") is not None and k["esik"] is not None:
        sure = max(1, int(k["sure"] or 1))
        cekirdek = psutil.cpu_count() or 1
        with closing(g.gdb()) as c:
            son = [r[0] for r in c.execute("SELECT yuk1 FROM saglik_ornekleri ORDER BY an DESC LIMIT ?", (sure,))]
        yuzdeler = [100 * y / cekirdek for y in son if y is not None]
        if ornek["yuk_yuzde"] < k["esik"] * 0.9:      # once anlik deger: yuk dustuyse eski ornekler alarmi tetiklemesin
            g.alarm_coz("yuk", "sunucu", f"Yük ortalaması {ornek['yuk1']} (%{ornek['yuk_yuzde']:g})")
        elif ornek["yuk_yuzde"] >= k["esik"] and len(yuzdeler) >= sure and all(y >= k["esik"] for y in yuzdeler):
            g.alarm_tetikle("yuk", "sunucu", "Yük ortalaması eşiği aştı",
                            f"1 dk yük ortalaması son {sure} dakikadır {cekirdek} çekirdeğin %{k['esik']:g}'inin üzerinde; şu an {ornek['yuk1']} "
                            f"(%{ornek['yuk_yuzde']:g}).", deger=ornek["yuk_yuzde"], esik=k["esik"])
    # Izlenen servisler
    servisler = servis_durumlari(taze=True)
    if not servisler.get("systemd"):
        return
    aktif = g.aktif_alarm_anahtarlari("servis")
    izlenen = set()
    for s in servisler["izlenen"]:
        izlenen.add(s["ad"])
        if s["durum"] in ("durdu", "hatali"):
            g.alarm_tetikle("servis", s["ad"], f"Servis çalışmıyor: {s['ad']}",
                            f"{s['ad']} durumu {s['aktif']}/{s['alt']}" + (f" · {s['aciklama']}" if s["aciklama"] else ""),
                            onem="kritik" if s["durum"] == "hatali" else None)
        elif s["durum"] == "calisiyor" and s["ad"] in aktif:
            g.alarm_coz("servis", s["ad"], f"{s['ad']} yeniden çalışıyor")
    for ad in aktif - izlenen:
        g.alarm_coz("servis", ad, "Servis izleme listesinden çıkarıldı")


# --------------------------------------------------------------------------
# Arka plan gorevleri (guvenlik modulunun tek dongusune eklenir)
# --------------------------------------------------------------------------
def canli_tik():
    olcum()


def dakika_tik():
    an = int(time.time())
    son = [o for o in list(_canli) if o["an"] > an - 60]
    if not son:
        olcum()
        son = [_canli[-1]]

    def ort(alan):
        d = [o[alan] for o in son if o[alan] is not None]
        return round(sum(d) / len(d), 2) if d else None
    tam = _durum["son"] or {}
    with closing(g.gdb()) as c, c:
        c.execute("INSERT OR REPLACE INTO saglik_ornekleri VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                  (an, ort("cpu"), ort("ram"), ort("swap"), ort("disk"), tam.get("yuk1"), tam.get("yuk5"), tam.get("yuk15"),
                   ort("gelen"), ort("giden")))
        if an % 3600 < 60:
            c.execute("DELETE FROM saglik_ornekleri WHERE an < ?", (an - SAKLAMA_GUN * 86400,))
    _alarm_kontrol(tam)


def kur(app):
    with closing(g.gdb()) as c:
        c.executescript(SEMA)
    app.register_blueprint(bp)
    g.gorev_ekle(5, canli_tik)
    g.gorev_ekle(60, dakika_tik)


# --------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------
@bp.get("/api/sunucu/saglik")
@g.giris_gerekli
def api_saglik():
    taze = request.args.get("taze") == "1"
    son = _durum["son"]
    ornek = olcum() if taze or son is None or time.time() - son["an"] > 15 else son
    servisler = servis_durumlari(taze=taze)
    with closing(g.gdb()) as c:
        alarmlar = [dict(r) for r in c.execute(
            "SELECT id, kural, onem, baslik, ayrinti, olusma FROM alarmlar WHERE cozulme IS NULL AND kural IN ('cpu','ram','disk','yuk','servis') ORDER BY id DESC")]
    diskler = _diskler()
    return jsonify(statik=statik_bilgi(), anlik=ornek, canli=list(_canli), diskler=diskler, servisler=servisler,
                   uyarilar=uyarilar(ornek, servisler, diskler), esikler=esikler(), alarmlar=alarmlar,
                   izlenen_ayar=g.ayar_oku("saglik_servisleri", VARSAYILAN_SERVISLER), simdi=time.time())


@bp.get("/api/sunucu/saglik/gecmis")
@g.giris_gerekli
def api_saglik_gecmis():
    aralik = request.args.get("aralik", "6s")
    if aralik not in ARALIKLAR:
        abort(400, "Geçersiz aralık.")
    sure = ARALIKLAR[aralik]
    kova = max(60, sure // 360)
    bas = int(time.time()) - sure
    with closing(g.gdb()) as c:
        satirlar = [dict(r) for r in c.execute(f"""
            SELECT (an / {kova}) * {kova} AS an, AVG(cpu) AS cpu, AVG(ram) AS ram, AVG(swap) AS swap, AVG(disk) AS disk,
                   AVG(yuk1) AS yuk1, AVG(ag_gelen) AS gelen, AVG(ag_giden) AS giden, MAX(cpu) AS cpu_max
            FROM saglik_ornekleri WHERE an >= ? GROUP BY an / {kova} ORDER BY 1""", (bas,))]
    return jsonify(noktalar=satirlar, bas=bas, kova=kova, aralik=aralik)


@bp.put("/api/sunucu/saglik/servisler")
@g.giris_gerekli
def api_saglik_servisler():
    liste = g.json_govde().get("servisler")
    if not isinstance(liste, list) or len(liste) > 20:
        abort(400, "En fazla 20 servis adı içeren bir liste gönderin.")
    temiz = []
    for ad in liste:
        if not isinstance(ad, str) or not SERVIS_ADI.match(ad.strip()):
            abort(400, f"Geçersiz servis adı: {str(ad)[:40]}")
        ad = ad.strip()
        if ad not in temiz:
            temiz.append(ad)
    g.ayar_yaz("saglik_servisleri", temiz)
    _onbellek.pop("servis", None)
    g.denetim("ayar_degisti", "Sağlık Merkezi izlenen servisler: " + (", ".join(temiz) or "(yok)"))
    return jsonify(ok=True, mesaj="İzlenen servis listesi kaydedildi.")
