# Switch Pack Manager

[![Platform](https://img.shields.io/badge/platform-Linux%20%7C%20macOS-blue)](https://github.com/uzmcoco-git/switch-pack-manager)
[![Python](https://img.shields.io/badge/Python-3.11%2B-blue)](https://www.python.org/)
[![Status](https://img.shields.io/badge/status-pre--release-orange)](CHANGELOG.md)

[English](README.md) | [Türkçe](README.tr.md)

Linux ve macOS için grafik arayüzlü Nintendo Switch homebrew paket oluşturucu, düzenleyici ve SD kart yöneticisi. Bu proje [sthetix/HATSKitPro 2.0.2](https://github.com/sthetix/HATSKitPro) uygulamasının platform uyarlamasıdır; yeni bir upstream proje değildir. Orijinal dört sekmeli çalışma akışı ve bileşen tanımları korunmuştur.

## Özellikler

| Sekme | Amaç |
| --- | --- |
| Pack Builder | Bileşenleri ve isimlendirilmiş hazır seçimleri seç; mevcut sürümleri incele, elle sürüm sabitle, bileşen manifestiyle ZIP oluştur. |
| Component Editor | GitHub/doğrudan indirme kaynaklarını, dosya kalıplarını, işleme adımlarını ve bileşene ait ekstra dosyaları yönet. |
| Manager | Mevcut HATS paketlerini indir, bağlı SD kartı seç, doğrulama ve yerel yedek sonrası kur, bileşenleri listele/kaldır/geri yükle ve kayıtlı yedeği geri yükle. |
| Extra Config | Mevcut sysMMC bağlantı seçeneklerini, Hekate önyükleme girişlerini ve USB 3.0 ayarlarını yönet; değişikliklerden önce yedek al. |

35 bileşen tanımı ve bileşene ait ekstra dosyalar korunmuştur. Eski tekli dosya tanımları yerel seçimleri değiştirmeden yeni liste biçimine taşınır. Kullanılmayan Windows paketleme başlatıcısı ve eski global skeleton ZIP düzenleyicisi/yedek mekanizması kaldırılmıştır. Katalog kullanıcıya ait veri dizinine kopyalanır; düzenleme kaynak kodu klasörünü değiştirmez.

Firmware bölümü korunmuş, aynı doğrulamalı indirme motoruna bağlanmıştır. Firmware ayrı klasöre kaydedilir ve otomatik olarak paket şeklinde kurulmaz. Uygulama Nintendo firmware'i içermez; yalnızca kullanma yetkiniz olan yazılım ve kaynakları kullanın.

## Gereksinimler

- Python 3.11+ ve Tk destekli Linux veya macOS.
- Grafik masaüstü oturumu ve bileşen indirmek için internet erişimi.
- Kurulum için bağlı kökte yazılabilir, çıkarılabilir FAT32/exFAT SD kart; belirsiz, sistem ve desteklenmeyen bağlama konumları reddedilir. Uygulama root/sudo kullanmaz.
- İndirme hazırlığı ve yedekler için ana bilgisayarda boş alan.
- İsteğe bağlı işletim sistemi kimlik bilgisi kasası (macOS Keychain veya Linux Secret Service/KWallet).

Python bağımlılıkları [requirements.txt](requirements.txt) dosyasında tanımlıdır. Windows, .NET, PowerShell ve çalıştırılabilir kurulum programları desteklenmez.

## Kurulum

Eksikse işletim sistemi paket yöneticisinden Python ve Tk kurun. Örnek komutlar (dağıtımınız için paket adlarını kontrol edin):

```bash
# Fedora
sudo dnf install python3 python3-tkinter

# Debian / Ubuntu
sudo apt install python3 python3-venv python3-tk

# macOS, with Homebrew
brew install python python-tk
```

Ardından kaynak kodu klonlayın veya arşivden çıkarın ve başlatıcıyı çalıştırın:

```bash
git clone https://github.com/uzmcoco-git/switch-pack-manager.git
cd switch-pack-manager
chmod +x launch.sh
./launch.sh
```

Başlatıcı kullanıcıya özel sanal ortam oluşturur, sabitlenmiş bağımlılıkları kurar ve GUI'yi açar. Ayarlar → Dil menüsünden İngilizce veya Türkçe seçip uygulamayı yeniden başlatın. Teknik günlükler, bileşen kimlikleri ve kaynak bilgileri orijinal biçimlerini korur. Sistem paketlerini kurmaz. Varsayılan dışı Python yorumlayıcısı için başlatmadan önce `PYTHON=/path/to/python3` ayarlayın.

Eski yerel HATSKitPro kurulumunu taşımak için `components.json`, `presets.json` ve `assets/component_extras/` dosyalarının ayrı kopyasını saklayın, ilk başlatmadan sonra bunları yeni kullanıcı veri dizinine kopyalayın. Bileşen ekstra kaynak yolları bileşen klasörlerine göreli olmalıdır. Eski `config.json` dosyasından düz metin PAT kopyalamayın. Özel legacy skeleton önce bileşen ekstralarına taşınmalıdır.

## Kullanım

1. **Pack Builder:** bileşenleri seçin veya hazır seçim yükleyin, isteğe bağlı sürümleri alın ya da bir bileşenin sürümünü sabitleyin ve yeni ZIP'in kaydedileceği konumu seçin. Var olan çıktı dosyalarının üzerine sessizce yazılmaz.
2. **Component Editor:** bileşen kataloğunu düzenleyin, sürüm dosyalarını ve işleme adımlarını seçin; bileşene ait yapılandırma/kaynak dosyalarını ekleyin. Eski özel ekstraları elle içe aktarmak için kullanıcı veri dizinini kullanın.
3. **Manager:** SD kartın **bağlama kökünü** seçin (örneğin Fedora'da `/run/media/USER/CARD`, macOS'ta `/Volumes/CARD`). Geçerli yerel paket ZIP'ini seçin ve kurulum onayını inceleyin. Kurulum arşivi hazırlayıp denetler, sonra yazmadan önce etkilenen dosyaları yedekler. Manager, yönetilen dosyaların elle yedeğini alabilir; bileşenleri Trash'e taşıyabilir ve gerçek yedek dosyalarını geri yükleyebilir.
4. **Extra Config:** kartınızı seçin, ayarları inceleyin ve tam hedefi onaylayın. Yapılandırma değişikliğinden önce yedek oluşturulur. Uygulama konsol güvenliğini garanti edemez veya çevrimiçi hizmet yasaklarını önleyemez.

### v0.2.1 yenilikleri (aday)

- Depoyu Tara son yayımlanan sürümü, tarihi ve güvenli dosya adlarını gösterir. Eklenecek dosyaları seçin; mevcut alanlar ve işleme adımları korunur. Tarama dosya indirmez.
- Paket oluşturucu, düzenleyici ve yerel katalog ortak kategori sıralamasını kullanır. Kayıt, silme, sürüm kontrolü ve katalog güncellemeleri ilgisiz verileri korur; kaydedilmemiş değişikliklerde Kaydet / At / İptal sorulur.
- Mevcut sürüm bilgisi ile başarıyla indirilen dosya kaydı ayrıdır. Doğrulanmış paket oluşturmada gerçek sürüm etiketleri (doğrulanmamış doğrudan URL'ler için bilinmiyor), dosya adları, boyut, SHA-256 ve doğrulama durumu yerel kataloğa ve kökteki `manifest.json` dosyasına kaydedilir.
- Doğrulanmış ZIP ayrıca okunabilir paket ve bileşen sürüm raporu olan `component_version.txt` dosyasını içerir. Eski `HATS_VERSION.txt` yedekleme ve kurulum temizliğinde desteklenmeye devam eder.
- On iki işleme adımı alanları ve pakete göre hedefleri doğrular; eksik zorunlu eşleşme veya hedef çakışması paket oluşturmayı durdurur. İsteğe bağlı `delete_file` eşleşmesinin bulunmaması sorun değildir. Dört yeni işlem yeni adla kopyalama, klasör kopyalama, taşıma ve arşiv dışlama sağlar.

### v0.2.0 yenilikleri

- Yerleşik **Minimal**, **Standard** ve **Custom** profilleri; kullanıcı profillerinin üzerine yazılmaz.
- Dosya → Katalog Güncellemelerini İncele, değişen tanımları gösterir ve eklenecek/değiştirilecek tanımları seçtirir. Seçilmeyen yerel kayıtlar ve özel ekstralar korunur.
- Yönetici → Karşılaştır / Önizle salt okunurdur: çıkarılabilir aygıtı, kapasiteyi, bileşen sürümlerini, eklenecek/değişen/değişmeyen/kaldırılacak dosyaları, çakışmaları ve yedek alanını inceleyin. Yazmadan önce değişiklikler yeniden kontrol edilir.
- İptal, bütünlük kontrolü, doğrulanmış önbellek kullanımı sunan ortak indirme motoru ve Ayarlar → İndirme Önbelleği altında onaylı yalnızca önbellek temizliği. Firmware ayrı kaydedilir, HATS paketi olarak seçilmez.
- İşlem Geçmişi sınırlı yerel işlem, durum, zaman ve adet kaydı tutar; token, kart kimliği veya özel yol saklamaz.
- Yardım → Uygulama Güncellemesini Kontrol Et, ön sürümler dahil resmi proje yayınlarını kontrol eder; güncellemeyi otomatik kurmaz.

### Dosya işleme adımları

İşleme motoru `unzip_to_root`, `unzip_to_path`, `unzip_subfolder_to_path` (jokerli alt klasör seçimi dahil), `copy_file`, `copy_file_to_auto_folder`, `find_and_rename`, `find_and_copy`, `delete_file`, `copy_file_as`, `copy_folder`, `move_path` ve `exclude_files` işlemlerini destekler. Yollar pakete göredir; mutlak yollar, dizin dışına çıkma, sembolik bağlantılar, çakışan arşiv adları ve aşırı büyük arşivler reddedilir.

- `copy_file_as`: indirilen dosya → `target_path` klasörü ve yeni `target_filename` dosya adı.
- `copy_folder`: geçici paketteki `source_path` klasörü → tam hedef `target_path`; iç klasör yapısı korunur.
- `move_path`: geçici paketteki dosya/klasör → tam yeni yol; mevcut hedef reddedilir.
- `exclude_files`: `path` arşive göreli desendir. Adımın konumundan bağımsız olarak bu dosyanın tüm arşiv çıkarma/kopyalama adımlarından önce uygulanır; önceki dosyalardan gelen içeriği silmez.


### Kullanıcı verileri ve güvenlik

- Linux: `${XDG_DATA_HOME:-$HOME/.local/share}/SwitchPackManager`
- macOS: `~/Library/Application Support/SwitchPackManager`
- Ayarlar, hazır seçimler, katalog ve ekstra dosyalar burada `downloads/`, `cache/`, `operation-history.json`, `backups/` ve `venv/` ile birlikte tutulur.
- GitHub PAT isteğe bağlıdır ve varsayılan olarak yalnızca oturum için geçerlidir. Desteklenen yerel kimlik bilgisi kasası varsa açıkça seçerek token'ı orada saklayabilirsiniz. JSON'a yeni düz metin PAT yazılmaz.
- ZIP/7z girişleri çıkarılmadan önce denetlenir; GitHub API sağladığında dosya boyutu ve SHA-256 doğrulanır. Yayımlanmış sağlama toplamı olmayan doğrudan kaynaklar kriptografik olarak doğrulanmış değildir.
- Uygulama SD yazma işlemlerinde sistem/ev köklerini ve normal klasörleri reddeder; seçilen bağlı kartı doğrular, Nintendo ve emuMMC verilerini korur ve kart dışında yedek kullanır. Tam SD kart imajı alma aracı değildir.
- Yedek kimliği karttaki küçük bir işaret dosyasında tutulur. Geri yükleme aynı kart kimliğini gerektirir. Gerçek yedeği olmayan eski Trash kayıtları gerçek dosyaları geri yükleyemez.
- Güç kesintisi, arızalı depolama veya kartın çıkarılması işlemleri kesintiye uğratabilir. Önemli verilerin bağımsız yedeğini tutun.

## Test

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

[TESTING.md](TESTING.md) ve [TEST_RESULTS.md](TEST_RESULTS.md) belgelerine bakın. Fiziksel Linux/macOS masaüstü ve SD kart testleri beklenmektedir; bu kararlı sürüm değil, aday sürümdür.

## Geliştirme

- [Değişiklik günlüğü](CHANGELOG.md)
- [Katkıda bulunma](CONTRIBUTING.md)
- [Güvenlik](SECURITY.md)
- [Orijinal upstream sürüm notları](UPSTREAM_RELEASE_NOTES.md)

## Kaynak atfı ve lisans

Nintendo Switch homebrew topluluğu için orijinal uygulamayı, bileşen sistemini ve çalışmaları ortaya koyan [HATSKitPro](https://github.com/sthetix/HATSKitPro) uygulamasının asıl geliştiricisi ve sürdürücüsü **[sthetix](https://github.com/sthetix)**'e içtenlikle teşekkür ederiz. Bu fork mevcut uygulamayı Linux ve macOS'a uyarlar; orijinal kodun ya da üçüncü taraf bileşenlerin yazarlığı üzerinde hak iddia etmez.

Orijinal repo açık bir açık kaynak lisansı sağlamamaktadır. README'de eğitim ve kişisel kullanım belirtilmektedir. Bu bildirimi ve kaynak atıflarını koruyoruz; bağımsız MIT/GPL lisansı veya yeniden dağıtım hakkı iddia etmiyoruz. İçerilen ve indirilen tüm bileşenlerin lisanslarına uyun. Değiştirilmiş yazılımı veya üçüncü taraf kaynaklarını geçerli koşulların izin verdiğinin ötesinde dağıtmadan önce uygun izni alın.

Orijinal geliştiricinin destek bağlantısı: [sthetix'e kahve ısmarlayın](https://www.buymeacoffee.com/sthetixofficial).

Bu proje homebrew ve yasal şekilde edinilmiş yazılımlar içindir. Nintendo bu projeye bağlı değildir. Kullanıcılar yasal kullanım ve verilerini yedeklemekten sorumludur.
