import os
import time
import shutil
import logging
import re
from typing import Dict, List, Optional, Any
try:
    from yt_dlp.utils import DownloadError
except ImportError:  # yt-dlp >=2025 moved some utils around
    try:
        from yt_dlp.utils._utils import DownloadError
    except ImportError:
        DownloadError = Exception  # type: ignore[assignment]
from yt_dlp import YoutubeDL
from app.config import settings
from app.jobs import JobRecord, JobStore
from app.validators import MP3_BITRATES, sanitize_filename

logger = logging.getLogger(__name__)

class JobCancelledError(Exception):
    """Raised when a job is cancelled by the user."""
    pass

def map_download_error(exc: Exception) -> str:
    """Convert yt_dlp.utils.DownloadError and common runtime errors to friendly, actionable strings."""
    err_msg = str(exc).lower()
    
    if isinstance(exc, DownloadError) or "download error" in err_msg:
        if "private" in err_msg or "unavailable" in err_msg or "deleted" in err_msg:
            return "The video is private, unavailable, or has been deleted by the owner."
        if "members-only" in err_msg or "premium" in err_msg:
            return "This video is restricted to channel members or premium subscribers."
        if "age-restricted" in err_msg:
            return "This video is age-restricted."
        if "geo-restricted" in err_msg or "not available in your country" in err_msg:
            return "This video is not available in your geographic region."
        if "live" in err_msg or "premiere" in err_msg or "not started" in err_msg:
            return "The live stream or premiere has not started yet."
        if "403" in err_msg or "429" in err_msg or "not a bot" in err_msg or "sign in" in err_msg:
            return "Rate limited or bot detection triggered. Try again later or use a cookies file for local use."
        if "ffmpeg" in err_msg or "ffprobe" in err_msg or "postprocessing" in err_msg:
            return "FFmpeg or FFprobe is missing. Please ensure they are installed and in your PATH."
        if "js_runtime" in err_msg or "js runtimes" in err_msg or "deno" in err_msg or "node" in err_msg:
            return "A valid JS runtime (Deno or Node.js) is required for some YouTube streams."
            
    return f"An unexpected error occurred: {str(exc)}"

def _build_base_opts(dep_report: dict) -> dict:
    """Fresh options dict per call (never share YoutubeDL instances across threads)."""
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "progress_hooks": [],
        "postprocessor_hooks": [],
    }

    if settings.ffmpeg_location:
        opts["ffmpeg_location"] = settings.ffmpeg_location

    js = (dep_report or {}).get("js_runtime") or {}
    js_runtime = js.get("selected")
    runtime_path = js.get("path")
    if js_runtime in ("node", "deno") and runtime_path:
        opts["js_runtimes"] = {js_runtime: {"path": runtime_path}}
    elif js_runtime in ("node", "deno") and not runtime_path:
        opts["js_runtimes"] = {js_runtime: {}}

    if settings.ytdlp_cookies_file and os.path.exists(settings.ytdlp_cookies_file):
        opts["cookiefile"] = settings.ytdlp_cookies_file

    return opts

def fetch_video_info(url: str, dep_report: dict) -> dict:
    opts = _build_base_opts(dep_report)
    opts.update({"skip_download": True, "extract_flat": False})
    
    with YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
        if not info:
            raise Exception("yt-dlp returned no video info.")
        info = ydl.sanitize_info(info)

    video_id = info.get("id")
    title = info.get("title", "Unknown Title")
    uploader = info.get("uploader", "Unknown Uploader")
    duration = info.get("duration")
    thumbnail = info.get("thumbnail")
    is_live = info.get("is_live", False)
    
    # Extract unique sorted available heights for video formats
    heights = []
    if "formats" in info:
        for f in info["formats"]:
            height = f.get("height")
            if isinstance(height, int) and height >= 144:
                heights.append(height)
    
    available_heights = sorted(list(set(heights)))
    # Filter for common qualities if desired, but the requirement says "any valid int >= 144"
    # The requirements mention specific ones but then say "or any valid int >= 144"
    # I'll keep all valid ones >= 144.
    
    return {
        "video_id": video_id,
        "title": title,
        "uploader": uploader,
        "duration_seconds": duration,
        "thumbnail_url": thumbnail,
        "is_live": is_live,
        "exceeds_max_duration": duration is not None and duration > settings.max_duration_seconds,
        "available_mp4_heights": available_heights,
        "mp3_bitrates": MP3_BITRATES,
    }

