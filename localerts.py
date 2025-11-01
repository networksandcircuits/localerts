import os
import subprocess
import sys
from pathlib import Path

def main():
    print("Starting Gmail Dual Message Notifier...\n")

    # Define paths
    base_dir = Path(r"C:\Users\kww001\localerts")
    venv_activate = base_dir / "venv" / "Scripts" / "activate.bat"

    # Check if virtual environment exists
    if not venv_activate.exists():
        print("❌ Virtual environment not found. Please create one first using:")
        print("   python -m venv venv")
        sys.exit(1)

    # Change to project directory
    os.chdir(base_dir)

    print("Starting FastAPI server...\n")

    # Command to run Uvicorn using the virtual environment
    command = f'cmd /k "{venv_activate} && uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload"'

    try:
        subprocess.run(command, shell=True)
    except KeyboardInterrupt:
        print("\nServer stopped by user.")
    except Exception as e:
        print(f"⚠️  Error occurred: {e}")

if __name__ == "__main__":
    main()
