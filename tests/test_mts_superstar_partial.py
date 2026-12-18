"""Offline regression tests: partial MTS Superstar availability must not block other channels."""

import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import import_mts_superstar as m

IDS = ("SuperstarTV1.rs", "SuperstarTV2.rs", "SuperstarTV3.rs")
CODES = ("superstar_tv_hd", "superstar_2_hd", "Superstar_3")
ALIASES = {"SuperstarTV1.rs": "superstar-one", "SuperstarTV2.rs": "superstar-two"}


def events(count=12, described=True):
    base = datetime(2026, 12, 18, 8, 0)
    return [
        {
            "start": (base + timedelta(hours=i)).isoformat(),
            "end": (base + timedelta(hours=i + 1)).isoformat(),
            "title": f"Verified programme {i}",
            "description": f"Official description {i}" if described else "",
        }
        for i in range(count)
    ]


class SuperstarPartialTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        folder = Path(self.temp.name)
        self.guide = folder / "guide.xml"
        self.aliases = folder / "aliases.csv"
        self.aliases.write_text(
            "playlist_tvg_id,guide_id,display_name\n"
            "superstar-one,SuperstarTV1.rs,Superstar One\n"
            "superstar-two,SuperstarTV2.rs,Superstar Two\n",
            encoding="utf-8",
        )
        root = ET.Element("tv")
        for cid in (*IDS, *ALIASES.values()):
            ch = ET.SubElement(root, "channel", id=cid)
            ET.SubElement(ch, "display-name").text = "Original " + cid
            ET.SubElement(ch, "icon", src="https://example.test/original.png")
            p = ET.SubElement(root, "programme", channel=cid,
                              start="20261217080000 +0100", stop="20261217090000 +0100")
            ET.SubElement(p, "title").text = "BASE " + cid
        ET.ElementTree(root).write(self.guide, encoding="utf-8", xml_declaration=True)
        self.products = [
            {"code": code, "name": "SUPERSTAR " + str(i + 1), "programs": events()}
            for i, code in enumerate(CODES)
        ]

    def run_import(self):
        with patch.object(m, "PLAYLIST_ALIASES", self.aliases):
            with patch.object(m, "fetch_products", side_effect=lambda _day: self.products):
                m.main(self.guide)

    def titles(self, cid):
        root = ET.parse(self.guide).getroot()
        return [(p.findtext("title") or "") for p in root.findall("programme")
                if p.get("channel") == cid]

    def test_all_sources_available_preserves_existing_behavior(self):
        self.run_import()
        for cid in IDS:
            self.assertEqual(len(self.titles(cid)), 12)
            self.assertEqual(self.titles(cid)[0], "Verified programme 0")
        self.assertEqual(self.titles("superstar-one"), self.titles(IDS[0]))
        self.assertEqual(self.titles("superstar-two"), self.titles(IDS[1]))

    def test_missing_superstar_two_keeps_base_and_other_channels_refresh(self):
        self.products[1]["programs"] = []
        self.run_import()
        self.assertEqual(len(self.titles(IDS[0])), 12)
        self.assertEqual(len(self.titles(IDS[2])), 12)
        self.assertEqual(self.titles(IDS[1]), ["BASE " + IDS[1]])
        self.assertEqual(self.titles("superstar-two"), ["BASE superstar-two"])
        root = ET.parse(self.guide).getroot()
        ch = next(x for x in root.findall("channel") if x.get("id") == IDS[1])
        self.assertEqual(ch.find("icon").get("src"), "https://example.test/original.png")

    def test_missing_product_entirely_is_optional_for_one_channel(self):
        self.products = [p for p in self.products if p["code"] != CODES[1]]
        self.run_import()
        self.assertEqual(self.titles(IDS[1]), ["BASE " + IDS[1]])
        self.assertEqual(len(self.titles(IDS[0])), 12)

    def test_short_or_undocumented_schedule_skipped_per_channel(self):
        for replacement in (events(9), events(12, described=False)):
            with self.subTest(count=len(replacement)):
                self.products[1]["programs"] = replacement
                self.run_import()
                self.assertEqual(self.titles(IDS[1]), ["BASE " + IDS[1]])
                self.assertEqual(len(self.titles(IDS[0])), 12)

    def test_all_three_missing_fails_and_keeps_file_unmodified(self):
        for p in self.products:
            p["programs"] = []
        original = self.guide.read_bytes()
        with self.assertRaisesRegex(SystemExit, "no channel passed"):
            self.run_import()
        self.assertEqual(self.guide.read_bytes(), original)

    def test_malformed_programme_payload_still_fatal(self):
        self.products[1]["programs"] = "not-a-list"
        original = self.guide.read_bytes()
        with self.assertRaisesRegex(ValueError, "Unexpected MTS programmes format"):
            self.run_import()
        self.assertEqual(self.guide.read_bytes(), original)

    def test_missing_canonical_channel_still_fatal(self):
        tree = ET.parse(self.guide)
        root = tree.getroot()
        for ch in list(root.findall("channel")):
            if ch.get("id") == IDS[1]:
                root.remove(ch)
        tree.write(self.guide, encoding="utf-8", xml_declaration=True)
        original = self.guide.read_bytes()
        with self.assertRaisesRegex(SystemExit, "Missing canonical guide channel"):
            self.run_import()
        self.assertEqual(self.guide.read_bytes(), original)

    def test_fetch_or_parsing_failure_still_fatal(self):
        original = self.guide.read_bytes()
        with patch.object(m, "fetch_products", side_effect=ValueError("Unexpected pagination")):
            with self.assertRaisesRegex(ValueError, "Unexpected pagination"):
                m.main(self.guide)
        self.assertEqual(self.guide.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
