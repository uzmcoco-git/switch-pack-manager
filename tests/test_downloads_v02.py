"""Synthetic tests: no external network, credentials or real SD cards."""
import hashlib
import io
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import zipfile
import unittest
from email.message import Message
from unittest import mock
from urllib.error import HTTPError, URLError
from urllib.request import Request

from src import downloads, network
from src.downloads import DownloadError, DownloadCancelled, cache_stats, clear_cache, download_file

API_ASSET = "https://api.github.com/repos/owner/repo/releases/assets/123"
DIRECT = "https://example.invalid/file?fake_secret=DO_NOT_LOG"
DATA = b"sample verified bytes"
DIGEST = hashlib.sha256(DATA).hexdigest()


class Response(io.BytesIO):
    def __init__(self, data, url=DIRECT, length=None, *, status=200, encoding=None):
        super().__init__(data)
        self.url = url
        self.status = status
        self.headers = Message()
        if length is not None:
            self.headers["Content-Length"] = str(length)
        if encoding is not None:
            self.headers["Content-Encoding"] = encoding

    def geturl(self):
        return self.url


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.cache = self.root / "cache"
        self.dest = self.root / "file.bin"
        self.dest.write_bytes(b"old existing file")

    def fake(self, data=DATA, url=DIRECT, length=None, **kw):
        return Response(data, url, len(data) if length is None else length, **kw)

    def assertNoPartial(self):
        self.assertFalse(list(self.root.rglob(".download-part-*")))

    def test_stream_verify_progress_replaces_only_after_validation(self):
        progress = []
        with mock.patch.object(downloads, "open_https", return_value=self.fake()) as opened:
            r = download_file(DIRECT, self.dest, expected_digest="sha256:"+DIGEST,
                              expected_size=len(DATA), cache_dir=self.cache,
                              progress=lambda n,t: progress.append((n,t)), chunk_size=3)
        self.assertEqual(self.dest.read_bytes(), DATA)
        self.assertEqual((r.path,r.sha256,r.size,r.from_cache,r.verification),
                         (self.dest,DIGEST,len(DATA),False,"upstream-sha256"))
        self.assertEqual(progress[0], (0,len(DATA)))
        self.assertEqual(progress[-1], (len(DATA),len(DATA)))
        self.assertEqual(progress,sorted(progress))
        self.assertEqual(opened.call_count,1)
        self.assertNoPartial()

    def test_digest_dedup_and_rehash_on_every_hit(self):
        second = self.root / "two.bin"
        third = self.root / "three.bin"
        with mock.patch.object(downloads, "open_https", return_value=self.fake()) as opened:
            download_file(DIRECT,self.dest,expected_digest=DIGEST,cache_dir=self.cache)
            r = download_file("https://other.invalid/file",second,expected_digest=DIGEST,
                              expected_size=len(DATA),cache_dir=self.cache)
        self.assertTrue(r.from_cache)
        self.assertEqual(opened.call_count,1)
        self.assertEqual(second.read_bytes(),DATA)
        self.assertEqual(cache_stats(self.cache),{"files":1,"bytes":len(DATA)})
        blob = next(self.cache.glob("*.blob"))
        blob.write_bytes(b"x"*len(DATA))
        with mock.patch.object(downloads,"open_https",return_value=self.fake()) as opened:
            r = download_file(DIRECT,third,expected_digest=DIGEST,cache_dir=self.cache)
        self.assertFalse(r.from_cache)
        self.assertEqual(opened.call_count,1)
        self.assertEqual(blob.read_bytes(), DATA)

    def test_versioned_immutable_source_cache_local_fingerprint(self):
        second=self.root/"second.bin"
        def open_response(req,timeout):return self.fake(url=API_ASSET)
        with mock.patch.object(downloads,"open_https",side_effect=open_response) as opened:
            download_file(API_ASSET,self.dest,version="v1.2.0",cache_dir=self.cache,
                          expected_size=len(DATA))
            r=download_file(API_ASSET,second,version="v1.2.0",cache_dir=self.cache,
                            expected_size=len(DATA))
            self.assertTrue(r.from_cache)
            self.assertEqual(r.verification,"local-fingerprint")
            download_file(API_ASSET,second,version="v1.3.0",cache_dir=self.cache,
                          expected_size=len(DATA))
            self.assertEqual(opened.call_count,2)
        self.assertEqual(cache_stats(self.cache)["files"],1)
        for f in self.cache.glob("*.json"):
            self.assertNotIn(API_ASSET,f.read_text())
            self.assertNotIn("v1.",f.read_text())
        self.assertNoPartial()

    def test_direct_or_unversioned_digestless_never_reused(self):
        for url,version in ((DIRECT,"v1.2.0"),(API_ASSET,None),(API_ASSET,"latest")):
            with self.subTest(url=url,version=version):
                with mock.patch.object(downloads,"open_https",side_effect=lambda *_a,**_k:self.fake(url=url)) as opened:
                    for _ in range(2):
                        self.assertFalse(download_file(url,self.dest,version=version,
                                                      cache_dir=self.cache).from_cache)
                    self.assertEqual(opened.call_count,2)
        self.assertEqual(cache_stats(self.cache),{"files":0,"bytes":0})

    def test_force_skips_cache(self):
        with mock.patch.object(downloads,"open_https",side_effect=lambda *_a,**_k:self.fake()) as opened:
            download_file(DIRECT,self.dest,expected_digest=DIGEST,cache_dir=self.cache)
            r=download_file(DIRECT,self.dest,expected_digest=DIGEST,cache_dir=self.cache,force=True)
        self.assertFalse(r.from_cache)
        self.assertEqual(opened.call_count,2)

    def test_size_digest_failures_clean_partial_and_keep_destination(self):
        for kwargs,response in (
            ({"expected_size":len(DATA)+1},self.fake()),
            ({"expected_digest":"0"*64},self.fake()),
            ({},self.fake(length=len(DATA)+1)),
            ({},self.fake(length=len(DATA)-1)),
            ({},self.fake(encoding="gzip")),
        ):
            with self.subTest(kwargs=kwargs,headers=response.headers):
                with mock.patch.object(downloads,"open_https",return_value=response):
                    with self.assertRaises(DownloadError):
                        download_file(DIRECT,self.dest,cache_dir=self.cache,**kwargs)
                self.assertEqual(self.dest.read_bytes(),b"old existing file")
                self.assertNoPartial()
        self.assertEqual(cache_stats(self.cache),{"files":0,"bytes":0})

    def test_cancel_mid_transfer_preserves_destination_and_no_partials(self):
        event=threading.Event()
        def progress(done,total):
            if done>0:event.set()
        with mock.patch.object(downloads,"open_https",return_value=self.fake()):
            with self.assertRaises(DownloadCancelled):
                download_file(DIRECT,self.dest,expected_digest=DIGEST,cache_dir=self.cache,
                              cancel=event,progress=progress,chunk_size=4,retries=3)
        self.assertEqual(self.dest.read_bytes(),b"old existing file")
        self.assertEqual(cache_stats(self.cache),{"files":0,"bytes":0})
        self.assertNoPartial()

    def test_cancel_before_network_and_during_cache_read(self):
        event=threading.Event()
        event.set()
        with mock.patch.object(downloads,"open_https") as opened:
            with self.assertRaises(DownloadCancelled):
                download_file(DIRECT,self.dest,cancel=event)
            opened.assert_not_called()
        with mock.patch.object(downloads,"open_https",return_value=self.fake()):
            download_file(DIRECT,self.dest,expected_digest=DIGEST,cache_dir=self.cache)
        other=self.root/"other.bin"
        other.write_bytes(b"old")
        event.clear()
        with mock.patch.object(downloads,"open_https") as opened:
            with self.assertRaises(DownloadCancelled):
                download_file(DIRECT,other,expected_digest=DIGEST,cache_dir=self.cache,
                              cancel=event,chunk_size=4,progress=lambda n,t:event.set() if n else None)
            opened.assert_not_called()
        self.assertEqual(other.read_bytes(),b"old")
        self.assertNoPartial()

    def test_unknown_length_and_progress(self):
        progress=[]
        response=Response(DATA,length=None)
        with mock.patch.object(downloads,"open_https",return_value=response):
            r=download_file(DIRECT,self.dest,progress=lambda n,t:progress.append((n,t)),chunk_size=5)
        self.assertEqual(r.verification,"local-fingerprint")
        self.assertEqual(progress[0],(0,None))
        self.assertEqual(progress[-1],(len(DATA),None))

    def test_clear_requires_confirm_and_preserves_unrelated_and_saved_files(self):
        with mock.patch.object(downloads,"open_https",return_value=self.fake()):
            download_file(DIRECT,self.dest,cache_dir=self.cache,expected_digest=DIGEST)
        unrelated=self.cache/"user-pack.zip"
        unrelated.write_bytes(b"keep")
        outside = self.root/"outside"
        outside.write_bytes(b"keep")
        link=self.cache/("sha256-"+"a"*64+".blob")
        link.symlink_to(outside)
        with self.assertRaisesRegex(DownloadError,"confirmation"):
            clear_cache(self.cache)
        self.assertEqual(clear_cache(self.cache,confirmed=True),{"files":1,"bytes":len(DATA)})
        self.assertEqual(cache_stats(self.cache),{"files":0,"bytes":0})
        self.assertEqual(unrelated.read_bytes(),b"keep")
        self.assertEqual(outside.read_bytes(),b"keep")
        self.assertTrue(link.is_symlink())
        self.assertEqual(self.dest.read_bytes(),DATA)

    def test_refuse_symlink_destination_and_cache(self):
        outside=self.root/"outside"
        outside.write_bytes(b"secret")
        link=self.root/"link"
        link.symlink_to(outside)
        cache_link=self.root/"cache-link"
        cache_link.symlink_to(self.root,target_is_directory=True)
        with mock.patch.object(downloads,"open_https") as opened:
            for dest,cache in ((link,None),(self.dest,cache_link)):
                with self.assertRaises(DownloadError):
                    download_file(DIRECT,dest,cache_dir=cache)
            opened.assert_not_called()
        self.assertEqual(outside.read_bytes(),b"secret")

    def test_error_does_not_disclose_url_or_exception_secret(self):
        failure=URLError("contains PAT_SECRET")
        with mock.patch.object(downloads,"open_https",side_effect=failure):
            with self.assertRaises(DownloadError) as err:
                download_file(DIRECT,self.dest)
        self.assertNotIn("PAT_SECRET",str(err.exception))
        self.assertNotIn("DO_NOT_LOG",str(err.exception))
        self.assertNoPartial()

    def test_transient_retry_and_no_retry_on_digest_mismatch(self):
        with mock.patch.object(downloads,"open_https",side_effect=[URLError("fake"),self.fake()]) as opened, mock.patch.object(downloads.time,"sleep"):
            download_file(DIRECT,self.dest,retries=1)
        self.assertEqual(opened.call_count,2)
        with mock.patch.object(downloads,"open_https",side_effect=lambda *_a,**_k:self.fake()) as opened:
            with self.assertRaisesRegex(DownloadError,"SHA-256 mismatch"):
                download_file(DIRECT,self.dest,expected_digest="0"*64,retries=3)
        self.assertEqual(opened.call_count,1)

    def test_invalid_digest_and_size_rejected_before_network(self):
        with mock.patch.object(downloads,"open_https") as opened:
            for kw in ({"expected_digest":"sha512:123"},{"expected_size":-1},{"expected_size":True}):
                with self.assertRaises(DownloadError):
                    download_file(DIRECT,self.dest,**kw)
            opened.assert_not_called()


