"""PythonAnywhere WSGI entry point for MediNearby.

HOW TO USE (see DEPLOY_PYTHONANYWHERE.md):
Copy this file's WHOLE contents into the WSGI configuration file that
PythonAnywhere shows on your Web tab, replacing everything in it.
Do not edit any username or path here -- it finds them by itself.

It expects the project folder to be exactly:
    /home/<your-pythonanywhere-username>/medinearby-mvp

Locally (file still inside the project) it also works, and does NOT
force secure cookies, so local http://127.0.0.1 testing is unchanged.
"""

import os
import re
import sys
from pathlib import Path

_THIS_FILE = Path(__file__).resolve()


def _candidate_project_folders():
    # 1. This file is still inside the project (local test).
    yield _THIS_FILE.parent

    # 2. Normal PythonAnywhere case: ~/medinearby-mvp
    try:
        yield Path.home() / "medinearby-mvp"
    except Exception:
        pass

    # 3. Username from the environment.
    for var in ("USER", "LOGNAME"):
        username = os.environ.get(var)
        if username:
            yield Path("/home") / username / "medinearby-mvp"

    # 4. Username from PythonAnywhere's own WSGI filename, e.g.
    #    /var/www/yourusername_pythonanywhere_com_wsgi.py
    #    /var/www/yourusername_eu_pythonanywhere_com_wsgi.py
    match = re.match(
        r"(.+?)(?:_eu)?_pythonanywhere_com_wsgi$", _THIS_FILE.stem
    )
    if match:
        yield Path("/home") / match.group(1) / "medinearby-mvp"


def _find_project() -> Path:
    seen = []
    for folder in _candidate_project_folders():
        if folder in seen:
            continue
        seen.append(folder)
        if (folder / "app" / "__init__.py").is_file():
            return folder
    raise RuntimeError(
        "MediNearby project folder not found. It must be exactly "
        "~/medinearby-mvp (with an 'app' folder inside). Tried: "
        + ", ".join(str(p) for p in seen)
    )


PROJECT_FOLDER = _find_project()

# On PythonAnywhere the real WSGI file lives in /var/www and the site is
# served over HTTPS, so login cookies must be Secure. Setting it here,
# before the app reads .env, means a COOKIE_SECURE=false left in .env
# cannot accidentally weaken the live site. Locally nothing changes.
_IS_PYTHONANYWHERE = "/var/www/" in _THIS_FILE.as_posix()
if _IS_PYTHONANYWHERE:
    os.environ["COOKIE_SECURE"] = "true"
    os.environ["FLASK_DEBUG"] = "false"

if str(PROJECT_FOLDER) not in sys.path:
    sys.path.insert(0, str(PROJECT_FOLDER))

# So relative paths / SQLite always mean the project folder.
os.chdir(PROJECT_FOLDER)

from app import create_app  # noqa: E402

# PythonAnywhere looks for a variable called exactly "application".
# Never call app.run() here -- PythonAnywhere runs the server itself.
application = create_app()
