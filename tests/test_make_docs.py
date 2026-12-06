#!/usr/bin/env python3
"""Verify configuration documentation generation."""

import re
import unittest
from html.parser import HTMLParser

from build_tools.docs.make_docs import SOURCE, TEMPLATE, render_docs


# Collect local anchors to detect broken documentation links
class AnchorParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.links = []
        self.in_main = False
        self.settings = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "main": self.in_main = True
        if tag == "h3" and self.in_main: self.settings.append(attrs.get("id"))
        if "id" in attrs: self.ids.append(attrs["id"])
        if tag == "a" and attrs.get("href", "").startswith("#"):
            self.links.append(attrs["href"][1:])

    def handle_endtag(self, tag):
        if tag == "main": self.in_main = False


class DocsGeneratorTests(unittest.TestCase):
    def test_current_reference_has_valid_anchors(self):
        source = SOURCE.read_text(encoding="utf-8")
        page = render_docs(source, TEMPLATE.read_text(encoding="utf-8"))
        parser = AnchorParser()
        parser.feed(page)
        self.assertEqual(len(parser.ids), len(set(parser.ids)))
        self.assertFalse(set(parser.links) - set(parser.ids))
        self.assertIn("match--filterifheadermatch", parser.ids)
        self.assertIn('<span class="nt">&lt;DocumentRoot&gt;</span>', page)
        self.assertIn('<table tabindex="0">', page)
        toc = source.split("## Table of Contents", 1)[1].split("\n# Config\n", 1)[0]
        links = re.findall(r"(?m)^[ \t]*- \[[^\]]+\]\(#([^)]+)\)", toc)
        order = [link for link in links if link in parser.settings]
        self.assertEqual(parser.settings[:len(order)], order)

    def test_sidebar_uses_source_categories(self):
        source = """# Reference

## Table of Contents

### Networking
- [Port](#port)

# Config

### Port
Server port.
"""
        page = render_docs(source, "<nav>{{TOC}}</nav><main>{{CONTENT}}</main>")
        navigation, content = page.split("</nav>")
        self.assertIn('<details class="docs-group" open><summary>Networking</summary>', navigation)
        self.assertIn('<a href="#port">Port</a>', navigation)
        self.assertNotIn("Networking", content)

    def test_setting_sections_follow_sidebar_without_losing_content(self):
        source = """# Reference

## Table of Contents

### Settings
- [Second](#second)
- [First](#first)

# Config

### First
First details.

#### First subsection
Subsection details.

```text
### Not a heading
```

### Second
Second details.

### Unlisted
Still available.

## Appendix
Appendix details.
"""
        page = render_docs(source, "<main>{{CONTENT}}</main>")
        self.assertLess(page.index('id="second"'), page.index('id="first"'))
        self.assertLess(page.index('id="first"'), page.index('id="first-subsection"'))
        self.assertLess(page.index('id="first-subsection"'), page.index('id="unlisted"'))
        self.assertLess(page.index('id="unlisted"'), page.index('id="appendix"'))
        self.assertIn("### Not a heading", page)
        self.assertIn("Subsection details.", page)
        self.assertIn("Still available.", page)
        self.assertIn("Appendix details.", page)

    def test_new_headings_alerts_and_fenced_content(self):
        source = """# Reference

### New Setting

> [!TIP]
> Choose a value.

```xml
<Setting enabled="true" />
```

```text
> [!NOTE]
```
"""
        page = render_docs(source, "{{TOC}}\n{{CONTENT}}")
        self.assertIn('href="#new-setting"', page)
        self.assertIn('<h3 id="new-setting">', page)
        self.assertIn("<strong>Tip</strong>", page)
        self.assertIn("Choose a value.", page)
        self.assertEqual(page.count("<blockquote>"), 1)
        self.assertIn("[!NOTE]", page)
        self.assertIn('class="nt"', page)


if __name__ == "__main__":
    unittest.main()
