"""Run against the real Fcitx core with isolated configuration and dummy engines."""
import os
from pathlib import Path
import subprocess
import shutil
import sys
import tempfile

with tempfile.TemporaryDirectory(prefix="xfce-input-policy-test-") as temporary:
    root = Path(temporary)
    config = root / "config/fcitx5"
    data = root / "data/fcitx5/addon"
    config.mkdir(parents=True)
    data.mkdir(parents=True)
    shutil.copyfile(sys.argv[3], data / "xfce-input-policy.conf")
    (data / "policy-test-engine.conf").write_text(
        "[Addon]\nName=Test engines\nCategory=InputMethod\nType=StaticLibrary\n"
        "Library=policy-test-engine\nOnDemand=False\n")
    (config / "config").write_text(
        "[Behavior]\nShareInputState=No\nActiveByDefault=False\nresetStateWhenFocusIn=No\n"
        "[Hotkey]\nEnumerateSkipFirst=False\n"
        "[Hotkey/EnumerateForwardKeys]\n0=Super+space\n")
    (config / "profile").write_text(
        "[Groups/0]\nName=Test\nDefault Layout=us\nDefaultIM=hangul\n"
        "[Groups/0/Items/0]\nName=keyboard-us\n"
        "[Groups/0/Items/1]\nName=keyboard-ru\n"
        "[Groups/0/Items/2]\nName=hangul\n[GroupOrder]\n0=Test\n")
    environment = {**os.environ, "HOME": temporary,
                   "XDG_CONFIG_HOME": str(root / "config"), "XDG_DATA_HOME": str(root / "data"),
                   "XDG_CONFIG_DIRS": str(root / "empty"), "XDG_DATA_DIRS": str(root / "empty"),
                   "FCITX_DATA_DIRS": str(root / "data/fcitx5"),
                   "FCITX_CONFIG_DIRS": str(root / "empty"),
                   "FCITX_ADDON_DIRS": sys.argv[2],
                   "XDG_CACHE_HOME": str(root / "cache")}
    sys.exit(subprocess.run([sys.argv[1]], env=environment).returncode)
