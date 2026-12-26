"""UI labels are localized only for presentation; identifiers, paths and logs stay unchanged."""
from __future__ import annotations
import re

_language="en"
def set_language(code):
    global _language
    _language = code if code in ("en","tr") else "en"

def get_language():
    return _language

_PAIRS = """
Status:|Durum:
All|Tümü
Selected|Seçili
Installed|Yüklü
Update available|Güncelleme mevcut
Different available version|Farklı sürüm mevcut
No SD card selected; installed status unknown.|SD kart seçilmedi; yüklü sürüm durumu bilinmiyor.
No SD card manifest; installed status unknown.|SD kart bildirimi yok; yüklü sürüm durumu bilinmiyor.
Installed status from selected SD manifest.|Yüklü durum bilgisi seçili SD kart bildiriminden.
SD manifest unavailable; installed status unknown.|SD kart bildirimine erişilemiyor; yüklü durum bilinmiyor.
Select Visible|Görünenleri Seç
Clear All|Tümünü Temizle
{count} hidden by filters|{count} filtre nedeniyle gizli
Save changes before leaving? Yes: Save, No: Discard, Cancel: Stay.|Çıkmadan önce değişiklikler kaydedilsin mi? Evet: Kaydet, Hayır: Vazgeç, İptal: Kal.
Component name and category are required.|Bileşen adı ve kategori gereklidir.
Invalid GitHub repository.|Geçersiz GitHub deposu.
Invalid source type.|Geçersiz kaynak türü.
Missing or invalid asset patterns.|Eksik veya geçersiz varlık desenleri.
Component IDs must be unique (case-insensitive).|Bileşen kimlikleri benzersiz olmalıdır (büyük/küçük harf duyarsız).
Version updates were not saved.|Sürüm güncellemeleri kaydedilmedi.
File|Dosya
Settings|Ayarlar
Help|Yardım
About|Hakkında
Exit|Çıkış
Language|Dil
English|English
Türkçe|Türkçe
Pack Builder|Paket Oluşturucu
Component Editor|Bileşen Düzenleyici
Manager|Yönetici
Extra Config|Ek Yapılandırma
Build, Edit, and Manage Homebrew Packs|Homebrew paketlerini oluştur, düzenle ve yönet
Information|Bilgi
Available Components|Mevcut Bileşenler
Selected Components|Seçili Bileşenler
Component Details|Bileşen Ayrıntıları
Components|Bileşenler
Component|Bileşen
Component Name|Bileşen Adı
Component ID:|Bileşen Kimliği:
Component Extras|Bileşen Ekleri
Search:|Ara:
Category|Kategori
Category:|Kategori:
Version|Sürüm
Version:|Sürüm:
Manual Version|Manuel Sürüm
Select All|Tümünü Seç
Clear Selection|Seçimi Temizle
Fetch Versions|Sürümleri Getir
View Details|Ayrıntılar
Build Pack|Paket Oluştur
Build Comment (optional):|Paket Notu (isteğe bağlı):
Preset|Profil
Preset:|Profil:
Preset name:|Profil adı:
Load preset:|Profil yükle:
Load Preset|Profil Yükle
Save Preset|Profil Kaydet
Delete Preset|Profil Sil
Add New|Yeni Ekle
Delete|Sil
Edit|Düzenle
Name:|Ad:
Description|Açıklama
Description:|Açıklama:
Source Information|Kaynak Bilgisi
Source Type:|Kaynak Türü:
GitHub URL:|GitHub Adresi:
Direct URL:|Doğrudan Adres:
Scan Repo|Depoyu Tara
Asset Pattern|Dosya Deseni
Asset Pattern:|Dosya Deseni:
Asset Patterns:|Dosya Desenleri:
Processing Steps for Selected Asset|Seçili Dosyanın İşleme Adımları
Action|İşlem
Action:|İşlem:
Add Step|Adım Ekle
Edit Step|Adım Düzenle
Remove Step|Adımı Kaldır
Edit Extras|Ekleri Düzenle
Save Changes|Değişiklikleri Kaydet
(no asset selected)|(dosya seçilmedi)
(direct URL)|(doğrudan adres)
0 extras|0 ek
+ Add|+ Ekle
SD Card Location|SD Kart Konumu
SD card|SD kart
Browse...|Gözat...
Download Official HATS Pack|Resmi HATS Paketi İndir
Latest Release:|Son Sürüm:
Select Refresh to check|Kontrol için Yenile'yi seç
Refresh|Yenile
View on GitHub|GitHub'da Gör
Download Latest|Son Sürümü İndir
Checking...|Kontrol ediliyor...
Pack Installer|Paket Kurucu
Select Pack (.zip)...|Paket Seç (.zip)...
Install to SD Card|SD Karta Kur
Compare / Preview|Karşılaştır / Önizle
Backup Pack Files|Paket Dosyalarını Yedekle
Restore Backup|Yedeği Geri Yükle
Installed Components|Kurulu Bileşenler
Trash Bin|Çöp Kutusu
Move to Trash|Çöp Kutusuna Taşı
Restore|Geri Yükle
Files|Dosyalar
Select SD Card...|SD Kart Seç...
Select SD Card Root Directory|SD Kart Kök Dizinini Seç
Select SD Card Root Folder|SD Kart Kök Dizinini Seç
Select Switch Pack Manager backup|Switch Pack Manager Yedeği Seç
Select Pack|Paket Seç
Save All Settings|Tüm Ayarları Kaydet
Show Current Configuration|Mevcut Yapılandırmayı Göster
Settings Detected|Ayarlar Algılandı
Hekate Boot Menu|Hekate Açılış Menüsü
Select boot options to show in menu:|Menüde gösterilecek açılış seçenekleri:
Default Mode|Varsayılan Mod
USB 3.0 Settings|USB 3.0 Ayarları
Enable USB 3.0 Superspeed|USB 3.0 Hızını Etkinleştir
Enable USB 3.0 superspeed for homebrew:|Homebrew için USB 3.0 hızını etkinleştir:
sysMMC Network|sysMMC Ağı
Allow sysMMC Nintendo connectivity|sysMMC Nintendo bağlantısına izin ver
Block sysMMC Nintendo connectivity|sysMMC Nintendo bağlantısını engelle
sysMMC CFW Online|sysMMC CFW Çevrimiçi
⚠ WARNING - Ban Risk|⚠ UYARI - Ban Riski
⚠ At least one option must be enabled|⚠ En az bir seçenek etkin olmalı
⚠ No SD card selected - Click 'Select SD Card...' to choose|⚠ SD kart seçilmedi. SD Kart Seç'e tıklayın.
💡 Settings are auto-detected when you select an SD card|💡 SD kart seçildiğinde ayarlar otomatik algılanır
Please select an SD card first|Önce bir SD kart seçin
Yes, Apply Settings|Evet, Ayarları Uygula
Apply settings|Ayarları uygula
Backup and apply|Yedekle ve uygula
Settings applied|Ayarlar uygulandı
Settings refused|Ayarlar uygulanamadı
Reload Components|Bileşenleri Yeniden Yükle
Review Catalog Updates|Katalog Güncellemelerini İncele
Catalog update|Katalog güncellemesi
Reloaded|Yeniden yüklendi
No new or changed bundled definitions.|Yeni veya değişmiş paket tanımı yok.
Select definitions to update. Unselected local definitions are preserved.|Güncellenecek tanımları seçin. Seçilmeyen yerel tanımlar korunur.
Replace selected definitions with bundled versions?|Seçili tanımlar paketle gelen sürümlerle değiştirilsin mi?
Apply Selected|Seçilenleri Uygula
GitHub PAT|GitHub PAT
GitHub Personal Access Token|GitHub Kişisel Erişim Anahtarı
Token:|Anahtar:
Save token in native credential vault (optional)|Anahtarı sistemin güvenli kasasına kaydet (isteğe bağlı)
Session only|Yalnızca oturum
Native credential storage is unavailable. The token is retained only for this session.|Sistem güvenli kasası kullanılamıyor. Anahtar yalnızca bu oturumda tutulacak.
Download Settings|İndirme Ayarları
Download Chunk Size|İndirme Parça Boyutu
Download Cache|İndirme Önbelleği
Clear Cache|Önbelleği Temizle
Clear cached downloads? Saved packs will remain.|Önbellekteki indirmeler temizlensin mi? Kaydedilen paketler korunur.
Cache cleared.|Önbellek temizlendi.
Size|Boyut
512 KB (Slower, more updates)|512 KB (Daha yavaş, sık güncelleme)
1 MB (Balanced)|1 MB (Dengeli)
2 MB (Recommended)|2 MB (Önerilen)
5 MB (Faster, fewer updates)|5 MB (Daha hızlı, seyrek güncelleme)
Check for App Updates|Uygulama Güncellemesini Kontrol Et
App Update Available|Yeni Uygulama Sürümü Var
Current version|Mevcut sürüm
Available version|Mevcut yeni sürüm
Open release page? No update is installed automatically.|Sürüm sayfası açılsın mı? Güncelleme otomatik kurulmaz.
Open Release|Sürümü Aç
No newer release found.|Daha yeni bir sürüm bulunamadı.
Saved. Restart the app to apply the language.|Kaydedildi. Dili uygulamak için uygulamayı yeniden başlatın.
OK|Tamam
Yes|Evet
No|Hayır
Cancel|İptal
Close|Kapat
Save|Kaydet
Saved|Kaydedildi
Continue|Devam
Select|Seç
Error|Hata
Success|Başarılı
Please wait|Lütfen bekleyin
A card operation or pack build is in progress.|Kart işlemi, indirme veya paket oluşturma devam ediyor.
A download or build is in progress.|İndirme veya paket oluşturma devam ediyor.
Checking archive and destination...|Arşiv ve hedef kontrol ediliyor...
Confirm this is the intended removable SD card.|Bu çıkarılabilir diskin doğru SD kart olduğunu onaylayın.
Target|Hedef
Device|Aygıt
Filesystem|Dosya sistemi
Free space|Boş alan
Required|Gerekli
Pack|Paket
Backup|Yedek
Added|Eklenecek
Changed|Değişen
Unchanged|Değişmeyen
Removed|Kaldırılacak
Conflicts|Çakışmalar
Protected|Korunanlar
Warnings|Uyarılar
Status|Durum
Time|Zaman
Operation|İşlem
Operation History|İşlem Geçmişi
added|eklenecek
changed|değişen
unchanged|değişmeyen
not_in_pack|pakette yok
unknown|bilinmiyor
started|başladı
success|başarılı
failed|başarısız
cancelled|iptal
install|kurulum
backup|yedekleme
restore|geri yükleme
trash|çöp kutusuna taşıma
restore-components|bileşenleri geri yükleme
build|paket oluşturma
download|indirme
update|güncelleme
Selected|Seçili
components|bileşen
files|dosya
Confirm clean installation|Temiz kurulumu onayla
Install refused|Kurulum reddedildi
Install with backup|Yedekle ve Kur
Install Pack|Paketi Kur
Backup card|Kartı yedekle
Backup refused|Yedekleme reddedildi
Create backup|Yedek oluştur
Restore backup|Yedeği geri yükle
Restore refused|Geri yükleme reddedildi
Confirm Restore|Geri yüklemeyi onayla
Restore components|Bileşenleri geri yükle
Removal refused|Kaldırma reddedildi
Move components to trash|Bileşenleri çöp kutusuna taşı
Manifest Error|Manifest Hatası
File Exists|Dosya Mevcut
Replace|Değiştir
Replace the existing downloaded pack? It will be verified before replacement.|Mevcut indirilen paket değiştirilsin mi? Değiştirmeden önce doğrulanacak.
No download URL available. Please refresh release info.|İndirme adresi bulunamadı. Sürüm bilgisini yenileyin.
Download refused|İndirme reddedildi
Download result|İndirme sonucu
Download Complete|İndirme Tamamlandı
Downloaded|İndirilen
Starting download...|İndirme başlıyor...
Download cancelled.|İndirme iptal edildi.
Verified cache used.|Doğrulanmış önbellek kullanıldı.
Pack downloaded successfully.|Paket başarıyla indirildi.
Failed to fetch|Bilgi getirilemedi
Build Complete|Paket Hazır
Build Failed|Paket Oluşturulamadı
Build failed|Paket oluşturulamadı
Building Pack...|Paket oluşturuluyor...
Building Pack|Paket Oluşturuluyor
Clear|Temizle
Fetching Versions|Sürümler Getiriliyor
Fetching latest component versions...|Bileşenlerin son sürümleri getiriliyor...
Fetch Complete|Sürümler Getirildi
Fetch Failed|Sürümler Getirilemedi
No Preset|Profil Yok
No Selection|Seçim Yok
Preset Loaded|Profil Yüklendi
Preset Not Found|Profil Bulunamadı
Save Pack|Paketi Kaydet
Please select a preset to load.|Yüklemek için bir profil seçin.
Please select at least one component to build.|Oluşturmak için en az bir bileşen seçin.
Please select at least one component to fetch versions.|Sürüm almak için en az bir bileşen seçin.
Please select at least one component to view details.|Ayrıntı için en az bir bileşen seçin.
Add File|Dosya Ekle
Add New Component|Yeni Bileşen Ekle
Confirm Delete|Silmeyi Onayla
Confirm ID Change|Kimlik Değişikliğini Onayla
Confirm Remove|Kaldırmayı Onayla
Deleted|Silindi
Edit Target Path|Hedef Yolu Düzenle
Enable/Disable|Etkinleştir/Devre Dışı Bırak
Encoding Error|Kodlama Hatası
Extra refused|Ek dosya reddedildi
Invalid Repository|Geçersiz Depo
Invalid Target|Geçersiz Hedef
Invalid component ID|Geçersiz bileşen kimliği
Missing Action|İşlem Eksik
Missing Asset Pattern|Dosya Deseni Eksik
Missing Pattern|Desen Eksik
No Asset Selected|Dosya Seçilmedi
No Component|Bileşen Yok
No Components|Bileşen Yok
No Files Found|Dosya Bulunamadı
On|Açık
Path to Delete:|Silinecek Yol:
Preset Deleted|Profil Silindi
Preset Name Required|Profil Adı Gerekli
Preset Saved|Profil Kaydedildi
Remove|Kaldır
Remove Extra|Eki Kaldır
Save Step|Adımı Kaydet
Save Text|Metni Kaydet
Scan Complete|Tarama Tamamlandı
Scan Failed|Tarama Başarısız
Scan Folder|Klasörü Tara
Scan refused|Tarama reddedildi
Select extra file|Ek dosya seç
Source|Kaynak
Source File Pattern:|Kaynak Dosya Deseni:
Source Subfolder:|Kaynak Alt Klasörü:
Target Filename:|Hedef Dosya Adı:
Target Path|Hedef Yol
Target Path (optional):|Hedef Yol (isteğe bağlı):
Target Path Updated|Hedef Yol Güncellendi
Target Path:|Hedef Yol:
Target folder inside pack:|Paket içindeki hedef klasör:
Type|Tür
Unsaved Changes|Kaydedilmemiş Değişiklikler
Validation Error|Doğrulama Hatası
Yes, Change ID|Evet, Kimliği Değiştir
Current Network Configuration|Mevcut Ağ Yapılandırması
No Configuration Found|Yapılandırma Bulunamadı
Files Not Found|Dosyalar Bulunamadı
Please set SD card path first|Önce SD kart yolunu seçin
Features:|Özellikler:
"""
_TRANSLATIONS = dict(line.split("|",1) for line in _PAIRS.strip().splitlines())
_TRANSLATIONS.update({
    "A unified tool for building and managing\nhomebrew packs for Nintendo Switch CFW": "Nintendo Switch CFW için homebrew paketlerini\noluşturma ve yönetme aracı",
    "Select components to include in your pack. Use Ctrl+Click or Shift+Click to select multiple.\n💡 Double-click any component to set a specific version manually.": "Pakete eklenecek bileşenleri seçin. Ctrl+Tık veya Shift+Tık ile çoklu seçim yapın.\n💡 Belirli bir sürümü seçmek için bileşene çift tıklayın.",
    "Tip: Select components from the left list, then click Build Pack": "İpucu: Sol listeden bileşenleri seçip Paket Oluştur'a tıklayın.",
    "Enter your GitHub PAT to increase API rate limits.\nThis is optional but recommended for building packs.": "API sınırlarını artırmak için GitHub PAT anahtarınızı girin.\nİsteğe bağlıdır.",
    "Configure how official HATS packs are downloaded from GitHub.": "Resmi HATS paketlerinin GitHub'dan nasıl indirileceğini yapılandırın.",
    "Larger chunks = faster downloads but less frequent progress updates.\nSmaller chunks = more frequent updates but slightly slower.": "Büyük parçalar: daha seyrek ilerleme güncellemesi.\nKüçük parçalar: daha sık ilerleme güncellemesi.",
    "A plaintext token was loaded for this session. It will not be saved in JSON again. Use Settings to save it in a native credential vault if desired.": "Düz metin anahtarı bu oturum için yüklendi. JSON'a yeniden kaydedilmeyecek. İsterseniz Ayarlar'dan güvenli kasaya kaydedin.",
    "Enter a specific version to download (e.g., v1.7.1, 6.2.0)\nLeave empty to fetch the latest version automatically.": "İndirilecek belirli bir sürümü girin (ör. v1.7.1, 6.2.0).\nSon sürüm için boş bırakın.",
    "One or more components failed to download or process.\nThe ZIP file was not created.": "Bir veya daha fazla bileşen indirilemedi veya işlenemedi.\nZIP dosyası oluşturulmadı.",
    "Component ID cannot be empty.": "Bileşen kimliği boş olamaz.",
    "Component name cannot be empty.": "Bileşen adı boş olamaz.",
    "Please select an action.": "Bir işlem seçin.",
    "Please enter a preset name.": "Bir profil adı girin.",
    "Please select a component to delete.": "Silmek için bir bileşen seçin.",
    "Please select an asset pattern first.": "Önce bir dosya deseni seçin.",
    "Please select a step to edit.": "Düzenlenecek adımı seçin.",
    "Remove this processing step?": "Bu işleme adımı kaldırılsın mı?",
    "Remove this asset pattern?": "Bu dosya deseni kaldırılsın mı?",
    "sysMMC CFW will be able to connect to Nintendo.\nYour console may be banned if detected.\n\nAre you sure you want to continue?": "sysMMC CFW Nintendo'ya bağlanabilir.\nAlgılanırsa konsolunuz yasaklanabilir.\n\nDevam etmek istediğinizden emin misiniz?",
})

