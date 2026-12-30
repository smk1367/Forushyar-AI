"""Install from the repository root. No service is started."""
import argparse
import hashlib
import json
import shutil
from pathlib import Path

here = Path(__file__).resolve().parent
root = Path.cwd()
backend = root / "backend"
main = backend / "app/main.py"
req = backend / "requirements.txt"
dest = backend / "app/lotus_live"
backup = root / ".lotus-live-backup"
parser = argparse.ArgumentParser()
parser.add_argument("--remove",action="store_true")
parser.add_argument("--check",action="store_true")
args = parser.parse_args()


def hashes():
    return {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (main,req,*dest.rglob("*")) if p.is_file() and "__pycache__" not in p.parts}


if args.remove:
    if hashes()!=json.loads((backup/"manifest").read_text()):
        raise SystemExit("Local files have changed; restore manually to preserve your edits.")
    for p in (main,req):
        shutil.copy2(backup/p.name,p)
    shutil.rmtree(dest)
    shutil.rmtree(backup)
    print("Removed. Rebuild API to apply.")
    raise SystemExit()

if backup.exists() or dest.exists():
    raise SystemExit("Already installed or directory exists.")
for name,marker in {"main.py":"await telephony_runtime.stop()","api/auth.py":"async def current_employee",
                    "db/session.py":"SessionLocal","security.py":"def require_csrf",
                    "models/inventory.py":"inventory_balances","models/product_price.py":"product_prices",
                    "models/customer.py":"full_name"}.items():
    p = backend/"app"/name
    if not p.is_file() or marker not in p.read_text():
        raise SystemExit("Incompatible checkout: "+str(p))
s = main.read_text()
if "lotus_live" in s or "redis_client" not in s or "        await telephony_runtime.stop()" not in s:
    raise SystemExit("Unexpected main.py")
s = s.replace("        await telephony_runtime.stop()",
              "        if live_enabled:\n            await live_shutdown()\n        await telephony_runtime.stop()")
s += """
import os as _live_os
live_enabled = _live_os.getenv("LOTUS_LIVE") == "1"
if live_enabled:
    from app.lotus_live.api import router as live_router, shutdown as live_shutdown
    app.include_router(live_router)
"""
compile(s,str(main),"exec")
if args.check:
    print("Compatible file layout")
    raise SystemExit()
backup.mkdir()
for p in (main,req):
    shutil.copy2(p,backup/p.name)
try:
    shutil.copytree(here/"lotus_live",dest,ignore=shutil.ignore_patterns("__pycache__"))
    req.write_text(req.read_text()+"\nwebsockets>=15,<17\nopenai>=2.0,<4\n")
    main.write_text(s)
    (backup/"manifest").write_text(json.dumps(hashes()))
except BaseException:
    for p in (main,req):
        shutil.copy2(backup/p.name,p)
    if dest.exists():
        shutil.rmtree(dest)
    shutil.rmtree(backup)
    raise
print("Installed, disabled by default. Keep .lotus-live-backup local.")
