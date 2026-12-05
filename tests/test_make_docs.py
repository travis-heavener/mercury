#!/usr/bin/env python3
"""Verify configuration documentation generation."""

import unittest
from html.parser import HTMLParser

from build_tools.make_docs import SOURCE, TEMPLATE, render_docs


# Collect local anchors to detect broken documentation links
class AnchorParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.links = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs: self.ids.append(attrs["id"])
        if tag == "a" and attrs.get("href", "").startswith("#"):
            self.links.append(attrs["href"][1:])


class DocsGeneratorTests(unittest.TestCase):
    def test_current_reference_has_valid_anchors(self):
        page = render_docs(SOURCE.read_text(encoding="utf-8"), TEMPLATE.read_text(encoding="utf-8"))
        parser = AnchorParser()
        parser.feed(page)
        self.assertEqual(len(parser.ids), len(set(parser.ids)))
        self.assertFalse(set(parser.links) - set(parser.ids))
        self.assertIn("match--filterifheadermatch", parser.ids)
        self.assertIn('<span class="nt">&lt;DocumentRoot&gt;</span>', page)
        self.assertIn("<table>", page)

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
