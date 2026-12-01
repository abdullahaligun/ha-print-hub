"""Unit tests for the eSCL client with a scripted fake session."""

from __future__ import annotations

import asyncio
import importlib
import sys
import types
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_PKG = _ROOT / "custom_components" / "print_hub"
if "print_hub" not in sys.modules:
    stub = types.ModuleType("print_hub")
    stub.__path__ = [str(_PKG)]
    sys.modules["print_hub"] = stub
client = importlib.import_module("print_hub.client")
scanner = importlib.import_module("print_hub.scanner")

CAPS_XML = (_ROOT / "tests" / "fixtures" / "escl-capabilities.xml").read_bytes()
STATUS_XML = (
    b'<scan:ScannerStatus xmlns:scan="http://schemas.hp.com/imaging/escl/2011/05/03" '
    b'xmlns:pwg="http://www.pwg.org/schemas/2010/12/sm"><pwg:State>Idle</pwg:State></scan:ScannerStatus>'
)
JOB = "/eSCL/ScanJobs/42"


class _Resp:
    def __init__(self, status: int, headers: dict, body: bytes) -> None:
        self.status, self.headers, self._body = status, headers, body

    async def read(self) -> bytes:
        return self._body

    async def __aenter__(self) -> "_Resp":
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None


class ScriptedSession:
    """Answers each (method, path) from a list of scripted replies, in order."""

    def __init__(self, script: dict[tuple[str, str], list], raises: Exception | None = None) -> None:
        self.script = {k: list(v) for k, v in script.items()}
        self.calls: list[tuple[str, str, dict]] = []
        self.raises = raises

    def request(self, method: str, url: str, **kwargs: object) -> _Resp:
        if self.raises:
            raise self.raises
        path = url.split("://", 1)[1].split("/", 1)[1]
        path = "/" + path
        self.calls.append((method, path, kwargs))
        replies = self.script.get((method, path))
        if not replies:
            return _Resp(404, {}, b"")
        reply = replies.pop(0) if len(replies) > 1 else replies[0]
        return _Resp(*reply)


async def _no_sleep(_: float) -> None:
    return None


def make(script, **kwargs):
    session = ScriptedSession(script, kwargs.pop("raises", None))
    return session, scanner.EsclClient(session, "scanner.example", sleep=_no_sleep, **kwargs)


def run(coro):
    return asyncio.run(coro)


SETTINGS = b"<scan:ScanSettings/>"


class ReadTests(unittest.TestCase):
    def test_capabilities(self) -> None:
        s, c = make({("GET", "/eSCL/ScannerCapabilities"): [(200, {}, CAPS_XML)]})
        caps = run(c.get_capabilities())
        self.assertIn("Platen", caps.sources)
        self.assertEqual(s.calls[0][1], "/eSCL/ScannerCapabilities")
        self.assertIs(s.calls[0][2]["ssl"], False)

    def test_status(self) -> None:
        _, c = make({("GET", "/eSCL/ScannerStatus"): [(200, {}, STATUS_XML)]})
        self.assertEqual(run(c.get_status()), "Idle")

    def test_capabilities_errors(self) -> None:
        _, c = make({("GET", "/eSCL/ScannerCapabilities"): [(500, {}, b"")]})
        with self.assertRaises(client.PrintHubResponseError):
            run(c.get_capabilities())
        _, c = make({("GET", "/eSCL/ScannerCapabilities"): [(200, {}, b"<html/>")]})
        with self.assertRaises(client.PrintHubResponseError):
            run(c.get_capabilities())

    def test_connection_and_auth_errors(self) -> None:
        _, c = make({}, raises=ConnectionRefusedError("no"))
        with self.assertRaises(client.PrintHubConnectionError):
            run(c.get_status())
        _, c = make({("GET", "/eSCL/ScannerStatus"): [(401, {}, b"")]})
        with self.assertRaises(client.PrintHubAuthError):
            run(c.get_status())


