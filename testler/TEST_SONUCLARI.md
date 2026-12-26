# Arslan Web 1.2 – Test kayıtları

Testler, teslim edilen son kodla çalıştırıldı (Ubuntu 24.04.5, kernel 6.18, 2 çekirdek, Python 3.13, Caddy 2.8.4).
Yorumlu özet GUNCELLEME.md'nin 9. bölümündedir. Aşağıdaki çıktılar düzenlenmeden alınmıştır.

## Aşama 1 tamamlandığında (Sağlık Merkezi + 1.1 gerileme)
```
============================== 21 passed in 9.21s ==============================
```

## Son durum: otomatik testler (`python -m pytest -v testler/`)
```
testler/test_guvenlik.py::test_01_mevcut_giris_sistemi PASSED            [  3%]
testler/test_guvenlik.py::test_02_03_dashboard_ve_hedef_verileri PASSED  [  7%]
testler/test_guvenlik.py::test_04_05_ip_engelleme_ve_kaldirma PASSED     [ 11%]
testler/test_guvenlik.py::test_06_basarisiz_girisler_kaydediliyor_sifre_yazilmiyor PASSED [ 14%]
testler/test_guvenlik.py::test_07_denetim_kaydi PASSED                   [ 18%]
testler/test_guvenlik.py::test_07b_denetim_yeniden_kurulum PASSED        [ 22%]
testler/test_guvenlik.py::test_08_supheli_etkinlik PASSED                [ 25%]
testler/test_guvenlik.py::test_09_port_izleme PASSED                     [ 29%]
testler/test_guvenlik.py::test_10_alarm_esikleri PASSED                  [ 33%]
testler/test_guvenlik.py::test_10b_otomatik_engel PASSED                 [ 37%]
testler/test_guvenlik.py::test_11_12_yedekleme PASSED                    [ 40%]
testler/test_guvenlik.py::test_13_mevcut_ozellikler_gerileme PASSED      [ 44%]
testler/test_guvenlik.py::test_14_engelli_erisim_kayitlari_yol_bazinda_ve_aninda_gorunur PASSED [ 48%]
testler/test_saglik.py::test_s1_gercek_sistem_verileri PASSED            [ 51%]
testler/test_saglik.py::test_s2_cpu_olcumu_gercek_yuke_tepki_veriyor PASSED [ 55%]
testler/test_saglik.py::test_s3_ag_hizi_gercek_trafikten PASSED          [ 59%]
testler/test_saglik.py::test_s4_canli_ve_gecmis_grafik_verisi PASSED     [ 62%]
testler/test_saglik.py::test_s5_esik_uyarilari_ve_alarmlar PASSED        [ 66%]
testler/test_saglik.py::test_s6_servis_durumlari PASSED                  [ 70%]
testler/test_saglik.py::test_s7_servis_listesi_dogrulama_ve_kayit PASSED [ 74%]
testler/test_saglik.py::test_s8_ec2_meta_ve_yetki PASSED                 [ 77%]
testler/test_terminal.py::test_t1_varsayilan_kapali_ve_port_acilmaz PASSED [ 81%]
testler/test_terminal.py::test_t2_https_zorunlu_ve_yetki PASSED          [ 85%]
testler/test_terminal.py::test_t3_sifre_onayi_ve_kilit PASSED            [ 88%]
testler/test_terminal.py::test_t4_on_kosullar_tehlikeli_kullanicilari_reddeder PASSED [ 92%]
testler/test_terminal.py::test_t5_kabuk_komutu_yetki_dusurur_ve_ortami_temizler PASSED [ 96%]
testler/test_terminal.py::test_t6_cikis_oturum_kimligini_iptal_eder PASSED [100%]
============================== 27 passed in 9.26s ==============================
```

## Aşama 2: Web Terminali uçtan uca (gerçek HTTPS + WSS, Caddy arkasında)

