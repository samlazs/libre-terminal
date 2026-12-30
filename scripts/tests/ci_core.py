"""Give the offline source check an isolated, populated clean-clone layout."""
import json
import os
import shutil
import subprocess
import sys

from _catalogs import catalog
from _common import ROOT

import build_dashboards as bd
import local_paths
import xwidgets

os.environ["LT_STRICT_CHILD"] = "1"
local_paths.ensure()
v5 = catalog("v5")
shutil.copyfile(v5, local_paths.CACHE_DIR / v5.name)
bd.load = lambda: {"x": xwidgets.widgets(), "v5": json.loads(v5.read_text(encoding="utf-8")), "v4": {}}
built = bd.build()
if not built["dashboards"]:
    raise SystemExit("No dashboards for the offline source check")
for args in (["scripts/launcher.py", "check"], ["scripts/check_sources.py", "--offline"]):
    subprocess.run([sys.executable, *args], cwd=ROOT, check=True)
size = sum(p.stat().st_size for p in (ROOT / "docs" / "demo").rglob("*") if p.is_file())
print("Demo bytes:", size)
if not 0 < size < 8_000_000:
    raise SystemExit("Missing demo or demo exceeds the 8 MB budget")
