from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional

class Settings(BaseSettings):
    host: str = "127.0.0.1"
    port: int = 8000
    temp_dir: str = "./tmp_jobs"
    max_concurrent_jobs: int = 2
    file_ttl_seconds: int = 1800
    cleanup_interval_seconds: int = 300
    max_duration_seconds: int = 7200
    max_filesize_mb: int = 1024
    rate_limit_requests: int = 10
    rate_limit_window_seconds: int = 60
    ytdlp_js_runtime: str = "auto"  # "auto" | "deno" | "node"
    ytdlp_js_runtime_path: Optional[str] = None
    ffmpeg_location: Optional[str] = None
    ytdlp_cookies_file: Optional[str] = None

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
