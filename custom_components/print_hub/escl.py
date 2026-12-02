"""eSCL (AirScan) helpers: read what a scanner can do, build a scan request.

Pure functions, no network and no Home Assistant imports. Sizes are in
eSCL units: 1/300 of an inch.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from xml.sax.saxutils import escape

NS_SCAN = "http://schemas.hp.com/imaging/escl/2011/05/03"
NS_PWG = "http://www.pwg.org/schemas/2010/12/sm"

COLOR_MODES = {"color": "RGB24", "grayscale": "Grayscale8", "blackwhite": "BlackAndWhite1"}
FORMATS = {"pdf": "application/pdf", "jpeg": "image/jpeg"}
# width, height in 1/300 inch
PAPER_SIZES = {
    "a4": (2480, 3508),
    "a5": (1748, 2480),
    "a6": (1240, 1748),
    "letter": (2550, 3300),
    "legal": (2550, 4200),
}
SOURCES = ("Platen", "Feeder")
# Home Assistant translation keys must be lower case, so the service uses these keys.
SOURCE_KEYS = {"platen": "Platen", "feeder": "Feeder"}


class EsclError(ValueError):
    """Capabilities or settings that cannot be used."""


@dataclass(frozen=True)
class SourceCaps:
    """What one input (flatbed or document feeder) can do."""

    name: str  # "Platen" or "Feeder"
    color_modes: tuple[str, ...]
    formats: tuple[str, ...]
    resolutions: tuple[int, ...]
    max_width: int
    max_height: int
    min_width: int = 0
    min_height: int = 0
    duplex: bool = False


@dataclass(frozen=True)
class Capabilities:
    """A scanner's capabilities."""

    make_and_model: str | None
    version: str
    sources: dict[str, SourceCaps] = field(default_factory=dict)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _children(el: ET.Element, name: str) -> list[ET.Element]:
    return [c for c in el if _local(c.tag) == name]


def _find(el: ET.Element, *path: str) -> ET.Element | None:
    cur: ET.Element | None = el
    for name in path:
        if cur is None:
            return None
        found = _children(cur, name)
        cur = found[0] if found else None
    return cur


def _find_or(el: ET.Element, name: str) -> ET.Element:
    """Child element by name, or the parent itself. (Never use `or` on elements: an
    element without children counts as false.)"""
    found = _find(el, name)
    return el if found is None else found


def _text(el: ET.Element | None) -> str | None:
    return el.text.strip() if el is not None and el.text and el.text.strip() else None


def _int(el: ET.Element | None, default: int = 0) -> int:
    try:
        return int(_text(el) or default)
    except ValueError:
        return default


def _parse(xml: bytes | str) -> ET.Element:
    try:
        return ET.fromstring(xml)
    except ET.ParseError as err:
        raise EsclError(f"not valid XML: {err}") from err


def _source(name: str, caps: ET.Element, duplex: bool = False) -> SourceCaps:
    # Real scanners nest colour modes, formats and resolutions inside
    # SettingProfiles/SettingProfile; simpler ones put them straight under the caps.
    profile = _find(caps, "SettingProfiles", "SettingProfile")
    if profile is None:
        profile = caps
    modes = tuple(_text(m) or "" for m in _children(_find_or(profile, "ColorModes"), "ColorMode"))
    formats: list[str] = []
    for fmt in _children(_find_or(profile, "DocumentFormats"), "DocumentFormat"):
        value = _text(fmt)
        if value and value not in formats:
            formats.append(value)
    resolutions: list[int] = []
    discrete = _find(profile, "SupportedResolutions", "DiscreteResolutions")
    for item in _children(discrete, "DiscreteResolution") if discrete is not None else []:
        value = _int(_find(item, "XResolution"))
        if value and value not in resolutions:
            resolutions.append(value)
    if not resolutions:  # some scanners list plain XResolution elements
        for el in _children(profile, "XResolution"):
            value = _int(el)
            if value and value not in resolutions:
                resolutions.append(value)
    return SourceCaps(
        name=name,
        color_modes=tuple(m for m in modes if m),
        formats=tuple(formats),
        resolutions=tuple(sorted(resolutions)),
        max_width=_int(_find(caps, "MaxWidth")),
        max_height=_int(_find(caps, "MaxHeight")),
        min_width=_int(_find(caps, "MinWidth")),
        min_height=_int(_find(caps, "MinHeight")),
        duplex=duplex,
    )


