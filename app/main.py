import asyncio
import os
import time
import logging
from typing import List, Literal, Optional
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, HTTPException, status
from fastapi.responses import JSONResponse, FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from concurrent.futures import ThreadPoolExecutor
from app.config import settings
from app.dependencies import check_dependencies, log_dependency_report
from app.validators import validate_youtube_url, MP3_BITRATES, MP4_QUALITIES, build_content_disposition
from app.jobs import JobStore, RateLimiter, JobRecord, TERMINAL_STATUSES
from app.downloader import run_conversion_job, fetch_video_info, map_download_error

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("api")

# Global State
# We use app.state to store shared resources
# Note: We need to initialize these before the app starts.
app_state = {}

# Dependency instances
store = JobStore(settings.temp_dir)
rate_limiter = RateLimiter(settings.rate_limit_requests, settings.rate_limit_window_seconds)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # 1. Prepare environment
    if not os.path.exists(settings.temp_dir):
        os.makedirs(settings.temp_dir, exist_ok=True)
    
    # 2. Run dependency check
    dep_report = check_dependencies()
    log_dependency_report(dep_report)
    app_state["dep_report"] = dep_report
    
    # 3. Setup state
    app.state.dep_report = dep_report
    app.state.executor = ThreadPoolExecutor(max_workers=settings.max_concurrent_jobs)
    store.set_event_loop(asyncio.get_running_loop())
    
    # 4. Start cleanup task
    cleanup_task = asyncio.create_task(cleanup_loop())
    app_state["cleanup_task"] = cleanup_task
    
    yield
    
    # Shutdown
    app_state.pop("cleanup_task", None)
    cleanup_task.cancel()
    app.state.executor.shutdown(wait=False)
    store.cleanup_all_dirs()
    logger.info("Application shut down.")

async def cleanup_loop():
    try:
        while True:
            await asyncio.sleep(settings.cleanup_interval_seconds)
            store.cleanup_expired(settings.file_ttl_seconds)
    except asyncio.CancelledError:
        pass
    except Exception as e:
        logger.error(f"Cleanup loop error: {e}")

app = FastAPI(lifespan=lifespan)

# Mount Static Files
app.mount("/static", path="static", directory="app/static")
app.mount("/", StaticFiles(directory="app/static", html=True), name="html")

# Request Models
class InfoRequest(BaseModel):
    url: str

class JobRequest(BaseModel):
    url: str
    format: Literal["mp3", "mp4"]
    quality: str
    embed_metadata: bool = True
    embed_thumbnail: bool = True
    h264_compatible: bool = True

# Middleware-like Rate Limiting Helper
async def check_rate_limit(request: Request):
    client_ip = request.client.host
    if not rate_limiter.allow(client_ip):
        return JSONResponse(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            content={"error": "Too many requests. Please try again later."}
        )

# Endpoints
@app.get("/api/health")
async def health():
    return app.state.dep_report

@app.post("/api/info")
async def get_info(request: Request, data: InfoRequest):
    await check_rate_limit(request)
    try:
        normalized_url, video_id = validate_youtube_url(data.url)
        
        # Run CPU-bound/Blocking info fetch in thread pool
        info = await asyncio.to_thread(fetch_video_info, data.url, app.state.dep_report)
        
        if info["is_live"]:
            raise HTTPException(status_code=400, detail="Cannot fetch info for a live stream.")
            
        return info
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        error_msg = map_download_error(e)
        raise HTTPException(status_code=500, detail=error_msg)

@app.post("/api/jobs")
async def create_job(request: Request, data: JobRequest):
    await check_rate_limit(request)
    
    if not app.state.dep_report.get("ready"):
        raise HTTPException(status_code=503, detail="System dependencies (FFmpeg/JS Runtime) are not met.")

    try:
        normalized_url, video_id = validate_youtube_url(data.url)
        
        # Validate quality based on format
        if data.format == "mp3" and data.quality not in MP3_BITRATES:
            raise ValueError(f"Invalid quality for MP3. Choose from: {MP3_BITRATES}")
        if data.format == "mp4" and data.quality not in MP4_QUALITIES:
            raise ValueError(f"Invalid quality for MP4. Choose from: {MP4_QUALITIES}")

        job = store.create_job(
            url=normalized_url,
            video_id=video_id,
            fmt=data.format,
            quality=data.quality,
            embed_metadata=data.embed_metadata,
            embed_thumbnail=data.embed_thumbnail,
            h264_compatible=data.h264_compatible
        )

        # Submit to thread pool
        loop = asyncio.get_running_loop()
        loop.run_in_executor(app.state.executor, run_conversion_job, job, store, app.state.dep_report)

        return {"job_id": job.job_id, "status": job.status}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=map_download_error(e))

@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str):
    job = store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job.to_dict()

@app.get("/api/jobs/{job_id}/events")
async def job_events(job_id: str):
    job = store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")

    async def event_generator():
        # Emit initial status
        initial_data = JSONResponse(content=job.to_dict()).body
        yield f"data: {initial_data.decode('utf-8')}\n\n"

        queue = store.subscribe(job_id)
        try:
            while True:
                # Check terminal status
                if job.status in TERMINAL_STATUSES:
                    break
                
                try:
                    # Wait for update with timeout for keepalive
                    update_data = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"data: {update_data}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                except Exception:
                    break
            
            # Final status
            final_data = JSONResponse(content=job.to_dict()).body
            yield f"data: {final_data.decode('utf-8')}\n\n"
        finally:
            store.unsubscribe(job_id, queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"
        }
    )

@app.delete("/api/jobs/{job_id}")
async def cancel_job(job_id: str):
    job = store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    
    store.request_cancel(job_id)
    return job.to_dict()

@app.get("/api/jobs/{job_id}/file")
async def get_file(job_id: str):
    job = store.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    
    if not job.file_path or not os.path.exists(job.file_path):
        raise HTTPException(status_code=404, detail="File not found.")
    
    if job.status != "completed":
        raise HTTPException(status_code=409, detail="Job is not completed.")

    media_type = "audio/mpeg" if job.format == "mp3" else "video/mp4"
    headers = {"Content-Disposition": build_content_disposition(job.download_filename)}
    
    return FileResponse(
        path=job.file_path,
        media_type=media_type,
        headers=headers
    )
