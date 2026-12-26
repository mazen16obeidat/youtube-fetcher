import subprocess
import sys
import shutil

def check_pyinstaller():
    """Check if PyInstaller is installed, if not print instructions."""
    if shutil.which("pyinstaller") is None:
        print("PyInstaller is not installed.")
        print("Please install it using:")
        print("pip install pyinstaller")
        sys.exit(1)

def build():
    print("Starting build process...")
    
    # Command arguments for PyInstaller
    # --noconfirm: don't ask for confirmation
    # --windowed: no console window on Windows
    # --collect-all: ensure customtkinter and yt-dlp's js runtime are included
    args = [
        "pyinstaller",
        "--noconfirm",
        "--windowed",
        "--name", "YouTubeConverter",
        "--collect-all", "customtkinter",
        "--collect-all", "yt_dlp_ejs",
        "gui.py"
    ]
    
    try:
        subprocess.run(args, check=True)
        print("Build successful! Your executable is in the 'dist' folder.")
    except subprocess.CalledProcessError as e:
        print(f"Build failed with error code: {e.returncode}")
        sys.exit(1)

if __name__ == "__main__":
    check_pyinstaller()
    build()
