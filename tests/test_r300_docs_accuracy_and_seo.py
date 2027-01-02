import json
import os
import re
import unittest
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEBSITE_DIR = ROOT / "docs" / "website"
HTML_PAGES = [
    "index.html",
    "user-guide.html",
    "downloads.html",
    "about.html",
    "developer-guide.html",
]

HYPE_RE = re.compile(
    r"\b(seamlessly|effortlessly|unleash|game-?changing|revolutionary|supercharge|"
    r"next-?gen|blazingly|magic|magical|unlock the power|cutting-?edge|"
    r"state-?of-?the-?art|world-?class)\b",
    re.I,
)


class TestR300DocsAccuracyAndSeo(unittest.TestCase):
    def test_all_website_pages_have_complete_seo_and_valid_jsonld(self):
        for page in HTML_PAGES:
            txt = (WEBSITE_DIR / page).read_text(encoding="utf-8")
            with self.subTest(page=page):
                self.assertRegex(txt, r'<link\s+rel="canonical"\s+href="https://kazehaya395\.github\.io/lytrize_desktop_official/')
                for prop in ("og:site_name", "og:title", "og:description", "og:type", "og:url", "og:image"):
                    self.assertIn(f'property="{prop}"', txt)
                for name in ("twitter:card", "twitter:title", "twitter:description", "twitter:image"):
                    self.assertIn(f'name="{name}"', txt)
                blocks = re.findall(
                    r'<script\s+type="application/ld\+json">\s*(.*?)\s*</script>',
                    txt,
                    re.S,
                )
                self.assertGreaterEqual(len(blocks), 1, f"{page} missing JSON-LD block")
                for raw in blocks:
                    data = json.loads(raw)
                    self.assertEqual(data.get("@context"), "https://schema.org")

        index_txt = (WEBSITE_DIR / "index.html").read_text(encoding="utf-8")
        raw_index = re.search(
            r'<script\s+type="application/ld\+json">\s*(.*?)\s*</script>',
            index_txt,
            re.S,
        ).group(1)
        graph_types = {node.get("@type") for node in json.loads(raw_index).get("@graph", [])}
        self.assertTrue({"SoftwareApplication", "WebSite", "FAQPage"}.issubset(graph_types))

    def test_zero_broken_local_website_assets(self):
        for page in HTML_PAGES:
            txt = (WEBSITE_DIR / page).read_text(encoding="utf-8")
            refs = re.findall(
                r'(?:src|href|data-src-light|data-src-dark|data-lightbox-src)=["\'](assets/[^"\']+)["\']',
                txt,
            )
            for ref in refs:
                resolved = WEBSITE_DIR / urllib.parse.unquote(ref)
                self.assertTrue(resolved.exists(), f"{page} references missing asset: {ref}")

    def test_zero_ai_hype_and_zero_em_dashes(self):
        files = [ROOT / "README.md", ROOT / "docs" / "USER_GUIDE.md"] + [
            WEBSITE_DIR / p for p in HTML_PAGES
        ]
        for fpath in files:
            txt = fpath.read_text(encoding="utf-8")
            with self.subTest(file=str(fpath.relative_to(ROOT))):
                self.assertEqual(HYPE_RE.findall(txt), [], f"Hype wording found in {fpath.name}")
                self.assertNotIn("—", txt, f"Em-dash found in {fpath.name}")

    def test_handholding_quickstart_and_transparency_notes_present(self):
        for fpath in (ROOT / "docs" / "USER_GUIDE.md", WEBSITE_DIR / "user-guide.html"):
            txt = fpath.read_text(encoding="utf-8")
            self.assertIn("Your First Dashboard in 5 Minutes", txt)
            self.assertIn("What to Expect (Transparency Notes)", txt)
            self.assertIn("21 sidebar modules", txt)
            self.assertIn("file://", txt)
            self.assertNotIn("Unify (Combine & Merge)", txt)
            self.assertNotIn("Unify (Combine &amp; Merge)", txt)

        about_txt = (WEBSITE_DIR / "about.html").read_text(encoding="utf-8")
        self.assertIn("third-party open-source library licenses", about_txt)

    def test_sitemap_valid_and_uses_canonical_root(self):
        tree = ET.parse(WEBSITE_DIR / "sitemap.xml")
        ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
        locs = [el.text for el in tree.findall(".//sm:loc", ns)]
        lastmods = [el.text for el in tree.findall(".//sm:lastmod", ns)]
        self.assertIn("https://kazehaya395.github.io/lytrize_desktop_official/", locs)
        self.assertNotIn("https://kazehaya395.github.io/lytrize_desktop_official/index.html", locs)
        self.assertEqual(len(locs), 5)
        self.assertEqual(len(lastmods), 5)

    def test_robots_txt_and_no_stale_pages_url(self):
        robots_txt = (WEBSITE_DIR / "robots.txt").read_text(encoding="utf-8")
        self.assertIn("Sitemap: https://kazehaya395.github.io/lytrize_desktop_official/sitemap.xml", robots_txt)
        for fname in HTML_PAGES + ["sitemap.xml", "robots.txt"]:
            txt = (WEBSITE_DIR / fname).read_text(encoding="utf-8")
            self.assertNotIn("https://kazehaya395.github.io/lytrize_desktop/", txt, f"Stale URL in {fname}")

    def test_apache_2_0_license_and_notice_alignment(self):
        lic = (ROOT / "LICENSE").read_text(encoding="utf-8")
        notice = (ROOT / "NOTICE").read_text(encoding="utf-8")
        self.assertIn("Apache License", lic)
        self.assertIn("Version 2.0, January 2004", lic)
        self.assertIn("Lytrize Analytics Desktop", notice)
        self.assertIn("Trademark Notice", notice)
        for rel in (
            "LICENSE",
            "docs/TERMS_OF_SERVICE.md",
            "Lytrize.iss",
            "rpm_packaging/lytrize.spec",
            "docs/website/index.html",
            "docs/website/about.html",
            "docs/website/downloads.html",
            "docs/website/assets/js/site-config.js",
            "docs/website/assets/js/layout.js",
        ):
            txt = (ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn("MITNC", txt, f"Stale MITNC reference in {rel}")

    def test_roadmap_section_present_on_website(self):
        idx_txt = (WEBSITE_DIR / "index.html").read_text(encoding="utf-8")
        dl_txt = (WEBSITE_DIR / "downloads.html").read_text(encoding="utf-8")
        for token in ('id="roadmap"', 'href="#roadmap"', "Lyra AI Assistant", "Image Tile Slicer", "ClickHouse"):
            self.assertIn(token, idx_txt)
        self.assertIn("index.html#roadmap", dl_txt)
        self.assertIn("Upcoming Roadmap (v2.1.0", dl_txt)


if __name__ == "__main__":
    unittest.main()
