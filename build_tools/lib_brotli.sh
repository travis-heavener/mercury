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

# Clean existing
linux_libc=$(bash "$TOOLS_PATH/linux_libc")
install_dir="brotli/linux-$linux_libc"
exec 201>".build-brotli.lock"
flock -x 201
if [[ -d "$install_dir" || ( "$LINUX_ONLY" != 1 && -d "brotli/windows" ) ]] && [ -t 0 ]; then
    read -r -p "This operation will overwrite an existing build of brotli. Continue? [y/N] " res
    if [[ ! "${res,,}" =~ ^(yes|y)$ ]]; then
        echo "Aborting..."
        exit 0
    fi
fi

"$TOOLS_PATH/update_artifact" "brotli" --invalidate
"$TOOLS_PATH/safe_rm" "$install_dir"
if [[ "$LINUX_ONLY" != 1 ]]; then
    "$TOOLS_PATH/safe_rm" "brotli/windows"
fi

# Fetch version
version=$( cat ../build_tools/dependencies.txt | grep -Po "(?<=^BROTLI=)(.*)$" )

# Clean existing
$TOOLS_PATH/safe_rm "brotli-$version.tar.gz"
$TOOLS_PATH/safe_rm "brotli-$version"
$TOOLS_PATH/safe_rm "brotli-$version-linux"
$TOOLS_PATH/safe_rm "brotli-$version-windows"

# Download Brotli tarball
wget -q --no-check-certificate "https://github.com/google/brotli/archive/refs/tags/v$version.tar.gz" -O "brotli-$version.tar.gz"
echo "Fetched Brotli archive."

mkdir -p "$install_dir/include" "$install_dir/lib"

if [ "$LINUX_ONLY" != "1" ]; then
    mkdir brotli/windows brotli/windows/include brotli/windows/lib
fi

# Extract archive
tar -xzf "brotli-$version.tar.gz"

# ==== Build in Parallel ====
if [ "$LINUX_ONLY" != "1" ]; then
    cp -r "brotli-$version" "brotli-$version-windows"
fi
mv "brotli-$version" "brotli-$version-linux"

# Update stored license
mv "brotli-$version-linux/LICENSE" ../licenses/Brotli_LICENSE.txt

(
    cd "brotli-$version-linux"
    mkdir build && cd build

    cmake .. \
        -DCMAKE_BUILD_TYPE=Release \
        -DBROTLI_BUNDLED_MODE=ON \
        -DBROTLI_BUILD_TOOLS=OFF \
        -DBROTLI_DISABLE_TESTS=ON \
        -DBUILD_SHARED_LIBS=OFF &> /dev/null
    make -j$(nproc) brotlienc brotlicommon &> /dev/null

    # Move library files
    mv *.a "$LIB_PATH/$install_dir/lib"
    cp -r ../c/include "$LIB_PATH/$install_dir"
) &
build_pids=("$!")

if [ "$LINUX_ONLY" != "1" ]; then
    (
        cd "brotli-$version-windows"
        mkdir build && cd build

        cmake .. \
            -DCMAKE_SYSTEM_NAME=Windows \
            -DCMAKE_C_COMPILER="${WIN_CC:-x86_64-w64-mingw32-gcc}" \
            -DCMAKE_BUILD_TYPE=Release \
            -DBROTLI_BUNDLED_MODE=ON \
            -DBROTLI_BUILD_TOOLS=OFF \
            -DBROTLI_DISABLE_TESTS=ON \
            -DBUILD_SHARED_LIBS=OFF &> /dev/null
        make -j$(nproc) brotlienc brotlicommon &> /dev/null

        # Move library files
        mv *.a "$LIB_PATH/brotli/windows/lib"
        cp -r ../c/include "$LIB_PATH/brotli/windows"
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
rm -f "brotli-$version.tar.gz"
rm -rf "brotli-$version-linux"

if [ "$LINUX_ONLY" != "1" ]; then
    rm -rf "brotli-$version-windows"
fi

# Update artifacts.lock
$TOOLS_PATH/update_artifact "brotli" "$version"

echo "✅ Successfully built Brotli v$version library."