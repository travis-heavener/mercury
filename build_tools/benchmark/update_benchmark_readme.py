#!/usr/bin/env python3
"""
Updates Performance tables in README.md from benchmark markdown outputs
"""

import argparse
import html
import os
import re
import sys
from typing import Optional, Tuple


# Render benchmark bars from the same values displayed in README tables
def website_chart(table: str, metric: str, title: str) -> str:
    rows = [[cell.strip().strip("*") for cell in line.strip().strip("|").split("|")]
            for line in table.splitlines() if line.startswith("|")]
    if not rows: return ""
    row = next((row for row in rows[2:] if row and (
        re.fullmatch(r"Req / Second \(([^)]+)\)", row[0]) if metric == "throughput"
        else row[0] == "Avg. Load Memory")), None)
    if not row: return ""
    values = []
    unit = "rps" if metric == "throughput" else "MB"
    for index, column in enumerate(rows[0]):
        name = re.fullmatch(r"(Mercury|Apache|Nginx) \(([^)]+)\)", column)
        if not name or index >= len(row): continue
        value = row[index]
        if not re.fullmatch(r"[0-9][0-9,]*(?:\.[0-9]+)? " + unit, value): continue
        values.append((name.group(1), name.group(2), value, float(value.split()[0].replace(",", ""))))
    if not values: return ""
    maximum = max(value[3] for value in values)
    detail = re.search(r"\(([^)]+)\)", row[0])
    label = f"{title} · {detail.group(1)}" if detail and metric == "throughput" else title
    direction = "Higher is better" if metric == "throughput" else "Lower is better"
    bars = []
    for name, version, value, number in values:
        width = number / maximum * 100 if maximum else 0
        bars.append(f'<div class="benchmark-row"><span>{html.escape(name)} <small>{html.escape(version)}</small></span>'
                    f'<div class="benchmark-track" aria-hidden="true"><span class="benchmark-fill '
                    f'{"is-mercury" if name == "Mercury" else ""}" style="width:{width:.2f}%"></span></div>'
                    f'<strong>{html.escape(value)}</strong></div>')
    return f'<section class="benchmark-group"><h3>{html.escape(label)}</h3><p>{direction}</p>{"".join(bars)}</section>'


# Update only the generated benchmark chart on the landing page
def update_website_content(content: str, linux_table: str, windows_table: str) -> str:
    start = "<!-- benchmark-summary:start -->"
    end = "<!-- benchmark-summary:end -->"
    if content.count(start) != 1 or content.count(end) != 1 or content.index(start) >= content.index(end):
        raise ValueError("Website benchmark summary markers are missing or duplicated")
    platforms = []
    for table, label in ((linux_table, "Linux x86_64 · glibc"), (windows_table, "Windows x64")):
        charts = [website_chart(table, "throughput", "Throughput"),
                  website_chart(table, "memory", "Load memory")]
        if any(charts):
            platforms.append(f'<details class="benchmark-platform" open><summary>{label}</summary>'
                             f'<div class="benchmark-metrics">{"".join(charts)}</div></details>')
    text = "".join(platforms) or "<p>See our latest benchmark results.</p>"
    before, rest = content.split(start, 1)
    _, after = rest.split(end, 1)
    return f"{before}{start}{text}{end}{after}"


def extract_table_and_footnote(content: str) -> Tuple[str, Optional[str]]:
    # Strip leading and trailing whitespace
    text = content.strip()
    footnote = None

    # Search for trailing baseline footnote
    footnote_match = re.search(r"(\*[Bb]aseline averages[^\n]+\*)\s*$", text)
    if footnote_match:
        footnote = footnote_match.group(1).strip()
        table_text = text[: footnote_match.start()].strip()
    else:
        table_text = text

    return table_text, footnote


def resolve_md_file(path: Optional[str]) -> Optional[str]:
    # Resolve path to markdown file from directory or file path
    if not path or not os.path.exists(path):
        return None
    if os.path.isfile(path):
        return path
    if os.path.isdir(path):
        for entry in sorted(os.listdir(path)):
            if entry.endswith(".md"):
                return os.path.join(path, entry)
    return None