class NetworkTests(unittest.TestCase):
    def test_initial_credentials_only_github_api(self):
        token={"Authorization":"Bearer TEST_SECRET","Cookie":"TEST_COOKIE","X-Api-Key":"TEST_KEY"}
        with mock.patch.object(network,"build_opener") as builder:
            opener=builder.return_value
            network.open_https(Request("https://github.com/owner/repo",headers=token),10)
            sent=opener.open.call_args.args[0]
            self.assertFalse(any(h.lower() in {"authorization","cookie","x-api-key"} for h,_ in sent.header_items()))
            network.open_https(Request(API_ASSET,headers=token),10)
            sent=opener.open.call_args.args[0]
            self.assertEqual(sent.get_header("Authorization"),"Bearer TEST_SECRET")
            self.assertIsNone(sent.get_header("Cookie"))
            self.assertIsNone(sent.get_header("X-api-key"))

    def test_redirect_strips_all_non_allowlisted_headers(self):
        r=Request(API_ASSET,headers={"Authorization":"Bearer TEST_SECRET","X-Custom-Secret":"test",
                                      "User-Agent":"Agent","Accept":"application/octet-stream"})
        d=network.SafeRedirect().redirect_request(r,None,302,"Found",{},"https://objects.githubusercontent.com/blob")
        names={n.lower() for n,_ in d.header_items()}
        self.assertNotIn("authorization",names)
        self.assertNotIn("x-custom-secret",names)
        self.assertIn("accept",names)
        self.assertIn("user-agent",names)
        with self.assertRaises(ValueError):
            network.SafeRedirect().redirect_request(r,None,302,"Found",{},"http://insecure.invalid")

    def test_same_origin_keeps_api_auth_and_explicit_default_port(self):
        r=Request(API_ASSET,headers={"Authorization":"Bearer TEST_SECRET"})
        d=network.SafeRedirect().redirect_request(r,None,302,"Found",{},"https://api.github.com:443/new")
        self.assertEqual(d.get_header("Authorization"),"Bearer TEST_SECRET")


