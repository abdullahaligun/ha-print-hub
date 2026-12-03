"""What the virtual printer announces over mDNS so phones and computers find it by themselves.

No Home Assistant imports: this builds plain values; __init__.py hands them to Home Assistant's zeroconf.
Only the virtual printer's own address, port and name are announced, never the real printer's.
"""

from __future__ import annotations

import ipaddress
import re

SERVICE_TYPE = "_ipp._tcp.local."
# What the real printer accepts that every phone can produce (the virtual printer forwards the job as is).
DOCUMENT_FORMATS = "image/jpeg,image/urf,image/pwg-raster"


def _label(text: str) -> str:
    """A name safe to use as a DNS host label."""
    return re.sub(r"[^a-z0-9-]+", "-", text.lower()).strip("-")[:40] or "printer"


def advert(name: str, bind: str, port: int, path: str, entry_id: str) -> dict:
    """Arguments for a zeroconf ServiceInfo.

    The service name carries the entry id so two printers on one Home Assistant never collide.
    """
    address = ipaddress.ip_address(bind)
    display = (name or "Printer").strip()[:48] or "Printer"
    instance = f"{display} (Print Hub)"
    properties = {
        "txtvers": "1",
        "qtotal": "1",
        "rp": path.lstrip("/"),
        "ty": display,
        "product": f"({display})",
        "note": "Print Hub",
        "pdl": DOCUMENT_FORMATS,
        "Color": "T",
        "Duplex": "F",
    }
    return {
        "type_": SERVICE_TYPE,
        "name": f"{instance}.{SERVICE_TYPE}",
        "port": port,
        "weight": 0,
        "priority": 0,
        "properties": properties,
        "server": f"print-hub-{_label(entry_id)[:12]}.local.",
        "addresses": [address.packed],
    }