def tr(value):
    if _language != "tr" or not isinstance(value,str):
        return value
    if value in _TRANSLATIONS:
        return _TRANSLATIONS[value]
    # Only established display templates; never translate identifiers or component names.
    patterns=(
        (r"Selected: (\d+) components",r"Seçili: \1 bileşen"),
        (r"Loaded (\d+) components",r"\1 bileşen yüklendi"),
        (r"(\d+) extras",r"\1 ek"),
        (r"About (.+)",r"\1 Hakkında"),
    )
    for pattern,replacement in patterns:
        if re.fullmatch(pattern,value):
            return re.sub(pattern,replacement,value)
    return value

_TRANSLATIONS.update({
    "Firmware Pack": "Firmware Paketi",
    "Only download firmware you are authorized to use. It will be saved separately, not installed.": "Yalnızca kullanma yetkiniz olan firmware dosyalarını indirin. Ayrı kaydedilir, kurulmaz.",
    "Firmware saved separately.": "Firmware ayrı klasöre kaydedildi.",
    "Firmware files cannot be installed as a homebrew pack.": "Firmware dosyaları homebrew paketi olarak kurulamaz.",
    "Cancel Build": "Paket Oluşturmayı İptal Et",
    "Cancelling...": "İptal ediliyor...",
    "Finishing...": "Tamamlanıyor...",
    "Build Cancelled": "Paket Oluşturma İptal Edildi",
    "Build cancelled. No final ZIP was created.": "Paket oluşturma iptal edildi. Son ZIP dosyası oluşturulmadı.",
    "Build Busy": "Paket Oluşturuluyor",
    "Wait for the current build to finish or cancel it.": "Mevcut paket oluşturmanın bitmesini bekleyin veya iptal edin.",
    "Component ID must contain only letters, numbers, underscores, and hyphens.": "Bileşen kimliği yalnızca harf, rakam, alt çizgi ve tire içerebilir.",
    "Direct URL cannot be empty.": "Doğrudan adres boş olamaz.",
    "Please select a category.": "Bir kategori seçin.",
    "Please select an asset to edit.": "Düzenlenecek dosyayı seçin.",
    "Please select an asset to remove.": "Kaldırılacak dosyayı seçin.",
    "Please select a step to remove.": "Kaldırılacak adımı seçin.",
    "Please enter an asset pattern.": "Bir dosya deseni girin.",
    "Please select a preset to delete.": "Silmek için bir profil seçin.",
    "Please select at least one component to build.": "Oluşturmak için en az bir bileşen seçin.",
    "Please select an extra to edit.": "Düzenlenecek eki seçin.",
    "Please select an extra to remove.": "Kaldırılacak eki seçin.",
    "Please select an extra to toggle.": "Değiştirilecek eki seçin.",
    "Current:": "Mevcut:",
    "Minimal": "Minimal", "Standard": "Standard", "Custom": "Custom",
    "Clear downloaded cache": "İndirme önbelleğini temizle",
})
_TRANSLATIONS.update({
    "Selected: 0 components": "Seçili: 0 bileşen",
    "A folder will be auto-created from the filename (without extension)": "Dosya adından (uzantısız) otomatik klasör oluşturulur.",
    "Configure critical system settings for your SD card. Settings are auto-detected when you select an SD card.\nAdjust sysMMC network blocking, Hekate boot menu options, and USB 3.0 settings, then click 'Save All Settings' to apply.": "SD kartın kritik sistem ayarlarını yapılandırın. Kart seçildiğinde ayarlar otomatik algılanır.\nsysMMC ağ engelleme, Hekate açılış menüsü ve USB 3.0 ayarlarını seçip Tüm Ayarları Kaydet'e tıklayın.",
    "Enables faster USB transfer speeds\nfor homebrew applications": "Homebrew uygulamaları için daha hızlı\nUSB aktarımı sağlar.",
    "Example: switch/ creates switch/FilenameWithoutExt/Filename.ext": "Örnek: switch/ yolu switch/DosyaAdı/DosyaAdı.ext oluşturur.",
    "Example: switch/DBI/ or atmosphere/contents/": "Örnek: switch/DBI/ veya atmosphere/contents/",
    "Note: After adding/editing, select the asset above to manage its processing steps.": "Not: Ekleme/düzenleme sonrası işleme adımları için yukarıdan dosyayı seçin.",
    "Source: e.g., 'SdOut' or 'theme-patches-master/systemPatches'": "Kaynak: ör. 'SdOut' veya 'theme-patches-master/systemPatches'",
    "Target: e.g., 'themes/' or leave empty for root": "Hedef: ör. 'themes/' veya kök için boş bırakın.",
    "The selected file name will be kept automatically.": "Seçilen dosya adı otomatik korunur.",
    "• Blocks Nintendo hosts for sysMMC\n• Blanks sysMMC PRODINFO\n• Enables sys-patch firmware update blocking": "• sysMMC için Nintendo adreslerini engeller\n• sysMMC PRODINFO'yu boş gösterir\n• sys-patch firmware güncelleme engelini etkinleştirir",
    "• Opens sysMMC Nintendo hosts\n• Disables sysMMC PRODINFO blanking\n• Keeps sys-patch network patches on, updates allowed": "• sysMMC Nintendo adreslerini açar\n• sysMMC PRODINFO boş göstermeyi kapatır\n• sys-patch ağ yamaları açık, güncellemeler izinli",
    "Configuration files not found on SD card.\n\nPlease ensure you've extracted a homebrew pack to this SD card first.": "SD kartta yapılandırma dosyaları bulunamadı.\n\nÖnce bu SD karta bir homebrew paketi çıkardığınızdan emin olun.",
    "Could not find configuration files on the selected SD card.\n\nPlease ensure you've extracted a homebrew pack to this SD card first.\n\nYou can still configure settings, they will be applied when you save.": "Seçilen SD kartta yapılandırma dosyaları bulunamadı.\n\nÖnce homebrew paketini karta çıkardığınızdan emin olun.\n\nAyarları seçebilirsiniz; kaydederken doğrulanır.",
    "Enter a GitHub repository as owner/repo or a full github.com URL.": "GitHub deposunu sahip/depo veya tam github.com adresi olarak girin.",
    "Enter a relative pack path.": "Pakete göreli bir yol girin.",
    "Form cleared. Enter a unique Component ID and fill in the details, then click 'Save Changes'.": "Form temizlendi. Benzersiz bileşen kimliği ve ayrıntıları girip Değişiklikleri Kaydet'e tıklayın.",
    "Please add at least one asset pattern.": "En az bir dosya deseni ekleyin.",
    "Please check at least one component for this preset.": "Profil için en az bir bileşeni işaretleyin.",
    "Please save or select a component before editing extras.": "Ekleri düzenlemeden önce bir bileşen kaydedin veya seçin.",
    "Please select a source type.": "Kaynak türü seçin.",
    "Please select an asset pattern first to add processing steps.": "İşleme adımı eklemeden önce dosya deseni seçin.",
    "Repo Scanned": "Depo Tarandı",
    "Repository must be owner/repo or a full GitHub repository URL.": "Depo sahip/depo veya tam GitHub depo adresi olmalı.",
    "Selected component was not found.": "Seçili bileşen bulunamadı.",
    "Set Source Type to github_release first.": "Önce kaynak türünü github_release olarak ayarlayın.",
    "The target path was updated, but the source file was not moved because a file already exists at the new component extras path.": "Hedef yol güncellendi; yeni ek yolunda dosya bulunduğu için kaynak dosya taşınmadı.",
    "This text extra is not valid UTF-8.": "Bu metin eki geçerli UTF-8 değil.",
    "Use a simple non-empty ID without path separators.": "Yol ayırıcı içermeyen, boş olmayan basit bir kimlik kullanın.",
    "You may have unsaved changes. Continue to add new component?": "Kaydedilmemiş değişiklikler olabilir. Yeni bileşen eklemeye devam edilsin mi?",
})

