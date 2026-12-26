# Arslan Web – Sunucu İzleme ve Yönetim Paneli

Arslan Web, Linux sunucularını tek bir web arayüzü üzerinden izlemek, analiz etmek ve yönetmek amacıyla geliştirilmiş kapsamlı bir sunucu izleme ve güvenlik platformudur.

Sistem kaynaklarının takibinden ağ trafiği analizine, güvenlik olaylarından sistem günlüklerine kadar birçok önemli özelliği merkezi bir panelde birleştirir.

---

## Özellikler

### Sunucu İzleme
- CPU kullanımını takip etme
- RAM ve disk kullanımını görüntüleme
- Sistem kaynaklarını izleme
- Sunucu sağlık durumunu kontrol etme
- Performans verilerini grafiklerle görüntüleme

### Ağ Trafiği Merkezi
- Ağ trafiğini izleme
- Gelen ve giden veri hareketlerini takip etme
- Ağ performansını analiz etme
- Sunucu bağlantı durumlarını görüntüleme

### Güvenlik Merkezi
- Başarısız giriş denemelerini takip etme
- IP adreslerini engelleme ve izin verme
- Şüpheli aktiviteleri tespit etme
- Güvenlik olaylarını kayıt altına alma
- Denetim kayıtlarını inceleme

### Gelişmiş Log Merkezi
- Sistem günlüklerini görüntüleme
- Uygulama kayıtlarını inceleme
- Güvenlik günlüklerini takip etme
- Kayıtlar üzerinde filtreleme ve analiz yapma

### IP ve Oturum Analizi
- IP adreslerini analiz etme
- Oturum hareketlerini takip etme
- Kullanıcı bağlantılarını inceleme
- Şüpheli oturum aktivitelerini değerlendirme

### Çoklu Sunucu Yönetimi
- Birden fazla Linux sunucusunu tek panelden takip etme
- Sunucu durumlarını görüntüleme
- Sistem kaynaklarını merkezi olarak izleme
- Hafif ajan mimarisiyle sunuculardan metrik toplama

### Hedef ve Bağlantı İzleme
- Belirlenen hedeflerin erişilebilirliğini kontrol etme
- Bağlantı gecikmesini ölçme
- DNS, TCP ve TLS sürelerini ayrı ayrı takip etme
- SSL sertifikalarının geçerlilik sürelerini izleme

### Ek Özellikler
- Özelleştirilebilir klavye kısayolları
- Akıllı alarm sistemi
- Sunucu sağlık merkezi
- Yedekleme takibi
- Merkezi yönetim arayüzü

---

## Kullanılan Teknolojiler

| Teknoloji | Kullanım Amacı |
|---|---|
| Python | Backend geliştirme |
| Flask | Web uygulaması ve API |
| JavaScript | Arayüz etkileşimleri |
| HTML / CSS | Web arayüzü |
| psutil | Sistem kaynaklarının izlenmesi |
| SQLite | Yerel veritabanı işlemleri |
| Waitress | Python uygulama sunucusu |
| Linux / Ubuntu | Sunucu işletim sistemi |
| Caddy | HTTPS ve ters proxy |

---

## Sistem Mimarisi

Arslan Web, Python tabanlı backend ve web tabanlı frontend mimarisiyle geliştirilmiştir.

Sistem, sunucudan aldığı performans ve güvenlik verilerini işleyerek kullanıcıya anlaşılır bir yönetim paneli üzerinden sunar.

Çoklu sunucu mimarisinde hafif ajanlar aracılığıyla uzak Linux sunucularından sistem metrikleri toplanabilir.

---

## Güvenlik

Arslan Web'de güvenlik önemli bir geliştirme önceliğidir.

- Oturum yönetimi
- E-posta doğrulamalı iki aşamalı giriş
- Kurtarma kodları
- Başarısız giriş takibi
- IP engelleme ve izin yönetimi
- Güvenlik olaylarının kayıt altına alınması
- HTTPS üzerinden güvenli erişim

Güvenlik ayarları uygulamanın yapılandırmasına ve sunucu ortamına bağlıdır. Gerçek kullanımda güçlü parolalar ve güvenli ortam değişkenleri kullanılmalıdır.

---

## Kurulum

Proje, Python destekli bir Linux ortamında çalışacak şekilde tasarlanmıştır.

Genel kurulum adımları:

1. Proje dosyalarını sunucuya aktarın.
2. Python sanal ortamını oluşturun.
3. Gerekli bağımlılıkları yükleyin.
4. `.env` dosyasını yapılandırın.
5. Uygulamayı başlatın.
6. İsteğe bağlı olarak systemd ve HTTPS ters proxy yapılandırmasını tamamlayın.

Bağımlılıkların kurulumu:

```bash
pip install -r requirements.txt
```

Önemli: `.env` dosyası kişisel yapılandırma ve gizli bilgiler içerir. Bu dosyayı herkese açık depolara yüklemeyin.

---

## Sunucu Ortamı

Arslan Web, Ubuntu Linux tabanlı AWS EC2 ortamında çalışacak şekilde yapılandırılmıştır.

Üretim ortamında:
- systemd ile servis yönetimi
- Waitress ile uygulama sunumu
- Caddy ile HTTPS ve ters proxy
- DuckDNS ile alan adı yönlendirmesi

kullanılmıştır.

---

## Projenin Amacı

Arslan Web'in temel amacı, birden fazla sunucunun performansını, güvenliğini ve çalışma durumunu farklı araçlara ihtiyaç duymadan tek bir merkezden takip edebilmektir.

Sunucu yönetimini kolaylaştırmak, olası sorunları erken fark etmek ve sistem yöneticilerine kapsamlı bir kontrol alanı sunmak için geliştirilmiştir.

---

## Geliştirici ve Proje Bilgileri

**Proje Adı:** Arslan Web

**Kategori:** Sunucu İzleme ve Yönetim Sistemi

**Platform:** Linux / Ubuntu

**Backend:** Python / Flask

**Dağıtım:** AWS EC2

---

Arslan Web – Sunucularınız için merkezi kontrol, izleme ve güvenlik.
