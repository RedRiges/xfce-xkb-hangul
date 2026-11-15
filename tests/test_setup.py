import importlib.machinery
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/xfce-xkb-hangul"
loader = importlib.machinery.SourceFileLoader("setup_xh", str(SCRIPT))
spec = importlib.util.spec_from_loader(loader.name, loader)
xh = importlib.util.module_from_spec(spec)
loader.exec_module(xh)


class SetupTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.setup = xh.Setup(self.home, self.home / "config", self.home / "state")
        self.patch = patch.dict(os.environ, {"XDG_CONFIG_DIRS": str(self.home / "system")})
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def configure(self):
        self.setup.configure("/usr/bin/xfce-xkb-hangul")

    def test_repeat_install_and_full_restore(self):
        path = self.setup.config / "fcitx5/config"
        original = "# user's config\n[Behavior]\nShareInputState=No\n[Hotkey/TriggerKeys]\n0=Control+space\n"
        xh.atomic(path, original)
        self.configure()
        first = {str(p): p.read_bytes() for p in self.home.rglob("*") if p.is_file()}
        self.configure()
        second = {str(p): p.read_bytes() for p in self.home.rglob("*") if p.is_file()}
        self.assertEqual(first, second)
        self.assertEqual(self.setup.restore(), [])
        self.assertEqual(path.read_text(), original)
        self.assertFalse((self.home / ".xprofile").exists())
        self.assertFalse((self.setup.config / "xfce4/xinitrc").exists())

    def test_keeps_user_edits_on_restore(self):
        path = self.setup.config / "fcitx5/config"
        xh.atomic(path, "[Behavior]\nShareInputState=No\n")
        self.configure()
        document = xh.ini(path.read_text())
        document["Behavior"]["ShareInputState"] = "Program"
        document["Unrelated"] = {"Theme": "new-theme"}
        xh.atomic(path, xh.dump(document))
        conflicts = self.setup.restore()
        restored = xh.ini(path.read_text())
        self.assertEqual(restored["Behavior"]["ShareInputState"], "Program")
        self.assertEqual(restored["Unrelated"]["Theme"], "new-theme")
        self.assertTrue(any("ShareInputState" in value for value in conflicts))

    def test_existing_groups_retained_and_reordered(self):
        original = "[Groups/0]\nName=Personal\nDefault Layout=ru\nDefaultIM=hangul\n[Groups/0/Items/0]\nName=keyboard-ru\n[GroupOrder]\n0=Personal\n"
        document = xh.profile_document(original)
        self.assertEqual(document["Groups/0"]["Name"], "Personal")
        self.assertEqual(document["Groups/1"]["Name"], xh.GROUP)
        self.assertEqual(document["GroupOrder"], {"0": xh.GROUP, "1": "Personal"})
        self.assertEqual(document, xh.profile_document(xh.dump(document)))

    def test_fcitx_owns_super_space(self):
        document = xh.config_document("[Behavior/DisabledAddons]\n0=hangul\n1=custom\n[Hotkey/TriggerKeys]\n0=Super+space\n1=Control+space\n")
        self.assertEqual(xh.get_list(document, "Hotkey", "EnumerateForwardKeys"), ["Super+space"])
        self.assertEqual(xh.get_list(document, "Hotkey", "TriggerKeys"), ["Control+space"])
        self.assertEqual(document["Hotkey"]["EnumerateGroupForwardKeys"], "")
        self.assertEqual(document["Hotkey"]["EnumerateSkipFirst"], "False")
        self.assertEqual(document["Behavior"]["ShareInputState"], "All")
        profile = xh.profile_document(None)
        self.assertEqual([profile[f"Groups/0/Items/{i}"]["Name"] for i in range(3)],
                         ["keyboard-us", "keyboard-ru", "hangul"])
        self.assertIn("custom", xh.get_list(document, "Behavior", "DisabledAddons"))
        self.assertNotIn("hangul", xh.get_list(document, "Behavior", "DisabledAddons"))
        self.assertIn("hangul", xh.get_list(document, "Behavior", "EnabledAddons"))

    def test_restore_after_fcitx_renumbers_groups(self):
        original = "[Groups/0]\nName=Personal\nDefault Layout=ru\n[GroupOrder]\n0=Personal\n"
        after = xh.dump(xh.profile_document(original))
        live = xh.ini(after)
        reordered = {}
        for section, values in live.items():
            if section.startswith("Groups/0"):
                section = section.replace("Groups/0", "Groups/1", 1)
            elif section.startswith("Groups/1"):
                section = section.replace("Groups/1", "Groups/0", 1)
            reordered[section] = values
        restored, conflicts = xh.restore_profile(original, after, xh.dump(reordered))
        self.assertEqual(restored, original)
        self.assertFalse(conflicts)

    def test_restore_after_selecting_russian(self):
        after = xh.dump(xh.profile_document(None))
        saved = xh.ini(after)
        saved["Groups/0"]["DefaultIM"] = "keyboard-ru"
        self.assertEqual(xh.restore_profile(None, after, xh.dump(saved)), (None, []))

    def test_upgrade_releases_old_hotkeys_and_addon_overrides(self):
        path = self.setup.config / "fcitx5/config"
        before = "[Behavior/DisabledAddons]\n0=custom\n[Hotkey/TriggerKeys]\n0=Control+space\n"
        xh.atomic(path, before)
        self.setup.write(path, "[Behavior/DisabledAddons]\n0=clipboard\n1=custom\n"
                         "[Behavior/EnabledAddons]\n0=xfce-xkb-hangul\n[Hotkey]\nTriggerKeys=\n", "ini")
        self.setup.journal.update({"active": True, "version": "0.1.1"})
        self.configure()
        document = xh.ini(path.read_text())
        self.assertNotIn("clipboard", xh.get_list(document, "Behavior", "DisabledAddons"))
        self.assertNotIn("xfce-xkb-hangul", xh.get_list(document, "Behavior", "EnabledAddons"))
        self.assertEqual(xh.get_list(document, "Hotkey", "TriggerKeys"), ["Control+space"])
        self.setup.restore()
        self.assertEqual(path.read_text(), before)

    def test_restore_keeps_new_profile_group(self):
        after = xh.dump(xh.profile_document(None))
        live = xh.ini(after)
        live["Groups/1"] = {"Name": "New", "Default Layout": "us"}
        live["GroupOrder"]["1"] = "New"
        restored, conflicts = xh.restore_profile(None, after, xh.dump(live))
        groups = xh.profile_groups(xh.ini(restored))
        self.assertEqual(set(groups), {"New"})
        self.assertFalse(conflicts)

    def test_environment_before_exec_and_preserves_user_additions(self):
        path = self.home / ".xinitrc"
        original = "#!/bin/sh\nexec startxfce4\n"
        xh.atomic(path, original)
        self.configure()
        self.assertTrue(path.read_text().startswith("#!/bin/sh\n" + xh.ENV_BLOCK))
        xh.atomic(path, path.read_text() + "# later change\n")
        self.setup.restore()
        self.assertEqual(path.read_text(), original + "# later change\n")

    def test_custom_autostart_and_old_bridge(self):
        directory = self.home / "system/autostart"
        xh.atomic(directory / "old-bridge.desktop", "[Desktop Entry]\nExec=xfce-hangul-bridge --watch\n")
        xh.atomic(directory / "music.desktop", "[Desktop Entry]\nExec=music-player\n")
        self.configure()
        disabled = self.setup.config / "autostart/old-bridge.desktop"
        self.assertIn("Hidden=true", disabled.read_text())
        self.assertFalse((self.setup.config / "autostart/music.desktop").exists())
        self.setup.restore()
        self.assertFalse(disabled.exists())

    def test_malformed_config_aborts(self):
        path = self.setup.config / "fcitx5/config"
        original = "[Behavior]\nShareInputState=All\nShareInputState=No\n"
        xh.atomic(path, original)
        with self.assertRaises(xh.configparser.Error):
            self.configure()
        self.assertEqual(path.read_text(), original)

    def test_edited_autostart_not_removed(self):
        self.configure()
        path = self.setup.config / "autostart/org.fcitx.Fcitx5.desktop"
        modified = path.read_text() + "# custom change\n"
        xh.atomic(path, modified)
        self.assertIn(str(path), self.setup.restore())
        self.assertEqual(path.read_text(), modified)

    def test_symlinks_are_not_replaced(self):
        target = self.home / "target"
        xh.atomic(target, "original")
        link = self.home / "link"
        link.symlink_to(target)
        with self.assertRaises(RuntimeError):
            xh.atomic(link, "replacement")
        self.assertEqual(target.read_text(), "original")

    def test_new_xinitrc_can_be_executed_by_xinit(self):
        self.configure()
        path = self.setup.config / "xfce4/xinitrc"
        self.assertEqual(path.stat().st_mode & 0o777, 0o700)

    def test_reinstall_after_restore_takes_new_baseline(self):
        path = self.setup.config / "fcitx5/config"
        self.configure()
        self.setup.restore()
        original = "[Behavior]\nShareInputState=Program\n"
        xh.atomic(path, original)
        self.configure()
        self.setup.restore()
        self.assertEqual(path.read_text(), original)
        self.assertTrue(list(self.setup.state.glob("changes-*.json")))

    def test_update_preserves_later_preferences_for_rollback(self):
        path = self.setup.config / "fcitx5/config"
        self.configure()
        document = xh.ini(path.read_text())
        document["Behavior"]["ShareInputState"] = "Program"
        xh.atomic(path, xh.dump(document))
        self.configure()
        self.assertEqual(xh.ini(path.read_text())["Behavior"]["ShareInputState"], "All")
        self.setup.restore()
        self.assertEqual(xh.ini(path.read_text())["Behavior"]["ShareInputState"], "Program")

    def test_panel_updates_discovered_plugins_without_hiding_others(self):
        props = {"/panels": ["1"], "/panels/panel-1/plugin-ids": ["2", "19"], "/plugins/plugin-19": ["systray"], "/plugins/plugin-2": ["xkb"],
                 "/plugins/plugin-19/hidden-items": ["keep-hidden"]}
        def fake_run(args, check=True):
            result = xh.subprocess.CompletedProcess(args, 0, "", "")
            if "-l" in args:
                result.stdout = "\n".join(props)
                return result
            prop = args[args.index("-p") + 1]
            if "-r" in args:
                props.pop(prop, None)
            elif "-s" in args:
                props[prop] = [args[i + 1] for i, value in enumerate(args) if value == "-s"]
            elif prop not in props:
                result.returncode = 1
            elif len(props[prop]) == 1 and prop.count("/") == 2:
                result.stdout = props[prop][0] + "\n"
            else:
                result.stdout = "Value is an array with items:\n\n" + "\n".join(props[prop]) + "\n"
            return result
        with patch.object(xh, "run", side_effect=fake_run), patch.object(xh.shutil, "which", return_value="xfconf-query"), patch.dict(os.environ, {"DBUS_SESSION_BUS_ADDRESS": "test"}):
            self.setup.panel()
            self.assertEqual(props["/plugins/plugin-19/hidden-items"], ["keep-hidden", "Fcitx"])
            self.assertEqual(props["/plugins/plugin-2"], ["fcitx-indicator"])
            # Preserve a subsequent user edit to the same array on rollback.
            props["/plugins/plugin-19/hidden-items"].append("later")
            self.setup.panel(restore=True)
            self.assertEqual(props["/plugins/plugin-2"], ["xkb"])
            self.assertIn("later", props["/plugins/plugin-19/hidden-items"])
            self.assertNotIn("/plugins/plugin-19/hidden-legacy-items", props)


if __name__ == "__main__":
    unittest.main()
