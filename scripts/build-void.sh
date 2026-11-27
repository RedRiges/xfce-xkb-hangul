#!/bin/bash
# Build and test locally. Installation and removal are explicit XBPS commands.
set -euo pipefail
if [[ $(uname -s) != Linux ]]; then
    echo 'Build the Void package on Linux.' >&2
    exit 1
fi
for tool in cmake ctest make cc c++ pkg-config python3 xbps-create xbps-rindex xbps-uhelper; do
    if ! command -v "$tool" >/dev/null; then
        echo "Missing build tool: $tool. Install the build-deps package with XBPS; see README.md." >&2
        exit 1
    fi
done
project_dir=$(cd -- "$(dirname -- "$0")/.." && pwd)
cmake -S "$project_dir" -B "$project_dir/build" -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_INSTALL_PREFIX=/usr -DCMAKE_INSTALL_LIBDIR=lib -DBUILD_TESTING=ON -DBUILD_PANEL=ON -DBUILD_INPUT_POLICY=ON
cmake --build "$project_dir/build" --parallel
(cd "$project_dir/build" && ctest --output-on-failure)
"$project_dir/scripts/package-void.sh" "$project_dir/build"
echo 'Package built in dist/. Install it with xbps-install, then run xfce-xkb-hangul setup; see README.md.'
