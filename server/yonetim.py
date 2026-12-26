"""Arslan Web - komut satiri yonetim araci (SSH ile sunucuda calistirilir).

Panelden kendinizi yanlislikla engellerseniz ya da panele erisemezseniz kullanin. Uygulama calisirken de
guvenle calistirilabilir. .env dosyasini yalnizca OKUR (SECRET_KEY'i denetim kaydi imzasi icin); degistirmez.

Kullanim (server klasorunde, servisin calistigi kullaniciyla):
    python3 yonetim.py ip-engelleri                 Engelli IP listesini gosterir
    python3 yonetim.py ip-engel-kaldir 203.0.113.5  Engeli kaldirir (IP/ag ya da liste numarasi)
    python3 yonetim.py ip-izin-ekle 203.0.113.5     IP'yi izin listesine ekler (asla engellenmez)
    python3 yonetim.py yedek-al                     Hemen bir yedek alir
    python3 yonetim.py denetim-dogrula              Denetim kaydinin butunlugunu kontrol eder
  Hesap guvenligi (e-posta 2FA) - web girisinden bagimsiz kurtarma:
    python3 yonetim.py hesap-durum                  2FA / e-posta / kurtarma kodu durumunu gosterir
    python3 yonetim.py hesap-kurtar                 Yonetici parolasini dogrular, YENI e-postayi kodla dogrular ve
                                                    atar (ilk kurulumda da kullanilir); tum oturumlari kapatir
    python3 yonetim.py oturumlari-kapat             Tum yonetici oturumlarini gecersiz kilar
    python3 yonetim.py kilit-kaldir                 Yanlis kod/deneme kilitlerini ve kod sinirlarini sifirlar
"""
import logging
import os
import sys
from contextlib import closing

KLASOR = os.path.dirname(os.path.abspath(__file__))


def env_oku():
    """Ortamda olmayan degerleri .env dosyasindan okur (dosyaya yazmaz)."""
    yol = os.path.join(KLASOR, ".env")
    if not os.path.exists(yol):
        return
    with open(yol, encoding="utf-8") as f:
        for satir in f:
            satir = satir.strip()
            if not satir or satir.startswith("#") or "=" not in satir:
                continue
            anahtar, deger = satir.split("=", 1)
            os.environ.setdefault(anahtar.strip(), deger.strip().strip('"').strip("'"))


def hazirla():
    env_oku()
    import guvenlik
    data_dir = os.getenv("DATA_DIR") or os.path.join(KLASOR, "data")
    if not os.path.isdir(data_dir):
        sys.exit(f"Veri klasörü bulunamadı: {data_dir} (DATA_DIR ortam değişkenini kontrol edin)")
    anahtar = os.getenv("SECRET_KEY", "")
    if not anahtar:
        sys.exit("SECRET_KEY bulunamadı (.env ya da ortam değişkeni). Denetim kaydı imzalanamaz.")

    class Sahte:
        logger = logging.getLogger("arslan-web-yonetim")
    guvenlik._ayar.update(data_dir=data_dir, gdb=os.path.join(data_dir, "guvenlik.db"),
                          ana_db=os.path.join(data_dir, "envanter.db"), admin_user=os.getenv("ADMIN_USER", "admin"),
                          gizliler=[os.getenv("ADMIN_PASS", ""), anahtar], logger=Sahte.logger, surum="cli",
                          anahtar=guvenlik.hashlib.sha256(b"arslan-web-denetim|" + anahtar.encode()).digest())
    guvenlik.veritabani_hazirla()
    import hesap
    hesap.ARKA_PLAN = False
    hesap.anahtar_ayarla(anahtar, os.getenv("ADMIN_USER", "admin"), os.getenv("ADMIN_PASS", ""))
    hesap.sema_hazirla()
    return guvenlik


