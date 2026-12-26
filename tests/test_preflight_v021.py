import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from src.preflight import inspect_selection
from src.safety import SafetyError


def component(pattern="a.zip", steps=None, **kwargs):
    return {"name": "App", "category": "Tools", "source_type": "github_release",
            "repo": "owner/repo", "asset_patterns": [{"pattern": pattern, "processing_steps": steps or []}], **kwargs}


class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_no_writes_or_network_and_all_builtins(self):
        source = Path(__file__).resolve().parents[1]
        catalog = json.loads((source / "components.json").read_text())
        before = copy.deepcopy(catalog)
        with patch("urllib.request.urlopen", side_effect=AssertionError("network")), patch("src.network.open_https", side_effect=AssertionError("network")):
            result = inspect_selection(catalog, catalog, source)
        self.assertTrue(result.ok, result.errors)
        self.assertEqual(result.selected_count, 35)
        self.assertTrue(result.warnings)
        self.assertEqual(before, catalog)

    def test_missing_required_conflict_and_lock(self):
        catalog = {"a": component(requires=["b"]), "b": component(conflicts=["c"]), "c": component()}
        self.assertFalse(inspect_selection(catalog, ["a"], self.root).ok)
        self.assertFalse(inspect_selection(catalog, ["a","b","c"], self.root).ok)
        result = inspect_selection(catalog, ["a","b"], self.root, lock={"order":["a"]})
        self.assertFalse(result.ok)
        with self.assertRaises(SafetyError):
            result.require_ok()
        self.assertTrue(inspect_selection(catalog, ["a","b"], self.root).ok)

    def test_invalid_definitions_and_secret_redaction(self):
        catalog = {"a": component(steps=[{"action": "INVALID", "value":"SECRET"}]),
                   "b": dict(component(), source_type="direct_url", repo="http://example.org/app?token=SECRET"),
                   "c": component("../SECRET.zip"),
                   "d": component(steps=[{"action":"exclude_files","path":"foo"}])}
        report = inspect_selection(catalog, catalog, self.root)
        self.assertFalse(report.ok)
        self.assertNotIn("SECRET", str(report))
        self.assertTrue(inspect_selection(catalog, [], self.root).errors)
        self.assertTrue(inspect_selection(catalog, ["unknown"], self.root).errors)

    def test_missing_and_unsafe_extras(self):
        a = component(component_extras=[{"source": "assets/component_extras/a/a.txt",
                                          "target": "switch/a.txt", "required":True}])
        report = inspect_selection({"a":a}, ["a"], self.root)
        self.assertFalse(report.ok)
        a["component_extras"][0]["required"] = False
        report = inspect_selection({"a":a}, ["a"], self.root)
        self.assertTrue(report.ok)
        self.assertTrue(any("optional" in w for w in report.warnings))
        a["component_extras"][0]["target"] = "Nintendo/a.txt"
        self.assertFalse(inspect_selection({"a":a}, ["a"], self.root).ok)
        a["component_extras"][0]["enabled"] = False
        self.assertTrue(inspect_selection({"a":a}, ["a"], self.root).ok)

    def test_explicit_file_collisions_warn_not_block_shared_dir(self):
        catalog = {"a":component("A.nro", [{"action":"copy_file","target_path":"switch"}]),
                   "b":component("a.nro", [{"action":"copy_file","target_path":"switch"}]),
                   "c":component("foo.zip", [{"action":"unzip_to_path","target_path":"switch"}]),
                   "d":component("d.nro", [{"action":"copy_file","target_path":"switch"}])}
        report = inspect_selection(catalog, catalog, self.root)
        self.assertTrue(report.ok)
        collisions = [w for w in report.warnings if "conflict" in w]
        self.assertEqual(len(collisions), 1)
        self.assertIn("a and b", collisions[0])
        self.assertTrue(inspect_selection(catalog, ["a","c","d"], self.root).ok)

    def test_worker_early_block(self):
        try:
            from src.builder import PackBuilder
        except ModuleNotFoundError as exc:
            self.skipTest(str(exc))
        from types import SimpleNamespace
        builder = object.__new__(PackBuilder)
        builder.gui = SimpleNamespace(components_data={"a":component(steps=[{"action":"bad"}])}, manual_versions={})
        with patch("src.builder.recipe_snapshot") as recipe, patch("src.builder.open_https") as network:
            with self.assertRaises(SafetyError):
                builder._worker_build_pack(["a"], self.root/"out.zip", None, None, None, None)
        recipe.assert_not_called()
        network.assert_not_called()
        self.assertFalse((self.root/"out.zip").exists())
