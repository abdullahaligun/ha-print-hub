"""Active and last job: parsing, the Get-Jobs request, and how often the printer is asked."""

from __future__ import annotations

import asyncio
import importlib
import struct
import sys
import types
import unittest
from pathlib import Path

_PKG = Path(__file__).resolve().parents[1] / "custom_components" / "print_hub"
if "print_hub" not in sys.modules:
    stub = types.ModuleType("print_hub")
    stub.__path__ = [str(_PKG)]
    sys.modules["print_hub"] = stub
ipp = importlib.import_module("print_hub.ipp")
model = importlib.import_module("print_hub.model")
client = importlib.import_module("print_hub.client")
jobs = importlib.import_module("print_hub.jobs")
defs = importlib.import_module("print_hub.sensor_defs")


def _a(tag: int, name: str, value: bytes) -> bytes:
    n = name.encode()
    return bytes([tag]) + struct.pack(">H", len(n)) + n + struct.pack(">H", len(value)) + value


def _jobs_response(items: list[tuple[int, str | None, int]]) -> bytes:
    out = bytearray(struct.pack(">BBHI", 2, 0, 0, 1))
    out.append(ipp.TAG_OPERATION)
    out += _a(ipp.TAG_CHARSET, "attributes-charset", b"utf-8")
    out += _a(ipp.TAG_LANGUAGE, "attributes-natural-language", b"en")
    for job_id, name, state in items:
        out.append(ipp.TAG_JOB)
        out += _a(ipp.TAG_INTEGER, "job-id", struct.pack(">i", job_id))
        if name:
            out += _a(0x42, "job-name", name.encode())
        out += _a(ipp.TAG_ENUM, "job-state", struct.pack(">i", state))
        out += _a(ipp.TAG_KEYWORD, "job-state-reasons", b"none")
    out.append(ipp.TAG_END)
    return bytes(out)


class _Resp:
    status = 200

    def __init__(self, body: bytes) -> None:
        self._body = body

    async def read(self) -> bytes:
        return self._body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None


class _Session:
    def __init__(self, body: bytes) -> None:
        self.body, self.sent = body, []

    def post(self, url, **kwargs):
        self.sent.append(kwargs["data"])
        return _Resp(self.body)


class ParseTests(unittest.TestCase):
    def test_parse_jobs(self) -> None:
        resp = ipp.decode_response(_jobs_response([(7, "letter.pdf", 5), (6, None, 9)]))
        parsed = model.parse_jobs(resp.groups_of(ipp.TAG_JOB))
        self.assertEqual([(j.job_id, j.name, j.state) for j in parsed], [(7, "letter.pdf", "processing"), (6, None, "completed")])
        self.assertEqual(parsed[0].reasons, ())

    def test_job_name_with_language_has_no_length_bytes_or_language_in_it(self) -> None:
        """A real HP Smart Tank sends job-name as nameWithLanguage: lang length, 'en-us', text length, text."""
        name = "tmp2558164307051871301.pdf".encode()
        value = struct.pack(">H", 5) + b"en-us" + struct.pack(">H", len(name)) + name
        out = bytearray(struct.pack(">BBHI", 2, 0, 0, 1))
        out.append(ipp.TAG_OPERATION)
        out += _a(ipp.TAG_CHARSET, "attributes-charset", b"utf-8")
        out.append(ipp.TAG_JOB)
        out += _a(ipp.TAG_INTEGER, "job-id", struct.pack(">i", 1))
        out += _a(ipp.TAG_NAME_WITH_LANGUAGE, "job-name", value)
        out += _a(ipp.TAG_TEXT_WITH_LANGUAGE, "job-state-message", struct.pack(">H", 2) + b"en" + struct.pack(">H", 2) + b"ok")
        out.append(ipp.TAG_END)
        group = ipp.decode_response(bytes(out)).group(ipp.TAG_JOB)
        self.assertEqual(group["job-name"], ["tmp2558164307051871301.pdf"])
        self.assertEqual(group["job-state-message"], ["ok"])

    def test_with_language_value_of_the_wrong_shape_is_kept_as_text(self) -> None:
        self.assertEqual(ipp._decode_with_language(b"plain"), "plain")
        self.assertEqual(ipp._decode_with_language(b""), "")

    def test_no_jobs(self) -> None:
        self.assertEqual(model.parse_jobs(ipp.decode_response(_jobs_response([])).groups_of(ipp.TAG_JOB)), ())


