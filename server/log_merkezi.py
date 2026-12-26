"""Arslan Web - Gelismis Log Merkezi.

Uc kaynagi tek yerde, ayni bicimde gosterir:
  - uygulama : envanter.db `loglar` (mevcut Gunluk sayfasinin kayitlari; tabloya dokunulmaz, yalnizca okunur)
  - guvenlik : guvenlik.db `denetim` (degistirilemez guvenlik olaylari kaydi; yalnizca okunur)
  - sistem   : systemd journal (`journalctl -o json`), journal yoksa /var/log/syslog ve auth.log'un son kismi

Bellege butun loglar alinmaz: her istekte kaynak basina en fazla SAYFA kayit okunur (SQL LIMIT, journalctl -n,
dosyalarda yalnizca son 512 KB). Sayfalama "daha eski" imleciyle yapilir. Tum metinler gosterilmeden once
maskelenir: parola, jeton, anahtar, Authorization basligi, ozel anahtar bloklari, AWS erisim anahtarlari ve
uygulamanin bildigi gizli degerler (ADMIN_PASS, SECRET_KEY, SMTP_PASS, KURULUM_ANAHTARI) "[gizlendi]" olur.
"""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import time
from contextlib import closing
from datetime import datetime

from flask import Blueprint, abort, jsonify, request

import guvenlik as g
import saglik

bp = Blueprint("log_merkezi", __name__)

SAYFA = 50
ONEMLER = ("kritik", "hata", "uyari", "bilgi")
KAYNAKLAR = ("tum", "uygulama", "guvenlik", "sistem")
SISTEM_TURLERI = {
    "": "Tüm sistem kayıtları",
    "kimlik": "Kimlik doğrulama (SSH, sudo, auth)",
    "ssh": "SSH servisi",
    "caddy": "Caddy (web sunucusu)",
    "arslan": "Arslan Web servisi",
    "kernel": "Çekirdek (kernel)",
}
_ayar = {"ana_db": None}

_EK_MASKE = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(-----END [A-Z ]*PRIVATE KEY-----|$)", re.S), "[özel anahtar gizlendi]"),
    (re.compile(r"(?i)\b(authorization|proxy-authorization)\s*[:=]\s*(bearer|basic|token)?\s*[A-Za-z0-9._~+/=-]+"), r"\1: [gizlendi]"),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"), "Bearer [gizlendi]"),
    (re.compile(r"(?i)([?&](?:t|token|jeton|key|apikey|api_key|access_token|sig|signature|password|sifre)=)[^&\s\"']+"), r"\1[gizlendi]"),
    (re.compile(r"\b(AKIA|ASIA)[A-Z0-9]{16}\b"), "[AWS anahtarı gizlendi]"),
    (re.compile(r"(?i)(aws_secret_access_key|secret_access_key)\s*[:=]\s*\S+"), r"\1=[gizlendi]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"), "[JWT gizlendi]"),
    (re.compile(r"(?i)\b(smtp_pass|kurulum_anahtari|secret_key|admin_pass|arslan_jeton)\b\s*[:=]\s*\S+"), r"\1=[gizlendi]"),
]


def maskele(metin):
    metin = "" if metin is None else str(metin)
    for desen, yerine in _EK_MASKE:
        metin = desen.sub(yerine, metin)
    return g.hassas_temizle(metin)


def kur(app, *, ana_db_yolu):
    _ayar["ana_db"] = ana_db_yolu
    app.register_blueprint(bp)


def _kayit(kaynak, kimlik, zaman, onem, tur, tur_ad, mesaj, ayrinti):
    return {"id": f"{kaynak}:{kimlik}", "kaynak": kaynak, "zaman": zaman, "onem": onem, "tur": tur, "tur_ad": tur_ad,
            "mesaj": maskele(mesaj)[:2000], "ayrinti": [[k, maskele(v)[:4000]] for k, v in ayrinti.items() if v not in (None, "")]}


# --------------------------------------------------------------------------
# Kaynak: uygulama (envanter.db / loglar)
# --------------------------------------------------------------------------
def _tsi(epoch):
    return datetime.fromtimestamp(epoch, g.TSI).strftime("%Y-%m-%d %H:%M:%S")


_UYG_ONEM_SQL = {
    "hata": "(islem LIKE 'KESINTI%' OR islem LIKE 'KESİNTİ%')",
    "uyari": "(islem NOT LIKE 'KESINTI%' AND islem NOT LIKE 'KESİNTİ%' AND (islem LIKE '%başarısız%' OR islem LIKE '%hata%' OR islem LIKE '%Hata%' OR islem LIKE '%engellendi%'))",
}
_UYG_ONEM_SQL["bilgi"] = f"NOT {_UYG_ONEM_SQL['hata']} AND NOT ({_UYG_ONEM_SQL['uyari']})"


