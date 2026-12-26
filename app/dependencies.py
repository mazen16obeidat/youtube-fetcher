import os
import shutil
import subprocess
import sys
import platform
import re
import logging
from typing import Dict, List, Optional
from app.config import settings

# Configure basic logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def get_version_info(command: List[str]) -> Optional[str]:
    """Executes a command and attempts to extract a version string from the first 10 lines of output."""
    try:
        # CREATE_NO_WINDOW: no cmd flash when launched from the windowed .exe
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=True,
            shell=False,
            timeout=15,
            creationflags=flags,
        )
        for line in (result.stdout + result.stderr).splitlines()[:10]:
            match = re.search(r"v?(\d+(?:\.\d+)+)", line)
            if match:
                return match.group(1)
    except Exception:
        pass
    return None

def _version_tuple(version: Optional[str]) -> tuple:
    if not version:
        return (0,)
    try:
        return tuple(int(p) for p in re.findall(r"\d+", version))
    except ValueError:
        return (0,)

def _resolve_tool(setting_path: Optional[str], exe_name: str) -> Optional[str]:
    """ffmpeg_location may be a file or a directory containing the exe."""
    if setting_path:
        if os.path.isdir(setting_path):
            candidate = os.path.join(setting_path, exe_name)
            return candidate if os.path.exists(candidate) else None
        return setting_path
    return shutil.which(exe_name.removesuffix(".exe"))

def check_dependencies() -> Dict:
    report = {
        "ffmpeg": {"installed": False, "path": None, "version": None},
        "ffprobe": {"installed": False, "path": None, "version": None},
        "js_runtime": {"selected": None, "path": None, "version": None, "supported": False},
        "yt_dlp": {"version": "unknown"},
        "ready": False,
        "warnings": [],
        "errors": [],
    }

    # Check yt-dlp (yt_dlp.__version__ was removed; use yt_dlp.version / metadata)
    try:
        try:
            from yt_dlp.version import __version__ as _v
        except Exception:
            from importlib.metadata import version as _pkg_version
            _v = _pkg_version("yt-dlp")
        report["yt_dlp"]["version"] = _v
    except Exception:
        report["errors"].append("yt-dlp package is not installed.")

    # Check FFmpeg (use the resolved path, not a bare "ffmpeg")
    ffmpeg_path = _resolve_tool(settings.ffmpeg_location, "ffmpeg.exe" if os.name == "nt" else "ffmpeg")

    if ffmpeg_path:
        report["ffmpeg"]["installed"] = True
        report["ffmpeg"]["path"] = ffmpeg_path
        report["ffmpeg"]["version"] = get_version_info([ffmpeg_path, "-version"])
    else:
        report["errors"].append("FFmpeg not found. Please install it and/or set FFMPEG_LOCATION.")

    # Check FFprobe
    ffprobe_path = _resolve_tool(settings.ffmpeg_location, "ffprobe.exe" if os.name == "nt" else "ffprobe")
    if not ffprobe_path and ffmpeg_path:  # ffprobe usually sits next to ffmpeg
        sibling = os.path.join(os.path.dirname(ffmpeg_path), "ffprobe.exe" if os.name == "nt" else "ffprobe")
        if os.path.exists(sibling):
            ffprobe_path = sibling

    if ffprobe_path:
        report["ffprobe"]["installed"] = True
        report["ffprobe"]["path"] = ffprobe_path
        report["ffprobe"]["version"] = get_version_info([ffprobe_path, "-version"])
    else:
        report["errors"].append("FFprobe not found. Please install it and/or set FFMPEG_LOCATION.")

    # Check JS Runtime
    runtime_type = settings.ytdlp_js_runtime
    runtime_path_override = settings.ytdlp_js_runtime_path
    
    selected_runtime = None
    final_runtime_path = None

    if runtime_type == "auto":
        # Try Deno first
        deno_path = runtime_path_override or shutil.which("deno")
        if deno_path:
            selected_runtime = "deno"
            final_runtime_path = deno_path
        else:
            # Fallback to Node
            node_path = runtime_path_override or shutil.which("node")
            if node_path:
                selected_runtime = "node"
                final_runtime_path = node_path
    elif runtime_type == "deno":
        selected_runtime = "deno"
        final_runtime_path = runtime_path_override or shutil.which("deno")
    elif runtime_type == "node":
        selected_runtime = "node"
        final_runtime_path = runtime_path_override or shutil.which("node")

    if final_runtime_path:
        report["js_runtime"]["selected"] = selected_runtime
        report["js_runtime"]["path"] = final_runtime_path
        version = get_version_info([final_runtime_path, "--version"])
        if version:
            report["js_runtime"]["version"] = version
            
            # Version checks: Deno >= 2.3, Node >= 22 (numeric compare,
            # string compare would call "2.10" < "2.3")
            supported = False
            if selected_runtime == "deno" and _version_tuple(version) >= (2, 3):
                supported = True
            elif selected_runtime == "node" and _version_tuple(version) >= (22,):
                supported = True
            
            report["js_runtime"]["supported"] = supported
            if not supported:
                report["warnings"].append(f"JS Runtime '{selected_runtime}' version {version} is below recommended requirements.")
        else:
            report["js_runtime"]["supported"] = False
    else:
        report["js_runtime"]["selected"] = runtime_type
        report["js_runtime"]["path"] = None
        report["js_runtime"]["supported"] = False
        report["errors"].append(f"JS Runtime '{runtime_type}' not found.")

    report["ready"] = len(report["errors"]) == 0
    return report

def log_dependency_report(report: Dict) -> None:
    for warning in report["warnings"]:
        logger.warning(f"WARNING: {warning}")
    
    if report["errors"]:
        logger.error(f"CRITICAL ERRORS FOUND: {report['errors']}")
        print("\n" + "="*40)
        print("DEPENDENCY INSTALLATION INSTRUCTIONS")
        print("="*40)
        
        if platform.system() == "Windows":
            print("Use winget to install requirements:")
            print("winget install FFmpeg")
            print("winget install DenoLand.Deno")
            print("winget install Microsoft.Nodejs.LTS")
        elif platform.system() == "Darwin":
            print("Use brew to install requirements:")
            print("brew install ffmpeg")
            print("brew install deno")
            print("brew install node")
        else:
            print("Use apt or curl to install requirements:")
            print("sudo apt update && sudo apt install ffmpeg")
            print("curl -fsSL https://deno.land/x/deno/install.sh | sh")
            print("curl -fsSL https://nodejs.org/dist/latest/dl/node-linux-x64.tar.xz | tar xz")
        print("="*40 + "\n")
    else:
        logger.info("All system dependencies are present and ready.")
