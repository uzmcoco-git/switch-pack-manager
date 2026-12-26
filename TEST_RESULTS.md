# Test Results / Test Sonuçları

## v0.2.2 candidate / adayı

### English
- Local Linux Python: 137 passed, one display-dependent Tk test skipped. The suite includes pre-download dependency/conflict validation, actual tag compatibility, locked replay, drift refusal, metadata handling, local preflight, package integrity and staged-file verification, persistent filters and rollback.
- Python compilation, launcher syntax and whitespace checks passed. The Tk display test exercises both languages, lock confirmation/selection, dependency fields, preflight, verify-button state and hidden selections when a display is available.
- Candidate CI and physical Linux/macOS/SD tests pending. No real third-party downloads or card writes.

### Türkçe
- Yerel Linux Python: 137 başarılı, ekrana bağlı bir Tk testi atlandı. Testler indirme öncesi bağımlılık/çakışma doğrulaması, gerçek etiket uyumluluğu, kilitli yeniden oluşturma, değişiklik reddi, üst veri yönetimi, yerel ön kontrol, paket bütünlüğü ve hazırlanan dosya doğrulaması, kalıcı filtre seçimi ve geri almayı kapsar.
- Python derleme, başlatıcı sözdizimi ve boşluk kontrolleri başarılı. Ekran bulunduğunda Tk testi iki dili, kilit onayı/seçimi, bağımlılık alanları, ön kontrol, doğrulama butonu durumu ve gizli seçimleri sınar.
- Aday CI ve fiziksel Linux/macOS/SD testleri bekliyor. Gerçek üçüncü taraf indirmesi veya karta yazma yapılmadı.

## v0.2.1 candidate / adayı

### English
- Local Linux Python test suite: 96 passed, 1 actual Tk smoke test skipped (no display).
- Includes catalog ordering and atomic-save preservation, read-only release scanning, actual asset provenance and verified ZIP/manifest, and processing-path/conflict regression tests for all twelve actions.
- No real third-party assets or firmware downloaded, no physical SD card used. Candidate CI and physical Linux/macOS tests pending.
- The published v0.2.0 [candidate CI](https://github.com/uzmcoco-git/switch-pack-manager/actions/runs/51942681209) passed Ubuntu and both language GUI smoke tests; macOS was cancelled before a runner was assigned.

### Türkçe
- Yerel Linux Python testleri: 96 başarılı, 1 gerçek Tk duman testi atlandı (ekran yok).
- Katalog sıralaması ve atomik kaydetme koruması, salt okunur sürüm taraması, gerçek dosya kaynak bilgisi ile doğrulanmış ZIP/manifest, on iki işlemin yol ve çakışma regresyon testlerini içerir.
- Gerçek üçüncü taraf dosyası veya firmware indirilmedi, fiziksel SD kart kullanılmadı. Aday CI ve fiziksel Linux/macOS testleri bekleniyor.
- Yayımlanan v0.2.0 [aday CI](https://github.com/uzmcoco-git/switch-pack-manager/actions/runs/51942681209) Ubuntu ve iki dilde GUI duman testlerini geçti; macOS çalıştırıcı atanmadan iptal edildi.

---

## Previous candidate record / Önceki aday kaydı

## English

v0.2.0 candidate, based on published v0.1.0 commit 0062e3d892559cdf28ad3465031ebb277b10cf97.

| Test | Result |
| --- | --- |
| Debian Linux, Python 3.12, pinned dependency installation | Passed |
| Python compilation, launcher shell syntax, diff whitespace | Passed |
| Existing ZIP/7z, build, path validation, backup and rollback tests | Passed |
| Catalog migration, selective updates, presets and preservation | Passed; all 35 components |
| SD mount validation, comparison, conflict prevention and history | Passed using isolated fixtures |
| Cache, integrity checks, partial transfer cleanup, cancellation, version check | Passed using synthetic downloads |
| Builder download integration and cancellation before final ZIP | Passed |
| GUI imports, language and stable widget bindings; firmware not selected as pack | Passed with mocked widgets |
| Automated total | 63 passed; 1 actual Tk smoke test skipped (isolated display unavailable) |
| Initial v0.2.0 GitHub Actions ([run 51941747200](https://github.com/uzmcoco-git/switch-pack-manager/actions/runs/51941747200)) | Ubuntu: 63 passed, 1 skipped; isolated Tk test failed creating a second root. macOS was cancelled before a runner was assigned. |
| GUI test isolation fix / independent CI jobs | Rerun pending |
| Physical Linux and macOS GUI / real SD card | Pending |

No actual firmware, homebrew download, physical device or card was used. The virtual X display could not create its local socket on the local isolated runner. The GUI smoke test now checks both languages in independent Python processes to avoid reusing ttkbootstrap's cached style across Tk roots; CI jobs no longer cancel one another on failure. This remains a preview candidate, not a stable or physically verified release.

## Türkçe

Yayımlanan v0.1.0 commit'i 0062e3d892559cdf28ad3465031ebb277b10cf97 temelindeki v0.2.0 adayı.

| Test | Sonuç |
| --- | --- |
| Debian Linux, Python 3.12, sabit bağımlılıkların kurulumu | Başarılı |
| Python derleme, başlatıcı shell sözdizimi, diff boşluk kontrolü | Başarılı |
| Mevcut ZIP/7z, paket oluşturma, yol doğrulama, yedek ve geri alma testleri | Başarılı |
| Katalog taşıma, seçici güncelleme, profiller ve koruma | Başarılı; 35 bileşenin tamamı |
| SD bağlama doğrulaması, karşılaştırma, çakışma engeli ve geçmiş | İzole test dizinlerinde başarılı |
| Önbellek, bütünlük, kısmi dosya temizliği, iptal, sürüm kontrolü | Sentetik indirmelerle başarılı |
| Paket oluşturucuda indirme entegrasyonu ve ZIP öncesi iptal | Başarılı |
| GUI modülleri, dil ve güvenli buton bağlantıları; firmware paket olarak seçilmedi | Sanal bileşenlerle başarılı |
| Otomatik test toplamı | 63 başarılı; 1 gerçek Tk duman testi atlandı (izole ekran kullanılamadı) |
| İlk v0.2.0 GitHub Actions ([çalıştırma 51941747200](https://github.com/uzmcoco-git/switch-pack-manager/actions/runs/51941747200)) | Ubuntu: 63 başarılı, 1 atlandı; izole Tk testi ikinci kök pencere oluştururken başarısız oldu. macOS çalıştırıcı atanmadan iptal edildi. |
| GUI test izolasyonu düzeltmesi / bağımsız CI işleri | Yeniden test bekleniyor |
| Fiziksel Linux ve macOS GUI / gerçek SD kart | Bekliyor |

Gerçek firmware, homebrew indirmesi, fiziksel aygıt veya kart kullanılmadı. Yerel izole ortamın sanal X ekranı yerel soket açamadı. GUI duman testi artık ttkbootstrap önbelleğe alınmış temasını farklı Tk kök pencerelerinde yeniden kullanmamak için iki dili bağımsız Python süreçlerinde denetliyor; CI işlerinden biri başarısız olduğunda diğeri artık iptal olmuyor. Bu fiziksel olarak doğrulanmış veya kararlı bir sürüm değil, ön sürüm adayıdır.
