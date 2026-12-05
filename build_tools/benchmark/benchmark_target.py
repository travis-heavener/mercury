#!/usr/bin/env python3
"""Resolve benchmark release archives and verify executable targets."""

import argparse
import struct
import subprocess
from pathlib import Path


# Map target to archive prefix, executable machine type, and runtime
TARGETS = {
    "linux-x86_64-glibc": ("Linux", 62, "glibc"),
    "linux-arm64-glibc": ("Linux_arm64", 183, "glibc"),
    "linux-x86_64-musl": ("Linux_musl_x86_64", 62, "musl"),
    "linux-arm64-musl": ("Linux_musl_arm64", 183, "musl"),
    "windows-x64": ("Windows", 0x8664, "windows"),
    "windows-arm64": ("Windows_arm64", 0xAA64, "windows"),
}

# Returns release archive name for target and version
def archive_name(target, version):
    prefix, _, libc = TARGETS[target]
    # Preserve Debian archive names used by older Linux releases
    if target == "linux-x86_64-glibc":
        parts = tuple(int(part) for part in version.removeprefix("v").split("."))
        if (0, 28, 4) <= parts <= (0, 29, 2):
            prefix = "Debian"
    extension = ".zip" if libc == "windows" else ".tar.gz"
    return f"{prefix}_{version.replace('.', '_')}{extension}"

# Used to verify executable architecture and Linux dynamic loader
def verify_binary(target, path):
    _, machine, libc = TARGETS[target]
    data = Path(path).read_bytes()
    if libc == "windows":
        # Read PE machine type from header offset stored in DOS header
        if len(data) < 64 or data[:2] != b"MZ":
            raise ValueError("Invalid PE executable")
        offset = struct.unpack_from("<I", data, 0x3C)[0]
        if offset + 6 > len(data) or data[offset:offset + 4] != b"PE\0\0":
            raise ValueError("Invalid PE header")
        actual = struct.unpack_from("<H", data, offset + 4)[0]
    else:
        # Read ELF machine type and verify architecture-specific interpreter
        if len(data) < 20 or data[:6] != b"\x7fELF\x02\x01":
            raise ValueError("Expected 64-bit little-endian ELF executable")
        actual = struct.unpack_from("<H", data, 18)[0]
        result = subprocess.run(["readelf", "-lW", str(path)], check=True, capture_output=True, text=True)
        loaders = {
            "linux-x86_64-glibc": "/lib64/ld-linux-x86-64.so.2",
            "linux-arm64-glibc": "/lib/ld-linux-aarch64.so.1",
            "linux-x86_64-musl": "/lib/ld-musl-x86_64.so.1",
            "linux-arm64-musl": "/lib/ld-musl-aarch64.so.1",
        }
        loader = f"[Requesting program interpreter: {loaders[target]}]"
        if loader not in result.stdout:
            # Accept older statically linked x86_64 Linux releases
            if target != "linux-x86_64-glibc" or " INTERP " in result.stdout:
                raise ValueError(f"Expected {libc} dynamic loader")
            dynamic = subprocess.run(["readelf", "-dW", str(path)], check=True, capture_output=True, text=True)
            if "(NEEDED)" in dynamic.stdout:
                raise ValueError("Static executable has dynamic library dependencies")
            print("Static Linux executable: libc cannot be identified from its loader")
    if actual != machine:
        raise ValueError(f"Incorrect architecture for {target}: {actual:#x}")

# Parse target operation and print archive name or verify executable
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("target", choices=TARGETS)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--version")
    group.add_argument("--verify", type=Path)
    args = parser.parse_args()
    if args.version:
        print(archive_name(args.target, args.version))
    else:
        verify_binary(args.target, args.verify)

if __name__ == "__main__":
    main()
