#!/bin/bash
# Disposable HOME, X server and session bus; run as a regular Linux user.
set -euo pipefail
if [[ ${1:-} != --session ]]; then
    sandbox=$(mktemp -d)
    export HOME=$sandbox
    mkdir -m 700 "$HOME/runtime"
    export XDG_RUNTIME_DIR="$HOME/runtime"
    Xvfb -displayfd 3 -screen 0 1024x768x24 -noreset 3>"$HOME/display" >"$HOME/xvfb.log" 2>&1 &
    server=$!
    cleanup() {
        kill "$server" 2>/dev/null || true
        wait "$server" 2>/dev/null || true
        # xfconfd flushes preferences when its private session bus exits.
        for ((i=0; i<20; i++)); do
            rm -rf -- "$sandbox" 2>/dev/null && return
            sleep .1
        done
        rm -rf -- "$sandbox"
    }
    trap cleanup EXIT
    for ((i=0; i<100; i++)); do [[ -s $HOME/display ]] && break; sleep .05; done
    export DISPLAY=":$(cat "$HOME/display")"
    dbus-run-session -- bash "$0" --session
    exit
fi
export XDG_CONFIG_HOME="$HOME/.config" XDG_STATE_HOME="$HOME/.local/state"
export XDG_CURRENT_DESKTOP=XFCE XDG_SESSION_TYPE=x11
wait_for() {
    for ((i=0; i<100; i++)); do "$@" && return 0; sleep .1; done
    echo "Timed out: $*" >&2
    return 1
}
controller=(gdbus call --session --dest org.fcitx.Fcitx5 --object-path /controller --method)
group_has_methods() {
    local reply
    reply=$("${controller[@]}" org.fcitx.Fcitx.Controller1.InputMethodGroupInfo 'Xfce XKB Hangul') || return 1
    python3 -c 'import ast, sys; sys.exit([v[0] for v in ast.literal_eval(sys.argv[1])[1]] != sys.argv[2:])' "$reply" "$@"
}
panel=(xfconf-query -c xfce4-panel)
"${panel[@]}" -n -p /configver -t int -s 2
"${panel[@]}" -n -a -p /panels -t int -s 1
"${panel[@]}" -n -a -p /panels/panel-1/plugin-ids -t int -s 7 -t int -s 8
"${panel[@]}" -n -p /panels/panel-1/position -t string -s 'p=6;x=0;y=0'
"${panel[@]}" -n -p /panels/panel-1/length -t double -s 100
"${panel[@]}" -n -p /panels/panel-1/size -t uint -s 32
"${panel[@]}" -n -p /plugins/plugin-7 -t string -s xkb
"${panel[@]}" -n -p /plugins/plugin-7/display-scale -t uint -s 67
xfconf-query -c keyboard-layout -n -p /Default/XkbOptions/Group -t string -s grp:win_space_toggle
"${panel[@]}" -n -p /plugins/plugin-8 -t string -s systray
xfce4-panel >"$HOME/initial-panel.log" 2>&1 &
old_panel=$!
sleep 1
# Reproduce the 0.3.0 profile from the bug report, including Fcitx's merging
# of quoted/unquoted duplicate names when setup stops the running daemon.
mkdir -p "$XDG_CONFIG_HOME/fcitx5"
cp "$(dirname -- "$0")/fixtures/duplicate-profile.ini" "$XDG_CONFIG_HOME/fcitx5/profile"
fcitx5 -d >"$HOME/broken-profile.log" 2>&1
wait_for group_has_methods keyboard-us keyboard-ru hangul keyboard-us keyboard-ru hangul
echo 'Reproduced: duplicate profile names load six methods'
xfce-xkb-hangul setup
xfce4-panel -q
wait "$old_panel"
[[ $("${panel[@]}" -p /plugins/plugin-8/hidden-items) == *Fcitx* ]]
[[ $("${panel[@]}" -p /plugins/plugin-7) == fcitx-indicator ]]
[[ $("${panel[@]}" -p /plugins/plugin-7/display-scale) == 67 ]]
source "$HOME/.xprofile"
xfce-xkb-hangul session
wait_for group_has_methods keyboard-us keyboard-ru hangul
# A second setup must survive the real daemon quoting and renumbering groups.
xfce-xkb-hangul setup
xfce-xkb-hangul session
wait_for group_has_methods keyboard-us keyboard-ru hangul
python3 - "$XDG_CONFIG_HOME/fcitx5/profile" <<'PROFILE'
import configparser
import sys
p = configparser.ConfigParser(interpolation=None)
p.read(sys.argv[1])
names = [p[s]['Name'].strip('"') for s in p.sections() if s.count('/') == 1 and s.startswith('Groups/')]
assert sorted(names) == ['Xfce XKB Hangul', 'Группа 1', 'Группа 2'], names
PROFILE
echo 'Passed: repair and repeated setup retain three methods and both personal groups'
xfwm4 --compositor=off >"$HOME/wm.log" 2>&1 &
wm=$!
xfce4-panel >"$HOME/panel.log" 2>&1 &
panel_pid=$!
touch "$HOME/input.txt"
mousepad --disable-server "$HOME/input.txt" >"$HOME/app.log" 2>&1 &
app=$!
trap 'r=$?; if [[ $r != 0 ]]; then cat "$HOME"/{panel,app,wm}.log; od -tx1 "$HOME/input.txt"; cat "$HOME/input.txt"; xwininfo -root -tree | head -80; fi; kill "$app" "$panel_pid" "$wm" 2>/dev/null || true; exit "$r"' EXIT
app_window() { xdotool search --onlyvisible --class mousepad 2>/dev/null | tail -1 | grep .; }
wait_for app_window >/dev/null
window=$(app_window)
xdotool windowactivate --sync "$window"
method_is() { [[ $(fcitx5-remote -n) == "$1" ]]; }
wait_for method_is keyboard-us
xfce-xkb-hangul doctor
xdotool key a super+space
wait_for method_is keyboard-ru
# Keycode 38 is the physical A key in this Xvfb keymap (Cyrillic ef in Russian).
python3 - <<'KEY'
import ctypes
x = ctypes.CDLL("libX11.so.6")
xt = ctypes.CDLL("libXtst.so.6")
x.XOpenDisplay.restype = ctypes.c_void_p
display = ctypes.c_void_p(x.XOpenDisplay(None))
for pressed in (1, 0):
    xt.XTestFakeKeyEvent(display, 38, pressed, 0)
