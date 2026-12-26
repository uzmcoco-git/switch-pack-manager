import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import tkinter as tk

from src.runtime import prepare_data

ROOT = Path(__file__).resolve().parents[1]


class GuiSmoke(unittest.TestCase):
    def test_gui_modules_import(self):
        import switch_pack_manager
        from src.builder import PackBuilder
        from src.editor import ComponentEditor
        from src.manager import PackManager
        from src.extra import PostProcessor
        self.assertEqual(switch_pack_manager.APP_NAME, "Switch Pack Manager")
        self.assertTrue(all((PackBuilder, ComponentEditor, PackManager, PostProcessor)))

    def test_locale_does_not_translate_component_identifiers(self):
        from src.i18n import tr, set_language
        try:
            set_language("tr")
            self.assertEqual(tr("Pack Builder"), "Paket Oluşturucu")
            self.assertEqual(tr("Select All"), "Tümünü Seç")
            self.assertEqual(tr("github_release"), "github_release")
            self.assertEqual(tr("Firmware Pack"), "Firmware Paketi")
        finally:
            set_language("en")

    def test_widget_commands_use_stable_names_in_both_languages(self):
        from src.i18n import set_language
        from src.builder import PackBuilder
        from src.editor import ComponentEditor
        from src.manager import PackManager
        class Widget:
            def __init__(self): self.command = None
            def config(self, **kw): self.command = kw.get("command")
            configure = config
            def bind(self, *args, **kwargs): pass
            def trace_add(self, *args): pass
        class FakeGUI:
            def __init__(self): self.widgets = {}
            def __getattr__(self,name):
                if name not in self.widgets: self.widgets[name]=Widget()
                return self.widgets[name]
        try:
            set_language("tr")
            gui=FakeGUI()
            # Builder and Manager can bind without needing a display.
            builder=PackBuilder(gui)
            manager=PackManager(gui)
            self.assertEqual(gui.builder_build_pack_button.command,builder.build_pack)
            self.assertEqual(gui.preview_install_btn.command,manager.manager_compare_pack)
            self.assertEqual(gui.firmware_download_btn.command,manager.download_latest_firmware)
            self.assertEqual(gui.manager_backup_btn.command,manager.manager_backup_card)
            # Actual widget assignment names are checked against the source.
            import ast
            source=ast.parse((ROOT/"switch_pack_manager.py").read_text())
            attrs={n.attr for n in ast.walk(source) if isinstance(n,ast.Attribute) and isinstance(n.ctx,ast.Store) and isinstance(n.value,ast.Name) and n.value.id=="self"}
            self.assertFalse(set(gui.widgets)-attrs)
        finally:
            set_language("en")

    def test_firmware_completion_does_not_select_as_installable_pack(self):
        from src.manager import PackManager
        manager=PackManager.__new__(PackManager)
        manager.gui=mock.Mock()
        manager.latest_release_info=manager.latest_firmware_info=None
        manager.download_complete("/tmp/fixture-fw.zip",None,False,"firmware")
        manager.gui.pack_path.set.assert_not_called()
        manager.gui.show_custom_info.assert_called_once()

    @unittest.skipUnless(os.environ.get("DISPLAY") or os.environ.get("SWITCH_PACK_MANAGER_GUI_SMOKE"),
                         "No graphical display available")
    def test_four_tabs_in_real_tk(self):
        # ttkbootstrap caches a process-wide Style. Destroying one Tk root and
        # creating another in the same interpreter can reuse invalid layouts.
        # A language change in the application restarts it, so test each locale
        # in a fresh interpreter as well.
        lang = os.environ.get("SWITCH_PACK_MANAGER_SMOKE_LANGUAGE")
        labels_by_language = {
            "en": ["Pack Builder", "Component Editor", "Manager", "Extra Config"],
            "tr": ["Paket Oluşturucu", "Bileşen Düzenleyici", "Yönetici", "Ek Yapılandırma"],
        }
        if lang is None:
            for locale in labels_by_language:
                with self.subTest(language=locale):
                    result = subprocess.run(
                        [sys.executable, "-m", "unittest", "discover", "-s", "tests",
                         "-p", "test_gui_smoke.py", "-k", "test_four_tabs_in_real_tk", "-v"],
                        cwd=ROOT, env={**os.environ, "SWITCH_PACK_MANAGER_SMOKE_LANGUAGE": locale},
                        capture_output=True, text=True, timeout=90,
                    )
                    output = result.stdout + result.stderr
                    self.assertEqual(result.returncode, 0, output)
                    self.assertIn("Ran 1 test", output)
                    self.assertNotIn("skipped", output)
            return
        self.assertIn(lang, labels_by_language)
        import ttkbootstrap as ttk
        import switch_pack_manager
        from src.manager import PackManager
        from src.safety import write_json
        from src.i18n import set_language, tr
        from src.processing import ACTIONS
        previous = Path.cwd()
        with tempfile.TemporaryDirectory() as temp, mock.patch.dict(os.environ, {"SWITCH_PACK_MANAGER_DATA_DIR":temp}), \
                mock.patch.object(PackManager, "check_latest_release"), \
                mock.patch.object(PackManager, "check_latest_firmware"), \
                mock.patch.object(switch_pack_manager, "load_token", return_value=""):
            try:
                os.chdir(prepare_data(ROOT))
                root = None
                try:
                    write_json(Path.cwd()/"config.json",{"language":lang})
                    root = ttk.Window(themename="darkly")
                    app = switch_pack_manager.SwitchPackManagerGUI(root)
                    root.update_idletasks()
                    self.assertEqual([app.notebook.tab(t,"text") for t in app.notebook.tabs()],labels_by_language[lang])
                    self.assertEqual(len(app.components_data),35)
                    self.assertTrue(all(x in app.presets_data for x in ("Minimal","Standard","Custom")))
                    for button in (app.builder_build_pack_button, app.editor_save_changes_button,app.preview_install_btn,app.firmware_download_btn, app.builder_load_lock_button, app.builder_clear_lock_button, app.builder_preflight_button, app.verify_package_btn):
                        self.assertTrue(button.cget("command"))
                    self.assertEqual(app.builder_load_lock_button.cget("text"), tr("Load Package Lock"))
                    self.assertEqual(app.builder_clear_lock_button.cget("text"), tr("Clear Package Lock"))
                    self.assertEqual(app.builder_preflight_button.cget("text"), tr("Preflight Check"))
                    self.assertEqual(app.verify_package_btn.cget("text"), tr("Verify Package"))
                    app.pack_path.set("fixture.zip")
                    app.manager.update_install_button_state()
                    self.assertFalse(app.verify_package_btn.instate(["disabled"]))
                    self.assertTrue(app.install_btn.instate(["disabled"]))
                    app.pack_path.set("")
                    app.manager.update_install_button_state()
                    previous_windows = set(root.winfo_children())
                    app.builder.show_preflight()
                    root.update_idletasks()
                    preflight_dialogs = [w for w in root.winfo_children() if w not in previous_windows and isinstance(w, tk.Toplevel)]
                    self.assertEqual(len(preflight_dialogs), 1)
                    self.assertEqual(preflight_dialogs[0].title(), tr("Preflight Check"))
                    preflight_dialogs[0].destroy()
                    owner, dep = list(app.components_data)[:2]
                    app.editor.load_component_to_form(owner)
                    app.editor_requires.insert(0, dep)
                    app.editor_compatible_versions.insert("1.0", '{"' + dep + '": ["v1"]}')
                    edited = app.editor._read_dependency_rules({})
                    self.assertEqual(edited, {"requires": [dep], "compatible_versions": {dep: ["v1"]}})
                    app.editor.clear_form()
                    old_selection = app.builder_list.selection()
                    manual = {owner: "vManual"}
                    app.manual_versions = manual.copy()
                    locked = {"order": [dep, owner], "components": {dep: {"version": "vLocked"}, owner: {"version": "vOld"}}}
                    with mock.patch("src.builder.filedialog.askopenfilename", return_value="fixture.json"), \
                         mock.patch("src.builder.read_lock", return_value=locked), \
                         mock.patch("src.builder.recipe_snapshot"), mock.patch("src.builder.assert_recipe"), \
                         mock.patch.object(app, "show_custom_confirm", return_value=False):
                        app.builder.load_package_lock()
                        self.assertIsNone(app.builder.package_lock)
                        self.assertEqual(app.builder_list.selection(), old_selection)
                    with mock.patch("src.builder.filedialog.askopenfilename", return_value="fixture.json"), \
                         mock.patch("src.builder.read_lock", return_value=locked), \
                         mock.patch("src.builder.recipe_snapshot"), mock.patch("src.builder.assert_recipe"), \
                         mock.patch.object(app, "show_custom_confirm", return_value=True):
                        app.builder.load_package_lock()
                        self.assertEqual(set(app.builder_list.selection()), {owner, dep})
                        self.assertEqual(app.builder_list.item(owner, "values")[2], "vOld")
                        self.assertEqual(app.manual_versions, manual)
                    app.builder_search.insert(0, app.components_data[owner]["name"])
                    app.builder.filter_builder_components()
                    self.assertEqual(set(app.builder.selected_components()), {owner, dep})
                    self.assertIn(owner, app.builder_list.selection())
                    app.builder_status_filter.current(2)
                    app.builder.refresh_sd_filter()
                    self.assertFalse(app.builder_list.get_children())
                    self.assertEqual(set(app.builder.selected_components()), {owner, dep})

                    with mock.patch("src.builder.filedialog.asksaveasfilename", return_value="fixture.zip"), \
                         mock.patch("src.builder.recipe_snapshot"), mock.patch("src.builder.assert_recipe"), \
                         mock.patch.object(app.builder, "show_build_progress") as build:
                        app.builder.build_pack()
                        self.assertEqual(tuple(build.call_args.args[0]), tuple(locked["order"]))
                    app.builder_status_filter.current(0)
                    app.builder_search.delete(0, "end")
                    app.builder.filter_builder_components()
                    app.builder.clear_package_lock()
                    self.assertIsNone(app.builder.package_lock)
                    self.assertEqual(app.builder_list.item(owner, "values")[2], "vManual")
                    self.assertEqual(app.editor_requires.get(), "")
                    self.assertEqual(app.editor_conflicts.get(), "")
                    self.assertFalse(app.editor_compatible_versions.get("1.0", "end").strip())
                    before = set(root.winfo_children())
                    app.editor._show_step_dialog()
                    root.update_idletasks()
                    dialogs = [w for w in root.winfo_children() if w not in before and isinstance(w, tk.Toplevel)]
                    self.assertEqual(len(dialogs), 1)
                    dialog = dialogs[0]
                    def descendants(widget):
                        for child in widget.winfo_children():
                            yield child
                            yield from descendants(child)
                    combos = [w for w in descendants(dialog) if w.winfo_class() == "TCombobox"]
                    self.assertEqual(len(combos), 1)
                    self.assertEqual(tuple(combos[0]["values"]), ACTIONS)
                    for action, label in (("copy_file_as", "Target Filename:"), ("copy_folder", "Source Path:"),
                                          ("move_path", "Source Path:"), ("exclude_files", "Archive exclusion pattern:")):
                        combos[0].set(action)
                        combos[0].event_generate("<<ComboboxSelected>>")
                        root.update_idletasks()
                        labels = [w.cget("text") for w in descendants(dialog) if w.winfo_class() == "TLabel"]
                        self.assertIn(tr(label), labels)
                    dialog.destroy()
                finally:
                    if root: root.destroy()
            finally:
                set_language("en")
                os.chdir(previous)