_TRANSLATIONS.update({
    "Latest published release": "Son yayımlanan sürüm",
    "No published release": "Yayımlanmış sürüm yok",
    "Select assets to add. Existing fields and asset steps are preserved.": "Eklenecek dosyaları seçin. Mevcut alanlar ve işleme adımları korunur.",
    "Asset filename": "Dosya adı",
    "Unsafe, ambiguous or excess asset names omitted: {count}": "Güvensiz, belirsiz veya sınırı aşan dosya adları atlandı: {count}",
    "Apply selected assets and metadata": "Seçili dosyaları ve üst verileri uygula",
    "GitHub response exceeded the scan limit.": "GitHub yanıtı tarama sınırını aştı.",
    "Invalid GitHub response.": "Geçersiz GitHub yanıtı.",
    "GitHub denied the request or limited the scan.": "GitHub isteği reddetti veya taramayı sınırladı.",
    "GitHub repository or release could not be read.": "GitHub deposu veya sürümü okunamadı.",
})

_TRANSLATIONS.update({"Review processing steps before building.": "Paket oluşturmadan önce işleme adımlarını gözden geçirin."})

_TRANSLATIONS.update({
    "Source Path:": "Kaynak Yol:",
    "Paths refer to the temporary package. Target is the exact destination.": "Yollar geçici pakete göredir. Hedef tam varış yoludur.",
    "Archive exclusion pattern:": "Arşiv dışlama deseni:",
    "Applies to all extraction steps for this asset; e.g. docs/* or *.md.": "Bu dosyanın tüm çıkarma adımlarına uygulanır; ör. docs/* veya *.md.",
})

