import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock
import zipfile
import json
from urllib.request import Request

import py7zr

from src import safety
from src.safety import (SafetyError, relative_name, confined, extract_zip, extract_7z,
                        mount_root, CardBackup, trash_components, restore_components,
                        write_json, load_json, check_members)
from src.runtime import prepare_data
from src.network import SafeRedirect, checked_url

ROOT = Path(__file__).resolve().parents[1]


class CardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.card = self.base / "sd"
        self.card.mkdir()
        self.store = CardBackup(self.card, self.base / "backups", require_mount=False)

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, name, data=b"old"):
        p = self.card / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return p

    def pack(self, files):
        p = self.base / "pack.zip"
        with zipfile.ZipFile(p, "w") as z:
            for name, value in files.items():
                z.writestr(name, value)
        return p

    def test_mounted_card_required(self):
        with self.assertRaises(SafetyError):
            mount_root(self.card)
        for path in ("/", Path.home(), ""):
            with self.assertRaises(SafetyError):
                mount_root(path, require_mount=False)

    def test_paths_refuse_traversal_and_links(self):
        for name in ("../outside", "/etc/hosts", "C:/file", "a/../../x", "a//b", "a/./b", "a\\..\\b", "\\absolute"):
            with self.subTest(name=name), self.assertRaises(SafetyError):
                relative_name(name)
        (self.card / "link").symlink_to(self.base, target_is_directory=True)
        with self.assertRaises(SafetyError):
            confined(self.card, "link/other")
        with self.assertRaises(SafetyError):
            safety.card_path(self.card, "Nintendo/save")

    def test_zip_traversal_preflight(self):
        z = self.pack({"switch/good.nro": b"x", "../outside": b"bad"})
        with self.assertRaises(SafetyError):
            extract_zip(z, self.card)
        self.assertFalse((self.base / "outside").exists())
        self.assertFalse((self.card / "switch").exists())

    def test_zip_link_refused(self):
        p = self.base / "link.zip"
        with zipfile.ZipFile(p, "w") as z:
            i = zipfile.ZipInfo("switch/link")
            i.create_system = 3
            i.external_attr = 0o120777 << 16
            z.writestr(i, "/etc")
        with self.assertRaises(SafetyError):
            extract_zip(p, self.card)

    def test_archive_collisions_and_limits(self):
        for entries in (
            [("a", 1, False), ("A", 1, False)],
            [("a", 1, False), ("a/b", 1, False)],
            [("a", 1, False), ("a", 1, False)],
            [("a", safety.MAX_ARCHIVE_BYTES+1, False)],
        ):
            with self.subTest(entries=entries), self.assertRaises(SafetyError):
                check_members(entries)

    def test_valid_7z(self):
        z = self.base / "good.7z"
        with py7zr.SevenZipFile(z, "w") as a:
            a.writestr(b"test", "switch/app.nro")
        self.assertEqual(extract_7z(z, self.card), ["switch/app.nro"])
        self.assertEqual((self.card/"switch/app.nro").read_bytes(), b"test")

    def test_install_and_restore_original(self):
        self.put("atmosphere/old.ini")
        self.put("switch/old.nro", b"original")
        self.put("Nintendo/save", b"protected")
        pack = self.pack({"atmosphere/new.ini": b"new", "switch/old.nro": b"replacement"})
        backup = self.store.install(pack)
        self.assertTrue((self.card/"atmosphere/new.ini").exists())
        self.assertFalse((self.card/"atmosphere/old.ini").exists())
        self.assertEqual((self.card/"switch/old.nro").read_bytes(), b"replacement")
        self.store.restore(backup)
        self.assertEqual((self.card/"atmosphere/old.ini").read_bytes(), b"old")
        self.assertFalse((self.card/"atmosphere/new.ini").exists())
        self.assertEqual((self.card/"switch/old.nro").read_bytes(), b"original")
        self.assertEqual((self.card/"Nintendo/save").read_bytes(), b"protected")

    def test_install_bad_archive_keeps_files(self):
        self.put("atmosphere/old.ini")
        pack = self.pack({"switch/app.nro": b"x", "Nintendo/save": b"bad"})
        with self.assertRaises(SafetyError):
            self.store.install(pack)
        self.assertTrue((self.card/"atmosphere/old.ini").exists())
        self.assertFalse((self.card/"Nintendo").exists())

    def test_install_manifest_traversal_refused_before_mutation(self):
        self.put("atmosphere/original.ini")
        manifest = json.dumps({"components": {"bad": {"files": ["../other"]}}})
        pack = self.pack({"switch/app.nro": b"yes", "manifest.json": manifest})
        with self.assertRaises(SafetyError):
            self.store.install(pack)
        self.assertTrue((self.card/"atmosphere/original.ini").exists())

    def test_install_failure_rolls_back(self):
        self.put("atmosphere/old.ini")
        self.put("switch/old.nro", b"original")
        pack = self.pack({"atmosphere/new.ini": b"new", "switch/old.nro": b"replacement"})
        # macOS tempfile may use /var while mount_root resolves to /private/var.
        # Deliberately include a parent alias on every platform so the injection
        # compares canonical destinations rather than path spellings.
        alias = self.base / "fixture-alias"
        alias.symlink_to(self.base.resolve(), target_is_directory=True)
        store = CardBackup(alias / "sd", self.base / "backups", require_mount=False)
        target = (alias / "sd" / "switch/old.nro").resolve()
        real = safety.shutil.copy2
        injected = []
        def fail_copy(src, dst, *a, **kw):
            if Path(dst).resolve() == target and any(p.name.startswith("hats-install-") for p in Path(src).parents):
                injected.append(Path(dst).resolve())
                raise OSError("simulated media error")
            return real(src, dst, *a, **kw)
        with mock.patch("src.safety.shutil.copy2", side_effect=fail_copy), self.assertRaisesRegex(SafetyError, "prior files restored"):
            store.install(pack)
        self.assertEqual(injected, [target])
        self.assertEqual((self.card/"atmosphere/old.ini").read_bytes(), b"old")
        self.assertEqual((self.card/"switch/old.nro").read_bytes(), b"original")
        self.assertFalse((self.card/"atmosphere/new.ini").exists())

    def test_card_backup_wrong_card_refused(self):
        self.put("switch/app.nro")
        backup = self.store.capture(["switch/app.nro"], "manual")
        other = self.base/"other"
        other.mkdir()
        other_store = CardBackup(other, self.base/"backups", require_mount=False)
        with self.assertRaises(SafetyError):
            other_store.restore(backup)

    def test_trash_and_real_restore_preserves_shared_file(self):
        self.put("switch/a.nro", b"a")
        self.put("switch/shared.nro", b"shared")
        self.put("switch/b.nro", b"b")
        write_json(self.card/"manifest.json", {"components": {
            "a": {"files": ["switch/a.nro", "switch/shared.nro"]},
            "b": {"files": ["switch/shared.nro", "switch/b.nro"]},
        }})
        backup, count = trash_components(self.store, ["a"])
        self.assertEqual(count, 1)
        self.assertFalse((self.card/"switch/a.nro").exists())
        self.assertTrue((self.card/"switch/shared.nro").exists())
        self.assertEqual((backup/"files/switch/a.nro").read_bytes(), b"a")
        restore_components(self.store, ["a"])
        self.assertEqual((self.card/"switch/a.nro").read_bytes(), b"a")
        self.assertIn("a", load_json(self.card/"manifest.json")["components"])
        self.assertNotIn("a", load_json(self.card/"trash.json")["components"])

    def test_trash_collision_refused(self):
        self.put("switch/a.nro", b"a")
        write_json(self.card/"manifest.json", {"components": {"a": {"files": ["switch/a.nro"]}}})
        trash_components(self.store, ["a"])
        self.put("switch/a.nro", b"different")
        with self.assertRaises(SafetyError):
            restore_components(self.store, ["a"])
        self.assertEqual((self.card/"switch/a.nro").read_bytes(), b"different")

    def test_manifest_path_outside_card_refused(self):
        external = self.base/"outside"
        external.write_bytes(b"private")
        write_json(self.card/"manifest.json", {"components": {"a": {"files": ["../outside"]}}})
        with self.assertRaises(SafetyError):
            trash_components(self.store, ["a"])
        self.assertEqual(external.read_bytes(), b"private")

    def test_legacy_trash_cannot_pretend_restore(self):
        write_json(self.card/"trash.json", {"components": {"a": {"files": ["switch/a.nro"]}}})
        with self.assertRaisesRegex(SafetyError, "no real backup"):
            restore_components(self.store, ["a"])

    def test_initial_catalog_and_extras_not_overwritten(self):
        root = self.base/"data"
        with mock.patch.dict(os.environ, {"SWITCH_PACK_MANAGER_DATA_DIR": str(root)}):
            self.assertEqual(prepare_data(ROOT), root)
            catalog = json.loads((root/"components.json").read_text())
            self.assertEqual(len(catalog), 35)
            extras = [e for c in catalog.values() for e in c.get("component_extras", []) if e.get("enabled", True)]
            self.assertEqual(len(extras), 18)
            self.assertTrue(all((root/e["source"]).is_file() for e in extras))
            write_json(root/"components.json", {"custom": {}})
            prepare_data(ROOT)
            self.assertEqual(load_json(root/"components.json"), {"custom": {}})

    def test_configuration_rollback_on_partial_write(self):
        from src.extra import PostProcessor
        # Copy only the upstream config examples into an isolated filesystem fixture.
        self.put("bootloader/hekate_ipl.ini",
                 (ROOT/"assets/component_extras/hekate/bootloader/hekate_ipl.ini").read_bytes())
        self.put("atmosphere/config/system_settings.ini",
                 (ROOT/"assets/component_extras/atmosphere/atmosphere/config/system_settings.ini").read_bytes())
        self.put("exosphere.ini", b"original")
        gui = mock.Mock()
        gui.show_custom_confirm.return_value = True
        processor = PostProcessor(gui)
        original_write = processor.write_file
        def fail_one(path, content):
            if path.name == "sysmmc.txt":
                return False
            return original_write(path, content)
        with mock.patch("src.extra.mount_root", return_value=self.card), \
                mock.patch("src.extra.CardBackup", return_value=self.store), \
                mock.patch.object(processor, "write_file", side_effect=fail_one):
            self.assertFalse(processor.save_all_settings(self.card, "default", True, True, True, True, True))
        self.assertEqual((self.card/"exosphere.ini").read_bytes(), b"original")
        self.assertFalse((self.card/"atmosphere/hosts/sysmmc.txt").exists())

    def test_token_native_vault_or_explicitly_session_only(self):
        from src.runtime import save_token, load_token
        with mock.patch("src.runtime.secure_keyring", return_value=None):
            self.assertEqual(load_token(), "")
            save_token("FAKE_TEST", False)
            with self.assertRaises(SafetyError):
                save_token("FAKE_TEST", True)
        vault = mock.Mock()
        vault.get_password.return_value = "FAKE_TEST"
        with mock.patch("src.runtime.secure_keyring", return_value=vault):
            self.assertEqual(load_token(), "FAKE_TEST")
            save_token("FAKE_TEST", True)
            vault.set_password.assert_called_once_with("Switch Pack Manager", "GitHub PAT", "FAKE_TEST")
            save_token("", False)
            vault.delete_password.assert_called_once_with("Switch Pack Manager", "GitHub PAT")

    def test_https_redirect_strips_token(self):
        req = Request("https://api.github.com/repos/a/b", headers={"Authorization":"Bearer FAKE_TEST"})
        new = SafeRedirect().redirect_request(req, None, 302, "Found", {}, "https://objects.githubusercontent.com/item")
        self.assertNotIn("Authorization", new.headers)
        for url in ("http://example.invalid", "file:///etc/passwd", "https://user:pass@example.invalid"):
            with self.assertRaises(ValueError):
                checked_url(url)


