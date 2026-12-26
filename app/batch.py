from dataclasses import dataclass
from pathlib import Path
from typing import List, Tuple
import shutil
import threading
from app.validators import validate_youtube_url

@dataclass
class InvalidBatchEntry:
    line_number: int
    raw_value: str
    reason: str

@dataclass
class ValidBatchEntry:
    line_number: int
    url: str       # normalized URL
    video_id: str

@dataclass
class BatchParseResult:
    valid: List[ValidBatchEntry]
    invalid: List[InvalidBatchEntry]
    duplicates_skipped: int

_lock = threading.Lock()

def parse_batch_text(raw_text: str) -> BatchParseResult:
    valid_entries = []
    invalid_entries = []
    duplicates_skipped = 0
    seen_video_ids = set()

    # Split input into lines (handle \r\n, \n, and \r)
    lines = raw_text.splitlines()
    for i, line in enumerate(lines, 1):
        stripped = line.strip()
        
        # Ignore empty lines and comment lines starting with #
        if not stripped or stripped.startswith("#"):
            continue

        try:
            # Try validating the whole line first.
            # If it succeeds, it's a single valid URL (or a valid line with some extra stuff 
            # that didn't prevent validation).
            normalized_url, video_id = validate_youtube_url(stripped)
            
            if video_id not in seen_video_ids:
                valid_entries.append(ValidBatchEntry(
                    line_number=i,
                    url=normalized_url,
                    video_id=video_id
                ))
                seen_video_ids.add(video_id)
            else:
                duplicates_skipped += 1
                
        except ValueError as e:
            # If validation failed, check if it's multiple items separated by whitespace or commas.
            # "split only if it's not a single URL"
            
            parts = []
            if ',' in stripped:
                parts = [p.strip() for p in stripped.split(',') if p.strip()]
            else:
                parts = stripped.split()
            
            if len(parts) > 1:
                # It contains multiple tokens. Validate each item.
                for p in parts:
                    try:
                        normalized_p, video_id_p = validate_youtube_url(p)
                        if video_id_p not in seen_video_ids:
                            valid_entries.append(ValidBatchEntry(
                                line_number=i,
                                url=normalized_p,
                                video_id=video_id_p
                            ))
                            seen_video_ids.add(video_id_p)
                        else:
                            duplicates_skipped += 1
                    except ValueError as e2:
                        invalid_entries.append(InvalidBatchEntry(
                            line_number=i,
                            raw_value=p,
                            reason=str(e2)
                        ))
            else:
                # It's either a single invalid URL or empty.
                # We know it's not empty because of the initial check.
                invalid_entries.append(InvalidBatchEntry(
                    line_number=i,
                    raw_value=stripped,
                    reason=str(e)
                ))

    return BatchParseResult(
        valid=valid_entries,
        invalid=invalid_entries,
        duplicates_skipped=duplicates_skipped
    )

def load_batch_file(file_path: str | Path) -> BatchParseResult:
    path = Path(file_path)
    try:
        # Guard against unreasonably huge files (e.g., reject files over 2 MB)
        if path.stat().st_size > 2 * 1024 * 1024:
            raise ValueError(f"File {path.name} is too large (limit 2 MB).")
        
        # Read the file as UTF-8 with utf-8-sig (to safely handle Windows BOMs)
        with open(path, 'r', encoding='utf-8-sig') as f:
            content = f.read()
            
        return parse_batch_text(content)
    except (OSError, UnicodeDecodeError) as e:
        raise ValueError(f"Failed to read batch file {path.name}: {e}")
    except ValueError as e:
        # Re-raise ValueErrors (like the size limit)
        raise e

def move_to_output_dir(src_path: str | Path, output_dir: str | Path, target_filename: str) -> Path:
    src = Path(src_path)
    out_dir = Path(output_dir)
    
    # Create output_dir if missing
    out_dir.mkdir(parents=True, exist_ok=True)
    
    # Thread-safe collision handling
    with _lock:
        target_path = out_dir / target_filename
        
        if not target_path.exists():
            final_path = target_path
        else:
            # Append (1), (2), etc. before the extension.
            # Path.suffix includes the dot (e.g., ".mp4")
            # Path.stem is the filename without suffix.
            stem = target_path.stem
            suffix = target_path.suffix
            
            counter = 1
            while True:
                # Construct new filename: stem (counter).suffix
                new_name = f"{stem} ({counter}){suffix}"
                final_path = out_dir / new_name
                if not final_path.exists():
                    break
                counter += 1
        
        shutil.move(str(src), str(final_path))
        return final_path