def run_conversion_job(job: JobRecord, store: JobStore, dep_report: dict) -> None:
    try:
        # 1. Fetch Metadata
        store.update(job.job_id, status="fetching", stage_label="Fetching video info...", updated_at=time.time())

        info = fetch_video_info(job.url, dep_report)

        if info["is_live"]:
            raise Exception("Live streams are not supported for conversion.")
        if info["exceeds_max_duration"]:
            raise Exception(f"Video duration exceeds the maximum limit of {settings.max_duration_seconds} seconds.")

        # 2. Configure Job
        store.update(job.job_id, title=info["title"], updated_at=time.time())
        
        out_tmpl = os.path.join(job.job_dir, "%(id)s.%(ext)s")
        max_size = settings.max_filesize_mb * 1024 * 1024
        
        opts = _build_base_opts(dep_report)
        opts.update({
            "outtmpl": out_tmpl,
            "max_filesize": max_size,
        })

        # Dict-style postprocessors: yt-dlp instantiates the *PP classes
        # (FFmpegExtractAudioPP, ...) itself. The old
        # `yt_dlp.ext.ffmpeg.FFmpegExtractAudio` imports no longer exist.
        if job.format == "mp3":
            opts["format"] = "bestaudio/best"
            postprocessors = [
                {"key": "FFmpegExtractAudio", "preferredcodec": "mp3",
                 "preferredquality": str(job.quality)}
            ]
            if job.embed_thumbnail:
                opts["writethumbnail"] = True
                postprocessors.append({"key": "FFmpegThumbnailsConvertor", "format": "jpg"})
                postprocessors.append({"key": "EmbedThumbnail"})
            if job.embed_metadata:
                postprocessors.append({"key": "FFmpegMetadata"})
            opts["postprocessors"] = postprocessors

        elif job.format == "mp4":
            opts["merge_output_format"] = "mp4"
            height = str(job.quality) if str(job.quality) != "best" else None

            if job.quality == "best" or not (height and height.isdigit()):
                if job.h264_compatible:
                    opts["format"] = "bv*[vcodec^=avc1]+ba[acodec^=mp4a]/bv*+ba/b"
                else:
                    opts["format"] = "bv*+ba/b"
            elif job.h264_compatible:
                opts["format"] = f"bv*[height<={height}][vcodec^=avc1]+ba[acodec^=mp4a]/bv*[height<={height}]+ba/b[height<={height}]"
            else:
                opts["format"] = f"bv*[height<={height}]+ba/b[height<={height}]"

            if job.embed_metadata:
                opts["postprocessors"] = [{"key": "FFmpegMetadata"}]

        # Progress hooks
        def progress_hook(d):
            if job.cancel_event.is_set():
                raise JobCancelledError()
            
            if d['status'] == 'downloading':
                stage = "Downloading audio stream..." if job.format == "mp3" else "Downloading video stream..."
                total = d.get('total_bytes') or d.get('total_bytes_estimate')
                downloaded = d.get('downloaded_bytes') or 0
                percent = (downloaded / total * 100.0) if total else 0.0
                store.update(
                    job.job_id,
                    percent=percent,
                    speed_bytes_per_sec=d.get('speed'),
                    eta_seconds=d.get('eta'),
                    stage_label=stage,
                    updated_at=time.time()
                )
            elif d['status'] == 'finished':
                store.update(
                    job.job_id,
                    stage_label=f"Converting to MP3 ({job.quality} kbps)..." if job.format == "mp3" else "Merging video & audio...",
                    updated_at=time.time()
                )

        # Postprocessor hooks
        def postprocessor_hook(d):
            if job.cancel_event.is_set():
                raise JobCancelledError()
            if d['status'] == 'finished':
                if job.embed_metadata or job.embed_thumbnail:
                    store.update(job.job_id, stage_label="Embedding metadata & thumbnail...", updated_at=time.time())
                else:
                    store.update(job.job_id, stage_label="Ready to download", updated_at=time.time())

        opts["progress_hooks"] = [progress_hook]
        opts["postprocessor_hooks"] = [postprocessor_hook]

        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(job.url, download=True)
            
            # Get final path (top-level 'filepath' first; requested_downloads
            # may point at the pre-postprocess file, which yt-dlp deletes)
            final_path = None
            candidates = [info.get("filepath") if isinstance(info, dict) else None]
            if isinstance(info, dict):
                if isinstance(info.get("info_dict"), dict):
                    candidates.append(info["info_dict"].get("filepath"))
                for rd in reversed(info.get("requested_downloads") or []):
                    candidates.append(rd.get("filepath"))
            for cand in candidates:
                if cand and os.path.exists(cand):
                    final_path = cand
                    break

            # Fallback: newest matching file in the fresh job dir
            if not final_path:
                files = [f for f in os.listdir(job.job_dir) if f.lower().endswith(f".{job.format}")]
                if files:
                    final_path = max(
                        (os.path.join(job.job_dir, f) for f in files),
                        key=lambda p: os.path.getmtime(p),
                    )

            # Verify path
            if final_path and os.path.exists(final_path):
                real_job_dir = os.path.realpath(job.job_dir)
                if os.path.realpath(final_path).startswith(real_job_dir):
                    store.update(
                        job.job_id,
                        status="completed",
                        percent=100.0,
                        file_path=final_path,
                        download_filename=sanitize_filename(info.get("title", "youtube_media"), job.format),
                        file_size_bytes=os.path.getsize(final_path),
                        stage_label="Ready to download",
                        updated_at=time.time()
                    )
                else:
                    raise Exception("Security Error: Output file path is outside of the job directory.")
            else:
                raise Exception("Could not verify final output file.")

    except JobCancelledError:
        store.update(job.job_id, status="cancelled", stage_label="Cancelled", updated_at=time.time())
        store.delete_job_dir(job.job_id)
    except Exception as e:
        store.update(
            job.job_id,
            status="failed",
            error=map_download_error(e), 
            stage_label="Failed", 
            updated_at=time.time()
        )
        store.delete_job_dir(job.job_id)
        logger.error(f"Job {job.job_id} failed: {e}", exc_info=True)
