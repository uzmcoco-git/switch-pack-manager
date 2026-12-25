import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import tkinter as tk

from src.runtime import prepare_data

ROOT = Path(__file__).resolve().parents[1]


class GuiSmoke(unittest.TestCase):
    def test_gui_modules_import(self):
        import hatskitpro
        from src.builder import PackBuilder
        from src.editor import ComponentEditor
        from src.manager import PackManager
        from src.extra import PostProcessor
        self.assertEqual(hatskitpro.APP_NAME, "Switch Pack Manager")
        self.assertTrue(all((PackBuilder, ComponentEditor, PackManager, PostProcessor)))

    @unittest.skipUnless(os.environ.get("DISPLAY") or os.environ.get("SWITCH_PACK_MANAGER_GUI_SMOKE"),
                         "No graphical display available")
    def test_four_tabs_in_real_tk(self):
        import ttkbootstrap as ttk
        import hatskitpro
        from src.manager import PackManager
        previous = Path.cwd()
        with tempfile.TemporaryDirectory() as temp, mock.patch.dict(os.environ, {"SWITCH_PACK_MANAGER_DATA_DIR":temp}), \
                mock.patch.object(PackManager, "check_latest_release"), \
                mock.patch.object(PackManager, "check_latest_firmware"), \
                mock.patch.object(hatskitpro, "load_token", return_value=""):
            root = None
            try:
                os.chdir(prepare_data(ROOT))
                root = ttk.Window(themename="darkly")
                app = hatskitpro.HATSKitProGUI(root)
                root.update_idletasks()
                self.assertEqual([app.notebook.tab(t,"text") for t in app.notebook.tabs()],
                                 ["Pack Builder", "Component Editor", "Manager", "Extra Config"])
                self.assertEqual(len(app.components_data), 35)
                self.assertIn("Switch Pack Manager", root.title())
                self.assertIsNotNone(app.manager)
            finally:
                if root:
                    root.destroy()
                os.chdir(previous)
