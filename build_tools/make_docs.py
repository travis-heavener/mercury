#!/usr/bin/env python3
"""Generate the website configuration reference from CONFIG.md."""

import re
from pathlib import Path

import markdown


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "CONFIG.md"
TEMPLATE = ROOT / "build_tools" / "docs_template.html"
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
    content = renderer.convert(convert_alerts(source))
    return template.replace("{{TOC}}", toc if toc is not None else renderer.toc).replace("{{CONTENT}}", content)


# Generate static page for local preview and website deployment
def main():
    output = render_docs(SOURCE.read_text(encoding="utf-8"), TEMPLATE.read_text(encoding="utf-8"))
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(output, encoding="utf-8")
    print(f"Generated {OUTPUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