class UpdateTests(unittest.TestCase):
    def response(self, req, items, url=None):
        return Response(json.dumps(items).encode(),url or req.full_url)

    def test_select_highest_published_semver_including_prerelease(self):
        items=[{"tag_name":"v0.1.0","draft":False,"prerelease":True},
               {"tag_name":"v0.9.0","draft":True,"prerelease":True},
               {"tag_name":"v0.3.0-rc.2","draft":False,"prerelease":True,"html_url":"https://evil.invalid"},
               {"tag_name":"v0.3.0-rc.10","draft":False,"prerelease":True}]
        with mock.patch.object(downloads,"open_https",side_effect=lambda req,timeout:self.response(req,items)) as opened:
            r=downloads.check_app_update("0.2.0")
        self.assertEqual(r["latest_version"],"v0.3.0-rc.10")
        self.assertTrue(r["update_available"])
        self.assertTrue(r["prerelease"])
        self.assertEqual(r["url"],"https://github.com/uzmcoco-git/switch-pack-manager/releases/tag/v0.3.0-rc.10")
        self.assertEqual(opened.call_count,1)
        self.assertEqual(opened.call_args.args[0].get_method(),"GET")

    def test_does_not_downgrade_and_rejects_foreign_endpoint(self):
        items=[{"tag_name":"v0.2.0","draft":False,"prerelease":True}]
        with mock.patch.object(downloads,"open_https",side_effect=lambda req,timeout:self.response(req,items)):
            self.assertFalse(downloads.check_app_update("0.3.0")["update_available"])
        with mock.patch.object(downloads,"open_https",side_effect=lambda req,timeout:self.response(req,items,"https://evil.invalid")):
            with self.assertRaisesRegex(DownloadError,"unexpected response"):
                downloads.check_app_update("0.3.0")

    def test_release_metadata_error_sanitized(self):
        exc=HTTPError("https://api.github.com/private?PAT_SECRET",403,"PAT_SECRET",None,None)
        with mock.patch.object(downloads,"open_https",side_effect=exc):
            with self.assertRaisesRegex(DownloadError,"HTTP 403") as err:
                downloads.check_app_update("0.1.0")
        self.assertNotIn("PAT_SECRET",str(err.exception))