def main(argv):
    logging.basicConfig(level=logging.WARNING)
    if len(argv) < 2 or argv[1] in ("-h", "--help", "yardim"):
        print(__doc__)
        return 0
    g = hazirla()
    komut = argv[1]
    if komut == "ip-engelleri":
        with closing(g.gdb()) as c:
            satirlar = c.execute("SELECT id, ag, neden, kaynak, olusma, bitis, deneme FROM ip_engelleri ORDER BY id").fetchall()
        if not satirlar:
            print("Engelli IP yok.")
        for r in satirlar:
            bitis = "süresiz" if r["bitis"] is None else f"bitiş {g.datetime.fromtimestamp(r['bitis'], g.TSI):%d.%m.%Y %H:%M}"
            print(f"#{r['id']:<4} {r['ag']:<40} {r['kaynak']:<9} {bitis:<24} deneme={r['deneme']}  {r['neden']}")
        return 0
    if komut == "ip-engel-kaldir" and len(argv) == 3:
        hedef = argv[2]
        with closing(g.gdb()) as c, c:
            if hedef.isdigit():
                r = c.execute("SELECT id, ag FROM ip_engelleri WHERE id = ?", (int(hedef),)).fetchone()
            else:
                try:
                    ag = str(g.ag_coz(hedef, 0, 0))
                except ValueError as h:
                    sys.exit(str(h))
                r = c.execute("SELECT id, ag FROM ip_engelleri WHERE ag = ?", (ag,)).fetchone()
            if r is None:
                sys.exit("Bu IP/ağ engelli listesinde yok. Listeyi görmek için: python3 yonetim.py ip-engelleri")
            c.execute("DELETE FROM ip_engelleri WHERE id = ?", (r["id"],))
        g.denetim("ip_engeli_kaldirildi", f"{r['ag']} engeli komut satırından kaldırıldı", kullanici="komut-satiri", ip="")
        print(f"{r['ag']} engeli kaldırıldı. Uygulama en geç 5 saniye içinde yeni listeyi kullanır.")
        return 0
    if komut == "ip-izin-ekle" and len(argv) == 3:
        try:
            ag = str(g.ag_coz(argv[2], 8, 32))
        except ValueError as h:
            sys.exit(str(h))
        with closing(g.gdb()) as c, c:
            c.execute("INSERT OR IGNORE INTO ip_izinleri (ag, aciklama, ekleyen, olusma) VALUES (?, 'Komut satırından eklendi', 'komut-satiri', ?)",
                      (ag, g.simdi()))
        g.denetim("ip_izin_eklendi", f"{ag} komut satırından izin listesine eklendi", kullanici="komut-satiri", ip="")
        print(f"{ag} izin listesinde. Bu adres artık engellenmez.")
        return 0
    if komut == "yedek-al":
        yid = g.yedek_al("manuel", "komut-satiri", "")
        if yid is None:
            sys.exit("Şu anda çalışan bir yedekleme var.")
        with closing(g.gdb()) as c:
            r = c.execute("SELECT * FROM yedekler WHERE id = ?", (yid,)).fetchone()
        if r["durum"] != "basarili":
            sys.exit(f"Yedekleme başarısız: {r['hata']}")
        print(f"Yedek alındı: {os.path.join(r['dizin'], r['dosya'])} ({r['boyut']} bayt)")
        return 0
    if komut == "denetim-dogrula":
        s = g.denetim_dogrula()
        print(f"{s['toplam']} kayıt kontrol edildi: " + ("zincir sağlam." if s["saglam"] else f"BOZUK kayıtlar: {s['bozuk']}"))
        return 0 if s["saglam"] else 1
    if komut in ("hesap-durum", "hesap-kurtar", "oturumlari-kapat", "kilit-kaldir"):
        return hesap_komutu(g, komut)
    print(__doc__)
    return 2


