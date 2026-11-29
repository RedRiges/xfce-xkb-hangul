import importlib.machinery
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/xfce-xkb-hangul"
DUPLICATE_PROFILE = (Path(__file__).parent / "fixtures/duplicate-profile.ini").read_text()
loader = importlib.machinery.SourceFileLoader("setup_xh", str(SCRIPT))
spec = importlib.util.spec_from_loader(loader.name, loader)
xh = importlib.util.module_from_spec(spec)
loader.exec_module(xh)


def mock_panel_properties(props):
    def xfconf(args, check=True):
        result = xh.subprocess.CompletedProcess(args, 0, "", "")
        if "-l" in args:
            if args[args.index("-c") + 1] == "xfce4-panel":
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

    return patch.object(xh, "run", side_effect=xfconf)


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

    def test_policy_upgrade_from_global_state_and_restore(self):
        path = self.setup.config / "fcitx5/config"
        original = "[Behavior]\nShareInputState=All\n[Behavior/DisabledAddons]\n0=xfce-input-policy\n"
        xh.atomic(path, original)
        self.configure()
        document = xh.ini(path.read_text())
        self.assertEqual(document["Behavior"]["ShareInputState"], "No")
        self.assertIn("xfce-input-policy", xh.get_list(document, "Behavior", "EnabledAddons"))
        self.assertNotIn("xfce-input-policy", xh.get_list(document, "Behavior", "DisabledAddons"))
        self.assertEqual(self.setup.restore(), [])
        self.assertEqual(path.read_text(), original)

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
        xh.atomic(path, "[Behavior]\nShareInputState=All\n")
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

    def test_restore_keeps_later_hotkeys_and_addons_in_contiguous_lists(self):
        path = self.setup.config / "fcitx5/config"
        xh.atomic(path, "[Behavior/EnabledAddons]\n0=clipboard\n"
                        "[Hotkey/EnumerateForwardKeys]\n0=Control+F12\n")
        self.configure()
        document = xh.ini(path.read_text())
        document["Hotkey/EnumerateForwardKeys"]["1"] = "Control+Alt+space"
        enabled = document["Behavior/EnabledAddons"]
        enabled[str(len(enabled))] = "notifications"
        xh.atomic(path, xh.dump(document))
        self.assertEqual(self.setup.restore(), [])
        restored = xh.ini(path.read_text())
        self.assertEqual(restored["Hotkey/EnumerateForwardKeys"],
                         {"0": "Control+F12", "1": "Control+Alt+space"})
        self.assertEqual(restored["Behavior/EnabledAddons"], {"0": "clipboard", "1": "notifications"})

    def test_restore_keeps_config_and_profile_deleted_after_setup(self):
        config = self.setup.config / "fcitx5/config"
        profile = self.setup.config / "fcitx5/profile"
        xh.atomic(config, "[Behavior]\nShareInputState=Program\n")
        xh.atomic(profile, "[Groups/0]\nName=Personal\nDefault Layout=us\n[GroupOrder]\n0=Personal\n")
        self.configure()
        config.unlink()
        profile.unlink()
        self.assertCountEqual(self.setup.restore(), [f"{config}: file removed", f"{profile}: file removed"])
        self.assertFalse(config.exists())
        self.assertFalse(profile.exists())

    def test_existing_groups_retained_and_reordered(self):
        original = "[Groups/0]\nName=Personal\nDefault Layout=ru\nDefaultIM=hangul\n[Groups/0/Items/0]\nName=keyboard-ru\n[GroupOrder]\n0=Personal\n"
        document = xh.profile_document(original)
        self.assertEqual(document["Groups/0"]["Name"], "Personal")
        self.assertEqual(document["Groups/1"]["Name"], xh.GROUP)
        self.assertEqual(document["GroupOrder"], {"0": xh.GROUP, "1": "Personal"})
        self.assertEqual(document, xh.profile_document(xh.dump(document)))

    def test_repair_quoted_duplicate_groups(self):
        document = xh.profile_document(DUPLICATE_PROFILE)
        self.assertEqual(document["GroupOrder"],
                         {"0": xh.GROUP, "1": "Группа 2", "2": "Группа 1"})
        self.assertEqual([document[f"Groups/{i}"]["Name"] for i in range(3)],
                         ["Группа 1", "Группа 2", xh.GROUP])
        self.assertNotIn("Groups/3", document)
        self.assertEqual(document["Groups/1/Items/1"], {"Name": "hangul", "Layout": "us"})
        self.assertEqual([document[f"Groups/2/Items/{i}"]["Name"] for i in range(3)],
                         ["keyboard-us", "keyboard-ru", "hangul"])
        saved = xh.profile_dump(document)
        self.assertIn('Name="Xfce XKB Hangul"', saved)
        self.assertEqual(xh.profile_document(saved), document)

    def test_profile_escaping_preserves_names_and_desktop_format(self):
        name = ' Личная "группа" \\ EN\tRU\nKO\r\f\v '
        original = {xh.ROOT: {}, "Groups/0": {"Name": name, "Default Layout": "us"},
                    "GroupOrder": {"0": name}}
        text = xh.profile_dump(original)
        self.assertEqual(xh.profile_ini(text), original)
        self.assertEqual(xh.profile_ini('[Groups/0]\nName="a\\qb"\n')["Groups/0"]["Name"], "aqb")
        after = xh.profile_dump(xh.profile_document(text))
        self.assertEqual(xh.restore_profile(text, after, after), (text, []))
        desktop = '[Desktop Entry]\nExec="/usr/bin/example" --arg\n'
        self.assertEqual(xh.ini(xh.dump(xh.ini(desktop))), xh.ini(desktop))

    def test_repeat_setup_after_fcitx_quotes_and_renumbers_profile(self):
        path = self.setup.config / "fcitx5/profile"
        original = '[Groups/0]\nName="Личная группа"\nDefault Layout=ru\n[GroupOrder]\n0="Личная группа"\n'
        xh.atomic(path, original)
        self.configure()
        document = xh.profile_ini(path.read_text())
        groups = xh.profile_groups(document)
        # Fcitx writes its unordered map in a different order and saves the
        # last non-first method. Subsequent setup must find the same group.
        groups = {xh.GROUP: groups[xh.GROUP], "Личная группа": groups["Личная группа"]}
        groups[xh.GROUP][""]["DefaultIM"] = "keyboard-ru"
        xh.atomic(path, xh.profile_dump(xh.rebuild_profile(document, groups, xh.profile_order(document))))
        self.configure()
        self.configure()
        self.assertEqual(set(xh.profile_groups(xh.profile_ini(path.read_text()))), set(groups))
        self.assertEqual(self.setup.restore(), [])
        self.assertEqual(path.read_text(), original)

    def test_upgrade_old_journal_with_quoted_and_merged_duplicates(self):
        path = self.setup.config / "fcitx5/profile"
        document = xh.profile_ini(DUPLICATE_PROFILE)
        groups = xh.profile_groups(document)
        personal = {name: group for name, group in groups.items() if name != xh.GROUP}
        original = xh.profile_dump(xh.rebuild_profile(document, personal, ["Группа 2", "Группа 1"]))
        merged = xh.rebuild_profile(document, groups, xh.profile_order(document))
        merged["Groups/2"]["DefaultIM"] = "keyboard-ru"
        for i in range(3):
            merged[f"Groups/2/Items/{i + 3}"] = merged[f"Groups/2/Items/{i}"].copy()
        for live in (DUPLICATE_PROFILE, xh.profile_dump(merged)):
            with self.subTest(merged=live != DUPLICATE_PROFILE):
                xh.atomic(path, original)
                # Simulate a 0.3.0 journal and the subsequent Fcitx save on exit.
                self.setup = xh.Setup(self.home, self.home / "config", self.home / "state")
                self.setup.journal = {"files": {}, "panel": {}, "active": True, "version": "0.3.0"}
                self.setup.write(path, DUPLICATE_PROFILE, "profile")
                xh.atomic(path, live)
                self.configure()
                repaired = xh.profile_ini(path.read_text())
                self.assertNotIn("Groups/3", repaired)
                self.assertNotIn("Groups/2/Items/3", repaired)
                self.assertEqual(self.setup.restore(), [])
                self.assertEqual(path.read_text(), original)

    def test_conflicting_duplicate_group_is_preserved(self):
        text = DUPLICATE_PROFILE.replace('[Groups/3/Items/2]\nLayout=\nName=hangul',
                                         '[Groups/3/Items/2]\nLayout=\nName=keyboard-de')
        path = self.setup.config / "fcitx5/profile"
        xh.atomic(path, text)
        with self.assertRaisesRegex(RuntimeError, "Conflicting duplicate profile group"):
            self.configure()
        self.assertEqual(path.read_text(), text)

    def test_fcitx_owns_super_space(self):
        document = xh.config_document("[Behavior/DisabledAddons]\n0=hangul\n1=custom\n[Hotkey/TriggerKeys]\n0=Super+space\n1=Control+space\n")
        self.assertEqual(xh.get_list(document, "Hotkey", "EnumerateForwardKeys"), ["Super+space"])
        self.assertEqual(xh.get_list(document, "Hotkey", "TriggerKeys"), ["Control+space"])
        self.assertEqual(document["Hotkey"]["EnumerateGroupForwardKeys"], "")
        self.assertEqual(document["Hotkey"]["EnumerateSkipFirst"], "False")
        self.assertEqual(document["Behavior"]["ShareInputState"], "No")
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

    def test_environment_overrides_existing_exports_before_launch(self):
        path = self.setup.config / "xfce4/xinitrc"
        original = '#!/bin/sh\nexport GTK_IM_MODULE=ibus\nexec printenv GTK_IM_MODULE\n'
        xh.atomic(path, original)
        self.configure()
        result = xh.run(["/bin/sh", str(path)])
        self.assertEqual(result.stdout.strip(), "fcitx")
        first = path.read_text()
        self.configure()
        self.assertEqual(path.read_text(), first)
        self.setup.restore()
        self.assertEqual(path.read_text(), original)

    def test_repeated_setup_moves_an_existing_block_after_later_exports(self):
        path = self.setup.config / "xfce4/xinitrc"
        original = "#!/bin/sh\nexec printenv GTK_IM_MODULE\n"
        edited = original.replace("exec ", "export GTK_IM_MODULE=ibus\nexec ")
        xh.atomic(path, original)
        self.configure()
        xh.atomic(path, path.read_text().replace("exec ", "export GTK_IM_MODULE=ibus\nexec "))
        self.configure()
        self.assertEqual(xh.run(["/bin/sh", str(path)]).stdout.strip(), "fcitx")
        self.setup.restore()
        self.assertEqual(path.read_text(), edited)

    def test_environment_for_wrapper_commands_and_sourced_profiles(self):
        startup = self.home / ".xinitrc"
        profile = self.home / ".xprofile"
        xh.atomic(startup, "#!/bin/sh\nexport XMODIFIERS=@im=ibus\nenv printenv XMODIFIERS\n")
        profile_text = "QT_IM_MODULE=ibus"
        xh.atomic(profile, profile_text)
        self.configure()
        self.assertEqual(xh.run(["/bin/sh", str(startup)]).stdout.strip(), "@im=fcitx")
        result = xh.run(["/bin/sh", "-c", '. "$1"; printenv QT_IM_MODULE', "sh", str(profile)])
        self.assertEqual(result.stdout.strip(), "fcitx")
        self.setup.restore()
        self.assertEqual(profile.read_text(), profile_text)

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
        self.assertEqual(xh.ini(path.read_text())["Behavior"]["ShareInputState"], "No")
        self.setup.restore()
        self.assertEqual(xh.ini(path.read_text())["Behavior"]["ShareInputState"], "Program")

    def test_restore_after_interrupted_update(self):
        for replace_file in (False, True):
            with self.subTest(replace_file=replace_file):
                self.configure()
                path = self.setup.config / "autostart/org.fcitx.Fcitx5.desktop"
                first = path.read_text()
                new = first.replace("/usr/bin/", "/usr/local/bin/")
                atomic = xh.atomic

                def interrupt(target, content, mode=0o600):
                    if target != path or replace_file:
                        atomic(target, content, mode)
                    if target == path:
                        raise OSError("interrupted update")

                with patch.object(xh, "atomic", side_effect=interrupt):
                    with self.assertRaisesRegex(OSError, "interrupted update"):
                        self.setup.write(path, new)
                self.assertEqual(path.read_text(), new if replace_file else first)
                self.setup = xh.Setup(self.home, self.home / "config", self.home / "state")
                with self.setup.lock():
                    self.assertEqual(self.setup.restore(), [])
                self.assertFalse(path.exists())

    def test_panel_updates_discovered_plugins_without_hiding_others(self):
        props = {"/panels": ["1"], "/panels/panel-1/plugin-ids": ["2", "19"], "/plugins/plugin-19": ["systray"], "/plugins/plugin-2": ["xkb"],
                 "/plugins/plugin-19/hidden-items": ["keep-hidden"]}
        with mock_panel_properties(props):
            self.setup.panel()
            self.assertEqual(props["/plugins/plugin-19/hidden-items"], ["keep-hidden", "Fcitx"])
            self.assertEqual(props["/plugins/plugin-2"], ["fcitx-indicator"])
            # Preserve a subsequent user edit to the same array on rollback.
            props["/plugins/plugin-19/hidden-items"].append("later")
            self.setup.panel(restore=True)
            self.assertEqual(props["/plugins/plugin-2"], ["xkb"])
            self.assertIn("later", props["/plugins/plugin-19/hidden-items"])
            self.assertNotIn("/plugins/plugin-19/hidden-legacy-items", props)

    def test_panel_restore_removes_an_added_indicator_after_it_moves(self):
        first, second = (f"/panels/panel-{index}/plugin-ids" for index in (1, 2))
        props = {"/panels": ["1", "2"], first: ["1"], second: ["2", "3"],
                 "/plugins/plugin-1": ["clock"], "/plugins/plugin-2": ["tasklist"],
                 "/plugins/plugin-3": ["pager"]}
        with mock_panel_properties(props):
            self.setup.panel()
            plugin_id = props[first].pop()
            plugin = f"/plugins/plugin-{plugin_id}"
            self.assertEqual(props[plugin], [xh.PANEL_MODULE])
            props[second] = ["3", plugin_id, "2"]
            self.setup.panel(restore=True)
            self.assertNotIn(plugin, props)
            self.assertEqual(props[first], ["1"])
            self.assertEqual(props[second], ["3", "2"])


if __name__ == "__main__":
    unittest.main()
