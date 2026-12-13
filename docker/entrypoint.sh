#!/usr/bin/env bash
set -e

# CD into script directory
cd "$(dirname "$0")/"

# Verify container loader can start Mercury before installing test dependencies
if ! ../bin/mercury -v; then
    echo "Failed to run bin/mercury in this container. Check loader output above and rebuild for the target if needed." >&2
    exit 1
fi

# Detect package manager
chmod +x ../build_tools/tools/getpm
PKG_MGR=$("../build_tools/tools/getpm")

# Install Python dependencies per distro
python=python3
case "$PKG_MGR" in
    apt)
        DEBIAN_FRONTEND=noninteractive apt-get update 1>/dev/null
        # Fall back to pip when distro lacks Python Zstandard package
        zstandard_package=python3-zstandard
        if ! apt-cache show python3-zstandard >/dev/null 2>&1; then
            zstandard_package=python3-venv
        fi
        DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
            python3 python3-brotli "$zstandard_package" python3-psutil \
            php-cgi php-fpm 1>/dev/null
        if [[ "$zstandard_package" == python3-venv ]]; then
            python3 -m venv --system-site-packages /tmp/mercury-test-venv
            python=/tmp/mercury-test-venv/bin/python
            "$python" -m pip install zstandard
        fi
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