x.XSync(display, 0)
KEY
xdotool key super+space
wait_for method_is hangul
xdotool key g k s r m f space super+space
wait_for method_is keyboard-us
xdotool key ctrl+s
saved() { [[ $(cat "$HOME/input.txt") == 'aф한글 ' ]]; }
wait_for saved
# Single indicator, at the beginning of the top panel. Select Hangul in its menu.
xdotool mousemove 18 14 click 1
sleep .25
xdotool key Home Down Down Return
wait_for method_is hangul
xdotool mousemove 18 14 click 4
wait_for method_is keyboard-us
if command -v emacs >/dev/null && command -v xfce4-terminal >/dev/null; then
    xdotool windowactivate --sync "$window" key super+space
    wait_for method_is keyboard-ru
    emacs -Q --name PolicyEmacs --eval '(setq inhibit-startup-screen t)' \
        "$HOME/emacs-input.txt" >"$HOME/emacs.log" 2>&1 &
    emacs_pid=$!
    emacs_window() { xdotool search --onlyvisible --class Emacs 2>/dev/null | tail -1 | grep .; }
    wait_for emacs_window >/dev/null
    editor=$(emacs_window)
    xdotool windowactivate --sync "$editor"
    wait_for method_is keyboard-us
    xdotool key super+space
    wait_for method_is keyboard-us
    # The same public controller command used by the panel must be rejected.
    fcitx5-remote -s hangul
    wait_for method_is keyboard-us
    xdotool key a ctrl+x ctrl+s
    editor_saved() { [[ $(cat "$HOME/emacs-input.txt") == 'a' ]]; }
    wait_for editor_saved
    xdotool windowactivate --sync "$window"
    wait_for method_is keyboard-ru
    xfce4-terminal --disable-server --title=PolicyTerminal >"$HOME/terminal.log" 2>&1 &
    terminal_pid=$!
    terminal_window() { xdotool search --onlyvisible --name '^PolicyTerminal$' 2>/dev/null | tail -1 | grep .; }
    wait_for terminal_window >/dev/null
    terminal=$(terminal_window)
    xdotool windowactivate --sync "$terminal"
    wait_for method_is keyboard-ru
    # Repeat complete cycles: the reported bug skipped EN after the first KO.
    for expected in hangul keyboard-us keyboard-ru hangul keyboard-us keyboard-ru; do
        xdotool key super+space
        wait_for method_is "$expected"
    done
    xdotool key super+space
    wait_for method_is hangul
    xdotool windowactivate --sync "$editor"
    wait_for method_is keyboard-us
    xdotool windowactivate --sync "$window"
    wait_for method_is hangul
    xdotool key super+space
    wait_for method_is keyboard-us
    kill "$emacs_pid" "$terminal_pid"
    wait "$emacs_pid" || true
    wait "$terminal_pid" || true
    echo 'Passed: graphical Emacs fixed EN, terminal cycles EN/RU/KO twice, common language preserved'