_TRANSLATIONS.update({
    "Component Dependencies": "Bileşen Bağımlılıkları",
    "Requires (IDs):": "Gerektirir (kimlikler):",
    "Conflicts (IDs):": "Çakışır (kimlikler):",
    "Compatible versions (JSON):": "Uyumlu sürümler (JSON):",
    'Use comma-separated exact component IDs. Version rules use JSON, e.g. {"dependency": ["v1.0"]}; list that ID in Requires. Leave blank for no rule.': 'Virgülle ayrılmış, tam bileşen kimlikleri kullanın. Sürüm kuralları JSON biçimindedir, ör. {"dependency": ["v1.0"]}; aynı kimliği Gerektirir alanına yazın. Kural yoksa boş bırakın.',
    "Compatible versions must be a JSON object.": "Uyumlu sürümler bir JSON nesnesi olmalıdır.",
    "Compatible versions must be a JSON object without duplicate keys.": "Uyumlu sürümler yinelenen anahtar içermeyen bir JSON nesnesi olmalıdır.",
    "Invalid dependency rule: {component} / {field}.": "Geçersiz bağımlılık kuralı: {component} / {field}.",
    "Dependency is both required and conflicting: {component}.": "Bağımlılık hem gerekli hem çakışıyor: {component}.",
    "Unknown dependency ID: {component} -> {dependency}.": "Bilinmeyen bağımlılık kimliği: {component} -> {dependency}.",
    "Unknown selected component: {component}.": "Bilinmeyen seçili bileşen: {component}.",
    "Missing required component: {component} requires {dependency}.": "Gerekli bileşen eksik: {component}, {dependency} gerektiriyor.",
    "Conflicting components: {component} and {dependency}.": "Çakışan bileşenler: {component} ve {dependency}.",
    "Actual release tag unavailable: {component} requires {dependency}.": "Gerçek sürüm etiketi alınamadı: {component}, {dependency} gerektiriyor.",
    "Incompatible release: {component} requires {dependency} in [{allowed}], resolved {tag}.": "Uyumsuz sürüm: {component}, {dependency} için [{allowed}] gerektiriyor, bulunan {tag}.",
    "Load Package Lock": "Paket kilidi yükle",
    "Clear Package Lock": "Paket kilidini temizle",
    "No package lock loaded": "Paket kilidi yüklenmedi",
    "Package lock loaded": "Paket kilidi yüklendi",
    "Package Lock Error": "Paket kilidi hatası",
    "Replace the current selection with the {count} locked components? Their exact versions and build order will be used. Manual versions are kept for when the lock is cleared.": "Mevcut seçim {count} kilitli bileşenle değiştirilsin mi? Bunların kesin sürümleri ve oluşturma sırası kullanılacak. Kilit temizlendiğinde elle girilen sürümler korunur.",
    "Selection differs from the package lock. Reload or clear the lock.": "Seçim paket kilidinden farklı. Kilidi yeniden yükleyin veya temizleyin.",
})

