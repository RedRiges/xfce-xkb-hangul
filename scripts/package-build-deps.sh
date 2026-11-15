#!/bin/bash
# This package only declares prerequisites; it does not install them.
set -euo pipefail
project_dir=$(cd -- "$(dirname -- "$0")/.." && pwd)
source "$project_dir/packaging/void.conf"
for tool in xbps-create xbps-rindex; do
    if ! command -v "$tool" >/dev/null; then
        echo "Missing $tool; run this on Void Linux." >&2
        exit 1
    fi
done
mkdir -p "$project_dir/dist"
stage_dir=$(mktemp -d)
trap 'rm -rf -- "$stage_dir"' EXIT
mkdir -p "$stage_dir/usr/share/doc/$pkgname-build-deps"
cat > "$stage_dir/usr/share/doc/$pkgname-build-deps/README" <<'EOF'
This package declares the tools and test dependencies used to build xfce-xkb-hangul.
After installing the main package, it may be removed with xbps-remove -R.
XBPS decides which automatic dependencies are unused; no private package journal is used.
EOF
cd "$project_dir/dist"
xbps-create -A noarch -n "$pkgname-build-deps-${version}_${revision}" \
    -s 'Build and test dependencies for xfce-xkb-hangul' -l GPL-3.0-only \
    -D "$build_depends" "$stage_dir"
xbps-rindex -fa "./$pkgname-build-deps-${version}_${revision}.noarch.xbps"
