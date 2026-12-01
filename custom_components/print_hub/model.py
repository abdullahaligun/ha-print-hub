"""Turn decoded IPP attributes into a plain printer model for the sensors."""

from __future__ import annotations

from dataclasses import dataclass, field

from .ipp import PRINTER_STATES, Value, first

# Attributes requested from the printer on every poll.
PRINTER_ATTRIBUTES = [
    "printer-state",
    "printer-state-reasons",
    "printer-state-message",
    "printer-is-accepting-jobs",
    "queued-job-count",
    "printer-up-time",
    "printer-make-and-model",
    "printer-firmware-string-version",
    "printer-firmware-version",
    "printer-location",
    "printer-info",
    "printer-impressions-completed",
    "printer-alert-description",
    "media-ready",
    "marker-names",
    "marker-levels",
    "marker-colors",
    "marker-types",
    "marker-low-levels",
    "document-format-supported",
]


@dataclass(frozen=True)
class Marker:
    """One ink tank, cartridge or toner."""

    name: str
    level: int | None  # percent, None when the printer does not know
    color: str | None
    kind: str | None
    low_level: int | None


@dataclass(frozen=True)
class PrinterInfo:
    """What Print Hub knows about the printer after one poll."""

    state: str
    state_reasons: tuple[str, ...]
    state_message: str
    accepting_jobs: bool | None
    queued_jobs: int | None
    uptime_s: int | None
    model: str | None
    firmware: str | None
    location: str | None
    pages: int | None
    media_ready: tuple[str, ...]
    alerts: tuple[str, ...]
    markers: tuple[Marker, ...] = field(default_factory=tuple)
    document_formats: tuple[str, ...] = field(default_factory=tuple)

    @property
    def has_problem(self) -> bool:
        """True when the printer reports a reason other than a plain one."""
        return bool(self.alerts) or any(
            r.endswith(("-error", "-warning")) and not r.startswith("none") for r in self.state_reasons
        )


def _percent(value: Value) -> int | None:
    """IPP uses negative numbers for 'unknown'; map them to None."""
    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 100:
        return value
    return None


def _strings(attrs: dict[str, list[Value]], name: str) -> tuple[str, ...]:
    return tuple(str(v) for v in attrs.get(name, []) if v not in (None, ""))


def _at(values: list[Value], index: int) -> Value:
    return values[index] if index < len(values) else None


def parse_printer(attrs: dict[str, list[Value]]) -> PrinterInfo:
    """Build a PrinterInfo from the printer attributes group of an IPP response."""
    state_code = first(attrs, "printer-state")
    reasons = tuple(r for r in _strings(attrs, "printer-state-reasons") if r != "none")

    names = attrs.get("marker-names", [])
    levels = attrs.get("marker-levels", [])
    colors = attrs.get("marker-colors", [])
    kinds = attrs.get("marker-types", [])
    lows = attrs.get("marker-low-levels", [])
    markers = tuple(
        Marker(
            name=str(name),
            level=_percent(_at(levels, i)),
            color=_at(colors, i) if isinstance(_at(colors, i), str) else None,
            kind=_at(kinds, i) if isinstance(_at(kinds, i), str) else None,
            low_level=_percent(_at(lows, i)),
        )
        for i, name in enumerate(names)
        if name
    )

    uptime = first(attrs, "printer-up-time")
    pages = first(attrs, "printer-impressions-completed")
    return PrinterInfo(
        state=PRINTER_STATES.get(state_code, "unknown") if isinstance(state_code, int) else "unknown",
        state_reasons=reasons,
        state_message=str(first(attrs, "printer-state-message", "") or ""),
        accepting_jobs=first(attrs, "printer-is-accepting-jobs"),
        queued_jobs=first(attrs, "queued-job-count"),
        uptime_s=uptime if isinstance(uptime, int) and uptime >= 0 else None,
        model=first(attrs, "printer-make-and-model"),
        firmware=first(attrs, "printer-firmware-string-version") or first(attrs, "printer-firmware-version"),
        location=first(attrs, "printer-location") or None,
        pages=pages if isinstance(pages, int) and pages >= 0 else None,
        media_ready=_strings(attrs, "media-ready"),
        alerts=_strings(attrs, "printer-alert-description"),
        markers=markers,
        document_formats=_strings(attrs, "document-format-supported"),
    )
