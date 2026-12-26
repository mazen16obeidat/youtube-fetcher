from urllib.parse import urlparse, parse_qs
import re
import unicodedata
from typing import Tuple

ALLOWED_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "music.youtube.com"}
MP3_BITRATES = ["128", "192", "256", "320"]
MP4_QUALITIES = ["best", "2160", "1440", "1080", "720", "480", "360"]

def validate_youtube_url(raw_url: str) -> Tuple[str, str]:
    """
    Validates a YouTube URL and returns (normalized_url, video_id).
    
    Supported formats:
    - https://www.youtube.com/watch?v=<id>
    - https://youtu.be/<id>
    - https://www.youtube.com/shorts/<id>
    - https://www.youtube.com/live/<id>
    - https://music.youtube.com/watch?v=<id>
    """
    parsed = urlparse(raw_url.strip())
    
    if not parsed.scheme or parsed.scheme not in ("http", "https"):
        raise ValueError("URL must have a valid http or https scheme.")
    
    hostname = parsed.hostname
    if not hostname or hostname.lower() not in ALLOWED_HOSTS:
        raise ValueError(f"URL hostname '{hostname}' is not a valid YouTube domain.")

    video_id = None
    path = parsed.path
    query = parse_qs(parsed.query)

    # Handle youtu.be/<id>
    if hostname.lower() == "youtu.be":
        # Path is /<id>
        path_parts = path.strip("/").split("/")
        if len(path_parts) == 1 and path_parts[0]:
            video_id = path_parts[0]
        else:
            raise ValueError("Invalid youtu.be URL format.")
    
    # Handle youtube.com variants
    else:
        # Handle watch?v=<id>
        if "v" in query:
            v_params = query["v"]
            if len(v_params) > 1:
                raise ValueError("URL contains multiple 'v' parameters.")
            video_id = v_params[0]
        else:
            # Handle /shorts/<id>, /live/<id>, /embed/<id>
            path_parts = path.strip("/").split("/")
            # path_parts[0] should be 'shorts', 'live', or 'embed'
            if path_parts and path_parts[0] in ("shorts", "live", "embed"):
                if len(path_parts) >= 2 and path_parts[1]:
                    video_id = path_parts[1]
                else:
                    raise ValueError("Shorts/Live URL missing video ID.")
            else:
                raise ValueError("URL must contain a 'v' parameter or follow /shorts/, /live/, or /embed/ format.")

    if not video_id or not re.match(r"^[A-Za-z0-9_-]{11}$", video_id):
        raise ValueError("Invalid YouTube video ID format.")

    # Reject playlists if they don't have a clear single video ID (unless it's a single video with playlist params)
    # This is a simple check: if 'list' in query and no 'v' param, it's likely a playlist.
    # But many single videos have 'list' params. If we found a 'v' param, we are likely okay.
    if "list" in query and not video_id:
        raise ValueError("Playlist URLs with no specific video ID are not supported.")

    normalized_url = f"https://www.youtube.com/watch?v={video_id}"
    return normalized_url, video_id

def sanitize_filename(title: str, extension: str, max_length: int = 120) -> str:
    # Strip control chars and path separators
    filename = "".join(ch for ch in title if unicodedata.category(ch)[0] != "C")
    filename = filename.replace("/", "").replace("\\", "").replace(":", "").replace("<", "").replace(">", "").replace("\"", "").replace("|", "").replace("*", "")
    
    # Strip leading/trailing dots and spaces
    filename = filename.strip(". ")
    
    if not filename:
        filename = "youtube_media"
    
    # Truncate title
    filename = filename[:max_length]
    
    # Ensure extension is clean
    extension = extension.lstrip(".")
    
    return f"{filename}.{extension}"

def build_content_disposition(filename: str) -> str:
    """
    Returns RFC 5987 header value for a filename.
    Example: attachment; filename="media.mp4"; filename*=UTF-8''media.mp4
    """
    ascii_safe = "".join(c for c in filename if ord(c) < 128)
    url_encoded = filename.encode("utf-8").decode("latin-1").replace("/", "%2F").replace(";", "%3B").replace("?", "%3F").replace(":", "%3A").replace("=", "%3D").replace("\"", "%22").replace("*", "%2A").replace("<", "%3C").replace(">", "%3E").replace("\"", "%22")
    # Proper urlquote would be better but let's do a standard one.
    import urllib.parse
    url_encoded = urllib.parse.quote(filename)
    
    return f'attachment; filename="{ascii_safe}"; filename*=UTF-8''{url_encoded}'