def parse_capabilities(xml: bytes | str) -> Capabilities:
    """Read a ScannerCapabilities document."""
    root = _parse(xml)
    if _local(root.tag) != "ScannerCapabilities":
        raise EsclError("this is not a ScannerCapabilities document")
    sources: dict[str, SourceCaps] = {}

    platen = _find(root, "Platen", "PlatenInputCaps")
    if platen is not None:
        sources["Platen"] = _source("Platen", platen)

    adf = _find(root, "Adf")
    if adf is not None:
        simplex = _find(adf, "AdfSimplexInputCaps")
        duplex = _find(adf, "AdfDuplexInputCaps")
        if simplex is not None:
            sources["Feeder"] = _source("Feeder", simplex, duplex=duplex is not None)

    if not sources:
        raise EsclError("the scanner reports no usable input")
    return Capabilities(
        make_and_model=_text(_find(root, "MakeAndModel")),
        version=_text(_find(root, "Version")) or "2.0",
        sources=sources,
    )


def parse_status(xml: bytes | str) -> str:
    """The scanner state: Idle, Processing, Testing, Stopped or Down."""
    root = _parse(xml)
    return _text(_find(root, "State")) or "Unknown"


def build_scan_settings(
    caps: Capabilities,
    *,
    source: str = "Platen",
    color: str = "color",
    resolution: int = 300,
    document_format: str = "pdf",
    paper: str = "a4",
) -> bytes:
    """Build the ScanSettings XML for a scan, checked against what the scanner can do."""
    if source not in caps.sources:
        raise EsclError(f"input '{source}' is not available; the scanner offers {', '.join(caps.sources)}")
    src = caps.sources[source]

    if color not in COLOR_MODES:
        raise EsclError(f"color must be one of {', '.join(COLOR_MODES)}")
    if COLOR_MODES[color] not in src.color_modes:
        raise EsclError(f"the scanner does not offer colour mode '{color}'")
    if document_format not in FORMATS:
        raise EsclError(f"format must be one of {', '.join(FORMATS)}")
    mime = FORMATS[document_format]
    if mime not in src.formats:
        raise EsclError(f"the scanner cannot produce {document_format}")
    if src.resolutions and resolution not in src.resolutions:
        raise EsclError(f"resolution must be one of {', '.join(str(r) for r in src.resolutions)}")
    if paper not in PAPER_SIZES:
        raise EsclError(f"paper must be one of {', '.join(PAPER_SIZES)}")
    width, height = PAPER_SIZES[paper]
    if width > src.max_width or height > src.max_height:
        raise EsclError(f"the scanner cannot scan a page as large as {paper}")

    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<scan:ScanSettings xmlns:scan="{NS_SCAN}" xmlns:pwg="{NS_PWG}">'
        f"<pwg:Version>{escape(caps.version)}</pwg:Version>"
        "<pwg:ScanRegions><pwg:ScanRegion>"
        f"<pwg:Height>{height}</pwg:Height><pwg:ContentRegionUnits>escl:ThreeHundredthsOfInches</pwg:ContentRegionUnits>"
        f"<pwg:Width>{width}</pwg:Width><pwg:XOffset>0</pwg:XOffset><pwg:YOffset>0</pwg:YOffset>"
        "</pwg:ScanRegion></pwg:ScanRegions>"
        f"<pwg:InputSource>{escape(source)}</pwg:InputSource>"
        f"<scan:ColorMode>{COLOR_MODES[color]}</scan:ColorMode>"
        f"<scan:XResolution>{resolution}</scan:XResolution><scan:YResolution>{resolution}</scan:YResolution>"
        f"<pwg:DocumentFormat>{mime}</pwg:DocumentFormat>"
        "</scan:ScanSettings>"
    ).encode("utf-8")