class BuilderIntegrationTests(unittest.TestCase):
    def setUp(self):
        try:
            from src.builder import PackBuilder
        except ModuleNotFoundError as exc:
            self.skipTest(f"GUI dependency unavailable: {exc.name}")
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.builder=object.__new__(PackBuilder)
        self.component={"name":"Test component","category":"Tool","source_type":"github_release",
                        "repo":"owner/repo","asset_patterns":[{"pattern":"*.zip","processing_steps":[]}],
                        "asset_info":{"version":"v1.2.0"}}
        self.builder.gui=SimpleNamespace(github_token="",last_build_data={},VERSION="0.2.0",
            components_data={"test":self.component},manual_versions={},MANIFEST_FILE=self.root/"manifest.json",
            post_ui=mock.Mock())
        self.log=[]

    def test_builder_passes_verified_release_metadata_and_cancellation(self):
        meta={"tag_name":"v1.2.0","assets":[{"name":"test.zip","url":API_ASSET,
                  "browser_download_url":"https://github.com/owner/repo/releases/download/v1.2.0/test.zip",
                  "size":len(DATA),"digest":"sha256:"+DIGEST}]}
        event=threading.Event()
        def fake(url,path,log,**kwargs):
            path.write_bytes(DATA)
            self.assertEqual(url,API_ASSET)
            self.assertEqual(kwargs["expected_size"],len(DATA))
            self.assertEqual(kwargs["expected_digest"],"sha256:"+DIGEST)
            self.assertEqual(kwargs["version"],"v1.2.0")
            self.assertIs(kwargs["cancel"],event)
            return downloads.DownloadResult(path,len(DATA),DIGEST,False,"upstream-sha256")
        with mock.patch("src.builder.open_https",return_value=Response(json.dumps(meta).encode(),API_ASSET)), \
             mock.patch.object(self.builder,"_download_file_with_progress",side_effect=fake):
            path=self.builder._download_asset(self.component,self.root,self.log.append,
                                              pattern="*.zip",version="v1.2.0",cancel=event)
        self.assertEqual(path.read_bytes(),DATA)

    def test_builder_cancellation_propagates_before_processing_or_final_zip(self):
        event=threading.Event()
        def cancel_download(*args,**kwargs):
            event.set()
            return self.root/"unused.zip"
        with mock.patch.object(self.builder,"_download_asset",side_effect=cancel_download), \
             mock.patch.object(self.builder,"_process_asset") as process:
            with self.assertRaises(DownloadCancelled):
                self.builder._worker_build_pack(["test"],self.root/"requested.zip",
                    None,None,None,None,cancel_event=event)
            process.assert_not_called()
        self.assertFalse(list(self.root.glob("*.zip")))
        self.assertFalse((self.root/"manifest.json").exists())

    def test_builder_cancellation_at_zip_verification_deletes_created_archive(self):
        event=threading.Event()
        committed=threading.Event()
        original_testzip=zipfile.ZipFile.testzip
        def make_file(asset,component,staging,log,**kwargs):
            output=staging/"file.txt"
            output.write_bytes(DATA)
            return [output]
        def cancel_at_verify(archive):
            result=original_testzip(archive)
            event.set()
            return result
        def downloaded(*args, **kwargs):
            kwargs["resolution"]["tag"] = "v1"
            kwargs["provenance"].append({"filename":"fixture","size":len(DATA),"sha256":DIGEST,
                                         "verification":"local-sha256","from_cache":False})
            return self.root/"fixture"
        with mock.patch.object(self.builder,"_download_asset",side_effect=downloaded), \
             mock.patch.object(self.builder,"_process_asset",side_effect=make_file), \
             mock.patch.object(zipfile.ZipFile,"testzip",cancel_at_verify):
            with self.assertRaises(DownloadCancelled):
                self.builder._worker_build_pack(["test"],self.root/"requested.zip",
                    None,None,None,None,cancel_event=event,committed=committed,
                    commit_lock=threading.Lock())
        self.assertFalse(committed.is_set())
        self.assertFalse(list(self.root.glob("*.zip")))
        self.assertFalse((self.root/"manifest.json").exists())

    def test_builder_direct_source_query_not_exported(self):
        d={"source_type":"direct_url","repo":DIRECT}
        self.assertEqual(self.builder._public_source(d),"https://example.invalid/file")


if __name__ == "__main__":
    unittest.main()
