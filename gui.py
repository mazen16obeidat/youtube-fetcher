import io
import os
import time
import threading
import queue
import shutil
import urllib.request
import subprocess
from pathlib import Path
from typing import Optional, Callable
from PIL import Image
import tkinter as tk
from tkinter import filedialog, messagebox
import customtkinter as ctk

from app.config import settings
from app.dependencies import check_dependencies, log_dependency_report
from app.validators import validate_youtube_url, MP3_BITRATES, MP4_QUALITIES, build_content_disposition
from app.jobs import JobStore, JobRecord
from app.downloader import run_conversion_job, fetch_video_info, map_download_error

# Global constants
APP_TITLE = "YouTube Converter"

def formatDuration(seconds) -> str:
    if not seconds:
        return "Unknown"
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"

def formatBytes(num_bytes) -> str:
    if not num_bytes:
        return "Unknown size"
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"

class App(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title(APP_TITLE)
        self.geometry("800x700")
        self.minsize(600, 600)
        
        # State
        # State
        self.store = JobStore(settings.temp_dir)
        self.ui_queue = queue.Queue()
        self.current_job: Optional[JobRecord] = None
        self.output_dir = Path(Path.home() / "Downloads")
        self.is_running = False
        self._mp4_heights: list = []
        self._thumb_img = None
        self.thread_pool = None # We'll use a single worker thread for simplicity as requested
        
        # Batch State
        self.batch_mode = False
        self.batch_entries: List[ValidBatchEntry] = []
        self.batch_invalid_entries: List[InvalidBatchEntry] = []
        self.batch_worker_threads: List[threading.Thread] = []
        self.batch_job_queue = queue.Queue()
        self.max_concurrent_jobs = settings.max_concurrent_jobs
        self.batch_progress_bar = None
        self.batch_status_frame = None
        self.batch_status_list = []

        # UI Setup
        self._setup_styles()
        self._create_widgets()
        
        # Initialization
        self.dependencies_ready = False
        self._init_dependencies()
        self._poll_ui_queue()

        # Protocol ("<Destroy>" binds fire for every child widget and pass an Event)
        self.protocol("WM_DELETE_WINDOW", self._on_closing)

    def _setup_styles(self):
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

    def _create_widgets(self):
        # Header
        self.header = ctk.CTkFrame(self, height=80, corner_radius=0, fg_color="transparent")
        self.header.pack(fill="x", padx=20, pady=(20, 10))
        
        self.title_label = ctk.CTkLabel(self.header, text=APP_TITLE, font=ctk.CTkFont(size=24, weight="bold"))
        self.title_label.pack(side="left")
        
        self.health_badge = ctk.CTkLabel(self.header, text="Checking...", fg_color="gray", corner_radius=10)
        self.health_badge.pack(side="right", padx=10)
        
        self.theme_toggle = ctk.CTkButton(self.header, text="Toggle Theme", width=100, command=self.toggle_theme)
        self.theme_toggle.pack(side="right")

        # Main Content Area
        self.content_frame = ctk.CTkScrollableFrame(self, fg_color="transparent", corner_radius=15)
        self.content_frame.pack(fill="both", expand=True, padx=20, pady=10)

        # Error Banner
        self.error_banner = ctk.CTkFrame(self.content_frame, fg_color="#ef4444", corner_radius=10)
        self.error_banner.pack(fill="x", pady=10)
        self.error_banner.pack_forget() # Hidden by default
        self.error_message = ctk.CTkLabel(self.error_banner, text="", text_color="white", font=ctk.CTkFont(weight="bold"))
        self.error_message.pack(side="left", padx=15, pady=10)
        self.error_dismiss = ctk.CTkButton(self.error_banner, text="×", width=30, command=lambda: self.error_banner.pack_forget())
        self.error_dismiss.pack(side="right", padx=10)

        # Step 1: Input
        self.input_card = ctk.CTkFrame(self.content_frame)
        self.input_card.pack(fill="x", pady=10, padx=10)
        ctk.CTkLabel(self.input_card, text="Paste YouTube URL", font=ctk.CTkFont(size=16, weight="bold")).pack(pady=(10, 5))
        
        self.url_entry = ctk.CTkEntry(self.input_card, placeholder_text="https://www.youtube.com/watch?v=...")
        self.url_entry.pack(fill="x", padx=15, pady=5)
        
        btn_row = ctk.CTkFrame(self.input_card, fg_color="transparent")
        btn_row.pack(fill="x", padx=15, pady=5)
        
        self.paste_btn = ctk.CTkButton(btn_row, text="Paste", command=self._handle_paste)
        self.paste_btn.pack(side="left", padx=5)
        
        self.fetch_btn = ctk.CTkButton(btn_row, text="Fetch Video Info", command=self._handle_fetch)
        self.fetch_btn.pack(side="left", padx=5)
        
        self.validation_msg = ctk.CTkLabel(self.input_card, text="", text_color="#ef4444")
        self.validation_msg.pack(pady=5)

        # Step 2: Preview & Options
        self.options_card = ctk.CTkFrame(self.content_frame)
        self.options_card.pack(fill="x", pady=10, padx=10)
        self.options_card.pack_forget() # Hidden initially

        self.preview_area = ctk.CTkFrame(self.options_card, fg_color="transparent")
        self.preview_area.pack(fill="x", padx=15, pady=10)
        
        self.thumb_label = ctk.CTkLabel(self.preview_area, text="") # Placeholder for Image
        self.thumb_label.pack(side="left", padx=10)
        
        self.info_label = ctk.CTkLabel(self.preview_area, text="", justify="left", wraplength=400)
        self.info_label.pack(side="left", padx=10)
        
        self.duration_warning = ctk.CTkLabel(self.preview_area, text="", text_color="#ef4444", font=ctk.CTkFont(weight="bold"))
        self.duration_warning.pack(side="left", padx=10)

        # Options Controls
        self.opt_controls = ctk.CTkFrame(self.options_card)
        self.opt_controls.pack(fill="x", padx=15, pady=10)
        
        self.fmtSegment = ctk.CTkSegmentedButton(self.opt_controls, values=["MP3 (Audio)", "MP4 (Video)"], 
                                                  command=self._on_format_change)
        self.fmtSegment.set("MP3 (Audio)")
        self.fmtSegment.pack(pady=10)

        self.quality_menu = ctk.CTkOptionMenu(self.opt_controls, values=["192", "256", "320"], command=self._on_quality_change)
        self.quality_menu.pack(pady=5)
        self.quality_label = ctk.CTkLabel(self.opt_controls, text="Quality (kbps)", font=ctk.CTkFont(size=12))
        self.quality_label.pack()

        self.mp3_opts = ctk.CTkFrame(self.opt_controls, fg_color="transparent")
        self.mp3_opts.pack(pady=10)
        self.chk_meta = ctk.CTkCheckBox(self.mp3_opts, text="Embed Metadata")
        self.chk_meta.select()
        self.chk_meta.pack(side="left", padx=10)
        self.chk_thumb = ctk.CTkCheckBox(self.mp3_opts, text="Embed Cover Art")
        self.chk_thumb.select()
        self.chk_thumb.pack(side="left", padx=10)

        self.mp4_opts = ctk.CTkFrame(self.opt_controls, fg_color="transparent")
        self.mp4_opts.pack(pady=10)
        self.chk_h264 = ctk.CTkCheckBox(self.mp4_opts, text="Prefer H.264/AAC")
        self.chk_h264.select()
        self.chk_h264.pack(side="left", padx=10)
        self.chk_mp4_meta = ctk.CTkCheckBox(self.mp4_opts, text="Embed Metadata")
        self.chk_mp4_meta.select()
        self.chk_mp4_meta.pack(side="left", padx=10)

        self.output_row = ctk.CTkFrame(self.opt_controls, fg_color="transparent")
        self.output_row.pack(pady=10)
        self.out_path_entry = ctk.CTkEntry(self.output_row, width=400)
        self.out_path_entry.insert(0, str(Path.home() / "Downloads"))
        self.out_path_entry.pack(side="left", padx=5)
        self.browse_btn = ctk.CTkButton(self.output_row, text="Browse", width=80, command=self._browse_folder)
        self.browse_btn.pack(side="left")

        self.convert_btn = ctk.CTkButton(self.content_frame, text="Start Conversion", 
                                          font=ctk.CTkFont(size=18, weight="bold"), height=60,
                                          command=self._handle_convert)
        self.convert_btn.pack(fill="x", padx=20, pady=10)
        
        self.cancel_btn = ctk.CTkButton(self.content_frame, text="Cancel", 
                                         fg_color="#ef4444", hover_color="#b91c1c",
                                         command=self._handle_cancel, state="disabled")
        self.cancel_btn.pack(pady=10)

        # Progress Area
        self.progress_card = ctk.CTkFrame(self.content_frame)
        self.progress_card.pack(fill="x", padx=20, pady=10)
        self.progress_card.pack_forget()
        
        self.stage_label = ctk.CTkLabel(self.progress_card, text="Initializing...", font=ctk.CTkFont(weight="bold"))
        self.stage_label.pack(pady=(10, 5))
        
        self.progress_bar = ctk.CTkProgressBar(self.progress_card)
        self.progress_bar.set(0)
        self.progress_bar.pack(fill="x", padx=20, pady=5)
        
        self.stats_label = ctk.CTkLabel(self.progress_card, text="0% | Speed: 0B/s | ETA: 00:00")
        self.stats_label.pack(pady=5)

        # Result Area
        self.result_area = ctk.CTkFrame(self.content_frame, fg_color="#22c55e", corner_radius=10)
        self.result_area.pack(fill="x", padx=20, pady=10)
        self.result_area.pack_forget()
        
        self.final_msg = ctk.CTkLabel(self.result_area, text="", font=ctk.CTkFont(weight="bold"))
        self.final_msg.pack(pady=10)
        self.open_folder_btn = ctk.CTkButton(self.result_area, text="Open Folder", command=self._open_folder)
        self.open_folder_btn.pack(pady=5)

    # --- Logic ---
    def _poll_ui_queue(self):
        # Reflect worker-thread job state in the progress widgets.
        try:
            job = self.current_job
            if job is not None and self.is_running:
                self.stage_label.configure(text=job.stage_label or "...")
                self.progress_bar.set(max(0.0, min(1.0, (job.percent or 0) / 100.0)))
                eta = formatDuration(job.eta_seconds) if job.eta_seconds else "00:00"
                self.stats_label.configure(
                    text=f"{job.percent or 0:.0f}% | Speed: {formatBytes(job.speed_bytes_per_sec)}/s | ETA: {eta}"
                )
        except Exception:
            pass
        try:
            self.after(150, self._poll_ui_queue)
        except Exception:
            pass  # window destroyed

    def _init_dependencies(self):
        def run():
            report = check_dependencies()
            log_dependency_report(report)
            self.dependencies_ready = report["ready"]
            status = "Ready"
            color = "green"
            if not report["ready"]:
                status = "Missing Deps"
                color = "red"
                msg = "\n".join([f"- {e}" for e in report["errors"]])
                self.after(0, lambda m=msg: self.show_error(f"Dependencies Missing:\n{m}"))

            self.after(0, lambda: self._update_health(status, color))

        threading.Thread(target=run, daemon=True).start()

    def _update_health(self, text, color):
        self.health_badge.configure(text=text, fg_color=color)

    def toggle_theme(self):
        current = ctk.get_appearance_mode()
        next_mode = "light" if current == "Dark" else "Dark"
        ctk.set_appearance_mode(next_mode)

    def _handle_paste(self):
        try:
            text = self.clipboard_get()
            self.url_entry.delete(0, "end")
            self.url_entry.insert(0, text)
        except Exception as e:
            self.show_error(f"Clipboard Error: {e}")

    def _handle_fetch(self):
        # validate_youtube_url returns (normalized_url, video_id) or raises
        try:
            url, _video_id = validate_youtube_url(self.url_entry.get().strip())
        except ValueError as e:
            self.validation_msg.configure(text=str(e), text_color="#ef4444")
            return

        self.validation_msg.configure(text="Fetching...", text_color="#3b82f6")
        threading.Thread(target=self._fetch_task, args=(url,), daemon=True).start()

    def _fetch_task(self, url):
        try:
            report = check_dependencies()
            info = fetch_video_info(url, report)
            
            if info["is_live"]:
                self.after(0, lambda: self.show_error("Cannot convert live streams."))
                return

            self.after(0, lambda: self._update_preview(info))
        except Exception as e:
            self.after(0, lambda: self.show_error(f"Fetch Error: {map_download_error(e)}"))
        finally:
            self.after(0, lambda: self.validation_msg.configure(text=""))

    def _update_preview(self, info):
        self.options_card.pack(fill="x", pady=10, padx=10)
        
        # Thumbnail
        try:
            img_data = urllib.request.urlopen(info["thumbnail_url"], timeout=10).read()
            img = Image.open(io.BytesIO(img_data)).convert("RGBA")
            img.thumbnail((200, 112))
            self._thumb_img = ctk.CTkImage(light_image=img, dark_image=img, size=(200, 112))
            self.thumb_label.configure(image=self._thumb_img, text="")
        except Exception:
            self.thumb_label.configure(text="No Thumb")

        self.info_label.configure(
            text=f"Title: {info['title']}\nUploader: {info['uploader']}\nDuration: {formatDuration(info['duration_seconds'])}"
        )
        
        if info["exceeds_max_duration"]:
            self.duration_warning.configure(text="Warning: Exceeds max duration.")
        else:
            self.duration_warning.pack_forget()

        # Quality menus are format-specific: MP3 bitrates vs MP4 heights
        # (as strings — OptionMenu.get() always returns a string).
        self._mp4_heights = self._get_qualities(info["available_mp4_heights"])
        self._on_format_change(self.fmtSegment.get())

    def _get_qualities(self, heights):
        if not heights:
            return ["best"]
        return ["best"] + [str(h) for h in sorted(set(heights), reverse=True)]

    def _on_format_change(self, val):
        if "MP3" in val:
            self.mp3_opts.pack(pady=10)
            self.mp4_opts.pack_forget()
            self.quality_menu.configure(values=list(MP3_BITRATES))
            self.quality_menu.set("192")
            self.quality_label.configure(text="Quality (kbps)")
        else:
            self.mp3_opts.pack_forget()
            self.mp4_opts.pack(pady=10)
            self.quality_menu.configure(values=self._mp4_heights or ["best"])
            self.quality_menu.set("best")
            self.quality_label.configure(text="Quality (height)")

    def _on_quality_change(self, val):
        pass # Handled in conversion

    def _browse_folder(self):
        path = filedialog.askdirectory()
        if path:
            self.out_path_entry.delete(0, "end")
            self.out_path_entry.insert(0, path)

    def _handle_convert(self):
        try:
            url, video_id = validate_youtube_url(self.url_entry.get().strip())
        except ValueError as e:
            self.validation_msg.configure(text=str(e), text_color="#ef4444")
            return

        fmt = "mp3" if "MP3" in self.fmtSegment.get() else "mp4"
        quality = str(self.quality_menu.get())

        if fmt == "mp3" and quality not in MP3_BITRATES:
            self.show_error("Select a valid MP3 bitrate.")
            return
        if fmt == "mp4" and quality != "best" and not quality.isdigit():
            self.show_error("Select a valid MP4 quality.")
            return

        embed_metadata = bool(self.chk_meta.get()) if fmt == "mp3" else bool(self.chk_mp4_meta.get())
        opts = {
            "embed_metadata": embed_metadata,
            "embed_thumbnail": bool(self.chk_thumb.get()) if fmt == "mp3" else False,
            "h264_compatible": bool(self.chk_h264.get()),
        }

        self.current_job = None
        self.is_running = True
        self.convert_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal")
        self.options_card.pack_forget()
        self.result_area.pack_forget()
        self.progress_card.pack(fill="x", padx=20, pady=10)

        threading.Thread(
            target=self._conversion_task, args=(url, video_id, fmt, quality, opts), daemon=True
        ).start()

    def _conversion_task(self, url, video_id, fmt, quality, opts):
        try:
            report = check_dependencies()
            # run_conversion_job fetches metadata itself; create the job up
            # front so Cancel/progress polling have a record immediately.
            self.current_job = self.store.create_job(
                url=url,
                video_id=video_id,
                fmt=fmt,
                quality=quality,
                embed_metadata=opts["embed_metadata"],
                embed_thumbnail=opts["embed_thumbnail"],
                h264_compatible=opts["h264_compatible"],
            )

            run_conversion_job(self.current_job, self.store, report)

            self.after(0, self._handle_success)
        except Exception as e:
            self.after(0, lambda: self.show_error(f"Job Error: {map_download_error(e)}"))
            self.after(0, self._reset_buttons)

    def _handle_success(self):
        if self.current_job and self.current_job.status == "completed":
            # Move file
            source = self.current_job.file_path
            if source and os.path.exists(source):
                dest_dir = Path(self.out_path_entry.get())
                dest_dir.mkdir(parents=True, exist_ok=True)
                
                filename = self.current_job.download_filename
                dest_path = dest_dir / filename
                
                # Handle naming collision
                counter = 1
                while dest_path.exists():
                    dest_path = dest_dir / f"{dest_path.stem} ({counter}){dest_path.suffix}"
                    counter += 1
                
                shutil.move(str(source), str(dest_path))
                self.store.delete_job_dir(self.current_job.job_id)
                
                self.result_area.pack(fill="x", padx=20, pady=10)
                self.final_msg.configure(text=f"Success! Saved to:\n{dest_path.name}\n{formatBytes(self.current_job.file_size_bytes)}")
                self.open_folder_btn.configure(command=lambda: self._open_folder(dest_path))
            
            self.progress_card.pack_forget()
            self.result_area.pack(fill="x", padx=20, pady=10)
            self._reset_buttons()
        else:
            # run_conversion_job records failures on the job instead of raising
            if self.current_job and self.current_job.error:
                self.show_error(self.current_job.error)
            elif self.current_job and self.current_job.status == "cancelled":
                self.show_error("Conversion cancelled.")
            self._reset_buttons()

    def _reset_buttons(self):
        self.is_running = False
        self.convert_btn.configure(state="normal")
        self.cancel_btn.configure(state="disabled")
        self.progress_card.pack_forget()

    def _handle_cancel(self):
        if self.current_job:
            self.store.request_cancel(self.current_job.job_id)
            self._reset_buttons()

    def _open_folder(self, path=None):
        try:
            target = Path(path) if path else Path(self.out_path_entry.get())
            if target.is_file():
                target = target.parent
            if os.name == 'nt':
                os.startfile(str(target))
            elif os.name == 'posix':
                subprocess.Popen(['open', str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass

    def _on_closing(self):
        if self.is_running and self.current_job:
            self.store.request_cancel(self.current_job.job_id)
        self.store.cleanup_all_dirs()
        self.destroy()

    def show_error(self, msg):
        self.error_banner.pack(fill="x", pady=10)
        self.error_message.configure(text=msg)

if __name__ == "__main__":
    app = App()
    app.mainloop()
