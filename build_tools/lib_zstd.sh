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
install_dir="zstd/linux-$linux_libc"
exec 201>".build-zstd.lock"
flock -x 201
if [[ -d "$install_dir" || ( "$LINUX_ONLY" != 1 && -d "zstd/windows" ) ]] && [ -t 0 ]; then
    read -r -p "This operation will overwrite an existing build of zstd. Continue? [y/N] " res
    if [[ ! "${res,,}" =~ ^(yes|y)$ ]]; then
        echo "Aborting..."
        exit 0
    fi
fi

"$TOOLS_PATH/update_artifact" "zstd" --invalidate
"$TOOLS_PATH/safe_rm" "$install_dir"
if [[ "$LINUX_ONLY" != 1 ]]; then
    "$TOOLS_PATH/safe_rm" "zstd/windows"
fi

# Fetch version
version=$( cat ../build_tools/dependencies.txt | grep -Po "(?<=^ZSTD=)(.*)$" )

# Clean existing
$TOOLS_PATH/safe_rm "zstd-$version"
$TOOLS_PATH/safe_rm "zstd-$version-linux"
$TOOLS_PATH/safe_rm "zstd-$version-windows"
$TOOLS_PATH/safe_rm "zstd-$version.tar.gz"

# Get Zstandard source
wget -q --no-check-certificate "https://github.com/meta/zstd/releases/download/v$version/zstd-$version.tar.gz"
echo "Fetched Zstandard archive."

mkdir -p "$install_dir/include" "$install_dir/lib"
if [ "$LINUX_ONLY" != "1" ]; then
    mkdir zstd/windows zstd/windows/include zstd/windows/lib
fi

# Extract archive
tar -xzf "zstd-$version.tar.gz"

# ==== Build in Parallel ====
if [ "$LINUX_ONLY" != "1" ]; then
    cp -r "zstd-$version" "zstd-$version-windows"
fi
mv "zstd-$version" "zstd-$version-linux"

# Update stored license
mv "zstd-$version-linux/LICENSE" ../licenses/Zstandard_LICENSE.txt

# Disable unused decompression, legacy decoders, dictionary builder, and deprecated APIs
ZSTD_FLAGS="ZSTD_LEGACY_SUPPORT=0 ZSTD_LIB_DECOMPRESSION=0 ZSTD_LIB_DICTBUILDER=0 ZSTD_LIB_DEPRECATED=0"

(
    cd "zstd-$version-linux/lib"
    make -j$(nproc) libzstd.a $ZSTD_FLAGS 1> /dev/null
    cp *.h "$LIB_PATH/$install_dir/include"
    mv libzstd.a "$LIB_PATH/$install_dir/lib"
) &
build_pids=("$!")

if [ "$LINUX_ONLY" != "1" ]; then
    (
        cd "zstd-$version-windows/lib"
        make -j$(nproc) libzstd.a CC="${WIN_CC:-x86_64-w64-mingw32-gcc}" AR="${WIN_PREFIX:-x86_64-w64-mingw32}-ar" $ZSTD_FLAGS 1> /dev/null
        cp *.h "$LIB_PATH/zstd/windows/include"
        mv libzstd.a "$LIB_PATH/zstd/windows/lib"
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
rm -rf "zstd-$version"
rm -rf "zstd-$version-linux"
if [ "$LINUX_ONLY" != "1" ]; then
    rm -rf "zstd-$version-windows"
fi
rm -f "zstd-$version.tar.gz"

# Update artifacts.lock
$TOOLS_PATH/update_artifact "zstd" "$version"

echo "✅ Successfully built Zstandard v$version library."