### Kip A – servis root, setpriv ile kullanıcı değişimi
```
1) Yetkisiz erisim
  GECTI Girissiz /api/terminal/durum 401
  GECTI Girissiz WebSocket reddedilir
  GECTI Giris yapilir
  GECTI On kosullar hazir ve HTTPS algilandi
  GECTI Durum yanitinda gizli bilgi yok
  GECTI Sifre onayi olmadan bilet verilmez (401)
  GECTI CSRF olmadan onay reddedilir (400)
  GECTI Yanlis sifreyle onay reddedilir (403)
  GECTI Dogru sifreyle onay
  GECTI CSRF olmadan bilet verilmez (400)
  GECTI Biletsiz WebSocket reddedilir
  GECTI Yanlis Origin reddedilir (CSWSH)
  GECTI Cerezsiz (baska tarayici) bilet kullanilamaz
  GECTI Baska oturumun bileti kullanilamaz
  GECTI HTTPS olmayan baglanti reddedilir
2) Baglanti ve komut calistirma
  GECTI Baglanti acildi (hazir mesaji)
  GECTI Ayni bilet ikinci kez kullanilamaz
  GECTI Komut calisir, kullanici root degil
  GECTI sudo ile root olunamaz
  GECTI no_new_privs acik
  GECTI Uygulamanin gizli ortam degiskenleri kabuga aktarilmaz
  GECTI .env okunamaz
3) Anlik cikti, Ctrl+C, gizli giris
  GECTI Cikti komut bitmeden parca parca gelir
  GECTI Ctrl+C calisan komutu durdurur
  GECTI Sifre istemi gizli giris olarak bildirilir
  GECTI Gizli giris kabuga ulasir ama ekrana yansimaz
  GECTI Cok satirli/kontrol karakterli komut reddedilir
4) Es zamanli oturum siniri
  GECTI Ucuncu oturum icin bilet verilmez (429)
5) Oturum kapatma (cikis yapinca)
  GECTI Cikis yapinca acik terminal kapanir
  GECTI Cikistan sonra eski cerezle baglanilamaz
6) Bosta zaman asimi (TERMINAL_BOSTA_DK=1 ile)
  GECTI Islem yapilmayan oturum zaman asimiyla kapanir
  GECTI Kapanan oturumlar listeden duser

SONUC: 32/32 kontrol gecti
```

### Kip B – servis root değil (sudoers: `Defaults!/usr/bin/setpriv !use_pty` + `NOPASSWD: /usr/bin/setpriv`)
```
1) Yetkisiz erisim
  GECTI Girissiz /api/terminal/durum 401
  GECTI Girissiz WebSocket reddedilir
  GECTI Giris yapilir
  GECTI On kosullar hazir ve HTTPS algilandi
  GECTI Durum yanitinda gizli bilgi yok
  GECTI Sifre onayi olmadan bilet verilmez (401)
  GECTI CSRF olmadan onay reddedilir (400)
  GECTI Yanlis sifreyle onay reddedilir (403)
  GECTI Dogru sifreyle onay
  GECTI CSRF olmadan bilet verilmez (400)
  GECTI Biletsiz WebSocket reddedilir
  GECTI Yanlis Origin reddedilir (CSWSH)
  GECTI Cerezsiz (baska tarayici) bilet kullanilamaz
  GECTI Baska oturumun bileti kullanilamaz
  GECTI HTTPS olmayan baglanti reddedilir
2) Baglanti ve komut calistirma
  GECTI Baglanti acildi (hazir mesaji)
  GECTI Ayni bilet ikinci kez kullanilamaz
  GECTI Komut calisir, kullanici root degil
  GECTI sudo ile root olunamaz
  GECTI no_new_privs acik
  GECTI Uygulamanin gizli ortam degiskenleri kabuga aktarilmaz
  GECTI .env okunamaz
3) Anlik cikti, Ctrl+C, gizli giris
  GECTI Cikti komut bitmeden parca parca gelir
  GECTI Ctrl+C calisan komutu durdurur
  GECTI Sifre istemi gizli giris olarak bildirilir
  GECTI Gizli giris kabuga ulasir ama ekrana yansimaz
  GECTI Cok satirli/kontrol karakterli komut reddedilir
4) Es zamanli oturum siniri
  GECTI Ucuncu oturum icin bilet verilmez (429)
5) Oturum kapatma (cikis yapinca)
  GECTI Cikis yapinca acik terminal kapanir
  GECTI Cikistan sonra eski cerezle baglanilamaz
6) Bosta zaman asimi (TERMINAL_BOSTA_DK=1 ile)
  GECTI Islem yapilmayan oturum zaman asimiyla kapanir
  GECTI Kapanan oturumlar listeden duser

SONUC: 32/32 kontrol gecti
```

