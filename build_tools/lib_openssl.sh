#!/usr/bin/env bash

set -e

case "$(uname -m)" in
    x86_64) linux_target=linux-x86_64 ;;
    aarch64) linux_target=linux-aarch64 ;;
    *) echo "Unsupported OpenSSL build architecture: $(uname -m)" >&2; exit 1 ;;
esac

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
install_dir="openssl/linux-$linux_libc"
exec 201>".build-openssl.lock"
flock -x 201
if [[ -d "$install_dir" || ( "$LINUX_ONLY" != 1 && -d "openssl/windows" ) ]] && [ -t 0 ]; then
    read -r -p "This operation will overwrite an existing build of openssl. Continue? [y/N] " res
    if [[ ! "${res,,}" =~ ^(yes|y)$ ]]; then
        echo "Aborting..."
        exit 0
    fi
fi

"$TOOLS_PATH/update_artifact" "openssl" --invalidate
"$TOOLS_PATH/safe_rm" "$install_dir"
if [[ "$LINUX_ONLY" != 1 ]]; then
    "$TOOLS_PATH/safe_rm" "openssl/windows"
fi

# Fetch version
version=$( cat ../build_tools/dependencies.txt | grep -Po "(?<=^OPENSSL=)(.*)$" )

# Clean existing
$TOOLS_PATH/safe_rm "openssl-$version"
$TOOLS_PATH/safe_rm "openssl-$version-linux"
$TOOLS_PATH/safe_rm "openssl-$version-windows"
$TOOLS_PATH/safe_rm "openssl-$version.tar.gz"

# Get OpenSSL source
wget -q --no-check-certificate "https://github.com/openssl/openssl/releases/download/openssl-$version/openssl-$version.tar.gz"
echo "Fetched OpenSSL archive."

mkdir -p "$install_dir/include" "$install_dir/lib"
if [ "$LINUX_ONLY" != "1" ]; then
    mkdir openssl/windows openssl/windows/include openssl/windows/lib
fi

# Extract archive
tar -xzf "openssl-$version.tar.gz"
echo "Building static libraries, please wait..."

# ==== Build in Parallel ====
if [ "$LINUX_ONLY" != "1" ]; then
    cp -r "openssl-$version" "openssl-$version-windows"
fi
mv "openssl-$version" "openssl-$version-linux"

# Update stored license
mv "openssl-$version-linux/LICENSE.txt" ../licenses/OpenSSL_LICENSE.txt

# Disable unused CLI apps, protocols, transports, and legacy ciphers
OPENSSL_OPTS="no-shared no-dso no-asm no-comp no-tests no-docs no-legacy no-apps no-quic no-dtls no-sctp no-cms no-cmp no-ts no-ocsp no-srp no-psk no-ct no-dsa no-des no-rc2 no-rc4 no-idea no-seed no-aria no-bf no-cast no-camellia no-sm2 no-sm3 no-sm4 no-md4 no-mdc2 no-whirlpool no-rmd160"

(
    cd "openssl-$version-linux"

    ./Configure "$linux_target" $OPENSSL_OPTS --prefix="$LIB_PATH/$install_dir" 1> /dev/null
    make -j$(nproc) build_libs &>/dev/null
    make install_dev &>/dev/null

    # Move library files
    if [ -d "$LIB_PATH/$install_dir/lib64" ]; then
        mv "$LIB_PATH/$install_dir/lib64/"*.a "$LIB_PATH/$install_dir/lib" 2>/dev/null || true
        rm -rf "$LIB_PATH/$install_dir/lib64"
    fi
    rm -rf "$LIB_PATH/$install_dir/bin"
) &
build_pids=("$!")

if [ "$LINUX_ONLY" != "1" ]; then
    (
        cd "openssl-$version-windows"

        win_prefix=${WIN_PREFIX:-x86_64-w64-mingw32}
        if [[ "$win_prefix" == aarch64-w64-mingw32 ]]; then
            CC=clang CXX=clang++ AR=ar RANLIB=ranlib ./Configure mingwarm64 $OPENSSL_OPTS \
                --cross-compile-prefix="$win_prefix-" --libdir=lib --prefix="$LIB_PATH/openssl/windows" > /dev/null
        else
            ./Configure mingw64 $OPENSSL_OPTS --cross-compile-prefix="$win_prefix-" \
                enable-ec_nistp_64_gcc_128 --prefix="$LIB_PATH/openssl/windows" > /dev/null
        fi
        make -j$(nproc) build_libs &>/dev/null
        make install_dev &>/dev/null

        # Move library files
        if [ -d "$LIB_PATH/openssl/windows/lib64" ]; then
            mv "$LIB_PATH/openssl/windows/lib64/"*.a "$LIB_PATH/openssl/windows/lib" 2>/dev/null || true
            rm -rf "$LIB_PATH/openssl/windows/lib64"
        fi
        rm -rf "$LIB_PATH/openssl/windows/bin"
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
rm -f "openssl-$version.tar.gz"
rm -rf "openssl-$version-linux"
if [ "$LINUX_ONLY" != "1" ]; then
    rm -rf "openssl-$version-windows"
fi

# Update artifacts.lock
$TOOLS_PATH/update_artifact "openssl" "$version"

echo "✅ Successfully built OpenSSL v$version library."
