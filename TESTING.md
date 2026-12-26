# Testing / Test

## English

Run unit tests on an isolated copy. They use disposable fixture directories, not actual cards:

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m py_compile switch_pack_manager.py src/*.py
python -m unittest discover -s tests -v
```

GUI smoke test (Linux with a graphical session or Xvfb). On macOS desktop set SWITCH_PACK_MANAGER_GUI_SMOKE=1 before running: `python -m unittest discover -s tests -p test_gui_smoke.py -v`. No downloads or real SD writes are performed.

Manual testing, Linux and macOS, using a spare card:
1. Launch and verify all four tabs, scaling and responsive dialogs.
2. Edit a test component/preset and reopen the app; existing local definitions must survive.
3. Use legally available test assets; fetch a version and build a ZIP. Load the generated `package-lock.json` and rebuild; verify equal payload hashes. Change a test asset or recipe and verify no output is created. Configure a missing dependency, conflict and incompatible tag and verify each prevents a build. Open Preflight Check. Verify the completed ZIP without an SD card, and verify that tampering blocks installation. Check status filters retain hidden selections.
4. Select the spare card root, preview and confirm installation. Inspect the off-card backup and files.
5. Move a test component to Trash; restore its actual files and confirm shared files remain.
6. Adjust test configuration and restore the saved backup. Check that game/emuMMC user data remains untouched.

## Türkçe

Birim testlerini izole bir kopyada çalıştırın. Gerçek kartlar yerine geçici test dizinleri kullanılır:

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m py_compile switch_pack_manager.py src/*.py
python -m unittest discover -s tests -v
```

GUI duman testi (grafik oturumlu Linux veya Xvfb). macOS masaüstünde çalıştırmadan önce SWITCH_PACK_MANAGER_GUI_SMOKE=1 ayarlayın: `python -m unittest discover -s tests -p test_gui_smoke.py -v`. İndirme veya gerçek SD yazma yapılmaz.

Boş bir kartla Linux ve macOS üzerinde elle test:
1. Başlatın ve dört sekmeyi, ölçeklemeyi ve duyarlı pencereleri doğrulayın.
2. Test bileşenini/hazır seçimini düzenleyip uygulamayı yeniden açın; yerel tanımlar korunmalıdır.
3. Yasal olarak erişilebilir test kaynaklarını kullanın; sürüm kontrolü yapın ve ZIP oluşturun. Oluşan `package-lock.json` dosyasını yükleyip yeniden oluşturun; içerik özetlerinin eşitliğini doğrulayın. Test dosyasını veya tarifini değiştirin, çıktı oluşmadığını doğrulayın. Eksik bağımlılık, çakışma ve uyumsuz sürüm ayarlayıp her birinin paket oluşturmayı engellediğini doğrulayın. Ön Kontrolü açın. Oluşturulan ZIP dosyasını SD kart olmadan doğrulayın ve dosya değişikliğinin kurulumu engellediğini sınayın. Durum filtrelerinin gizli seçimleri koruduğunu doğrulayın.
4. Boş kartın kökünü seçin, kurulumu inceleyip onaylayın. Kart dışı yedeği ve dosyaları kontrol edin.
5. Test bileşenini Trash'e taşıyın; gerçek dosyalarını geri yükleyin, paylaşılan dosyaların korunduğunu doğrulayın.
6. Test yapılandırmasını değiştirip kayıtlı yedeği geri yükleyin. Oyun/emuMMC kullanıcı verilerine dokunulmadığını kontrol edin.