## Test sırasında bulunup düzeltilen hatalar
1. Engelli erişim tablosu (1.1 düzeltmesi): sayfa yenilenmiyordu, arabellekteki denemeler görünmüyordu ve farklı yollar tek satırda birleşiyordu.
2. Sağlık Merkezi: yük düştüğünde veritabanındaki eski yüksek örnekler alarmı yeniden açıyordu.
3. Sağlık Merkezi: yeni modül adı, mevcut `/saglik` sağlık kontrolü fonksiyonuyla çakışıyordu (mevcut uç noktaya dokunmadan çözüldü).
4. Terminal: oturum kapanırken temizlik başka bir iş parçacığında olay döngüsüne erişip hata veriyor, kabuklar yetim kalıyordu.
5. Terminal: servis SIGINT'i "yok sayılır" olarak devraldığında Ctrl+C çalışmıyordu.
6. Terminal (güvenlik): servis root değilken sudo'nun `use_pty` varsayılanı kabuğu ayrı bir terminalde çalıştırıyor ve komutlar kayda geçmiyordu. Artık bu durum algılanıp terminal açılmıyor.
7. Terminal arayüzü: `pencere` yardımcı fonksiyonu içe aktarılmadığı için şifre penceresi açılmıyordu.
8. Terminal: 401/403 yanıtlarında "Şifre hatalı." gibi açıklayıcı mesajlar, uygulamanın genel hata işleyicisi tarafından gizleniyordu.

## Test edilemeyenler
Gerçek EC2 meta veri servisi, gerçek systemd servis durumları (bu ortamda systemd çalışmıyor), sizin sunucunuzdaki systemd/Caddy dosyaları ve Let's Encrypt sertifikası, Firefox/Safari, uzun süreli çalışma. Ayrıntılar: GUNCELLEME.md bölüm 9.


# 1.3 – Hesap güvenliği test sonuçları
Çalıştırma: `python testler/calistir.py test_hesap test_guvenlik test_saglik test_terminal` (bu ortamda pytest/websockets/waitress/flask-compress kurulu olmadığı için en küçük yedekler kullanıldı; gerçek sunucuda `pytest` ile de çalışır).

| Test seti | Sonuç |
|---|---|
| `test_hesap` (12 test) | 12/12 geçti |
| `test_guvenlik` (13) – giriş yardımcısı 2FA'ya uyarlandı | 13/13 geçti |
| `test_saglik` (8) | 8/8 geçti |
| `test_terminal` (6) | 6/6 geçti |

Kapsam: parola tek başına yetmez; kurulum anahtarı ve ilk e-posta; maskeli adres; kod hash'li/tek kullanımlık/5 dk/5 deneme/kilit/yeniden gönderme sınırı; eski kodun geçersizliği; oturum süresi ve eski oturum biçimi; e-posta değiştirme (onay, ret, süre dolumu, tek talep, yeni adres doğrulanmadan değişmeme, oturumların kapanması, bildirimler); kurtarma kodu + parola akışı (yanlış parolada kod yanmaz, kod tek kullanımlık, yenilenince eskiler geçersiz); SSH komutu; gerçek `smtplib` ile yerel SMTP sunucusuna gönderim (kimlik doğrulama, HTML+metin, hata yolunda parola sızmaması); satır içi betik/stil yok; HMAC zinciri bozulmadı.

**Test edilemeyenler:** gerçek Gmail SMTP'ye gönderim ve teslimat, tarayıcıda görsel kontrol/yazdırma, gerçek HTTPS/Caddy arkasında çerez `Secure` bayrağı (kod `HTTPS_ONLY=1` ile ayarlıyor), `terminal_e2e.py` (parola-only giriş yaptığı için gerçek SMTP ile elle güncellenmeli).


