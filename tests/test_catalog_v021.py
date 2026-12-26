import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.catalog import ordered_catalog, validate_component, validate_ids, parse_repo
from src.runtime import normalize_catalog, prepare_data
from src.safety import SafetyError

ROOT = Path(__file__).resolve().parents[1]

class CatalogOrderTests(unittest.TestCase):
    def test_category_order_and_nested_data_unchanged(self):
        steps = [{"action": "copy_file", "target": "z"}, {"action": "delete_file", "path": "a"}]
        data = {key: {"name": name, "category": category, "custom": {"steps": steps}}
                for key, name, category in [
                    ("z", "Zulu", "Essential"), ("a", "alpha", "Essential"),
                    ("p", "Patches", "Patches"), ("c", "Custom", "Custom"),
                    ("h", "Homebrew", "Homebrew Apps"), ("t", "Tesla", "Tesla Overlays"),
                    ("b", "Payload", "Payloads")]}
        self.assertEqual(list(ordered_catalog(data)), ["a", "z", "h", "p", "t", "b", "c"])
        self.assertEqual(ordered_catalog(data)["a"], data["a"])
        self.assertEqual(list(normalize_catalog(data)), list(ordered_catalog(data)))

    def test_id_and_sources(self):
        with self.assertRaises(SafetyError):
            validate_ids({"One": {}, "one": {}})
        self.assertEqual(parse_repo("https://github.com/owner/repo.git"), "owner/repo")
        for value in ["http://github.com/owner/repo", "../repo", "owner/..", "https://github.com/owner/repo/releases", "https://user@github.com/o/r"]:
            self.assertIsNone(parse_repo(value))
        component = {"name":"Test","category":"Custom","source_type":"direct_url","repo":"https://example.com/file.zip","asset_patterns":[{"pattern":"not_applicable","processing_steps":[]}]}
        validate_component("Test", component)
        for value in ["http://example.com/file.zip", "https://user:password@example.com/file.zip"]:
            bad = dict(component, repo=value)
            with self.assertRaises(ValueError):
                validate_component("Test", bad)
        with self.assertRaises(ValueError):
            validate_component("Test", dict(component, asset_patterns=[]))
        with self.assertRaises(ValueError):
            validate_component("Test", dict(component, source_type="github_release", repo="owner/repo"))

    def test_prepare_data_reorders_existing_catalog(self):
        catalog = json.loads((ROOT / "components.json").read_text())
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "components.json"
            path.write_text(json.dumps(dict(reversed(list(ordered_catalog(catalog).items())))))
            with patch.dict("os.environ", {"SWITCH_PACK_MANAGER_DATA_DIR": directory}):
                prepare_data(ROOT)
            self.assertEqual(list(json.loads(path.read_text())), list(ordered_catalog(catalog)))
            self.assertEqual(json.loads(path.read_text()), catalog)

    def test_save_failure_keeps_gui_data(self):
        try:
            from switch_pack_manager import SwitchPackManagerGUI
        except ImportError:
            self.skipTest("GUI dependencies unavailable")
        from types import SimpleNamespace
        from unittest.mock import Mock
        original = {"a": {"name": "A", "category": "Essential"}}
        gui = SimpleNamespace(components_data=original, show_custom_info=Mock())
        candidate = copy.deepcopy(original)
        candidate["a"]["name"] = "B"
        with patch("switch_pack_manager.write_json", side_effect=OSError("failed")):
            self.assertFalse(SwitchPackManagerGUI.save_components_file(gui, candidate))
        self.assertIs(gui.components_data, original)
        self.assertEqual(gui.components_data["a"]["name"], "A")
        gui.show_custom_info.assert_called_once()

if __name__ == "__main__":
    unittest.main()
