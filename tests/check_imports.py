"""Import + byte-compile check for the new modules. No database access."""
import compileall
import importlib
import sys

MODULES = [
    "backend.limits",
    "backend.config_store",
    "backend.quota",
    "backend.ratelimit",
    "backend.invites",
    "backend.uploads",
    "backend.accounts",
    "backend.ai",
    "backend.main",
]

ok = compileall.compile_dir("backend", quiet=1)
print("compile_dir backend:", ok)

failed = []
for name in MODULES:
    try:
        importlib.import_module(name)
        print("import ok:", name)
    except Exception as exc:
        failed.append((name, exc))
        print("import FAIL:", name, type(exc).__name__, exc)

print("FAILURES:", len(failed))
sys.exit(1 if failed or not ok else 0)