# 1.4 – Ağ Trafiği, Log Merkezi, IP ve Oturum Analizi, Çoklu Sunucu test sonuçları
Komut: `python -m pytest -v testler/test_X.py` (her dosya ayrı süreçte). Yorumlu özet GUNCELLEME.md → 1.4 bölümünde.
```
test_guvenlik: 13 passed in 4.24s
test_hesap: 12 passed in 1.45s
test_saglik: 8 passed in 5.82s
test_terminal: 6 passed in 0.40s
testler/test_yeni_ozellikler.py::test_n1_yeni_uclar_yetkisiz_erisime_kapali PASSED [  7%]
testler/test_yeni_ozellikler.py::test_n2_ag_trafigi_gercek_sayaclardan PASSED [ 14%]
testler/test_yeni_ozellikler.py::test_n3_ag_veri_yoksa_sahte_deger_uretmez PASSED [ 21%]
testler/test_yeni_ozellikler.py::test_n4_log_merkezi_kaynaklar_filtreler_sayfalama PASSED [ 28%]
testler/test_yeni_ozellikler.py::test_n5_loglarda_gizli_bilgiler_maskelenir PASSED [ 35%]
testler/test_yeni_ozellikler.py::test_n6_sistem_logu_journal_ayristirma_ve_yetki_mesaji PASSED [ 42%]
testler/test_yeni_ozellikler.py::test_n7_oturumlar_listelenir_ve_sonlandirilir PASSED [ 50%]
testler/test_yeni_ozellikler.py::test_n8_digerlerini_sonlandir_ve_cikis PASSED [ 57%]
testler/test_yeni_ozellikler.py::test_n9_giris_analizi_supheli_ip_ve_filtreler PASSED [ 64%]
testler/test_yeni_ozellikler.py::test_n10_coklu_sunucu_ekleme_jeton_rapor_ve_silme PASSED [ 71%]
testler/test_yeni_ozellikler.py::test_n11_cevrimdisi_sunucu_alarm_ve_cozum PASSED [ 78%]
testler/test_yeni_ozellikler.py::test_n12_gecersiz_jeton_sinirlamasi_ve_ajan_dosyalari PASSED [ 85%]
testler/test_yeni_ozellikler.py::test_n13_ajan_gercek_olcum_uretir PASSED [ 92%]
testler/test_yeni_ozellikler.py::test_n14_mevcut_ozellikler_bozulmadi PASSED [100%]
============================== 14 passed in 3.33s ==============================
```

Kaynak ölçümü (waitress, arka plan döngüsü açık, 30 istek ortalaması): /api/ag 3,5 ms · /api/sunucular 4,6 ms · /api/loglar?kaynak=uygulama 3,1 ms · /api/loglar (tümü) 6,6 ms · /api/oturumlar 3,1 ms · /api/oturumlar/analiz?gun=30 3,6 ms · RSS 59,4 MB · boşta 60 sn CPU %0,07.

# 1.4 test sonuçları
| Test seti | Sonuç |
|---|---|
| `test_olcum.py` (7) – bilinen gecikmeli yerel HTTP/HTTPS/TCP sunucularına karşı | 7/7 |
| `test_kisayol.mjs` (9, Node) – birleşim, yasaklı kısayol, çakışma, kalıcılık, varsayılana dönüş, yazı alanında tetiklenmeme | 9/9 |
| Mevcut: `test_hesap` 12, `test_guvenlik` 13, `test_saglik` 8, `test_yeni_ozellikler` | hepsi geçti |
| Python derleme (`py_compile`) ve tüm `.js` dosyaları için `node --check` | hatasız |

**Test edilemeyenler (bu ortamda internet, tarayıcı ve `websockets` paketi yok):** gerçek internet hedeflerinin ölçümü, kısayol kayıt arayüzünün (DOM) tarayıcıda görsel testi, gerçek tarayıcıdan HTTPS/WSS terminal bağlantısı ve Caddy üzerinden gerçek WebSocket yükseltmesi, kabuğun kendisi (pty). Bunlar sunucuda README'deki doğrulama komutları ve elle denemeyle teyit edilmelidir.

**Web Terminali kaldırıldı:** terminal testleri silindi; diğer tüm testler terminalsiz haliyle yeniden çalıştırıldı ve geçti.
