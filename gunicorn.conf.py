"""Also load the server settings when launching with --chdir backend."""
from pathlib import Path
from runpy import run_path

globals().update({k: v for k, v in run_path(str(Path(__file__).parent / "backend/gunicorn.conf.py")).items()
                  if not k.startswith("_")})