class ScanTests(unittest.TestCase):
    def test_flatbed_one_page(self) -> None:
        s, c = make(
            {
                ("POST", "/eSCL/ScanJobs"): [(201, {"Location": f"https://scanner.example{JOB}"}, b"")],
                ("GET", f"{JOB}/NextDocument"): [(200, {}, b"%PDF-page1")],
                ("DELETE", JOB): [(200, {}, b"")],
            }
        )
        pages = run(c.scan(SETTINGS))
        self.assertEqual(pages, [b"%PDF-page1"])
        self.assertEqual([m for m, _, _ in s.calls], ["POST", "GET", "DELETE"])
        self.assertEqual(s.calls[0][2]["data"], SETTINGS)

    def test_feeder_collects_until_404(self) -> None:
        _, c = make(
            {
                ("POST", "/eSCL/ScanJobs"): [(201, {"Location": JOB}, b"")],
                ("GET", f"{JOB}/NextDocument"): [(200, {}, b"p1"), (200, {}, b"p2"), (404, {}, b"")],
            }
        )
        self.assertEqual(run(c.scan(SETTINGS, max_pages=10)), [b"p1", b"p2"])

    def test_busy_page_is_retried(self) -> None:
        _, c = make(
            {
                ("POST", "/eSCL/ScanJobs"): [(201, {"Location": JOB}, b"")],
                ("GET", f"{JOB}/NextDocument"): [(503, {}, b""), (503, {}, b""), (200, {}, b"ok")],
            }
        )
        self.assertEqual(run(c.scan(SETTINGS)), [b"ok"])

    def test_page_never_ready(self) -> None:
        _, c = make({("POST", "/eSCL/ScanJobs"): [(201, {"Location": JOB}, b"")], ("GET", f"{JOB}/NextDocument"): [(503, {}, b"")]})
        with self.assertRaises(scanner.PrintHubScanError):
            run(c.scan(SETTINGS))

    def test_job_is_deleted_even_when_it_fails(self) -> None:
        s, c = make(
            {
                ("POST", "/eSCL/ScanJobs"): [(201, {"Location": JOB}, b"")],
                ("GET", f"{JOB}/NextDocument"): [(500, {}, b"")],
            }
        )
        with self.assertRaises(scanner.PrintHubScanError):
            run(c.scan(SETTINGS))
        self.assertIn("DELETE", [m for m, _, _ in s.calls])

    def test_scanner_busy_or_refusing(self) -> None:
        _, c = make({("POST", "/eSCL/ScanJobs"): [(503, {}, b"")]})
        with self.assertRaises(scanner.PrintHubScanError) as ctx:
            run(c.scan(SETTINGS))
        self.assertIn("busy", str(ctx.exception))
        _, c = make({("POST", "/eSCL/ScanJobs"): [(409, {}, b"")]})
        with self.assertRaises(scanner.PrintHubScanError):
            run(c.scan(SETTINGS))

    def test_location_on_another_host_is_reduced_to_its_path(self) -> None:
        s, c = make(
            {
                ("POST", "/eSCL/ScanJobs"): [(201, {"Location": f"http://evil.example{JOB}"}, b"")],
                ("GET", f"{JOB}/NextDocument"): [(200, {}, b"x")],
            }
        )
        run(c.scan(SETTINGS))
        self.assertTrue(all("evil.example" not in str(call) for call in s.calls))

    def test_bad_locations_are_refused(self) -> None:
        for location in (None, "", "/other/path", "/eSCL/ScanJobs", "/eSCL/ScanJobs/", "/eSCL/ScanJobs/../../x"):
            headers = {} if location is None else {"Location": location}
            _, c = make({("POST", "/eSCL/ScanJobs"): [(201, headers, b"")]})
            with self.assertRaises(scanner.PrintHubScanError, msg=str(location)):
                run(c.scan(SETTINGS))

    def test_oversized_page_is_refused(self) -> None:
        _, c = make(
            {
                ("POST", "/eSCL/ScanJobs"): [(201, {"Location": JOB}, b"")],
                ("GET", f"{JOB}/NextDocument"): [(200, {"Content-Length": str(10**9)}, b"x")],
            }
        )
        with self.assertRaises(scanner.PrintHubScanError):
            run(c.scan(SETTINGS))


if __name__ == "__main__":
    unittest.main()
