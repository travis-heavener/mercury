#!/usr/bin/env python3
"""Verify and label emulated Windows benchmark servers."""

import argparse
import json
import struct
from pathlib import Path

from benchmark import Discovery


# Returns Windows executable architecture from PE header
def pe_architecture(path):
    data = Path(path).read_bytes()
    if len(data) < 64 or data[:2] != b"MZ":
        raise ValueError(f"Invalid PE executable: {path}")
    offset = struct.unpack_from("<I", data, 0x3C)[0]
    if offset + 6 > len(data) or data[offset:offset + 4] != b"PE\0\0":
        raise ValueError(f"Invalid PE header: {path}")
    machine = struct.unpack_from("<H", data, offset + 4)[0]
    architectures = {0x14C: "x86", 0x8664: "x64"}
    if machine not in architectures:
        raise ValueError(f"Expected emulated x86 or x64 executable: {path} ({machine:#x})")
    return architectures[machine]


# Resolve requested competitors and verify their executable architectures
def competitor_architectures(servers):
    architectures = {}
    for name in ("apache", "nginx"):
        if name not in servers:
            continue
        path = getattr(Discovery, f"find_{name}")()
        if not path:
            raise FileNotFoundError(f"Requested {name} executable not found")
        architectures[name] = pe_architecture(path)
        print(f"{name}: {path} ({architectures[name]} emulated)")
    return architectures


# Update report headings and JSON metadata with verified architectures
def label_reports(markdown_path, json_path, architectures):
    report = json.loads(json_path.read_text(encoding="utf-8"))
    markdown = markdown_path.read_text(encoding="utf-8")
    for name, arch in architectures.items():
        summary = report["summaries"][name]
        original = f"{name.capitalize()} ({summary['version']})"
        label = f"{name.capitalize()} ({summary['version']}, {arch} emulated)"
        if original not in markdown:
            raise ValueError(f"Missing {name} benchmark heading")
        markdown = markdown.replace(original, label, 1)
        summary["architecture"] = arch
        summary["execution"] = "emulated"
    markdown_path.write_text(markdown, encoding="utf-8")
    json_path.write_text(json.dumps(report, indent=4) + "\n", encoding="utf-8")


# Verify competitors before benchmark and label completed reports
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--servers", required=True)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    servers = {name.strip().lower() for name in args.servers.split(",")}
    architectures = competitor_architectures(servers)
    if args.report:
        label_reports(args.report.with_suffix(".md"), args.report.with_suffix(".json"), architectures)


if __name__ == "__main__":
    main()
