import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from src.repo_scan import parse_repo, scan_repo, ScanError, MAX_RESPONSE, literal_asset_pattern


class RepoScanTests(unittest.TestCase):
    def setUp(self):
        self.meta = {"full_name": "Owner/Repo", "name": "Repo", "description": "Demo"}
        self.release = {"tag_name": "v1", "published_at": "2026-01-01T00:00:00Z",
                        "draft": False, "prerelease": False,
                        "assets": [{"name": name} for name in ("app.zip", "a.nro", "../unsafe", "*.zip", "dup.ZIP", "dup.zip")]}

    def fetch(self, *responses):
        return patch("src.repo_scan.open_https", side_effect=responses)

    def test_parse_strict(self):
        self.assertEqual(parse_repo("https://github.com/Owner/Repo.git"), "Owner/Repo")
        for bad in ["http://github.com/a/b", "https://github.com/a/b/issues",
                    "https://github.com.evil/a/b", "https://x@github.com/a/b",
                    "a/..", "a/b?x", "a/../b", "a/%2f"]:
            self.assertIsNone(parse_repo(bad))

    def test_release_assets_and_auth(self):
        with self.fetch(io.BytesIO(json.dumps(self.meta).encode()),
                        io.BytesIO(json.dumps(self.release).encode())) as opener:
            result = scan_repo("owner/repo", "SECRET")
        self.assertEqual(result.assets, ("app.zip", "a.nro"))
        self.assertEqual(result.omitted, 4)
        self.assertEqual(result.tag, "v1")
        self.assertEqual(opener.call_count, 2)
        for call in opener.call_args_list:
            req = call.args[0]
            self.assertTrue(req.full_url.startswith("https://api.github.com/repos/"))
            self.assertEqual(req.get_header("Authorization"), "Bearer SECRET")

    def test_no_release(self):
        with self.fetch(io.BytesIO(json.dumps(self.meta).encode()),
                        HTTPError("https://api.github.com", 404, "", {}, None)):
            result = scan_repo("owner/repo")
        self.assertFalse(result.tag)
        self.assertFalse(result.assets)

    def test_bounded_and_redacted(self):
        with self.fetch(io.BytesIO(b"x" * (MAX_RESPONSE + 1))):
            with self.assertRaisesRegex(ScanError, "scan limit"):
                scan_repo("owner/repo")
        with self.fetch(RuntimeError("SECRET")):
            with self.assertRaises(ScanError) as ctx:
                scan_repo("owner/repo", "SECRET")
        self.assertNotIn("SECRET", str(ctx.exception))

    def test_mismatch_or_invalid_release(self):
        with self.fetch(io.BytesIO(json.dumps(dict(self.meta, full_name="other/repo")).encode())):
            with self.assertRaises(ScanError):
                scan_repo("owner/repo")
        with self.fetch(io.BytesIO(json.dumps(self.meta).encode()),
                        io.BytesIO(json.dumps(dict(self.release, draft=True)).encode())):
            with self.assertRaises(ScanError):
                scan_repo("owner/repo")

    def test_literal(self):
        for name in ["[a].zip", "a?b", "a*b", "x/y", "a\\b", "..", "x\n", " spaced "]:
            self.assertIsNone(literal_asset_pattern(name))
        self.assertEqual(literal_asset_pattern("App-v1.0.zip"), "App-v1.0.zip")


class EditorScanTests(unittest.TestCase):
    def setUp(self):
        try:
            from src.editor import ComponentEditor
        except ModuleNotFoundError as exc:
            self.skipTest(str(exc))
        from unittest.mock import Mock
        self.editor = ComponentEditor.__new__(ComponentEditor)
        self.editor.gui = Mock()
        self.editor._scan_generation = 5
        self.editor._scan_snapshot = Mock(return_value=("snapshot",))

    def test_stale_generation_and_snapshot(self):
        with patch("src.editor.ttk.Toplevel") as dialog:
            self.editor._finish_repo_scan(4, ("snapshot",), None)
            self.editor._finish_repo_scan(5, ("different",), None)
        dialog.assert_not_called()
        self.editor.gui.show_custom_info.assert_not_called()

    def test_existing_steps_and_fields_preserved(self):
        from src.repo_scan import RepoScan
        gui = self.editor.gui
        gui.editor_id.get.return_value = "custom_id"
        gui.editor_name.get.return_value = "Custom name"
        gui.editor_description.get.return_value = "Custom description"
        gui.editor_assets_list.insert.return_value = "new_item"
        steps = [{"action": "copy_file", "target_path": "switch/"}]
        self.editor.temp_asset_configs = {"old": {"pattern": "existing*.zip", "processing_steps": steps}}
        result = RepoScan("owner/repo", "Repo", "Description", "v1", "2026-01-01T00:00:00Z",
                          ("existing-v1.zip", "new.zip", "unselected.zip"))
        self.editor._apply_github_repo_autofill(result, ["existing-v1.zip", "new.zip", "not-listed.zip"])
        gui.editor_id.insert.assert_not_called()
        gui.editor_name.insert.assert_not_called()
        gui.editor_description.insert.assert_not_called()
        gui.editor_assets_list.insert.assert_called_once()
        self.assertEqual(self.editor.temp_asset_configs["old"]["processing_steps"], steps)
        self.assertEqual(self.editor.temp_asset_configs["new_item"], {"pattern": "new.zip", "processing_steps": []})