fi
if [[ -n ${BRAVE_TEST_BINARY:-} ]]; then
    xdotool windowactivate --sync "$window" key super+space
    wait_for method_is keyboard-ru
    xdotool key super+space
    wait_for method_is hangul
    echo '<title>Fcitx input test</title><textarea autofocus style="position:fixed;inset:0;width:100%;height:100%" oninput="document.title=this.value"></textarea>'  > "$HOME/input.html"
    "$BRAVE_TEST_BINARY" --user-data-dir="$HOME/brave" --no-first-run --no-default-browser-check \
        --disable-background-networking --disable-component-update --disable-gpu --ozone-platform=x11 \
        --app="file://$HOME/input.html" >"$HOME/brave.log" 2>&1 &
    browser=$!
    browser_window() { xdotool search --onlyvisible --name 'Fcitx input test' 2>/dev/null | head -1 | grep .; }
    wait_for browser_window >/dev/null || { cat "$HOME/brave.log"; exit 1; }
    brave_window=$(browser_window)
    xdotool windowactivate --sync "$brave_window"
    xdotool mousemove --window "$brave_window" 120 120 click 1
    sleep .3
    wait_for method_is hangul
    xdotool key g k s r m f space ctrl+a ctrl+c
    clipboard_ok() { [[ $(timeout 1 xclip -selection clipboard -o 2>/dev/null) == '한글 ' ]]; }
    wait_for clipboard_ok || {
        xdotool getwindowname "$brave_window"
        timeout 1 xclip -selection clipboard -o | od -An -tx1
        exit 1
    }
    xdotool key super+space
    wait_for method_is keyboard-us
    xdotool windowactivate --sync "$window"
    wait_for method_is keyboard-us
    kill "$browser"
    wait "$browser" || true
    echo "Passed: Hangul in Brave and shared input state with Mousepad"
fi
xfce-xkb-hangul restore
xfce4-panel -q
wait "$panel_pid"
[[ $("${panel[@]}" -p /plugins/plugin-7) == xkb ]]
[[ $(xfconf-query -c keyboard-layout -p /Default/XkbOptions/Group) == grp:win_space_toggle ]]
# A panel without an XKB indicator gets one new item; restore removes just that ID.
"${panel[@]}" -a -p /panels/panel-1/plugin-ids -t int -s 8
xfce-xkb-hangul setup
ids=$("${panel[@]}" -p /panels/panel-1/plugin-ids)
added_id=$(tail -1 <<< "$ids")
[[ $added_id != 8 && $("${panel[@]}" -p "/plugins/plugin-$added_id") == fcitx-indicator ]]
xfce-xkb-hangul restore
[[ $("${panel[@]}" -p /panels/panel-1/plugin-ids | tail -1) == 8 ]]
if "${panel[@]}" -p "/plugins/plugin-$added_id" >/dev/null 2>&1; then exit 1; fi
echo "Passed: GTK input, hotkey, panel menu, scroll, panel insertion and rollback"
