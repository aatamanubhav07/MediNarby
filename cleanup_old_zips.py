"""Remove OLD uploaded MediNearby*.zip files from the home folder only.

Run on PythonAnywhere:  python3 ~/medinearby-mvp/cleanup_old_zips.py
It lists them first and deletes nothing unless you type DELETE. The
newest ZIP is kept. It never looks inside medinearby-mvp/, so the
database, .env, Firebase key, uploads and virtualenv are untouched.
"""
import sys
from pathlib import Path

home = Path(sys.argv[1]).expanduser() if len(sys.argv) > 1 else Path.home()
zips = sorted((p for p in home.glob("MediNearby*.zip") if p.is_file()),
              key=lambda p: p.stat().st_mtime, reverse=True)
if len(zips) < 2:
    print("Nothing old to remove."); raise SystemExit
keep, old = zips[0], zips[1:]
print(f"Keeping newest: {keep.name}")
for p in old:
    print(f"  old: {p.name}  ({p.stat().st_size/1e6:.1f} MB)")
print(f"Total old: {sum(p.stat().st_size for p in old)/1e6:.1f} MB. "
      "Database, app, uploads and keys are NOT touched.")
if input("Type DELETE to remove only those old ZIPs: ").strip() != "DELETE":
    print("Cancelled - nothing deleted."); raise SystemExit
for p in old:
    p.unlink()
print(f"DONE - removed {len(old)} old ZIP(s).")