def _uyg_onem(islem):
    if islem.startswith(("KESINTI", "KESİNTİ")):
        return "hata", "kesinti", "Kesinti"
    if islem.startswith("KURTARILDI"):
        return "bilgi", "kurtarma", "Kurtarıldı"
    if re.search(r"başarısız|hata|Hata|engellendi", islem):
        return "uyari", "uygulama", "Uygulama"
    if islem.startswith("Manuel test"):
        return "bilgi", "test", "Elle test"
    return "bilgi", "uygulama", "Uygulama"


def uygulama_loglari(once, bas, bit, q, onem, tur, limit):
    if onem == "kritik" or tur not in ("", "kesinti", "kurtarma"):
        return [], None
    kosul, deger = [], []
    if once is not None:
        kosul.append("tarih < ?")
        deger.append(_tsi(once))
    if bas is not None:
        kosul.append("tarih >= ?")
        deger.append(_tsi(bas))
    if bit is not None:
        kosul.append("tarih < ?")
        deger.append(_tsi(bit))
    if q:
        kosul.append("islem LIKE ?")
        deger.append(f"%{q}%")
    if onem:
        kosul.append(_UYG_ONEM_SQL[onem])
    if tur == "kesinti":
        kosul.append(_UYG_ONEM_SQL["hata"])
    elif tur == "kurtarma":
        kosul.append("islem LIKE 'KURTARILDI%'")
    where = ("WHERE " + " AND ".join(kosul)) if kosul else ""
    try:
        with closing(sqlite3.connect(_ayar["ana_db"], timeout=30)) as c:
            c.row_factory = sqlite3.Row
            satirlar = c.execute(f"SELECT id, islem, tarih FROM loglar {where} ORDER BY tarih DESC, id DESC LIMIT ?", (*deger, limit)).fetchall()
    except sqlite3.Error as h:
        return [], f"Uygulama günlüğü okunamadı: {h}"
    sonuc = []
    for r in satirlar:
        try:
            zaman = datetime.strptime(r["tarih"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=g.TSI).timestamp()
        except ValueError:
            continue
        o, t, t_ad = _uyg_onem(r["islem"])
        sonuc.append(_kayit("uygulama", r["id"], zaman, o, t, t_ad, r["islem"],
                            {"Kaynak": "Arslan Web uygulama günlüğü (Günlük sayfası)", "Kayıt no": str(r["id"]), "Tarih (TSİ)": r["tarih"]}))
    return sonuc, None


# --------------------------------------------------------------------------
# Kaynak: guvenlik (guvenlik.db / denetim)
# --------------------------------------------------------------------------
_GUV_ONEM = """CASE
    WHEN tur = 'supheli_tespit' AND aciklama LIKE '[Kritik]%' THEN 'kritik'
    WHEN tur = 'supheli_tespit' AND aciklama LIKE '[Yüksek]%' THEN 'hata'
    WHEN tur IN ('alarm_olusturuldu', 'alarm_tetiklendi') AND aciklama LIKE '%[Kritik]%' THEN 'kritik'
    WHEN tur IN ('yedek_basarisiz') THEN 'hata'
    WHEN tur IN ('alarm_olusturuldu', 'alarm_tetiklendi', 'supheli_tespit', 'ip_engellendi', 'terminal_reddedildi',
                 'ajan_reddedildi', 'oturum_sonlandirildi', 'oturumlar_kapatildi', 'port_acildi') OR basarili = 0 THEN 'uyari'
    ELSE 'bilgi' END"""


def guvenlik_loglari(once, bas, bit, q, onem, tur, limit):
    if tur and tur not in g.DENETIM_TURLERI:
        return [], None
    kosul, deger = [], []
    if once is not None:
        kosul.append("zaman < ?")
        deger.append(once)
    if bas is not None:
        kosul.append("zaman >= ?")
        deger.append(bas)
    if bit is not None:
        kosul.append("zaman < ?")
        deger.append(bit)
    if q:
        kosul.append("(aciklama LIKE ? OR COALESCE(ip, '') LIKE ? OR kullanici LIKE ?)")
        deger += [f"%{q}%"] * 3
    if onem:
        kosul.append("onem = ?")
        deger.append(onem)
    if tur:
        kosul.append("tur = ?")
        deger.append(tur)
    where = ("WHERE " + " AND ".join(kosul)) if kosul else ""
    with closing(g.gdb()) as c:
        satirlar = c.execute(f"""SELECT * FROM (SELECT id, zaman, tur, aciklama, kullanici, ip, basarili, {_GUV_ONEM} AS onem FROM denetim)
                                 {where} ORDER BY zaman DESC, id DESC LIMIT ?""", (*deger, limit)).fetchall()
    return [_kayit("guvenlik", r["id"], float(r["zaman"]), r["onem"], r["tur"], g.DENETIM_TURLERI.get(r["tur"], r["tur"]), r["aciklama"],
                   {"Kaynak": "Güvenlik olayları (denetim kaydı)", "Olay türü": g.DENETIM_TURLERI.get(r["tur"], r["tur"]),
                    "Kullanıcı": r["kullanici"], "IP adresi": r["ip"] or "", "Sonuç": "Başarılı" if r["basarili"] else "Başarısız",
                    "Kayıt no": str(r["id"])}) for r in satirlar], None


# --------------------------------------------------------------------------
# Kaynak: sistem (systemd journal; yoksa /var/log dosyalari)
# --------------------------------------------------------------------------
PRIO = {"kritik": "0..2", "hata": "3..3", "uyari": "4..4", "bilgi": "5..7"}
PRIO_AD = {0: "emerg", 1: "alert", 2: "crit", 3: "err", 4: "warning", 5: "notice", 6: "info", 7: "debug"}
_ALANLAR = ("__REALTIME_TIMESTAMP", "PRIORITY", "MESSAGE", "SYSLOG_IDENTIFIER", "_SYSTEMD_UNIT", "_PID", "_COMM",
            "_HOSTNAME", "_TRANSPORT", "SYSLOG_FACILITY", "__CURSOR")
JOURNAL_YETKI = ("Sistem günlüğü okunamadı: servis kullanıcısının journal okuma yetkisi yok. "
                 "Çözüm: sudo usermod -aG systemd-journal SERVIS_KULLANICISI && sudo systemctl restart SERVIS_ADI")


def _prio_onem(p):
    return "kritik" if p <= 2 else "hata" if p == 3 else "uyari" if p == 4 else "bilgi"


def _journal_eslesmeleri(tur):
    if tur == "kimlik":
        return ["SYSLOG_FACILITY=4", "SYSLOG_FACILITY=10"]          # auth + authpriv
    if tur == "ssh":
        return ["_SYSTEMD_UNIT=ssh.service", "_SYSTEMD_UNIT=sshd.service"]
    if tur == "caddy":
        return ["_SYSTEMD_UNIT=caddy.service"]
    if tur == "arslan":
        servis = saglik.kendi_servisim()
        return [f"_SYSTEMD_UNIT={servis}"] if servis else None
    if tur == "kernel":
        return ["_TRANSPORT=kernel"]
    return []


def _journal(once, bas, bit, q, onem, tur, limit):
    eslesme = _journal_eslesmeleri(tur)
    if eslesme is None:
        return [], "Arslan Web bir systemd servisi olarak çalışmıyor; servis günlüğü ayrılamıyor."
    arg = ["journalctl", "--no-pager", "-q", "-r", "-o", "json", "-n", str(limit), "--output-fields=" + ",".join(_ALANLAR[1:-1])]
    ust = [x for x in (int(once) + 1 if once is not None else None, int(bit) if bit is not None else None) if x is not None]
    if ust:
        arg.append(f"--until=@{min(ust)}")
    if bas is not None:
        arg.append(f"--since=@{int(bas)}")
    if onem:
        arg += ["-p", PRIO[onem]]
    if q:
        arg += ["--case-sensitive=false", "-g", re.escape(q)]
    arg += eslesme
    try:
        p = subprocess.run(arg, capture_output=True, timeout=8, env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "SYSTEMD_COLORS": "0"})
    except subprocess.TimeoutExpired:
        return [], "Sistem günlüğü zamanında okunamadı (8 sn). Filtreyi daraltın."
    hata_metni = p.stderr.decode("utf-8", "replace")
    if p.returncode != 0 and not p.stdout:
        if "insufficient permissions" in hata_metni or "Permission denied" in hata_metni:
            return [], JOURNAL_YETKI
        if q and ("grep" in hata_metni.lower() or "pcre" in hata_metni.lower()):
            return None, "grep-yok"
        if "No journal files were found" in hata_metni:
            return [], "Sistem günlüğü (journal) bulunamadı."
        return [], "Sistem günlüğü okunamadı: " + maskele(hata_metni.strip()[:200])
    sonuc = []
    for satir in p.stdout.decode("utf-8", "replace").splitlines()[: limit * 2]:
        try:
            j = json.loads(satir)
        except ValueError:
            continue
        mesaj = j.get("MESSAGE")
        if isinstance(mesaj, list):            # ikili mesajlar bayt listesi olarak gelir
            try:
                mesaj = bytes(mesaj).decode("utf-8", "replace")
            except (TypeError, ValueError):
                mesaj = "(ikili veri)"
        try:
            zaman = int(j.get("__REALTIME_TIMESTAMP", "0")) / 1e6
            prio = int(j.get("PRIORITY", 6))
        except (TypeError, ValueError):
            continue
        if (once is not None and zaman >= once) or (bit is not None and zaman >= bit) or (bas is not None and zaman < bas):
            continue
        kaynak_adi = j.get("SYSLOG_IDENTIFIER") or j.get("_COMM") or j.get("_SYSTEMD_UNIT") or "sistem"
        tur_kayit = "kimlik" if str(j.get("SYSLOG_FACILITY")) in ("4", "10") else "kernel" if j.get("_TRANSPORT") == "kernel" else "sistem"
        sonuc.append(_kayit("sistem", f"{int(zaman * 1e6)}-{len(sonuc)}", zaman, _prio_onem(prio), tur_kayit, kaynak_adi, mesaj,
                            {"Kaynak": "systemd journal", "Program": kaynak_adi, "Servis (unit)": j.get("_SYSTEMD_UNIT", ""),
                             "PID": j.get("_PID", ""), "Öncelik": f"{prio} ({PRIO_AD.get(prio, '?')})", "Makine": j.get("_HOSTNAME", ""),
                             "Taşıma": j.get("_TRANSPORT", "")}))
    return sonuc[:limit], None


