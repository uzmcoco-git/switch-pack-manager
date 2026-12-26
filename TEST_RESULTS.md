# Test Results / Test Sonuçları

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
