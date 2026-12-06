#!/usr/bin/env python3
"""Generate the website configuration reference from CONFIG.md."""

import html
import re
from pathlib import Path

import markdown


ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "CONFIG.md"
TEMPLATE = ROOT / "build_tools" / "docs" / "docs_template.html"
OUTPUT = ROOT / "website" / "docs" / "index.html"


# Return GitHub-compatible heading anchors for existing configuration links
def github_slugify(value, separator):
    value = value.lower()
    value = "".join(char for char in value if char.isalnum() or char in " _-")
    return value.replace(" ", separator)


# Convert GitHub alert markers into readable blockquote headings
def convert_alerts(source):
    lines = source.splitlines(keepends=True)
    fence = None
    for index, line in enumerate(lines):
        match = re.match(r"^\s*(`{3,}|~{3,})", line)
        if match:
            marker = match.group(1)
            if fence is None:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence):
                fence = None
            continue
        if fence is None:
            lines[index] = re.sub(
                r"^([ \t]*>[ \t]*)\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\][ \t]*(?:\r?\n)?$",
                lambda alert: f"{alert.group(1)}**{alert.group(2).title()}**\n{alert.group(1).rstrip()}\n",
                line,
                flags=re.IGNORECASE,
            )
    return "".join(lines)


# Arrange complete setting sections in table-of-contents order
def reorder_sections(source, toc_source):
    config = re.search(r"(?m)^# Config[ \t]*$", source)
    if not config: return source

    lines = source[config.end():].splitlines(keepends=True)
    preamble = []
    sections = []
    suffix = []
    current = None
    fence = None
    for index, line in enumerate(lines):
        # Ignore headings inside fenced examples
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})([^\r\n]*)", line)
        if marker:
            token, rest = marker.groups()
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence) and not rest.strip():
                fence = None
        elif fence is None:
            if re.match(r"^#{1,2}[ \t]+", line):
                suffix = lines[index:]
                break
            heading = re.match(r"^###[ \t]+(.+?)[ \t]*#*[ \t]*$", line.rstrip("\r\n"))
            if heading:
                title = markdown.markdown(heading.group(1), output_format="html5")
                title = html.unescape(re.sub(r"<[^>]+>", "", title))
                current = (github_slugify(title, "-"), [])
                sections.append(current)
        if current is None:
            preamble.append(line)
        else:
            current[1].append(line)

    # Keep unmatched sections in source order without discarding content
    ordered = []
    remaining = list(sections)
    for anchor in re.findall(r"(?m)^[ \t]*[-*+][ \t]+\[[^\]]+\]\(#([^\s)]+)\)", toc_source):
        match = next((section for section in remaining if section[0] == anchor), None)
        if match:
            ordered.append(match)
            remaining.remove(match)
    return source[:config.end()] + "".join(preamble) + "".join("".join(lines) for _, lines in ordered + remaining) + "".join(suffix)


# Render configuration content and generate heading navigation
def render_docs(source, template):
    # Extract grouped navigation from source table of contents
    toc_match = re.search(r"(?ms)^## Table of Contents[ \t]*\r?\n(.*?)(?=^# Config[ \t]*$)", source)
    if toc_match:
        toc = markdown.markdown(toc_match.group(1), extensions=["sane_lists"], output_format="html5")
        # Wrap category headings and their links in native disclosure controls
        toc = re.sub(
            r"<h3>(.*?)</h3>(.*?)(?=<h3>|\Z)",
            lambda section: f'<details class="docs-group" open><summary>{section.group(1)}</summary>{section.group(2)}</details>',
            toc,
            flags=re.DOTALL,
        )
        source = source[:toc_match.start()] + source[toc_match.end():]
        source = reorder_sections(source, toc_match.group(1))
    else:
        toc = None
    renderer = markdown.Markdown(
        extensions=["toc", "tables", "fenced_code", "codehilite", "sane_lists"],
        extension_configs={
            "toc": {"slugify": github_slugify, "toc_depth": "2-4", "permalink": "#"},
            "codehilite": {"guess_lang": False, "css_class": "codehilite"},
        },
        output_format="html5",
    )
    # Keep settings beneath Config in a sequential heading hierarchy
    source = re.sub(r"(?m)^# Config[ \t]*$", "## Config", source, count=1)
    content = renderer.convert(convert_alerts(source))
    # Allow keyboard users to scroll wide tables
    content = content.replace("<table>", '<table tabindex="0">')
    return template.replace("{{TOC}}", toc if toc is not None else renderer.toc).replace("{{CONTENT}}", content)


# Generate static page for local preview and website deployment
def main():
    output = render_docs(SOURCE.read_text(encoding="utf-8"), TEMPLATE.read_text(encoding="utf-8"))
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(output, encoding="utf-8")
    print(f"Generated {OUTPUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
