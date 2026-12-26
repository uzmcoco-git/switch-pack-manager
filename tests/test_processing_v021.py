import json
import tempfile
import unittest
from pathlib import Path
import zipfile

from src.builder import PackBuilder
from src.processing import ACTIONS, validate_step
from src.safety import SafetyError


class ProcessingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.stage = self.root / 'staging'
        self.stage.mkdir()
        self.asset = self.root / 'app.nro'
        self.asset.write_bytes(b'fixture')
        self.builder = PackBuilder.__new__(PackBuilder)

    def tearDown(self):
        self.temp.cleanup()

    def archive(self, entries):
        path = self.root / 'fixture.zip'
        with zipfile.ZipFile(path, 'w') as archive:
            for name, content in entries.items():
                archive.writestr(name, content)
        return path

    def apply(self, steps, asset=None):
        return [p.relative_to(self.stage).as_posix() for p in self.builder._process_asset(
            asset or self.asset, {}, self.stage, lambda _: None, steps)]

    def test_all_catalog_steps_are_supported(self):
        root = Path(__file__).resolve().parents[1]
        catalog = json.loads((root / 'components.json').read_text())
        for c in catalog.values():
            for asset in c['asset_patterns']:
                for step in asset['processing_steps']:
                    with self.subTest(step=step):
                        self.assertIn(step['action'], ACTIONS)
                        validate_step(step)

    def test_every_step_validated_before_mutation(self):
        with self.assertRaises(SafetyError):
            self.apply([{'action':'copy_file','target_path':'switch'}, {'action':'unknown'}])
        self.assertEqual(list(self.stage.iterdir()), [])
        for step in (
            {'action':'copy_file'}, {'action':'copy_file','target_path':'../escape'},
            {'action':'copy_file','target_path':'Nintendo'}, {'action':'delete_file','path':'/'},
            {'action':'find_and_rename','source_file_pattern':'*.nro','target_filename':'../x'},
            {'action':'copy_file','target_path':'switch/*'},
            {'action':'find_and_copy','source_file_pattern':'../x'},
            {'action':'delete_file','path':'manifest.json'},
        ):
            with self.subTest(step=step), self.assertRaises(SafetyError):
                self.apply([step])

    def test_copy_and_auto_folder_conflict(self):
        self.assertEqual(self.apply([{'action':'copy_file','target_path':'switch'}]), ['switch/app.nro'])
        self.assertEqual(self.apply([{'action':'copy_file_to_auto_folder','target_path':'switch'}]), ['switch/app/app.nro'])
        self.assertEqual(self.apply([{'action':'copy_file','target_path':'switch'}]), ['switch/app.nro'])
        self.asset.write_bytes(b'new')
        with self.assertRaises(SafetyError):
            self.apply([{'action':'copy_file','target_path':'switch'}])
        self.assertEqual((self.stage/'switch/app.nro').read_bytes(), b'fixture')
        with self.assertRaises(SafetyError):
            self.apply([{'action':'copy_file','target_path':'Switch'}])

    def test_archive_extract_and_optional_cleanup(self):
        arc = self.archive({'switch/demo.nro':b'a', 'README.md':b'comment', 'docs/README.md':b'keep'})
        files = self.apply([{'action':'unzip_to_root'}, {'action':'delete_file','path':'/README.md'},
                            {'action':'delete_file','path':'/not-present.txt'}], arc)
        self.assertEqual(set(files), {'switch/demo.nro','docs/README.md'})
        self.assertEqual((self.stage/'docs/README.md').read_bytes(), b'keep')
        self.assertFalse((self.stage/'README.md').exists())
        self.assertEqual(set(self.apply([{'action':'unzip_to_path','target_path':'nested'}],arc)),
                         {'nested/switch/demo.nro','nested/README.md','nested/docs/README.md'})

    def test_find_copy_rename_and_ambiguity(self):
        arc = self.archive({'a/demo.nro':b'one','b/second.nro':b'two'})
        self.assertEqual(set(self.apply([{'action':'find_and_copy','source_file_pattern':'*.nro','target_path':'switch'}],arc)),
                         {'switch/demo.nro','switch/second.nro'})
        with self.assertRaises(SafetyError):
            self.apply([{'action':'find_and_rename','source_file_pattern':'*.nro','target_filename':'new.nro'}])
        self.assertEqual(set(self.apply([{'action':'find_and_rename','source_file_pattern':'demo.nro','target_filename':'new.nro','target_path':'switch'}])), {'switch/new.nro'})
        self.assertFalse((self.stage/'switch/demo.nro').exists())

    def test_subfolder_missing_or_ambiguous_refused(self):
        arc = self.archive({'foo-v1/path/a':b'a','foo-v2/path/b':b'b'})
        for folder in ('missing','foo-*/path'):
            with self.subTest(folder=folder), self.assertRaises(SafetyError):
                self.apply([{'action':'unzip_subfolder_to_path','subfolder_name':folder}],arc)
        self.assertEqual(list(self.stage.iterdir()), [])
        self.assertEqual(self.apply([{'action':'unzip_subfolder_to_path','subfolder_name':'foo-v1/path','target_path':'themes'}],arc),['themes/a'])

    def test_conflicting_archive_preflight_preserves_existing_files(self):
        (self.stage/'a').write_bytes(b'original')
        arc = self.archive({'b':b'new', 'a':b'different'})
        with self.assertRaises(SafetyError):
            self.apply([{'action':'unzip_to_root'}],arc)
        self.assertFalse((self.stage/'b').exists())
        self.assertEqual((self.stage/'a').read_bytes(), b'original')

    def test_archive_reserved_and_symlink_refused(self):
        arc = self.archive({'component_version.txt': b'spoof'})
        with self.assertRaises(SafetyError):
            self.apply([{'action':'unzip_to_root'}],arc)
        external = self.root/'external'; external.mkdir()
        (self.stage/'switch').symlink_to(external, target_is_directory=True)
        with self.assertRaises(SafetyError):
            self.apply([{'action':'copy_file','target_path':'switch'}])
        self.assertEqual(list(external.iterdir()), [])

    def test_copy_file_as(self):
        self.assertEqual(self.apply([{'action':'copy_file_as','target_path':'switch','target_filename':'renamed.nro'}]), ['switch/renamed.nro'])
        self.assertEqual((self.stage/'switch/renamed.nro').read_bytes(), b'fixture')
        self.assertFalse((self.stage/'switch/app.nro').exists())
        with self.assertRaises(SafetyError):
            self.apply([{'action':'copy_file_as','target_path':'switch','target_filename':'../escape.nro'}])

    def test_copy_folder_preserves_nested_paths(self):
        self.apply([{'action':'copy_file','target_path':'source/nested'}])
        self.assertEqual(self.apply([{'action':'copy_folder','source_path':'source','target_path':'folder-copy'}]), ['folder-copy/nested/app.nro'])
        self.assertEqual((self.stage/'source/nested/app.nro').read_bytes(), b'fixture')
        self.assertEqual((self.stage/'folder-copy/nested/app.nro').read_bytes(), b'fixture')
        for source, target in [('missing','dest'), ('source','source/nested/copy'), ('source','../escape'), ('source/nested/app.nro','dest')]:
            with self.subTest(source=source, target=target), self.assertRaises(SafetyError):
                self.apply([{'action':'copy_folder','source_path':source,'target_path':target}])

    def test_move_file_and_directory_and_reject_existing(self):
        self.apply([{'action':'copy_file','target_path':'source/sub'}])
        self.assertEqual(self.apply([{'action':'move_path','source_path':'source/sub/app.nro','target_path':'source/sub/renamed.nro'}]), ['source/sub/renamed.nro'])
        self.assertFalse((self.stage/'source/sub/app.nro').exists())
        self.assertEqual(self.apply([{'action':'move_path','source_path':'source','target_path':'moved'}]), ['moved/sub/renamed.nro'])
        self.assertFalse((self.stage/'source').exists())
        self.apply([{'action':'copy_file','target_path':'destination'}])
        with self.assertRaises(SafetyError):
            self.apply([{'action':'move_path','source_path':'moved','target_path':'destination'}])
        self.assertTrue((self.stage/'moved/sub/renamed.nro').is_file())

    def test_exclusions_are_asset_scoped_before_extraction(self):
        (self.stage/'README.md').write_bytes(b'previous asset')
        arc = self.archive({'README.md':b'ignore', 'docs/nested/help.txt':b'ignore',
                            'manifest.json':b'not manager manifest', 'switch/app.nro':b'keep'})
        steps = [{'action':'unzip_to_root'}, {'action':'exclude_files','path':'*.md'},
                 {'action':'exclude_files','path':'docs'}, {'action':'exclude_files','path':'/manifest.json'}]
        self.assertEqual(self.apply(steps, arc), ['switch/app.nro'])
        self.assertEqual((self.stage/'README.md').read_bytes(), b'previous asset')
        self.assertFalse((self.stage/'docs').exists())
        self.assertFalse((self.stage/'manifest.json').exists())
        with self.assertRaises(SafetyError):
            self.apply([{'action':'exclude_files','path':'../outside'},{'action':'unzip_to_root'}],arc)
        with self.assertRaises(SafetyError):
            self.apply([{'action':'exclude_files','path':'*.nro'},{'action':'copy_file','target_path':'switch'}])

    def test_exclusion_used_with_archive_subfolder(self):
        arc = self.archive({'bundle/app.nro':b'yes','bundle/doc/readme.txt':b'no'})
        self.assertEqual(self.apply([{'action':'exclude_files','path':'bundle/doc'},
                 {'action':'unzip_subfolder_to_path','subfolder_name':'bundle','target_path':'switch'}],arc),['switch/app.nro'])
