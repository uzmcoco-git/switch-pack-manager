import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest import mock
import zipfile

from src import downloads
from src.safety import SafetyError, load_json, write_json, install_cleanup, component_files


class BuildProvenanceTests(unittest.TestCase):
    def setUp(self):
        try:
            from src.builder import PackBuilder
        except ModuleNotFoundError as exc:
            self.skipTest(f"GUI dependency unavailable: {exc.name}")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.root)
        self.builder = object.__new__(PackBuilder)
        self.original = {
            "app": {"name":"App", "category":"Tools", "source_type":"github_release",
                    "repo":"owner/repo", "asset_info":{"version":"stale"},
                    "asset_patterns":[{"pattern":"a.zip","processing_steps":[]},
                                      {"pattern":"b.zip","processing_steps":[]}]},
            "unrelated":{"name":"Other"}
        }
        write_json(self.root/"components.json", self.original)
        self.callbacks = []
        self.builder.gui = SimpleNamespace(github_token="", VERSION="0.2.1",
            last_build_data={}, components_data=copy.deepcopy(self.original), manual_versions={},
            MANIFEST_FILE=self.root/"manifest.json", post_ui=lambda delay, fn: self.callbacks.append(fn),
            prepare_for_install=mock.Mock(), show_custom_info=mock.Mock())
        self.widget = mock.Mock()
        self.release = {"tag_name":"vActual", "assets":[
            {"name":"a.zip","url":"https://api.github.com/repos/owner/repo/releases/assets/1","size":1},
            {"name":"b.zip","url":"https://api.github.com/repos/owner/repo/releases/assets/2","size":1}]}

    def download(self, url, path, log, **kwargs):
        data = path.name[0].encode()
        path.write_bytes(data)
        self.assertEqual(kwargs["version"], "vActual")
        return downloads.DownloadResult(path, len(data), hashlib.sha256(data).hexdigest(),
                                        path.name == "b.zip", "local-sha256")

    def process(self, asset, component, staging, log, **kwargs):
        output = staging/"switch"/(asset.name+".nro")
        output.parent.mkdir(exist_ok=True)
        output.write_bytes(asset.read_bytes())
        return [output]

    def build(self, *, processor=None, cancel=None):
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps(self.release).encode()
        committed = threading.Event()
        with mock.patch("src.builder.open_https", return_value=response) as request, \
             mock.patch.object(self.builder, "_download_file_with_progress", side_effect=self.download), \
             mock.patch.object(self.builder, "_process_asset", side_effect=processor or self.process):
            self.builder._worker_build_pack(["app"],self.root/"requested.zip",None,
                self.widget,self.widget,self.widget,cancel_event=cancel,committed=committed,
                commit_lock=threading.Lock())
            request.assert_called_once()
        return committed

    def test_success_actual_tag_cache_and_payload_then_main_thread_persist(self):
        committed = self.build()
        self.assertTrue(committed.is_set())
        # Worker has not persisted before the queued UI callback.
        self.assertEqual(load_json(self.root/"components.json"), self.original)
        with zipfile.ZipFile(next(self.root.glob("*.zip"))) as z:
            manifest = json.loads(z.read("manifest.json"))
            self.assertIn("component_version.txt", z.namelist())
            self.assertNotIn("HATS_VERSION.txt", z.namelist())
            self.assertEqual(manifest["components"]["app"]["version"], "vActual")
            assets = manifest["components"]["app"]["assets"]
            self.assertEqual([a["filename"] for a in assets], ["a.zip", "b.zip"])
            self.assertEqual([a["from_cache"] for a in assets], [False, True])
            for row in manifest["payload"]:
                self.assertEqual(row["sha256"], hashlib.sha256(z.read(row["path"])).hexdigest())
            self.assertEqual(len(manifest["content_sha256"]), 64)
        for callback in list(self.callbacks):
            callback()
        saved = load_json(self.root/"components.json")
        self.assertEqual(saved["app"]["asset_info"]["version"], "vActual")
        self.assertEqual(saved["app"]["asset_info"]["last_download"]["assets"], assets)
        self.assertEqual(saved["unrelated"], self.original["unrelated"])

    def test_failure_does_not_persist(self):
        committed = self.build(processor=lambda *a,**kw: None)
        self.assertFalse(committed.is_set())
        self.assertEqual(load_json(self.root/"components.json"), self.original)
        self.assertFalse(list(self.root.glob("*.zip")))

    def test_cancel_does_not_persist(self):
        event = threading.Event()
        def cancel(*args, **kwargs):
            event.set()
            return self.process(*args, **kwargs)
        with self.assertRaises(downloads.DownloadCancelled):
            self.build(processor=cancel,cancel=event)
        self.assertEqual(load_json(self.root/"components.json"), self.original)
        self.assertFalse(list(self.root.glob("*.zip")))

    def test_save_detects_external_changes(self):
        changed = copy.deepcopy(self.original)
        changed["unrelated"]["name"] = "Edited externally"
        write_json(self.root/"components.json", changed)
        with self.assertRaises(SafetyError):
            self.builder.persist_download_metadata(self.original, {"app":{"version":"actual","assets":[]}})
        self.assertEqual(load_json(self.root/"components.json"), changed)

    def test_save_preserves_unrelated_edits_and_manual_selection(self):
        latest = copy.deepcopy(self.original)
        latest["app"]["asset_info"]["custom"] = "preserve"
        latest["unrelated"]["name"] = "Edited through GUI"
        self.builder.gui.components_data = copy.deepcopy(latest)
        self.builder.gui.manual_versions = {"app": "next-manual-version"}
        write_json(self.root/"components.json", latest)
        self.builder.persist_download_metadata(self.original, {"app":{"version":"vActual","assets":[]}})
        saved = load_json(self.root/"components.json")
        self.assertEqual(saved["unrelated"], latest["unrelated"])
        self.assertEqual(saved["app"]["asset_info"]["custom"], "preserve")
        self.assertEqual(self.builder.gui.manual_versions, {"app": "next-manual-version"})

    def test_failed_atomic_save_does_not_update_memory(self):
        with mock.patch("src.builder.write_json", side_effect=OSError("fixture disk error")):
            with self.assertRaises(OSError):
                self.builder.persist_download_metadata(self.original, {"app":{"version":"vActual","assets":[]}})
        self.assertEqual(self.builder.gui.components_data, self.original)
        self.assertEqual(load_json(self.root/"components.json"), self.original)

    def test_direct_url_no_fabricated_version(self):
        comp = {"source_type":"direct_url","repo":"https://example.invalid/123/app.nro"}
        resolution, provenance = {}, []
        def fake(url,path,log,**kwargs):
            self.assertIsNone(kwargs["version"])
            path.write_bytes(b"x")
            return downloads.DownloadResult(path,1,hashlib.sha256(b"x").hexdigest(),False,"local-sha256")
        with mock.patch.object(self.builder,"_download_file_with_progress",side_effect=fake):
            self.builder._download_asset(comp,self.root,self.widget,version="fake",
                                        resolution=resolution,provenance=provenance)
        self.assertIsNone(resolution["tag"])
        self.assertEqual(provenance[0]["filename"],"app.nro")
        self.assertNotIn("asset_info",comp)


class MetadataSafetyTests(unittest.TestCase):
    def test_legacy_and_new_metadata_cleanup_and_ownership(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIn("HATS_VERSION.txt", install_cleanup(tmp))
            self.assertIn("component_version.txt", install_cleanup(tmp))
            for name in ("component_version.txt","COMPONENT_VERSION.TXT","HATS_VERSION.txt","manifest.json"):
                with self.assertRaises(SafetyError):
                    component_files({"files":[name]})


if __name__ == "__main__":
    unittest.main()
