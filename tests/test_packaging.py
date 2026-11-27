"""Exercise shell orchestration without installing anything or requiring XBPS.

These tests check the arguments given to XBPS, not its dependency solver.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

PROJECT = Path(__file__).resolve().parents[1]
STUB = r'''
import json
import os
from pathlib import Path
import sys

name = Path(sys.argv[0]).name
args = sys.argv[1:]
entry = {"name": name, "args": args, "cwd": os.getcwd()}
if name == "xbps-create":
    entry["files"] = sorted(str(p.relative_to(args[-1])) for p in Path(args[-1]).rglob("*") if p.is_file())
with open(os.environ["PACKAGING_CALLS"], "a") as log:
    log.write(json.dumps(entry) + "\n")
if name in {"sudo", "doas", "xbps-install", "xbps-remove", "xbps-pkgdb"}:
    sys.exit(93)
if name == "uname":
    print("Linux")
elif name == "ctest":
    sys.exit(int(os.environ.get("PACKAGING_TEST_EXIT", "0")))
elif name == "xbps-uhelper":
    print("x86_64")
elif name == "cmake" and "-B" in args:
    Path(args[args.index("-B") + 1]).mkdir(exist_ok=True)
elif name == "cmake" and "--install" in args:
    root = Path(os.environ["DESTDIR"])
    files = ["usr/share/xfce4/panel/plugins/fcitx-indicator.desktop", "usr/bin/xfce-xkb-hangul"]
    if not os.environ.get("PACKAGING_SKIP_PANEL"):
        files.append("usr/lib/xfce4/panel/plugins/libfcitx-indicator.so")
    if not os.environ.get("PACKAGING_SKIP_POLICY"):
        files += ["usr/lib/fcitx5/libxfce-input-policy.so", "usr/share/fcitx5/addon/xfce-input-policy.conf"]
    for relative in files:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("fixture\n")
        path.chmod(0o755)
elif name == "xbps-create":
    version = args[args.index("-n") + 1]
    arch = args[args.index("-A") + 1]
    Path(version + "." + arch + ".xbps").write_text("fixture\n")
elif name == "xbps-rindex":
    if not Path(args[-1]).is_file():
        sys.exit(94)
'''


class PackagingTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "project with spaces"
        self.root.mkdir()
        for name in ("scripts", "packaging"):
            shutil.copytree(PROJECT / name, self.root / name, ignore=shutil.ignore_patterns("__pycache__"))
        self.bin = self.root / "fake-bin"
        self.bin.mkdir()
        for name in ("cmake", "ctest", "make", "cc", "c++", "pkg-config", "python3", "uname",
                     "xbps-create", "xbps-rindex", "xbps-uhelper", "sudo", "doas",
                     "xbps-install", "xbps-remove", "xbps-pkgdb"):
            file = self.bin / name
            file.write_text(f"#!{sys.executable}\n" + STUB)
            file.chmod(0o755)
        self.calls_file = self.root / "calls.jsonl"
        self.environment = {**os.environ, "PATH": str(self.bin) + os.pathsep + os.environ["PATH"],
                            "PACKAGING_CALLS": str(self.calls_file)}

    def run_script(self, name, **environment):
        return subprocess.run(["/bin/bash", str(self.root / "scripts" / name)],
                              env={**self.environment, **environment}, text=True, capture_output=True)

    def calls(self):
        return [json.loads(line) for line in self.calls_file.read_text().splitlines()]

    def assert_no_installs(self):
        self.assertFalse({call["name"] for call in self.calls()} &
                         {"sudo", "doas", "xbps-install", "xbps-remove", "xbps-pkgdb"})

    def test_build_prerequisites_are_xbps_dependencies(self):
        result = self.run_script("package-build-deps.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        package = next(call for call in self.calls() if call["name"] == "xbps-create")
        args = package["args"]
        self.assertEqual(args[args.index("-A") + 1], "noarch")
        self.assertIn("xfce-xkb-hangul-build-deps-", args[args.index("-n") + 1])
        dependencies = args[args.index("-D") + 1].split()
        for name in ("cmake", "make", "gcc", "pkg-config", "xfce4-panel-devel", "xfconf-devel", "python3", "gettext", "libfcitx5-devel"):
            self.assertTrue(any(dep.startswith(name + ">=") for dep in dependencies), name)
        self.assertEqual(package["files"], ["usr/share/doc/xfce-xkb-hangul-build-deps/README"])
        index = next(call for call in self.calls() if call["name"] == "xbps-rindex")
        self.assertIn("-fa", index["args"])
        self.assert_no_installs()

    def test_runtime_package_does_not_require_build_tools(self):
        result = self.run_script("build-void.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls()
        package = next(call for call in calls if call["name"] == "xbps-create")
        args = package["args"]
        dependencies = args[args.index("-D") + 1].split()
        for name in ("fcitx5", "fcitx5-hangul", "fcitx5-gtk+3", "fcitx5-qt5", "fcitx5-qt6"):
            self.assertTrue(any(dep.startswith(name + ">=") for dep in dependencies), name)
        self.assertFalse(any(dep.split(">=")[0] in {"cmake", "make", "gcc", "pkg-config", "xfce4-panel-devel", "xfconf-devel"}
                             for dep in dependencies))
        self.assertIn("usr/lib/xfce4/panel/plugins/libfcitx-indicator.so", package["files"])
        names = [call["name"] for call in calls]
        self.assertLess(names.index("ctest"), names.index("xbps-create"))
        ctest = next(call for call in calls if call["name"] == "ctest")
        self.assertEqual(Path(ctest["cwd"]), (self.root / "build").resolve())
        self.assertNotIn("--test-dir", ctest["args"])
        self.assert_no_installs()

    def test_failed_tests_stop_before_packaging(self):
        result = self.run_script("build-void.sh", PACKAGING_TEST_EXIT="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("xbps-create", [call["name"] for call in self.calls()])
        self.assert_no_installs()

    def test_missing_panel_module_is_not_packaged(self):
        result = self.run_script("package-void.sh", PACKAGING_SKIP_PANEL="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Missing panel module", result.stderr)
        self.assertNotIn("xbps-create", [call["name"] for call in self.calls()])
        self.assert_no_installs()

    def test_missing_policy_module_is_not_packaged(self):
        result = self.run_script("package-void.sh", PACKAGING_SKIP_POLICY="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Missing input policy", result.stderr)
        self.assertNotIn("xbps-create", [call["name"] for call in self.calls()])


if __name__ == "__main__":
    unittest.main()
