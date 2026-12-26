import copy
import hashlib
import json
import threading
import unittest
from unittest import mock
import zipfile

import test_build_provenance_v021 as fixture
from src.package_lock import LOCK, read_lock, parse_lock, recipe_snapshot, assert_recipe, make_lock
from src.safety import SafetyError, CardBackup, component_files
from src.operations import preview_install
from src import downloads


class PackageLockTests(unittest.TestCase):
    def setUp(self):
        case = fixture.BuildProvenanceTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.case = case

    def original(self):
        self.assertTrue(self.case.build().is_set())
        pack = next(self.case.root.glob("*.zip"))
        return pack, read_lock(pack)

    def replay(self, lock, *, downloader=None, processor=None):
        c = self.case
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps(c.release).encode()
        committed = threading.Event()
        with mock.patch("src.builder.open_https", return_value=response) as request, \
             mock.patch.object(c.builder,"_download_file_with_progress",side_effect=downloader or c.download), \
             mock.patch.object(c.builder,"_process_asset",side_effect=processor or c.process):
            c.builder._worker_build_pack(["app"],c.root/"requested.zip",None,
                c.widget,c.widget,c.widget,committed=committed,commit_lock=threading.Lock(),
                lock_snapshot=lock)
            self.assertEqual(request.call_count,1)
            self.assertIn("/tags/vActual", request.call_args.args[0].full_url)
        return committed.is_set()

    def test_replay_exact_tag_assets_hash(self):
        c = self.case
        original, lock = self.original()
        c.builder.gui.manual_versions = {"app":"unrelated-manual-version"}
        def download(url,path,log,**kwargs):
            expected = next(a for a in lock["components"]["app"]["assets"] if a["filename"] == path.name)
            self.assertEqual(kwargs["expected_size"], expected["size"])
            self.assertEqual(kwargs["expected_digest"], "sha256:"+expected["sha256"])
            self.assertTrue(kwargs["digest_from_lock"])
            return c.download(url,path,log,**kwargs)
        self.assertTrue(self.replay(lock, downloader=download))
        packs = sorted(c.root.glob("*.zip"))
        self.assertEqual(len(packs),2)
        for pack in packs:
            self.assertEqual(read_lock(pack),lock)
        self.assertEqual(lock["components"]["app"]["assets"][0]["address"],
                         "https://github.com/owner/repo/releases/download/vActual/a.zip")

    def test_wrong_bytes_rejected(self):
        c = self.case
        original, lock = self.original()
        def wrong(url,path,log,**kwargs):
            path.write_bytes(b"z")
            return downloads.DownloadResult(path,1,hashlib.sha256(b"z").hexdigest(),False,"local-sha256")
        self.assertFalse(self.replay(lock, downloader=wrong))
        self.assertEqual(list(c.root.glob("*.zip")), [original])

    def test_payload_drift_no_output(self):
        c = self.case
        original, lock = self.original()
        def drift(*a, **kw):
            files = c.process(*a,**kw)
            files[0].write_bytes(b"changed")
            return files
        with self.assertRaises(SafetyError):
            self.replay(lock,processor=drift)
        self.assertEqual(list(c.root.glob("*.zip")), [original])

    def test_recipe_drift_and_untrusted_address_rejected_pre_download(self):
        c = self.case
        _, lock = self.original()
        bad = copy.deepcopy(lock)
        bad["components"]["app"]["assets"][0]["address"] = "https://evil.invalid/a.zip"
        recipes = recipe_snapshot(c.original,["app"])
        with self.assertRaises(SafetyError):
            assert_recipe(bad,c.original,["app"],recipes)
        with self.assertRaises(SafetyError):
            assert_recipe(lock,c.original,["app","unrelated"],recipes)
        changed = copy.deepcopy(c.original)
        changed["app"]["asset_patterns"][0]["pattern"] = "*.zip"
        with self.assertRaises(SafetyError):
            assert_recipe(lock,changed,["app"],recipe_snapshot(changed,["app"]))

    def test_extra_bytes_change_recipe(self):
        c = self.case
        catalog = copy.deepcopy(c.original)
        source = "assets/component_extras/app/fixture"
        path = c.root/source
        path.parent.mkdir(parents=True)
        path.write_bytes(b"one")
        catalog["app"]["component_extras"] = [{"source":source,"target":"switch/f","enabled":True}]
        first = recipe_snapshot(catalog,["app"])
        path.write_bytes(b"two")
        self.assertNotEqual(first,recipe_snapshot(catalog,["app"]))

    def test_zip_only_lock_and_reserved_metadata(self):
        c = self.case
        pack, lock = self.original()
        card = c.root/"card"
        card.mkdir()
        (card/LOCK).write_text("legacy")
        # Old report files are no longer managed, removed or taken into the automatic backup.
        old_reports = [card/"HATS_VERSION.txt", card/"HATS-2025-01-01.txt"]
        for report in old_reports:
            report.write_text("existing user file")
        storage = c.root/"backup"
        plan = preview_install(card,pack,backup_storage=storage,require_mount=False)
        self.assertTrue(plan["can_install"])
        self.assertNotIn(LOCK,[row["path"] for row in plan["added"]])
        self.assertIn(LOCK,[row["path"] for row in plan["removed"]])
        self.assertTrue(all(report.name not in [row["path"] for row in plan["removed"]] for report in old_reports))
        store = CardBackup(card,storage,require_mount=False)
        saved = store.install(pack)
        self.assertFalse((card/LOCK).exists())
        for report in old_reports:
            self.assertEqual(report.read_text(), "existing user file")
            self.assertNotIn(report.name, store.metadata(saved)["paths"])
        store.restore(saved)
        self.assertEqual((card/LOCK).read_text(),"legacy")
        with self.assertRaises(SafetyError):
            component_files({"files":[LOCK]})

    def test_direct_address_does_not_export_secret_and_replay_hash_pinned(self):
        c = self.case
        catalog = {"app":{"source_type":"direct_url","repo":"https://example.invalid/private-token/app.nro?secret=key#frag",
                          "asset_patterns":[{"pattern":"not_applicable","processing_steps":[]}]}}
        digest = hashlib.sha256(b"x").hexdigest()
        manifest = {"content_sha256":digest,"components":{"app":{"version":None,"assets":[
            {"filename":"app.nro","size":1,"sha256":digest}]}}}
        lock = make_lock(manifest,["app"],recipe_snapshot(catalog,["app"]),catalog)
        self.assertEqual(lock["components"]["app"]["assets"][0]["address"],"https://example.invalid")
        raw = json.dumps(lock)
        self.assertNotIn("private-token", raw)
        self.assertNotIn("secret", raw)
        def download(url,path,log,**kwargs):
            self.assertEqual(url,catalog["app"]["repo"])
            self.assertEqual(kwargs["expected_digest"],"sha256:"+digest)
            path.write_bytes(b"x")
            return downloads.DownloadResult(path,1,digest,False,"upstream-sha256")
        metadata = []
        with mock.patch.object(c.builder,"_download_file_with_progress",side_effect=download):
            c.builder._download_asset(catalog["app"],c.root,c.widget,provenance=metadata,
                                      locked_asset=lock["components"]["app"]["assets"][0])
        self.assertEqual(metadata[0]["verification"],"locked-sha256")

    def test_lock_reader_strict(self):
        with self.assertRaises(SafetyError):
            parse_lock(b'{"schema":1,"schema":1}')
        with self.assertRaises(SafetyError):
            parse_lock(b" "*(8*1024*1024+1))


if __name__ == "__main__":
    unittest.main()
