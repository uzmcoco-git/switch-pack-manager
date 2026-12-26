import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import zipfile

import test_build_provenance_v021 as fixture
from src import safety
from src.package_verify import verify_package
from src.operations import preview_install, preview_snapshot
from src.safety import SafetyError, CardBackup


class PackageVerifyTests(unittest.TestCase):
    def setUp(self):
        case = fixture.BuildProvenanceTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        case.builder.gui.VERSION = "0.2.2"
        self.case = case
        self.assertTrue(case.build().is_set())
        self.pack = next(case.root.glob("*.zip"))
        self.root = case.root
        with zipfile.ZipFile(self.pack) as archive:
            self.files = {n: archive.read(n) for n in archive.namelist()}

    def rewrite(self, change):
        files = dict(self.files)
        change(files)
        path = self.root/"mutated.zip"
        with zipfile.ZipFile(path,"w") as archive:
            for n,data in files.items():
                archive.writestr(n,data)
        return path

    def manifest_edit(self, fn):
        def change(files):
            data = json.loads(files["manifest.json"])
            fn(data)
            files["manifest.json"] = json.dumps(data)
        return self.rewrite(change)

    def test_modern_build_read_only_and_lock(self):
        before = self.pack.read_bytes()
        report = verify_package(self.pack)
        self.assertEqual(report["status"],"verified")
        self.assertTrue(report["lock_verified"])
        self.assertEqual(report["file_count"],len(self.files))
        self.assertEqual(report["content_sha256"],json.loads(self.files["manifest.json"])["content_sha256"])
        self.assertEqual(self.pack.read_bytes(),before)
        self.assertIn("no publisher",report["warnings"][0])

    def test_modern_root_only_pack_can_verify_but_install_still_refused(self):
        def root_only(asset, component, staging, log, **kwargs):
            target = staging / (asset.name + ".bin")
            target.write_bytes(asset.read_bytes())
            return [target]
        self.assertTrue(self.case.build(processor=root_only).is_set())
        path = next(p for p in self.root.glob("*.zip") if p != self.pack)
        self.assertEqual(verify_package(path)["status"], "verified")
        card = self.root / "card"
        card.mkdir()
        plan = preview_install(card, path, backup_storage=self.root / "backup", require_mount=False)
        self.assertFalse(plan["can_install"])
        self.assertFalse(list(card.iterdir()))

    def test_payload_tamper_extra_and_missing(self):
        name = next(n for n in self.files if n.startswith("switch/"))
        for change in (lambda f:f.update({name:b"modified"}),
                       lambda f:f.update({"switch/extra.nro":b"x"}),
                       lambda f:f.pop(name)):
            with self.subTest(change=change):
                with self.assertRaises(SafetyError):
                    verify_package(self.rewrite(change))

    def test_partial_metadata_and_duplicate_json_rejected(self):
        for field in ("payload","content_sha256","builder_version"):
            with self.subTest(field=field), self.assertRaises(SafetyError):
                verify_package(self.manifest_edit(lambda m:m.pop(field)))
        with self.assertRaises(SafetyError):
            verify_package(self.rewrite(lambda f:f.pop("package-lock.json")))
        with self.assertRaises(SafetyError):
            verify_package(self.rewrite(lambda f:f.update({"manifest.json":b'{"components":{},"components":{}}'})))

    def test_content_and_lock_provenance_tamper(self):
        with self.assertRaises(SafetyError):
            verify_package(self.manifest_edit(lambda m:m["components"]["app"]["assets"][0].update({"sha256":"a"*64})))
        def change(files):
            lock = json.loads(files["package-lock.json"])
            lock["components"]["app"]["assets"][0]["size"] += 1
            files["package-lock.json"] = json.dumps(lock)
        with self.assertRaises(SafetyError):
            verify_package(self.rewrite(change))

    def test_predates_lock_but_verifiable(self):
        def change(files):
            m = json.loads(files["manifest.json"])
            m["builder_version"] = "0.2.1"
            files["manifest.json"] = json.dumps(m)
            files.pop("package-lock.json")
        report = verify_package(self.rewrite(change))
        self.assertEqual(report["status"],"verified")
        self.assertFalse(report["lock_verified"])

    def test_legacy_unverifiable_safe_install(self):
        card = self.root/"card"; card.mkdir()
        path = self.root/"legacy.zip"
        with zipfile.ZipFile(path,"w") as archive:
            archive.writestr("switch/old.nro",b"old")
            archive.writestr("manifest.json", json.dumps({"builder_version":"2.0.2","content_hash":"abc1234","components":{"old":{"files":["switch/old.nro"],"version":"1"}}}))
        report = verify_package(path)
        self.assertEqual(report["status"],"unverifiable")
        plan = preview_install(card,path,backup_storage=self.root/"backup",require_mount=False)
        self.assertTrue(plan["can_install"])
        store = CardBackup(card,self.root/"backup",require_mount=False)
        store.install(path,expected_snapshot=preview_snapshot(plan))
        self.assertEqual((card/"switch/old.nro").read_bytes(),b"old")

    def test_invalid_preview_and_install_before_backup(self):
        card = self.root/"card"; card.mkdir()
        path = self.rewrite(lambda f:f.update({"switch/extra.nro":b"x"}))
        plan = preview_install(card,path,backup_storage=self.root/"backup",require_mount=False)
        self.assertFalse(plan["can_install"])
        self.assertEqual(plan["verification"]["status"],"invalid")
        store = CardBackup(card,self.root/"backup",require_mount=False)
        with self.assertRaises(SafetyError):
            store.install(path)
        self.assertFalse(list(card.iterdir()))

    def test_replaced_archive_during_extract_refused(self):
        card = self.root/"card"; card.mkdir()
        orig_extract = safety.extract_zip
        def replace_archive(archive_path, staging):
            replacement = self.rewrite(lambda f:f.update({"switch/extra.nro":b"x"}))
            return orig_extract(replacement,staging)
        store = CardBackup(card,self.root/"backup",require_mount=False)
        with mock.patch("src.safety.extract_zip",side_effect=replace_archive),self.assertRaises(SafetyError):
            store.install(self.pack)
        self.assertFalse(list(card.iterdir()))

    def test_preview_snapshot_checks_metadata_and_hashes(self):
        card = self.root/"card"; card.mkdir()
        storage = self.root/"backup"
        plan = preview_install(card,self.pack,backup_storage=storage,require_mount=False)
        changed = self.rewrite(lambda f:f.update({"component_version.txt":b"changed report"}))
        store = CardBackup(card,storage,require_mount=False)
        with self.assertRaises(SafetyError):
            store.install(changed,expected_snapshot=preview_snapshot(plan))
        self.assertFalse(list(card.iterdir()))

    def test_manager_verify_button_independent_of_sd(self):
        from src.manager import PackManager
        manager = object.__new__(PackManager)
        manager._card_busy = False
        manager.gui = mock.Mock()
        manager.gui.sd_path.get.return_value = ""
        manager.gui.pack_path.get.return_value = str(self.pack)
        manager.update_install_button_state()
        from ttkbootstrap.constants import NORMAL, DISABLED
        manager.gui.verify_package_btn.config.assert_called_once_with(state=NORMAL)
        manager.gui.install_btn.config.assert_called_once_with(state=DISABLED)
        manager.gui.preview_install_btn.config.assert_called_once_with(state=DISABLED)

    def test_cancel_verification(self):
        def stop():
            raise SafetyError("cancelled")
        with self.assertRaisesRegex(SafetyError,"cancelled"):
            verify_package(self.pack,check_cancel=stop)


if __name__ == "__main__":
    unittest.main()
