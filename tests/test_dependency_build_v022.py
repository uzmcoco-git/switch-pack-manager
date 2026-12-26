"""Exercise dependency validation in the real build worker with synthetic assets."""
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

from src.downloads import DownloadResult
from src.safety import SafetyError, write_json, load_json


class DependencyBuildTests(unittest.TestCase):
    def setUp(self):
        from src.builder import PackBuilder
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(self.root)
        self.builder = object.__new__(PackBuilder)
        self.catalog = {cid: dict(name=cid, category="Tools", source_type="github_release",
                                 repo=f"owner/{cid}", asset_patterns=[{"pattern": f"{cid}.bin", "processing_steps": []}])
                        for cid in ("app", "base", "incompatible")}
        self.catalog["app"].update(requires=["base"], conflicts=["incompatible"], compatible_versions={"base": ["v1"]})
        write_json(self.root/"components.json", self.catalog)
        self.callbacks = []
        self.builder.gui = SimpleNamespace(github_token="", VERSION="0.2.2", last_build_data={},
            components_data=copy.deepcopy(self.catalog), manual_versions={}, MANIFEST_FILE=self.root/"manifest.json",
            post_ui=lambda delay, fn: self.callbacks.append(fn), prepare_for_install=mock.Mock(), show_custom_info=mock.Mock())
        self.widget = mock.Mock()

    def build(self, chosen, base_tag="v1"):
        def metadata(request, **kwargs):
            cid = request.full_url.split("/repos/owner/", 1)[1].split("/",1)[0]
            tag = base_tag if cid == "base" else "v4"
            response = mock.MagicMock()
            response.__enter__.return_value.read.return_value = json.dumps({"tag_name":tag, "assets":[{
                    "name":f"{cid}.bin", "browser_download_url":f"https://github.com/owner/{cid}/releases/download/{tag}/{cid}.bin", "size":1}]}).encode()
            return response
        def download(url,path,log,**kwargs):
            path.write_bytes(b"x")
            return DownloadResult(path,1,hashlib.sha256(b"x").hexdigest(),False,"local-sha256")
        def process(asset,comp,staging,log,**kwargs):
            target = staging/asset.name
            target.write_bytes(asset.read_bytes())
            return [target]
        committed = threading.Event()
        with mock.patch("src.builder.open_https", side_effect=metadata) as request, \
             mock.patch.object(self.builder,"_download_file_with_progress",side_effect=download), \
             mock.patch.object(self.builder,"_process_asset",side_effect=process):
            try:
                self.builder._worker_build_pack(chosen,self.root/"requested.zip",None,
                    self.widget,self.widget,self.widget,committed=committed,commit_lock=threading.Lock())
            except SafetyError as exc:
                return committed,request.call_count,str(exc)
            return committed,request.call_count,None

    def test_missing_required_component_blocks_before_network(self):
        committed, requests, error = self.build(["app"])
        self.assertFalse(committed.is_set())
        self.assertEqual(requests,0)
        self.assertIsNotNone(error)
        self.assertFalse(list(self.root.glob("*.zip")))

    def test_conflict_blocks_before_network(self):
        committed, requests, error = self.build(["app","base","incompatible"])
        self.assertFalse(committed.is_set())
        self.assertEqual(requests,0)
        self.assertIsNotNone(error)

    def test_mismatched_actual_tag_never_publishes(self):
        committed, requests, error = self.build(["app","base"],"v2")
        self.assertFalse(committed.is_set())
        self.assertIsNotNone(error)
        self.assertFalse(list(self.root.glob("*.zip")))
        self.assertEqual(load_json(self.root/"components.json"), self.catalog)

    def test_matching_actual_tag_publishes(self):
        committed, requests, error = self.build(["app","base"])
        self.assertIsNone(error)
        self.assertTrue(committed.is_set())
        self.assertEqual(len(list(self.root.glob("*.zip"))),1)