def update_readme(
    readme_path: str,
    linux_md_path: Optional[str] = None,
    windows_md_path: Optional[str] = None,
    dry_run: bool = False,
    website_path: Optional[str] = None,
) -> bool:
    if not os.path.exists(readme_path):
        print(f"Error: README file not found: {readme_path}", file=sys.stderr)
        return False

    with open(readme_path, "r", encoding="utf-8") as f:
        readme_content = f.read()

    # Locate Performance section boundaries
    perf_header = "### Performance"
    if perf_header not in readme_content:
        print(f"Error: Could not locate '{perf_header}' in {readme_path}", file=sys.stderr)
        return False

    start_idx = readme_content.find(perf_header)

    # Find separator following Performance section
    separator_match = re.search(r"\n+---\n", readme_content[start_idx:])
    if not separator_match:
        print(
            f"Error: Could not locate section end delimiter '---' after {perf_header}",
            file=sys.stderr,
        )
        return False

    perf_section = readme_content[start_idx : start_idx + separator_match.start()]
    trailing_content = readme_content[start_idx + separator_match.end() :]

    # Parse new content
    linux_table = None
    windows_table = None
    footnote = None

    linux_file = resolve_md_file(linux_md_path)
    windows_file = resolve_md_file(windows_md_path)
    if (linux_md_path and not linux_file) or (windows_md_path and not windows_file):
        print("Error: Requested benchmark Markdown input is missing", file=sys.stderr)
        return False

    if linux_file:
        with open(linux_file, "r", encoding="utf-8") as f:
            tbl, fn = extract_table_and_footnote(f.read())
            linux_table = tbl
            if fn:
                footnote = fn

    if windows_file:
        with open(windows_file, "r", encoding="utf-8") as f:
            tbl, fn = extract_table_and_footnote(f.read())
            windows_table = tbl
            if fn:
                footnote = fn

    if not linux_table and not windows_table:
        print("Error: No valid benchmark inputs provided via --linux or --windows", file=sys.stderr)
        return False

    # Default footnote fallback if none found in outputs
    if not footnote:
        footnote = "*Baseline averages across 5 separate trials over loopback using tests/conf_files/benchmark.*"

    # Extract existing Linux and Windows blocks if updating only one platform
    existing_linux_match = re.search(
        r"(#### Linux[^\n]*\n\n\|.*?)(?=\n\n####|\n\n\*[Bb]aseline|\Z)", perf_section, re.DOTALL
    )
    existing_windows_match = re.search(
        r"(#### Windows[^\n]*\n\n\|.*?)(?=\n\n####|\n\n\*[Bb]aseline|\Z)", perf_section, re.DOTALL
    )

    final_linux = (
        linux_table or (existing_linux_match.group(1) if existing_linux_match else "")
    ).strip()
    final_windows = (
        windows_table or (existing_windows_match.group(1) if existing_windows_match else "")
    ).strip()

    # Reassemble performance block
    section_intro = "### Performance\n\nThe following measurements compare Mercury, Apache, and Nginx under the benchmark conditions listed below:"
    blocks = [section_intro]
    if final_linux:
        blocks.append(final_linux)
    if final_windows:
        blocks.append(final_windows)
    blocks.append(footnote)

    new_perf_section = "\n\n".join(blocks)

    updated_readme = (
        readme_content[:start_idx]
        + new_perf_section
        + "\n\n---\n\n"
        + trailing_content.lstrip("\n")
    )

    updated_website = None
    if website_path:
        try:
            with open(website_path, "r", encoding="utf-8") as f:
                updated_website = update_website_content(f.read(), final_linux, final_windows)
        except (OSError, ValueError) as error:
            print(f"Error updating website benchmark summary: {error}", file=sys.stderr)
            return False

    if dry_run:
        print("=== DRY RUN: Updated Performance Section ===")
        print(new_perf_section)
        print("===========================================")
        return True

    with open(readme_path, "w", encoding="utf-8") as f:
        f.write(updated_readme)

    if website_path and updated_website is not None:
        with open(website_path, "w", encoding="utf-8") as f:
            f.write(updated_website)

    print(f"Successfully updated Performance section in {readme_path}")
    return True


def main():
    parser = argparse.ArgumentParser(description="Update Performance benchmark tables in README.md")
    parser.add_argument("--readme", default="README.md", help="Path to README.md file")
    parser.add_argument("--linux", help="Path to Linux benchmark markdown output")
    parser.add_argument("--windows", help="Path to Windows benchmark markdown output")
    parser.add_argument("--website", help="Path to landing page HTML to update")
    parser.add_argument(
        "--dry-run", action="store_true", help="Print updated section without writing to file"
    )

    args = parser.parse_args()

    success = update_readme(
        readme_path=args.readme,
        linux_md_path=args.linux,
        windows_md_path=args.windows,
        dry_run=args.dry_run,
        website_path=args.website,
    )

    if not success:
        sys.exit(1)


if __name__ == "__main__":
    main()
