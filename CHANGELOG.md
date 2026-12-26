# Changelog / Değişiklik Günlüğü

## 0.2.2 — Candidate / Aday

### English
- Package locks record ordered component recipes, exact resolved release tags, asset fingerprints and final payload hash. Rebuilds verify those values before creating the ZIP; they do not guarantee byte-identical archive metadata or continued asset availability.
- Optional component dependency, conflict and exact compatible-version rules are checked before download and against actual resolved versions before publication. No selection is silently changed.
- Local preflight reports missing dependencies, invalid sources/recipes and possible destination conflicts before downloads; remote contents are not assumed.
- Verify Package checks ZIP structure, payload SHA-256, manifest and lock consistency without an SD card; older archives without integrity metadata are explicitly unverifiable. Installation rechecks the approved archive and staged bytes before backup or writes.
- Smart filters preserve hidden selections and distinguish installed components, newer numeric release tags and different unordered tags using the selected SD manifest and fetched versions.
- Consistent Switch Pack Manager interface and custom package names; removed repeated hints while preserving genuine upstream HATS download labels and attribution.
- Exercise rollback fault injection through a canonical path alias to cover macOS filesystem behavior.
- Removed special backup and cleanup handling for obsolete HATS version reports. Existing unmanaged reports on cards are not automatically deleted.

### Türkçe
- Paket kilitleri sıralı bileşen tariflerini, kesin sürüm etiketlerini, dosya parmak izlerini ve son içerik özetini kaydeder. Yeniden oluşturma ZIP'i oluşturmadan önce bunları doğrular; arşiv üst verilerinin birebir eşitliğini veya dosyaların sürekli erişilebilirliğini garanti etmez.
- İsteğe bağlı bileşen bağımlılığı, çakışma ve kesin uyumlu sürüm kuralları indirme öncesi ve paket yayımlanmadan önce gerçek çözümlenmiş sürümlerle denetlenir. Hiçbir seçim sessizce değiştirilmez.
- Yerel ön kontrol indirmeden önce eksik bağımlılıkları, geçersiz kaynakları/tarifleri ve olası hedef çakışmalarını bildirir; uzak dosyaların içeriği varsayılmaz.
- Paket Doğrula SD kart olmadan ZIP yapısını, içerik SHA-256 değerini, manifest ve kilit tutarlılığını denetler; bütünlük üst verisi olmayan eski arşivler açıkça doğrulanamaz olarak gösterilir. Kurulum, yedeklemeden veya yazmadan önce onaylanan arşivi ve hazırlanan dosyaları yeniden denetler.
- Akıllı filtreler gizli seçimleri korur; seçili SD manifesti ve alınan sürümlerle kurulu bileşenleri, daha yeni sayısal etiketleri ve sıralanamayan farklı etiketleri ayırır.
- Tutarlı Switch Pack Manager arayüzü ve özel paket isimleri; tekrar eden ipuçları kaldırılırken gerçek upstream HATS indirme etiketleri ve atıflar korunur.
- macOS dosya sistemi davranışını kapsamak için geri alma hata tetikleme testi standart yol takma adıyla denenir.
- Eski HATS sürüm raporlarına özel yedekleme ve temizleme kaldırıldı. Kartlardaki yönetilmeyen mevcut raporlar otomatik silinmez.

## 0.2.1 — Pre-release / Ön sürüm

### English
- Read-only release/asset scanning and explicit asset selection; stale scan results discarded.
- Canonical category order, validated transactional catalog edits and unsaved-form protection.
- Actual asset and payload provenance in the validated ZIP and local catalog; `component_version.txt` replaces the old report name without losing legacy backup support.
- Validated processing steps, deterministic matching and conflicting-target prevention across twelve actions; added `copy_file_as`, `copy_folder`, `move_path` and `exclude_files`.

### Türkçe
- Salt okunur sürüm/dosya taraması ve açık dosya seçimi; eski tarama sonuçları kullanılmaz.
- Ortak kategori sırası, doğrulamalı işlemsel katalog düzenleme ve kaydedilmemiş form koruması.
- Doğrulanmış ZIP ve yerel katalogda gerçek dosya/paket kaynak bilgisi; `component_version.txt` eski rapor adının yerini alır, eski yedek desteği korunur.
- On iki işlem adımında doğrulama, belirli eşleşme ve hedef çakışmalarını engelleme; `copy_file_as`, `copy_folder`, `move_path` ve `exclude_files` eklendi.

## 0.2.0 — Pre-release / Ön sürüm

### English
- Unified HATS and firmware download code; removed label-dependent button routing.
- Renamed the app entry point; preserved all 35 components and upstream attribution, migrated the asset schema, added reviewed catalog updates and non-overwriting preset profiles.
- Removable FAT32/exFAT device validation, read-only package/version/file/space comparison, pre-write recheck, bounded local history.
- Verified cache, progress and cancellation; firmware saves separately; manual release update checks.
- English/Turkish UI selection; technical identifiers and logs remain unchanged. Physical tests pending.

### Türkçe
- HATS ve firmware indirme kodu birleştirildi; etiket metnine bağlı buton yönlendirmeleri kaldırıldı.
- Giriş dosyası yeniden adlandırıldı; 35 bileşen ve kaynak atıfları korundu, dosya şeması taşındı, incelemeli katalog güncellemesi ve üzerine yazmayan hazır profiller eklendi.
- Çıkarılabilir FAT32/exFAT aygıt doğrulaması, salt okunur paket/sürüm/dosya/alan karşılaştırması, yazma öncesi kontrol ve sınırlı yerel geçmiş.
- Doğrulanmış önbellek, ilerleme ve iptal; firmware ayrı kaydedilir; manuel sürüm kontrolü.
- İngilizce/Türkçe arayüz seçimi; teknik kimlikler ve günlükler değişmedi. Fiziksel testler bekliyor.

## 0.1.0 — Pre-release / Ön sürüm

### English
- Linux/macOS-only graphical adaptation of HATSKitPro 2.0.2; four tabs and the component catalog retained.
- Per-user Python virtual environment and data storage; removed Windows packaging and obsolete skeleton editor/fallback.
- Validated ZIP/7z extraction, staged installation, off-card backups and rollback, actual component-trash file restoration, protected Nintendo/emuMMC data.
- Native credential vault or session-only PAT, HTTPS redirect credential protection, and asset size/SHA verification where provided.
- Scalable layout and background worker/UI coordination; added tests and bilingual documentation. Physical hardware testing pending.

### Türkçe
- HATSKitPro 2.0.2'nin yalnızca Linux/macOS için grafik uyarlaması; dört sekme ve bileşen kataloğu korundu.
- Kullanıcıya özel Python sanal ortamı ve veri depolama; Windows paketleme ve eski skeleton düzenleyicisi/yedek mekanizması kaldırıldı.
- Doğrulanmış ZIP/7z çıkarma, hazırlıklı kurulum, kart dışında yedek ve geri alma, bileşen çöp kutusundan gerçek dosya geri yükleme, Nintendo/emuMMC verilerinin korunması.
- Yerel kimlik bilgisi kasası veya yalnızca oturumluk PAT, HTTPS yönlendirmesinde kimlik bilgisi koruması ve sağlandığında dosya boyutu/SHA doğrulaması.
- Ölçeklenebilir görünüm ve arka plan işçi/GUI koordinasyonu; testler ve iki dilli dokümantasyon eklendi. Fiziksel donanım testi bekleniyor.
