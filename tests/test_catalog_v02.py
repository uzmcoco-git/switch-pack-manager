import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.runtime import (normalize_catalog, prepare_data, preview_catalog_update,
                         apply_catalog_update, builtin_presets, merge_builtin_presets)
from src.safety import SafetyError, write_json, load_json

ROOT = Path(__file__).resolve().parents[1]


class CatalogV02(unittest.TestCase):
    def setUp(self):
        self.catalog = json.loads((ROOT / "components.json").read_text())
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.local = Path(self.temporary.name)
        self.source = self.local / "source"
        self.source.mkdir()
        write_json(self.source / "components.json", self.catalog)

    def legacy(self):
        catalog = copy.deepcopy(self.catalog)
        component = catalog["Theme-Patches"]
        asset = component.pop("asset_patterns")[0]
        component["asset_pattern"] = asset["pattern"]
        component["processing_steps"] = asset["processing_steps"]
        return catalog

    def test_all_35_canonical(self):
        self.assertEqual(len(self.catalog), 35)
        self.assertEqual(normalize_catalog(self.catalog), self.catalog)
        self.assertEqual(normalize_catalog(self.legacy()), self.catalog)
        self.assertEqual(self.catalog["Theme-Patches"]["asset_patterns"][0]["processing_steps"][0]["target_path"], "themes/")

    def test_startup_migration_preserves_custom_data(self):
        old = self.legacy()
        old["Theme-Patches"]["description"] = "custom description"
        old["Theme-Patches"]["processing_steps"][0]["target_path"] = "mythemes/"
        old["new_local"] = copy.deepcopy(old["atmosphere"])
        del old["Cyberfoil"]
        write_json(self.local / "components.json", old)
        with patch.dict("os.environ", {"SWITCH_PACK_MANAGER_DATA_DIR": str(self.local)}):
            prepare_data(ROOT)
            first = (self.local / "components.json").read_bytes()
            prepare_data(ROOT)
        self.assertEqual(first, (self.local / "components.json").read_bytes())
        after = load_json(self.local / "components.json")
        self.assertEqual(after, normalize_catalog(old))
        self.assertNotIn("Cyberfoil", after)

    def test_conflict_does_not_write(self):
        old = self.legacy()
        old["Theme-Patches"]["asset_patterns"] = [{"pattern": "other", "processing_steps": []}]
        write_json(self.local / "components.json", old)
        before = (self.local / "components.json").read_bytes()
        with patch.dict("os.environ", {"SWITCH_PACK_MANAGER_DATA_DIR": str(self.local)}):
            with self.assertRaises(SafetyError):
                prepare_data(ROOT)
        self.assertEqual(before, (self.local / "components.json").read_bytes())

    def test_selective_reviewed_merge(self):
        old = self.legacy()
        old["atmosphere"]["description"] = "keep my edit"
        old["hekate"]["description"] = "reviewed replacement"
        del old["Cyberfoil"]
        old["user_only"] = copy.deepcopy(old["atmosphere"])
        write_json(self.local / "components.json", old)
        before = (self.local / "components.json").read_bytes()
        preview = preview_catalog_update(self.source, self.local)
        self.assertEqual(preview["added"], ["Cyberfoil"])
        self.assertEqual(preview["changed"], ["atmosphere", "hekate"])
        self.assertEqual(preview["local_only"], ["user_only"])
        self.assertEqual(before, (self.local / "components.json").read_bytes())
        result = apply_catalog_update(self.source, preview, ["hekate"], self.local)
        self.assertEqual(result["atmosphere"], old["atmosphere"])
        self.assertEqual(result["hekate"], self.catalog["hekate"])
        self.assertEqual(result["user_only"], old["user_only"])
        self.assertNotIn("Cyberfoil", result)
        self.assertEqual(load_json(self.local / "components.json"), result)
        with self.assertRaises(SafetyError):
            apply_catalog_update(self.source, preview, ["Cyberfoil"], self.local)

    def test_stale_incoming_and_no_selection(self):
        write_json(self.local / "components.json", self.catalog)
        preview = preview_catalog_update(self.source, self.local)
        before = (self.local / "components.json").read_bytes()
        apply_catalog_update(self.source, preview, [], self.local)
        self.assertEqual(before, (self.local / "components.json").read_bytes())
        self.catalog["hekate"]["description"] += " newer"
        write_json(self.source / "components.json", self.catalog)
        with self.assertRaises(SafetyError):
            apply_catalog_update(self.source, preview, ["hekate"], self.local)
        self.assertEqual(before, (self.local / "components.json").read_bytes())

    def test_presets_preserve_user_values(self):
        profiles = builtin_presets(self.catalog)
        self.assertEqual(profiles["Minimal"]["components"], ["atmosphere", "hekate"])
        self.assertEqual(profiles["Custom"]["components"], [])
        self.assertTrue(set(profiles["Standard"]["components"]) >= set(profiles["Minimal"]["components"]))
        saved = {"Minimal": {"components": ["jksv"], "manual_versions": {"jksv": "v1"}},
                 "My choices": {"components": ["hekate"]}}
        merged = merge_builtin_presets(self.catalog, saved)
        self.assertEqual(merged["Minimal"], saved["Minimal"])
        self.assertEqual(merged["My choices"], saved["My choices"])
        self.assertIn("Standard", merged)
        self.assertNotIn("Standard", saved)


if __name__ == "__main__":
    unittest.main()