def hesap_komutu(g, komut):
    import getpass
    import hesap
    if komut == "hesap-durum":
        d = hesap.hesap_durumu()
        print(f"2FA: {'aktif' if d['eposta'] else 'pasif (e-posta tanımlı değil; web girişi kurulum ekranına düşer)'}")
        print(f"Güvenlik e-postası: {hesap.maske(d['eposta'])}   Oturum dönemi: {d['epok']}   Kalan kurtarma kodu: {hesap.kurtarma_kalan()}")
        print(f"SMTP hazır: {'evet' if hesap.smtp_hazir() else 'hayır'}   Kurulum anahtarı tanımlı: {'evet' if os.getenv('KURULUM_ANAHTARI') else 'hayır'}")
        return 0
    if komut == "oturumlari-kapat":
        hesap.tum_oturumlari_kapat("komut satırından", ip="", kullanici="komut-satiri")
        print("Tüm yönetici oturumları geçersiz kılındı (web istekleri anında).")
        return 0
    if komut == "kilit-kaldir":
        with closing(g.gdb()) as c, c:
            c.execute("DELETE FROM hiz")
        g.denetim("servis", "Doğrulama kilitleri komut satırından sıfırlandı", kullanici="komut-satiri", ip="")
        print("Kilitler ve kod gönderim sınırları sıfırlandı.")
        return 0
    # hesap-kurtar
    if not hesap.smtp_hazir():
        sys.exit("SMTP ayarları (.env: SMTP_HOST/SMTP_USER/SMTP_PASS) eksik; yeni e-posta doğrulanamaz.")
    parola = getpass.getpass("Yönetici parolası: ")
    if not hesap.parola_dogru_mu(parola):
        g.denetim("kurtarma_reddedildi", "Komut satırı kurtarma denemesi: parola hatalı", basarili=False, kullanici="komut-satiri", ip="")
        sys.exit("Parola hatalı. (Parolayı unuttuysanız önce .env içindeki ADMIN_PASS'i yeni bir değerle değiştirin.)")
    yeni = hesap.eposta_normal(input("Yeni güvenlik e-postası: "))
    if not yeni:
        sys.exit("Geçerli bir e-posta adresi girin.")
    if yeni == hesap.kayitli_eposta():
        sys.exit("Yeni adres mevcut adresle aynı.")
    aktif = hesap.degisim_aktif()
    if aktif:
        hesap._degisim_guncelle(aktif["id"], durum="iptal")
    did = hesap._degisim_olustur("komut-satiri", "onaylandi", hesap.ASAMA_OMRU, "")
    g.denetim("kurtarma_basladi", "Komut satırı kurtarma süreci başladı (parola doğrulandı)", kullanici="komut-satiri", ip="")
    for deneme in range(3):
        if deneme:
            import time
            time.sleep(hesap.bekleme_kalan(f"ye:{did}") + 1)
        d = {"id": did, "durum": "onaylandi", "bitis": hesap.simdi() + 600}
        hata = hesap.yeni_eposta_gonder(d, yeni, "")
        if hata:
            sys.exit(hata)
        d = hesap.degisim_aktif()
        for hak in range(hesap.KOD_HAK):
            sonuc, kalan = hesap.kod_dogrula("yeni_eposta", f"{did}|{yeni}", input(f"{hesap.maske(yeni)} adresine gelen 6 haneli kod: "))
            if sonuc == "ok":
                hesap.eposta_ata(d, "", kullanici="komut-satiri")
                if not hesap.kurtarma_kalan():
                    print("Not: kurtarma kodu yok. Web panelde Hesap Güvenliği > Yeni kodlar üret ile oluşturun.")
                print(f"Tamamlandı. Güvenlik e-postası {hesap.maske(yeni)} olarak ayarlandı, tüm oturumlar kapatıldı.")
                return 0
            if sonuc in ("yok", "tukendi"):
                break
            print(f"Hatalı kod, kalan hak: {kalan}")
        if input("Yeni kod gönderilsin mi? (e/h): ").strip().lower() != "e":
            break
    hesap._degisim_guncelle(did, durum="iptal")
    sys.exit("Doğrulama tamamlanamadı; e-posta değiştirilmedi.")


if __name__ == "__main__":
    sys.exit(main(sys.argv))
