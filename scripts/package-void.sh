#!/bin/bash
set -euo pipefail
project_dir=$(cd -- "$(dirname -- "$0")/.." && pwd)
source "$project_dir/packaging/void.conf"
build_dir=${1:-"$project_dir/build"}
mkdir -p "$project_dir/dist"
stage_dir=$(mktemp -d)
trap 'rm -rf -- "$stage_dir"' EXIT
DESTDIR="$stage_dir" cmake --install "$build_dir"
if [[ ! -f "$stage_dir/usr/lib/xfce4/panel/plugins/libfcitx-indicator.so" ||
      ! -f "$stage_dir/usr/share/xfce4/panel/plugins/fcitx-indicator.desktop" ||
      ! -x "$stage_dir/usr/bin/xfce-xkb-hangul" ]]; then
    echo 'Missing panel module, metadata or command. Configure with BUILD_PANEL=ON, prefix=/usr and libdir=lib.' >&2
    exit 1
fi
if [[ ! -f "$stage_dir/usr/lib/fcitx5/libxfce-input-policy.so" ||
      ! -f "$stage_dir/usr/share/fcitx5/addon/xfce-input-policy.conf" ]]; then
    echo 'Missing input policy addon or metadata. Configure with BUILD_INPUT_POLICY=ON.' >&2
    exit 1
fi
package_arch=$(xbps-uhelper arch)
cd "$project_dir/dist"
xbps-create -A "$package_arch" -n "$pkgname-${version}_${revision}" \
    -s 'Xfce panel indicator and Fcitx5 configuration for English, Russian and Hangul' \
    -l GPL-3.0-only -D "$runtime_depends" \
    "$stage_dir"
xbps-rindex -fa "./$pkgname-${version}_${revision}.$package_arch.xbps"
