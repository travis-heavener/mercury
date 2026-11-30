#!/usr/bin/env bash

set -e

# CD into project directory
cd "$(dirname "$0")/../"

lockfile="/tmp/libs.lock"
exec 200>"$lockfile"
flock -x 200
if [ ! -d "libs" ]; then
    mkdir libs
fi
flock -u 200

TOOLS_PATH=$(pwd)/build_tools/tools
cd libs
LIB_PATH=$(pwd)

linux_libc=$(bash "$TOOLS_PATH/linux_libc")
install_dir="zlib/linux-$linux_libc"
exec 201>".build-zlib.lock"
flock -x 201
if [[ -d "$install_dir" || ( "$LINUX_ONLY" != 1 && -d "zlib/windows" ) ]] && [ -t 0 ]; then
    read -r -p "This operation will overwrite an existing build of zlib. Continue? [y/N] " res
    if [[ ! "${res,,}" =~ ^(yes|y)$ ]]; then
        echo "Aborting..."
        exit 0
    fi
fi

"$TOOLS_PATH/update_artifact" "zlib" --invalidate
"$TOOLS_PATH/safe_rm" "$install_dir"
if [[ "$LINUX_ONLY" != 1 ]]; then
    "$TOOLS_PATH/safe_rm" "zlib/windows"
fi

# Fetch version
version=$( cat ../build_tools/dependencies.txt | grep -Po "(?<=^ZLIB=)(.*)$" )

# Clean existing
$TOOLS_PATH/safe_rm "zlib-$version"
$TOOLS_PATH/safe_rm "zlib-$version-linux"
$TOOLS_PATH/safe_rm "zlib-$version-windows"
$TOOLS_PATH/safe_rm "zlib-$version.tar.gz"

# Get Zlib source
wget -q --no-check-certificate "https://github.com/madler/zlib/releases/download/v$version/zlib-$version.tar.gz"
echo "Fetched Zlib archive."

mkdir -p "$install_dir/include" "$install_dir/lib"
if [ "$LINUX_ONLY" != "1" ]; then
    mkdir zlib/windows zlib/windows/include zlib/windows/lib
fi

# Extract archive
tar -xzf "zlib-$version.tar.gz"

# ==== Build in Parallel ====
if [ "$LINUX_ONLY" != "1" ]; then
    cp -r "zlib-$version" "zlib-$version-windows"
fi
mv "zlib-$version" "zlib-$version-linux"

# Update stored license
mv "zlib-$version-linux/LICENSE" ../licenses/zlib_LICENSE.txt

(
    cd "zlib-$version-linux"

    ./configure --static 1> /dev/null
    make -j$(nproc) libz.a &> /dev/null

    cp zlib.h "$LIB_PATH/$install_dir/include/"
    cp zconf.h "$LIB_PATH/$install_dir/include/"
    mv libz.a "$LIB_PATH/$install_dir/lib/"
) &
build_pids=("$!")

if [ "$LINUX_ONLY" != "1" ]; then
    (
        cd "zlib-$version-windows"

        win_prefix=${WIN_PREFIX:-x86_64-w64-mingw32}
        win_cc=${WIN_CC:-x86_64-w64-mingw32-gcc}
        if [[ "$win_prefix" == x86_64-w64-mingw32 ]] && command -v "$win_prefix-gcc-win32" >/dev/null 2>&1; then
            win_cc="$win_prefix-gcc-win32"
        fi

        make -j$(nproc) -f win32/Makefile.gcc libz.a PREFIX="$win_prefix-" CC="$win_cc" > /dev/null

        cp zlib.h "$LIB_PATH/zlib/windows/include/"
        cp zconf.h "$LIB_PATH/zlib/windows/include/"
        mv libz.a "$LIB_PATH/zlib/windows/lib/"
    ) &
    build_pids+=("$!")
fi

build_status=0
for pid in "${build_pids[@]}"; do
    wait "$pid" || build_status=$?
done
if (( build_status != 0 )); then
    exit "$build_status"
fi

# ==== Clean Up ====
cd "$LIB_PATH"
rm -rf "zlib-$version"
rm -rf "zlib-$version-linux"
if [ "$LINUX_ONLY" != "1" ]; then
    rm -rf "zlib-$version-windows"
fi
rm -f "zlib-$version.tar.gz"

# Update artifacts.lock
$TOOLS_PATH/update_artifact "zlib" "$version"

echo "✅ Successfully built Zlib v$version library."