_SYSLOG_ISO = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[+-]\d{2}:\d{2}|Z))\s+(\S+)\s+([^:\[\s]+)(?:\[(\d+)\])?:\s?(.*)$")
_SYSLOG_ESKI = re.compile(r"^([A-Z][a-z]{2}\s+\d{1,2}\s\d{2}:\d{2}:\d{2})\s+(\S+)\s+([^:\[\s]+)(?:\[(\d+)\])?:\s?(.*)$")
_ANAHTAR_ONEM = (("kritik", re.compile(r"(?i)\b(panic|emerg|critical|segfault|oom-killer|out of memory)\b")),
                 ("hata", re.compile(r"(?i)\b(error|failed|failure|denied|fatal)\b")),
                 ("uyari", re.compile(r"(?i)\b(warn|warning|invalid user|authentication failure|refused)\b")))


def _dosya_sonu(yol, bayt=512 * 1024):
    with open(yol, "rb") as f:
        f.seek(0, os.SEEK_END)
        boy = f.tell()
        f.seek(max(0, boy - bayt))
        veri = f.read()
    satirlar = veri.decode("utf-8", "replace").splitlines()
    return satirlar[1:] if boy > bayt else satirlar


def _dosyalar(once, bas, bit, q, onem, tur, limit):
    dosyalar = [("/var/log/auth.log", "kimlik")] if tur in ("kimlik", "ssh") else [("/var/log/syslog", "sistem"), ("/var/log/auth.log", "kimlik")]
    if tur in ("caddy", "arslan", "kernel"):
        dosyalar = [("/var/log/syslog", "sistem"), ("/var/log/kern.log", "kernel")]
    sonuc, okunan, yil = [], 0, datetime.now().year
    for yol, t in dosyalar:
        if not os.path.exists(yol):
            continue
        try:
            satirlar = _dosya_sonu(yol)
        except OSError:
            continue
        okunan += 1
        for i, satir in enumerate(satirlar):
            m = _SYSLOG_ISO.match(satir) or _SYSLOG_ESKI.match(satir)
            if not m:
                continue
            try:
                if "T" in m.group(1):
                    zaman = datetime.fromisoformat(m.group(1).replace("Z", "+00:00")).timestamp()
                else:
                    zaman = datetime.strptime(f"{yil} {m.group(1)}", "%Y %b %d %H:%M:%S").timestamp()
            except ValueError:
                continue
            program, mesaj = m.group(3), m.group(5)
            if tur == "ssh" and not program.startswith("sshd"):
                continue
            if tur == "caddy" and program != "caddy":
                continue
            if (once is not None and zaman >= once) or (bas is not None and zaman < bas) or (bit is not None and zaman >= bit):
                continue
            if q and q.lower() not in satir.lower():
                continue
            o = next((ad for ad, d in _ANAHTAR_ONEM if d.search(mesaj)), "bilgi")
            if onem and o != onem:
                continue
            sonuc.append(_kayit("sistem", f"d{zaman:.6f}-{i}", zaman, o, t, program, mesaj,
                                {"Kaynak": yol, "Program": program, "PID": m.group(4) or "", "Makine": m.group(2),
                                 "Önem": "Metindeki anahtar kelimelerden tahmin edildi (dosyada öncelik bilgisi yok)"}))
    if not okunan:
        return [], "Sistem günlüğüne erişilemedi: journalctl yok ve /var/log dosyaları okunamıyor (servis kullanıcısının adm grubunda olması gerekir)."
    sonuc.sort(key=lambda k: -k["zaman"])
    return sonuc[:limit], None


def journal_yetkisi_tam():
    """root ya da systemd-journal/adm/wheel grubu uyesi degilse journal yalnizca kullanicinin kendi kayitlarini gosterir."""
    if os.geteuid() == 0:
        return True
    try:
        import grp
        adlar = {grp.getgrgid(gid).gr_name for gid in os.getgroups()}
    except (ImportError, KeyError, OSError):
        return True
    return bool(adlar & {"systemd-journal", "adm", "wheel"})


def sistem_loglari(once, bas, bit, q, onem, tur, limit):
    if tur not in SISTEM_TURLERI:
        return [], None
    if shutil.which("journalctl", path="/usr/bin:/bin"):
        kayitlar, mesaj = _journal(once, bas, bit, q, onem, tur, limit)
        if kayitlar is None:                                   # journalctl --grep desteklemiyor: aramayi Python'da yap
            kayitlar, mesaj = _journal(once, bas, bit, "", onem, tur, 1000)
            kayitlar = [k for k in kayitlar if q.lower() in k["mesaj"].lower()][:limit]
        if not mesaj and not journal_yetkisi_tam():
            mesaj = "Yalnızca servis kullanıcısının kendi kayıtları görünüyor. " + JOURNAL_YETKI.split(": ", 1)[1]
        if kayitlar or mesaj != "Sistem günlüğü (journal) bulunamadı.":
            return kayitlar, mesaj
    return _dosyalar(once, bas, bit, q, onem, tur, limit)


# --------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------
KAYNAK_FN = {"uygulama": uygulama_loglari, "guvenlik": guvenlik_loglari, "sistem": sistem_loglari}


@bp.get("/api/loglar")
@g.giris_gerekli
def api_loglar():
    kaynak = request.args.get("kaynak", "tum")
    if kaynak not in KAYNAKLAR:
        abort(400, "Geçersiz kaynak.")
    onem = request.args.get("onem", "")
    if onem and onem not in ONEMLER:
        abort(400, "Geçersiz önem seviyesi.")
    tur = request.args.get("tur", "")[:40]
    q = request.args.get("q", "").strip()[:100]
    once = request.args.get("once", type=float)
    bas, bit = g.tarih_araligi()
    limit = max(10, min(request.args.get("limit", SAYFA, type=int) or SAYFA, 200))
    hedefler = list(KAYNAK_FN) if kaynak == "tum" else [kaynak]
    kayitlar, uyarilar = [], {}
    for ad in hedefler:
        t = tur if kaynak != "tum" else ""
        try:
            parca, mesaj = KAYNAK_FN[ad](once, bas, bit, q, onem, t, limit)
        except Exception:
            g.log().exception("Log kaynagi okunamadi: %s", ad)
            parca, mesaj = [], "Bu kaynak okunurken beklenmeyen bir hata oluştu."
        kayitlar += parca
        if mesaj:
            uyarilar[ad] = mesaj
    kayitlar.sort(key=lambda k: -k["zaman"])
    if len(kayitlar) > limit:
        sinir = kayitlar[limit - 1]["zaman"]
        kayitlar = [k for k in kayitlar if k["zaman"] >= sinir][: limit * 2]   # ayni saniyedeki kayitlar bolunmesin
        sonraki = kayitlar[-1]["zaman"]
    else:
        sonraki = kayitlar[-1]["zaman"] if len(kayitlar) == limit else None
    return jsonify(kayitlar=kayitlar, sonraki=sonraki, uyarilar=uyarilar, sayfa=limit,
                   turler={"guvenlik": g.DENETIM_TURLERI, "sistem": SISTEM_TURLERI,
                           "uygulama": {"": "Tüm uygulama kayıtları", "kesinti": "Kesinti", "kurtarma": "Kurtarma"}})