_TRANSLATIONS.update({
    "Invalid lock SHA-256.": "Geçersiz kilit SHA-256 değeri.",
    "Unsupported package lock.": "Desteklenmeyen paket kilidi.",
    "Invalid lock component selection.": "Geçersiz kilit bileşen seçimi.",
    "Lock component not in the local catalog.": "Kilitli bileşen yerel katalogda yok.",
    "Invalid lock component order.": "Geçersiz kilit bileşen sırası.",
    "Missing locked assets.": "Kilitli dosyalar eksik.",
    "Package lock exceeds size limit.": "Paket kilidi boyut sınırını aşıyor.",
    "Invalid package lock path.": "Geçersiz paket kilidi yolu.",
    "ZIP has no valid root package lock.": "ZIP kökünde geçerli paket kilidi yok.",
    "Lock component selection or build order differs.": "Kilit bileşen seçimi veya oluşturma sırası farklı.",
    "Locked source type or version differs.": "Kilitli kaynak türü veya sürüm farklı.",
    "Lock display address differs from local catalog.": "Kilit adresi yerel katalogdan farklı.",
    "Locked asset count differs.": "Kilitli dosya sayısı farklı.",
    "Locked asset bytes or identity differ.": "Kilitli dosyanın içeriği veya kimliği farklı.",
    "Locked build payload hash or provenance differs.": "Kilitli paket içerik özeti veya kaynak bilgisi farklı.",
    "Build recipe or extras changed during build.": "Paket tarifi veya ekler oluşturma sırasında değişti.",
})