class ClientTests(unittest.TestCase):
    def test_get_jobs_sends_which_jobs_and_limit(self) -> None:
        session = _Session(_jobs_response([(3, "a", 9)]))
        c = client.PrintHubClient(session, "p")
        result = asyncio.run(c.get_jobs("completed", limit=1))
        self.assertEqual(result[0].job_id, 3)
        request = ipp.decode_response(session.sent[0])
        self.assertEqual(request.status, ipp.OP_GET_JOBS)
        attrs = request.group(ipp.TAG_OPERATION)
        self.assertEqual(attrs["which-jobs"], ["completed"])
        self.assertEqual(attrs["limit"], [1])
        self.assertIn("job-state", attrs["requested-attributes"])

    def test_which_jobs_is_checked(self) -> None:
        with self.assertRaises(ValueError):
            asyncio.run(client.PrintHubClient(_Session(b""), "p").get_jobs("all"))


class FakeClient:
    """Answers get_jobs from lists and counts the questions."""

    def __init__(self, active=(), completed=(), fail=False) -> None:
        self.active, self.completed, self.fail, self.asked = list(active), list(completed), fail, []

    async def get_jobs(self, which, limit=5):
        self.asked.append(which)
        if self.fail:
            raise client.PrintHubConnectionError("down")
        return tuple(self.active if which == "not-completed" else self.completed)


def _info(state="idle", queued=0):
    return model.parse_printer({"printer-state": [{"idle": 3, "processing": 4}[state]], "queued-job-count": [queued]})


def _job(job_id, state, name=None):
    return model.Job(job_id, name, state)


class TrackerTests(unittest.TestCase):
    def test_quiet_printer_is_asked_for_history_once_only(self) -> None:
        fake = FakeClient(completed=[_job(1, "completed", "old")])
        tracker = jobs.JobTracker(fake)
        first = asyncio.run(tracker.add_to(_info()))
        self.assertEqual(first.last_job.job_id, 1)
        self.assertIsNone(first.active_job)
        asyncio.run(tracker.add_to(_info()))
        asyncio.run(tracker.add_to(_info()))
        self.assertEqual(fake.asked, ["completed"])  # no further questions while idle

    def test_busy_printer_gives_the_active_job(self) -> None:
        fake = FakeClient(active=[_job(5, "pending", "next"), _job(4, "processing", "now")])
        tracker = jobs.JobTracker(fake)
        out = asyncio.run(tracker.add_to(_info("processing", 2)))
        self.assertEqual(out.active_job.job_id, 4)  # the one being printed, not the first listed

    def test_history_is_read_again_when_a_job_ends(self) -> None:
        fake = FakeClient(active=[_job(9, "processing", "x")], completed=[_job(8, "completed", "before")])
        tracker = jobs.JobTracker(fake)
        asyncio.run(tracker.add_to(_info()))
        asyncio.run(tracker.add_to(_info("processing", 1)))
        fake.active, fake.completed = [], [_job(9, "completed", "x")]
        out = asyncio.run(tracker.add_to(_info()))
        self.assertEqual(out.last_job.job_id, 9)
        self.assertIsNone(out.active_job)

    def test_printer_without_history_is_not_asked_every_poll(self) -> None:
        fake = FakeClient()
        tracker = jobs.JobTracker(fake)
        for _ in range(3):
            self.assertIsNone(asyncio.run(tracker.add_to(_info())).last_job)
        self.assertEqual(fake.asked, ["completed"])

    def test_errors_never_fail_the_poll(self) -> None:
        tracker = jobs.JobTracker(FakeClient(fail=True))
        out = asyncio.run(tracker.add_to(_info("processing", 1)))
        self.assertIsNone(out.active_job)
        self.assertIsNone(out.last_job)

    def test_a_failed_poll_keeps_the_previous_active_job(self) -> None:
        fake = FakeClient(active=[_job(2, "processing", "doc")])
        tracker = jobs.JobTracker(fake)
        asyncio.run(tracker.add_to(_info("processing", 1)))
        fake.fail = True
        self.assertEqual(asyncio.run(tracker.add_to(_info("processing", 1))).active_job.job_id, 2)


class SensorValueTests(unittest.TestCase):
    def test_labels(self) -> None:
        sensors = {d.key: d for d in defs.SENSORS}
        info = model.parse_printer({})
        self.assertIsNone(sensors["active_job"].value(info))
        self.assertIsNone(sensors["last_job"].value(info))
        from dataclasses import replace

        info = replace(info, active_job=_job(3, "processing", "report.pdf"), last_job=_job(2, "aborted"))
        self.assertEqual(sensors["active_job"].value(info), "report.pdf")
        self.assertEqual(sensors["last_job"].value(info), "aborted")
        self.assertEqual(sensors["last_job"].attributes(info)["job_id"], 2)
        self.assertEqual(defs._job_label(_job(9, "pending")), "#9")  # a job without a name shows its number
        self.assertEqual(len(defs._job_label(_job(1, "pending", "x" * 400))), 255)  # fits a Home Assistant state


if __name__ == "__main__":
    unittest.main()
