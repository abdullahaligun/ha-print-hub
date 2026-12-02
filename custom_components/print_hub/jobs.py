"""Finds the active and the last print job without asking the printer too often.

No Home Assistant imports, so it can be tested with a fake client.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from .client import PrintHubError
from .model import Job, PrinterInfo


def _pick_active(jobs: tuple[Job, ...]) -> Job | None:
    """The job being printed, else the first waiting one, else whatever is listed first."""
    for wanted in ("processing", "pending"):
        for job in jobs:
            if job.state == wanted:
                return job
    return jobs[0] if jobs else None


class JobTracker:
    """Adds the active and the last job to a PrinterInfo.

    A failure here never fails the poll. The printer is asked for jobs only
    when there is something to see: a busy printer is asked for its active job,
    and the finished job is read once at the start and again right after a job
    ends. Small printers can be slow, so a quiet printer gets one request per
    poll (the status), not three.
    """

    def __init__(self, client: Any) -> None:
        self._client = client
        self._last_job: Job | None = None
        self._asked_last = False
        self._was_busy = False
        self._previous_active: Job | None = None

    async def add_to(self, info: PrinterInfo) -> PrinterInfo:
        busy = info.state == "processing" or bool(info.queued_jobs)
        active = None
        if busy:
            try:
                jobs = await self._client.get_jobs("not-completed", limit=5)
                active = _pick_active(jobs)
            except PrintHubError:
                active = self._previous_active
        if not self._asked_last or (self._was_busy and not busy):
            self._asked_last = True  # also when the printer keeps no history, so it is not asked every poll
            try:
                finished = await self._client.get_jobs("completed", limit=1)
                if finished:
                    self._last_job = finished[0]
            except PrintHubError:
                pass
        self._was_busy = busy
        self._previous_active = active
        return replace(info, active_job=active, last_job=self._last_job)
