"""In-process registry for background folder scans.

Scanning a large folder takes minutes, which no HTTP request should hold open.
POST /api/scan starts a job here and returns immediately; the client polls the
job for progress and can cancel it. Jobs live in memory only: a restart loses
their status, but the rows already written stay in the database.
"""

import threading
import time
import uuid

from backend.scanner import scan_directory

# Keep the registry small; only the last few runs are interesting to a client.
MAX_JOBS = 20


class ScanJob:
    def __init__(self, folder_path, user_id):
        self.id = uuid.uuid4().hex[:12]
        self.folder_path = folder_path
        self.user_id = user_id
        self.state = "running"  # running | done | cancelled | error
        self.total = 0
        self.done = 0
        self.scanned = 0
        self.errors = 0
        self.message = ""
        self.cancel_event = threading.Event()
        self.started_at = time.time()
        self.finished_at = None

    def update(self, done, total, scanned, errors):
        self.done = done
        self.total = total
        self.scanned = scanned
        self.errors = errors

    def snapshot(self):
        elapsed = (self.finished_at or time.time()) - self.started_at
        return {
            "job_id": self.id,
            "state": self.state,
            "total": self.total,
            "done": self.done,
            "scanned": self.scanned,
            "errors": self.errors,
            "message": self.message,
            "elapsed": round(elapsed, 1),
        }


class ScanJobs:
    def __init__(self):
        self._jobs = {}
        self._lock = threading.Lock()

    def start(self, folder_path, user_id):
        job = ScanJob(folder_path, user_id)
        with self._lock:
            self._jobs[job.id] = job
            self._prune()
        thread = threading.Thread(target=self._run, args=(job,), daemon=True, name="scan-" + job.id)
        thread.start()
        return job

    def get(self, job_id, user_id=None):
        with self._lock:
            job = self._jobs.get(job_id)
        if job is not None and user_id is not None and job.user_id != user_id:
            return None
        return job

    def cancel(self, job_id, user_id=None):
        job = self.get(job_id, user_id)
        if job is not None and job.state == "running":
            job.cancel_event.set()
        return job

    def _prune(self):
        if len(self._jobs) <= MAX_JOBS:
            return
        finished = [job for job in self._jobs.values() if job.state != "running"]
        finished.sort(key=lambda job: job.started_at)
        for job in finished[: len(self._jobs) - MAX_JOBS]:
            self._jobs.pop(job.id, None)

    def _run(self, job):
        try:
            result = scan_directory(job.folder_path, job.user_id, progress=job.update, cancel=job.cancel_event)
            job.scanned = result["scanned"]
            job.errors = result["errors"]
            job.state = "cancelled" if result["cancelled"] else "done"
        except Exception as exc:  # surfaced to the client through snapshot()
            job.state = "error"
            job.message = str(exc)
        finally:
            job.finished_at = time.time()


scan_jobs = ScanJobs()
