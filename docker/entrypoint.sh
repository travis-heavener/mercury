#!/usr/bin/env bash
set -e

# CD into script directory
cd "$(dirname "$0")/"

# Detect package manager
chmod +x ../build_tools/tools/getpm
PKG_MGR=$("../build_tools/tools/getpm")

# Compare GLIBC versions
glibc=$(ldd --version | grep -Po "\d+\.\d+$")

if [[ "$glibc" != "$HOST_GLIBC" ]] && [ "$(printf '%s\n' "$glibc" "$HOST_GLIBC" | sort -V | head -n1)" = "$glibc" ]; then
    echo "GLIBC version outdated ($glibc vs $HOST_GLIBC), aborting..."
    exit 1
fi

# Install Python dependencies per distro
python=python3
case "$PKG_MGR" in
    apt)
        DEBIAN_FRONTEND=noninteractive apt-get update 1>/dev/null
        DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
            python3 python3-brotli python3-zstandard python3-psutil \
            php-cgi php-fpm 1>/dev/null
        ;;
    pacman)
        pacman -Syu --noconfirm 1>/dev/null
        pacman -S --noconfirm \
            python python-brotli python-zstandard python-psutil \
            php-cgi php-fpm 1>/dev/null
        ;;
    dnf)
        dnf makecache -y
        dnf install -y \
            gcc python3 python3-devel python3-pip \
            php-cgi php-fpm
        python3 -m venv /tmp/mercury-test-venv
        python=/tmp/mercury-test-venv/bin/python
        "$python" -m pip install brotli zstandard psutil
        ;;
    *)
        echo "Unsupported package manager: $PKG_MGR" >&2
        exit 1
        ;;
esac

# Run tests
set +e
"$python" ../tests/run.py
code=$?
set -e
if [ $code -ne 0 ]; then
    if [ -f ../tests/logs/error.log ]; then cat ../tests/logs/error.log; fi
fi

exit "$code"
