"""Unit tests for the eSCL helpers, using a (redacted) real capabilities document."""

from __future__ import annotations

import importlib
import sys
import types
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_PKG = _ROOT / "custom_components" / "print_hub"
if "print_hub" not in sys.modules:
    stub = types.ModuleType("print_hub")
    stub.__path__ = [str(_PKG)]
    sys.modules["print_hub"] = stub
escl = importlib.import_module("print_hub.escl")

CAPS_XML = (_ROOT / "tests" / "fixtures" / "escl-capabilities.xml").read_bytes()

ADF_XML = b"""<?xml version="1.0"?>
<scan:ScannerCapabilities xmlns:scan="http://schemas.hp.com/imaging/escl/2011/05/03" xmlns:pwg="http://www.pwg.org/schemas/2010/12/sm">
  <pwg:Version>2.0</pwg:Version>
  <pwg:MakeAndModel>Example MFP</pwg:MakeAndModel>
  <scan:Platen><scan:PlatenInputCaps>
    <scan:MaxWidth>2550</scan:MaxWidth><scan:MaxHeight>3508</scan:MaxHeight>
    <scan:ColorModes><scan:ColorMode>RGB24</scan:ColorMode></scan:ColorModes>
    <scan:DocumentFormats><pwg:DocumentFormat>application/pdf</pwg:DocumentFormat></scan:DocumentFormats>
    <scan:XResolution>200</scan:XResolution><scan:XResolution>300</scan:XResolution>
  </scan:PlatenInputCaps></scan:Platen>
  <scan:Adf>
    <scan:AdfSimplexInputCaps>
      <scan:MaxWidth>2550</scan:MaxWidth><scan:MaxHeight>4200</scan:MaxHeight>
      <scan:ColorModes><scan:ColorMode>RGB24</scan:ColorMode><scan:ColorMode>Grayscale8</scan:ColorMode></scan:ColorModes>
      <scan:DocumentFormats><pwg:DocumentFormat>application/pdf</pwg:DocumentFormat></scan:DocumentFormats>
    </scan:AdfSimplexInputCaps>
    <scan:AdfDuplexInputCaps><scan:MaxWidth>2550</scan:MaxWidth><scan:MaxHeight>4200</scan:MaxHeight></scan:AdfDuplexInputCaps>
  </scan:Adf>
</scan:ScannerCapabilities>"""


class CapabilitiesTests(unittest.TestCase):
    def test_real_flatbed_document(self) -> None:
        caps = escl.parse_capabilities(CAPS_XML)
        self.assertEqual(caps.make_and_model, "Smart Tank 580-590 series")
        self.assertEqual(caps.version, "2.63")
        self.assertEqual(list(caps.sources), ["Platen"])
        p = caps.sources["Platen"]
        self.assertEqual(set(p.color_modes), {"BlackAndWhite1", "Grayscale8", "RGB24"})
        self.assertIn("application/pdf", p.formats)
        self.assertIn("image/jpeg", p.formats)
        self.assertEqual(p.resolutions, (75, 100, 150, 200, 300, 400, 600, 1200))
        self.assertEqual((p.max_width, p.max_height), (2550, 3508))
        self.assertFalse(p.duplex)

    def test_feeder_and_plain_resolution_elements(self) -> None:
        caps = escl.parse_capabilities(ADF_XML)
        self.assertEqual(set(caps.sources), {"Platen", "Feeder"})
        self.assertEqual(caps.sources["Platen"].resolutions, (200, 300))
        self.assertTrue(caps.sources["Feeder"].duplex)
        self.assertEqual(caps.sources["Feeder"].max_height, 4200)

    def test_bad_documents(self) -> None:
        with self.assertRaises(escl.EsclError):
            escl.parse_capabilities(b"<html>not xml")
        with self.assertRaises(escl.EsclError):
            escl.parse_capabilities(b"<x/>")
        with self.assertRaises(escl.EsclError):
            escl.parse_capabilities(b'<scan:ScannerCapabilities xmlns:scan="http://schemas.hp.com/imaging/escl/2011/05/03"/>')

    def test_status(self) -> None:
        xml = b'<scan:ScannerStatus xmlns:scan="http://schemas.hp.com/imaging/escl/2011/05/03" xmlns:pwg="http://www.pwg.org/schemas/2010/12/sm"><pwg:State>Idle</pwg:State></scan:ScannerStatus>'
        self.assertEqual(escl.parse_status(xml), "Idle")
        self.assertEqual(escl.parse_status(b"<ScannerStatus/>"), "Unknown")


class SettingsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.caps = escl.parse_capabilities(CAPS_XML)

    def _parsed(self, **kwargs):
        root = ET.fromstring(escl.build_scan_settings(self.caps, **kwargs))
        return {escl._local(el.tag): (el.text or "").strip() for el in root.iter()}

    def test_defaults(self) -> None:
        v = self._parsed()
        self.assertEqual(v["InputSource"], "Platen")
        self.assertEqual(v["ColorMode"], "RGB24")
        self.assertEqual((v["XResolution"], v["YResolution"]), ("300", "300"))
        self.assertEqual(v["DocumentFormat"], "application/pdf")
        self.assertEqual((v["Width"], v["Height"]), ("2480", "3508"))
        self.assertEqual(v["Version"], "2.63")
        self.assertEqual(v["ContentRegionUnits"], "escl:ThreeHundredthsOfInches")

    def test_options(self) -> None:
        v = self._parsed(color="grayscale", resolution=600, document_format="jpeg", paper="a5")
        self.assertEqual(v["ColorMode"], "Grayscale8")
        self.assertEqual(v["XResolution"], "600")
        self.assertEqual(v["DocumentFormat"], "image/jpeg")
        self.assertEqual((v["Width"], v["Height"]), ("1748", "2480"))

    def test_element_order_is_the_one_scanners_expect(self) -> None:
        xml = escl.build_scan_settings(self.caps).decode()
        order = ["Version", "ScanRegions", "InputSource", "ColorMode", "XResolution", "YResolution", "DocumentFormat"]
        positions = [xml.index(f":{name}>") for name in order]
        self.assertEqual(positions, sorted(positions))

    def test_choices_the_scanner_cannot_do_are_refused(self) -> None:
        for kwargs in (
            {"source": "Feeder"},
            {"color": "neon"},
            {"resolution": 250},
            {"document_format": "tiff"},
            {"paper": "tabloid"},
            {"paper": "legal"},  # 4200 > 3508
        ):
            with self.assertRaises(escl.EsclError, msg=str(kwargs)):
                escl.build_scan_settings(self.caps, **kwargs)

    def test_scanner_without_a_colour_mode_is_refused(self) -> None:
        caps = escl.parse_capabilities(ADF_XML)  # flatbed offers colour only
        with self.assertRaises(escl.EsclError):
            escl.build_scan_settings(caps, color="grayscale")  # Platen has RGB24 only


if __name__ == "__main__":
    unittest.main()
