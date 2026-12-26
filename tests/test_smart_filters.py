import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, Mock

from src.smart_filters import installed_components, matches_status, version_relation, merge_visible_selection


class SmartFilters(unittest.TestCase):
    def test_version_relation_is_conservative(self):
        for left, right, expected in [
            ("v1.2.3", "1.3.0", "newer"), ("2.0.0", "1.9.9", "older"),
            ("v1.2.3", "1.2.3", "same"), ("v1-rc1", "v1", "different"),
            ("release-a", "release-b", "different"), ("N/A", "v1", "unknown"),
            (None, "v1", "unknown"), ("same", "same", "same")]:
            self.assertEqual(version_relation(left, right), expected)

    def test_only_fetched_versions_and_installed_tags(self):
        comp = {"source_type": "github_release", "asset_info": {"available_version": "v2.0.0", "version": "v0.0.1"}}
        installed = {"a": {"version": "v1.0.0"}}
        self.assertTrue(matches_status("a", comp, set(), installed, "Update available"))
        self.assertFalse(matches_status("a", comp, set(), None, "Installed"))
        self.assertFalse(matches_status("a", comp, set(), {}, "Update available"))
        self.assertFalse(matches_status("b", comp, set(), installed, "Installed"))
        self.assertFalse(matches_status("a", dict(comp, source_type="direct_url"), set(), installed, "Update available"))
        self.assertFalse(matches_status("a", dict(comp, asset_info={"version": "v2.0.0"}), set(), installed, "Update available"))
        self.assertTrue(matches_status("a", comp, set(), {"a":{"version":"release-old"}}, "Different available version"))
        self.assertFalse(matches_status("a", comp, set(), {"a":{"version":"release-old"}}, "Update available"))
        self.assertFalse(matches_status("a", comp, set(), {"a":{"version":"3.0.0"}}, "Update available"))

    def test_manifest_only_and_unknown(self):
        self.assertIsNone(installed_components("")[0])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "trash.json").write_text(json.dumps({"components":{"trash": {"version":"1.0.0"}}}))
            with patch("src.smart_filters.mount_root", return_value=root):
                self.assertIsNone(installed_components(directory)[0])
                manifest = root / "manifest.json"
                manifest.write_text(json.dumps({"components":{"a":{"version":"1.0.0"}}}))
                self.assertEqual(installed_components(directory)[0], {"a":{"version":"1.0.0"}})
                self.assertEqual(set(p.name for p in root.iterdir()), {"manifest.json","trash.json"})
                manifest.write_text("broken")
                self.assertIsNone(installed_components(directory)[0])
        with patch("src.smart_filters.mount_root", side_effect=ValueError("gone")):
            self.assertIsNone(installed_components("/missing")[0])

    def test_visible_selection_only(self):
        self.assertEqual(merge_visible_selection({"a","hidden"}, {"a","b"}, {"b"}), {"b","hidden"})
        self.assertEqual(merge_visible_selection({"hidden"}, {}, {}), {"hidden"})

    def test_builder_hidden_selection_and_explicit_clear(self):
        from src.builder import PackBuilder
        class Tree:
            def __init__(self):
                self.rows = {}
                self.selected = ()
            def get_children(self): return tuple(self.rows)
            def selection(self): return self.selected
            def selection_set(self, ids): self.selected = tuple(ids)
            def delete(self, item):
                self.rows.pop(item)
                self.selected = tuple(i for i in self.selected if i != item)
            def insert(self, parent, end, iid, values): self.rows[iid] = values
        tree = Tree()
        query = Mock()
        query.get.return_value = ""
        category = Mock()
        category.get.return_value = "All Categories"
        status = Mock()
        status.current.return_value = 0
        gui = SimpleNamespace(builder_list=tree, builder_search=query,
            builder_category_filter=category,builder_status_filter=status,manual_versions={},
            components_data={"a":{"name":"Alpha","category":"Essential"},
                             "b":{"name":"Beta","category":"Homebrew Apps"}})
        builder = PackBuilder.__new__(PackBuilder)
        builder.gui = gui
        builder._selected_ids = {"a", "b"}
        builder.package_lock = None
        builder._installed = None
        builder._rendering_selection = False
        builder.update_builder_preview = Mock()
        builder.filter_builder_components(initial_load=True)
        query.get.return_value = "Alpha"
        builder.filter_builder_components()
        self.assertEqual(tree.selection(), ("a",))
        self.assertEqual(builder.selected_components(), ("a", "b"))
        tree.selection_set(())
        builder.on_builder_selection_change()
        self.assertEqual(builder.selected_components(), ("b",))
        builder.builder_select_all()
        self.assertEqual(builder.selected_components(), ("a", "b"))
        builder.builder_clear_selection()
        self.assertEqual(builder.selected_components(), ())
        query.get.return_value = ""
        builder.filter_builder_components()
        self.assertEqual(tree.selection(), ())


if __name__ == "__main__":
    unittest.main()