_TRANSLATIONS.update({
    "• Build custom homebrew packs": "• Özel homebrew paketleri oluştur",
    "• Edit component definitions": "• Bileşen tanımlarını düzenle",
    "• Manage installed components": "• Kurulu bileşenleri yönet",
    "• Trash bin with restore capability": "• Geri yükleme destekli çöp kutusu",
    "This SD card has no Switch Pack Manager backup identity.": "Bu SD kartın Switch Pack Manager yedekleme kimliği yok.",
    "Choose a Switch Pack Manager backup from local backup storage.": "Yerel yedek deposundan bir Switch Pack Manager yedeği seçin.",
    "Preflight Check": "Ön Kontrol",
    "Selected components: {count}": "Seçili bileşenler: {count}",
    "Errors": "Hatalar",
    "Warnings": "Uyarılar",
    "No local blocking errors found.": "Yerel engelleyici hata bulunmadı.",
    "No static destination warnings found.": "Statik hedef uyarısı bulunmadı.",
    "Read-only local check. Remote availability, actual release compatibility and all file collisions are not verified.": "Salt okunur yerel kontrol. Uzak kaynak erişimi, gerçek sürüm uyumluluğu ve tüm dosya çakışmaları doğrulanmaz.",
    "Invalid component selection.": "Geçersiz bileşen seçimi.",
    "Invalid component dependency definitions.": "Geçersiz bileşen bağımlılığı tanımları.",
    "{component}: invalid component source, asset or processing definition.": "{component}: geçersiz bileşen kaynağı, dosya veya işleme tanımı.",
    "{component}: invalid filename pattern for asset {number}.": "{component}: {number}. dosyanın adı deseni geçersiz.",
    "{component}: asset {number} has exclusions without archive extraction.": "{component}: {number}. dosyada arşiv çıkarma olmadan hariç tutma var.",
    "{component}: invalid processing action at asset {number}, step {step}.": "{component}: {number}. dosyanın {step}. işleme adımı geçersiz.",
    "{component}: invalid extra definitions.": "{component}: geçersiz ek dosya tanımları.",
    "{component}: invalid extra {number}.": "{component}: {number}. ek dosya geçersiz.",
    "{component}: required extra {number} is missing.": "{component}: zorunlu {number}. ek dosya eksik.",
    "{component}: optional extra {number} is missing.": "{component}: isteğe bağlı {number}. ek dosya eksik.",
    "Possible destination conflict: {first} and {second} ({path}).": "Olası hedef çakışması: {first} ve {second} ({path}).",
    "Archive contents, wildcard filenames and dynamic processing paths cannot be fully checked until build.": "Arşiv içeriği, joker karakterli dosya adları ve dinamik işleme yolları paket oluşturulana kadar tümüyle denetlenemez.",
    "Verify Package": "Paketi doğrula",
    "Checking package integrity...": "Paket bütünlüğü denetleniyor...",
    "Package verification cancelled.": "Paket doğrulama iptal edildi.",
    "Package verification failed": "Paket doğrulaması başarısız",
    "Package integrity verified": "Paket bütünlüğü doğrulandı",
    "Package integrity unverifiable": "Paket bütünlüğü doğrulanamıyor",
    "Package lock verified": "Paket kilidi doğrulandı",
    "Content SHA-256": "İçerik SHA-256",
    "Legacy package: archive structure and CRC checked, but no verifiable payload manifest is available.": "Eski paket: arşiv yapısı ve CRC denetlendi, ancak doğrulanabilir içerik manifesti yok.",
    "No publisher authentication was performed.": "Yayıncı kimlik doğrulaması yapılmadı.",
    "Integrity matches the package's own manifest; no publisher authentication was performed.": "Bütünlük paketin kendi manifestiyle eşleşiyor; yayıncı kimlik doğrulaması yapılmadı.",
    "Package has payload integrity metadata but predates the reproducibility lock.": "Paket içerik bütünlüğü üst verilerine sahip, ancak yeniden üretim kilidinden önce oluşturulmuş.",
})
