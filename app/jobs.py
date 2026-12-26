import asyncio
import json
import threading
import shutil
import os
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any, Callable

TERMINAL_STATUSES = {"completed", "failed", "cancelled"}

class RateLimiter:
    """Simple per-key sliding-window limiter (used by app/main.py)."""

    def __init__(self, max_requests: int, window_seconds: int):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: Dict[str, deque] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.time()
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= now - self.window_seconds:
                hits.popleft()
            if len(hits) >= self.max_requests:
                return False
            hits.append(now)
            return True

@dataclass
class JobRecord:
    job_id: str
    url: str
    video_id: str
    format: str
    quality: str
    embed_metadata: bool
    embed_thumbnail: bool
    h264_compatible: bool
    status: str = "queued"
    percent: float = 0.0
    speed_bytes_per_sec: Optional[float] = None
    eta_seconds: Optional[int] = None
    stage_label: str = "queued"
    title: Optional[str] = None
    file_path: Optional[str] = None
    download_filename: Optional[str] = None
    file_size_bytes: Optional[int] = None
    error: Optional[str] = None
    job_dir: str = ""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    cancel_event: threading.Event = field(default_factory=threading.Event)

    def to_dict(self) -> dict:
        data = {
            "job_id": self.job_id,
            "url": self.url,
            "video_id": self.video_id,
            "format": self.format,
            "quality": self.quality,
            "embed_metadata": self.embed_metadata,
            "embed_thumbnail": self.embed_thumbnail,
            "h264_compatible": self.h264_compatible,
            "status": self.status,
            "percent": self.percent,
            "speed_bytes_per_sec": self.speed_bytes_per_sec,
            "eta_seconds": self.eta_seconds,
            "stage_label": self.stage_label,
            "title": self.title,
            "download_filename": self.download_filename,
            "file_size_bytes": self.file_size_bytes,
            "error": self.error,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }
        return data

class JobStore:
    def __init__(self, temp_dir: str, on_update: Optional[Callable[[dict], None]] = None):
        self.temp_dir = temp_dir
        self._jobs: Dict[str, JobRecord] = {}
        self._lock = threading.Lock()
        self.on_update = on_update
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._subscribers: Dict[str, List[asyncio.Queue]] = {}

    # --- SSE support for app/main.py ---
    def set_event_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def subscribe(self, job_id: str) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        with self._lock:
            self._subscribers.setdefault(job_id, []).append(q)
        return q

    def unsubscribe(self, job_id: str, q: asyncio.Queue) -> None:
        with self._lock:
            subs = self._subscribers.get(job_id, [])
            if q in subs:
                subs.remove(q)

    def _notify(self, data: dict) -> None:
        if self.on_update:
            self.on_update(data)
        if self._loop is not None:
            with self._lock:
                subs = list(self._subscribers.get(data.get("job_id", ""), []))
            payload = json.dumps(data)
            for q in subs:
                try:
                    self._loop.call_soon_threadsafe(q.put_nowait, payload)
                except RuntimeError:
                    pass

    def create_job(self, url: str, video_id: str, fmt: str, quality: str, 
                    embed_metadata: bool, embed_thumbnail: bool, h264_compatible: bool) -> JobRecord:
        job_id = str(uuid.uuid4())
        job_dir = os.path.join(self.temp_dir, job_id)
        os.makedirs(job_dir, exist_ok=True)

        record = JobRecord(
            job_id=job_id,
            url=url,
            video_id=video_id,
            format=fmt,
            quality=quality,
            embed_metadata=embed_metadata,
            embed_thumbnail=embed_thumbnail,
            h264_compatible=h264_compatible,
            job_dir=job_dir,
            stage_label="queued"
        )

        with self._lock:
            self._jobs[job_id] = record
        
        self._notify(record.to_dict())
            
        return record

    def get(self, job_id: str) -> Optional[JobRecord]:
        with self._lock:
            return self._jobs.get(job_id)

    def update(self, job_id: str, **fields) -> Optional[JobRecord]:
        with self._lock:
            record = self._jobs.get(job_id)
            if not record:
                return None
            
            for key, value in fields.items():
                if hasattr(record, key):
                    setattr(record, key, value)
            
            record.updated_at = time.time()
            result = record.to_dict()
        
        self._notify(result)
            
        return record

    def request_cancel(self, job_id: str) -> Optional[JobRecord]:
        with self._lock:
            record = self._jobs.get(job_id)
            if not record:
                return None
            
            record.cancel_event.set()
            if record.status == "queued":
                record.status = "cancelled"
                self.delete_job_dir(job_id)
            
            result = record.to_dict()
        
        self._notify(result)
            
        return record

    def delete_job_dir(self, job_id: str) -> None:
        path = os.path.join(self.temp_dir, job_id)
        if os.path.exists(path):
            shutil.rmtree(path, ignore_errors=True)

    def cleanup_expired(self, ttl_seconds: int) -> int:
        now = time.time()
        removed_count = 0
        with self._lock:
            to_delete = []
            for job_id, record in self._jobs.items():
                if now - record.updated_at > ttl_seconds:
                    to_delete.append(job_id)
            
            for job_id in to_delete:
                self.delete_job_dir(job_id)
                del self._jobs[job_id]
                removed_count += 1
        return removed_count

    def cleanup_all_dirs(self) -> None:
        with self._lock:
            for job_id in list(self._jobs.keys()):
                self.delete_job_dir(job_id)
            self._jobs.clear()
