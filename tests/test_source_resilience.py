"""Offline regression tests for optional broadcaster feed outages."""

import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import import_super_tv_media as supertv
import import_cinemania_telemach as cinema
import import_kids_telemach as kids
import import_regional_epg as regional


def fixture_schedule(n):
    return ("<html><body>" + "".join(
        f"<h2>{8+i:02d}:00 - {9+i:02d}:00</h2><p>Programme {i}</p>"
        for i in range(n)
    ) + "</body></html>").encode("utf-8")


def make_channel(root, cid):
    ch = ET.SubElement(root, "channel", {"id": cid})
    ET.SubElement(ch, "display-name").text = cid
    ET.SubElement(ch, "icon", {"src": "https://example.test/original.png"})
    p = ET.SubElement(root, "programme", {
        "channel": cid, "start": "20270101080000 +0100", "stop": "20270101090000 +0100"
    })
    ET.SubElement(p, "title").text = "OLD " + cid


def titles(root, cid):
    return [p.findtext("title") for p in root.findall("programme") if p.get("channel") == cid]


class OptionalBroadcasterTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.folder = Path(self.directory.name)
        self.guide = self.folder / "guide.xml"
        root = ET.Element("tv")
        for cid in (supertv.CID, cinema.GUIDE_ID, "NickJr.hr", "NickJr.rs", "PinkSuperKids.rs"):
            make_channel(root, cid)
        ET.ElementTree(root).write(self.guide, encoding="utf-8", xml_declaration=True)

    def getroot(self):
        return ET.parse(self.guide).getroot()

    def test_super_short_preserves_previous_programmes(self):
        with patch.object(supertv, "fetch", return_value=fixture_schedule(1)):
            supertv.main(self.guide)
        self.assertEqual(titles(self.getroot(), supertv.CID), ["OLD " + supertv.CID])
        self.assertEqual(self.getroot().find("channel[@id='supermediatelevizija.ba']/icon").get("src"), supertv.LOGO)

    def test_super_healthy_replaces_previous_programmes(self):
        with patch.object(supertv, "fetch", return_value=fixture_schedule(3)):
            supertv.main(self.guide)
        self.assertEqual(titles(self.getroot(), supertv.CID), ["Programme 0", "Programme 1", "Programme 2"])

    def test_super_temporary_network_failure_preserves_guide(self):
        with patch.object(supertv, "fetch", side_effect=URLError("temporary")):
            supertv.main(self.guide)
        self.assertEqual(titles(self.getroot(), supertv.CID), ["OLD " + supertv.CID])

    def test_cinemania_missing_id_preserves_previous_guide(self):
        prior = self.guide.read_bytes()
        with patch.object(cinema, "token", return_value="token"):
            with patch.object(cinema, "request_json", return_value=[]):
                with self.assertRaises(cinema.CinemaniaSourceUnavailable):
                    cinema.main(self.guide)
        self.assertEqual(self.guide.read_bytes(), prior)

    def test_cinemania_wrong_identity_is_fatal(self):
        prior = self.guide.read_bytes()
        with patch.object(cinema, "token", return_value="token"):
            with patch.object(cinema, "request_json", return_value=[{"id": "1522", "name": "Wrong provider"}]):
                with self.assertRaisesRegex(ValueError, "Unexpected Telemach channel 1522"):
                    cinema.main(self.guide)
        self.assertEqual(self.guide.read_bytes(), prior)

    def test_kids_missing_nick_helper_preserves_old_targets_but_updates_pink(self):
        root = self.getroot()
        helper = ET.SubElement(root, "channel", id="PinkSuperKidsTelemach.ba")
        ET.SubElement(helper, "display-name").text = "Super Kids verified"
        ET.SubElement(helper, "icon", {"src": "https://example.test/helper.png"})
        p = ET.SubElement(root, "programme", {
            "channel": "PinkSuperKidsTelemach.ba",
            "start": "20270102080000 +0100",
            "stop": "20270102090000 +0100",
        })
        ET.SubElement(p, "title").text = "Verified Pink programme"
        ET.ElementTree(root).write(self.guide, encoding="utf-8")
        catalogue = [{"id": 1879, "images": [{"path": "/logo.png"}]}]
        with patch.object(kids, "telemach_catalog", return_value=catalogue):
            with patch.object(kids, "download_png", return_value=None):
                kids.main(self.guide, self.folder / "config.js", self.folder / "logos")
        root = self.getroot()
        self.assertEqual(titles(root, "NickJr.hr"), ["OLD NickJr.hr"])
        self.assertEqual(titles(root, "NickJr.rs"), ["OLD NickJr.rs"])
        self.assertEqual(titles(root, "PinkSuperKids.rs"), ["Verified Pink programme"])

    def test_kids_missing_catalogue_network_keeps_original_bytes(self):
        prior = self.guide.read_bytes()
        with patch.object(kids, "telemach_catalog", side_effect=URLError("temporarily down")):
            kids.main(self.guide, self.folder / "config.js", self.folder / "logos")
        self.assertEqual(self.guide.read_bytes(), prior)

    def test_regional_missing_slon_day_keeps_channel_identity(self):
        ET.ElementTree(ET.Element("tv")).write(self.guide, encoding="utf-8")
        cfg = Path(__file__).resolve().parents[1] / "config" / "regional-channels.xml"
        with patch.object(regional, "download", return_value=b"<html><body></body></html>"), \
             patch.object(regional, "parse_tvprogram", return_value=[]), \
             patch.object(regional, "parse_rtvhb", return_value=[]), \
             patch.object(regional, "fetch_mytv", return_value=[]), \
             patch.object(regional, "fetch_rtl_world", return_value=[]), \
             patch.object(regional, "host_logos", return_value=None):
            regional.main(self.guide, cfg, self.folder / "logos.csv", self.folder / "logos")
        root = self.getroot()
        ids = {c.get("id") for c in root.findall("channel")}
        self.assertIn("TVSlonExtra.ba", ids)
        self.assertEqual(titles(root, "TVSlonExtra.ba"), [])


if __name__ == "__main__":
    unittest.main()
