import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import zipfile

from src.operations import OperationHistory, preview_install
from src.safety import CardBackup, SafetyError, mount_root


class OperationsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.card = self.base / "card"
        self.card.mkdir()
        self.backup = self.base / "backup"
        self.pack = self.base / "pack.zip"

    def put(self, name, value):
        dest = self.card / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(value)

    def zip(self, files):
        with zipfile.ZipFile(self.pack, "w") as z:
            for name, value in files.items():
                z.writestr(name, value)
        return self.pack

    def preview(self, files):
        return preview_install(self.card, self.zip(files), backup_storage=self.backup, require_mount=False)

    def test_read_only_summary_and_versions(self):
        self.put("switch/old.nro", b"a")
        self.put("switch/same.nro", b"same")
        self.put("atmosphere/old.ini", b"gone")
        old = {"components": {"app": {"version":"v1", "files":["switch/old.nro"]}}}
        self.put("manifest.json", json.dumps(old).encode())
        new = {"components": {"app": {"version":"v2", "files":["switch/old.nro"]}}}
        plan = self.preview({"switch/old.nro": b"b", "switch/same.nro": b"same",
                             "switch/new.nro": b"new", "manifest.json": json.dumps(new)})
        self.assertTrue(plan["can_install"])
        self.assertEqual([x["path"] for x in plan["added"]], ["switch/new.nro"])
        self.assertEqual([x["path"] for x in plan["unchanged"]], ["switch/same.nro"])
        self.assertEqual({x["path"] for x in plan["changed"]}, {"switch/old.nro", "manifest.json"})
        self.assertEqual([x["path"] for x in plan["removed"]], ["atmosphere/old.ini"])
        self.assertEqual(plan["versions"], [{"component":"app","installed":"v1","incoming":"v2","status":"changed"}])
        self.assertEqual((self.card/"switch/old.nro").read_bytes(), b"a")
        self.assertFalse((self.card/"switch/new.nro").exists())
        self.assertFalse((self.card/".hatskitpro-card-id").exists())
        self.assertFalse(self.backup.exists())

    def test_protected_and_existing_parent_conflicts(self):
        self.put("switch", b"file")
        plan = self.preview({"switch/app.nro": b"new", "Nintendo/save": b"bad"})
        self.assertFalse(plan["can_install"])
        self.assertIn("Nintendo/save", plan["protected"])
        self.assertTrue(plan["conflicts"])

    def test_case_alias_and_symlink_refused(self):
        self.put("Switch/old.nro", b"file")
        (self.card/"atmosphere").symlink_to(self.base, target_is_directory=True)
        plan = self.preview({"switch/app.nro": b"new"})
        self.assertFalse(plan["can_install"])
        self.assertTrue(plan["conflicts"])

    def test_invalid_manifest_refused_before_writes(self):
        plan = self.preview({"switch/app.nro": b"new", "manifest.json": '{"components":{"x":{"files":["../x"]}}}'})
        self.assertFalse(plan["can_install"])

    def test_full_space_requirement_is_conservative(self):
        with mock.patch("src.operations.shutil.disk_usage", return_value=mock.Mock(total=10, free=1)):
            plan = self.preview({"switch/app.nro": b"new"})
        self.assertFalse(plan["enough_space"])
        self.assertFalse(plan["can_install"])

    def test_disallowed_mount_and_oncard_backup(self):
        with mock.patch("src.safety.os.path.ismount", return_value=True), mock.patch("src.safety.mount_info", side_effect=SafetyError("not a device")):
            with self.assertRaises(SafetyError):
                mount_root(self.card)
        with self.assertRaises(SafetyError):
            preview_install(self.card, self.zip({"switch/app.nro":b"x"}), backup_storage=self.card/"backup", require_mount=False)

    def test_install_conflict_blocks_mutation(self):
        self.put("switch/app.nro", b"x")
        self.put("atmosphere/old.ini", b"old")
        store = CardBackup(self.card, self.backup, require_mount=False)
        with self.assertRaises(SafetyError):
            store.install(self.zip({"switch/App.nro":b"bad"}))
        self.assertEqual((self.card/"atmosphere/old.ini").read_bytes(), b"old")
        self.assertFalse((self.card/".hatskitpro-card-id").exists())

    def test_history_bounded_private_and_read_only_init(self):
        history = OperationHistory(self.base/"data", card_root=self.card, limit=2)
        self.assertEqual(history.entries(), [])
        self.assertFalse(history.path.exists())
        history.record("install", "started")
        history.record("install", "success", count=3)
        history.record("backup", "failed")
        rows = history.entries()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["operation"], "backup")
        self.assertEqual(rows[1]["count"], 3)
        self.assertNotIn(str(self.card), history.path.read_text())
        with self.assertRaises(SafetyError):
            history.record("private path", "failed")
        with self.assertRaises(SafetyError):
            OperationHistory(self.card/"data", card_root=self.card)
        (self.base/"link").symlink_to(self.card)
        with self.assertRaises(SafetyError):
            OperationHistory(self.base/"link", card_root=self.card)

if __name__ == "__main__":
    unittest.main()