class BuilderTests(unittest.TestCase):
    def test_builder_preserves_processing_actions(self):
        from src.builder import PackBuilder
        builder = PackBuilder.__new__(PackBuilder)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging = root/"staging"
            staging.mkdir()
            z = root/"test.zip"
            with zipfile.ZipFile(z, "w") as arc:
                arc.writestr("theme-patches-main/systemPatches/a.ips", b"patch")
            files = builder._process_asset(z, {}, staging, lambda _:None, [
                {"action":"unzip_subfolder_to_path", "subfolder_name":"theme-patches-*/systemPatches", "target_path":"/atmosphere/exefs_patches/test"}
            ])
            self.assertEqual([p.relative_to(staging).as_posix() for p in files], ["atmosphere/exefs_patches/test/a.ips"])
            with self.assertRaises(SafetyError):
                builder._process_asset(z, {}, staging, lambda _:None, [{"action":"unzip_to_path","target_path":"../../outside"}])

    def test_real_copy_and_rename_actions(self):
        from src.builder import PackBuilder
        builder = PackBuilder.__new__(PackBuilder)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); staging=root/"staging"; staging.mkdir()
            raw=root/"app.nro"; raw.write_bytes(b"app")
            files=builder._process_asset(raw, {}, staging, lambda _:None,[{"action":"copy_file_to_auto_folder","target_path":"/switch"}])
            self.assertEqual(files,[staging/"switch/app/app.nro"])
            moved=builder._process_asset(raw, {}, staging, lambda _:None,[{"action":"find_and_rename","source_file_pattern":"app.nro","target_path":"/switch","target_filename":"new.nro"}])
            self.assertEqual(moved,[staging/"switch/new.nro"])


if __name__ == "__main__":
    unittest.main()
