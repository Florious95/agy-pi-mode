#!/bin/sh
# Run from a reviewed checkout. No network, no agy invocation, no global hooks.
exec python3 -I - "$0" "$@" <<'PY'
import hashlib
import json
import os
import shlex
import sys
from contextlib import ExitStack
from pathlib import Path
from tempfile import NamedTemporaryFile

if sys.version_info < (3, 8):
    sys.exit("Requires Python 3.8+")
if sys.argv[2:] not in ([], ["--uninstall"]):
    sys.exit("Usage: sh install.sh [--uninstall]")
uninstall = bool(sys.argv[2:])
repo = Path(sys.argv[1]).resolve().parent
home = Path(os.environ.get("HOME", ""))
if not home.is_absolute() or not home.is_dir() or home.resolve() == Path("/") or ".." in home.parts:
    sys.exit("Set HOME to your absolute home directory")
os.umask(0o077)
config = home / ".gemini/config"
private = config / "agy-pi"
skills = home / ".gemini/antigravity-cli/skills"
manifest = private / "installed.json"
# Only these destinations may be changed. Never take paths from the manifest.
helper = "skills/pi-compact/scripts/checkpoint.py"
files = {
    "LICENSE": private / "LICENSE",
    "THIRD_PARTY_NOTICES.md": private / "THIRD_PARTY_NOTICES.md",
    "hooks/context.py": private / "hooks/context.py",
    "hooks/hooks.json": private / "hooks/hooks.json",
    "skills/pi-compact/SKILL.md": skills / "pi-compact/SKILL.md",
    "skills/pi-resume/SKILL.md": skills / "pi-resume/SKILL.md",
    helper: skills / "pi-compact/scripts/checkpoint.py",
    "agents/core.md": config / "agents/core.md",
}
previous = set(files) - {helper}  # 3c661fb had no script.


def current(path):
    part = home
    for name in path.relative_to(home).parts:
        part /= name
        if part.is_symlink() or (part.exists() and not (part.is_file() if part == path else part.is_dir())):
            sys.exit(f"Refusing symlink or wrong file type: {part}. Check and move it aside first.")
    return path.read_bytes() if path.exists() else None


def replace(path, data):
    if data is None:
        path.unlink()
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with tmp:
            tmp.write(data)
        os.replace(tmp.name, path)
    except BaseException:
        Path(tmp.name).unlink(missing_ok=True)
        raise


raw = current(manifest)
if raw is None and uninstall:
    print(f"No {manifest}; nothing removed.")
    sys.exit(0)
owned = {}
if raw is not None:
    try:
        owned = json.loads(raw)
    except ValueError:
        sys.exit(f"Cannot read {manifest}; restore the original manifest first.")
    if not isinstance(owned, dict) or set(owned) not in (previous, set(files)):
        sys.exit(f"Unexpected {manifest}; check the installation version before retrying.")
    if uninstall and helper not in owned:
        del files[helper]  # A prior install cannot own a script of this name.

before = {name: current(path) for name, path in files.items()}
conflicts = [str(files[name]) for name, data in before.items()
             if data is not None and hashlib.sha256(data).hexdigest() != owned.get(name)]
if conflicts:
    sys.exit("Back up and move these unmanaged or modified files aside, then retry:\n" + "\n".join(conflicts))

if uninstall:
    after = dict.fromkeys(reversed(files))  # Unregister the agent first.
    receipt = None
else:
    after = {name: (repo / name).read_bytes() for name in files}
    command = shlex.join([sys.executable, "-I", str(files["hooks/context.py"])])
    for name, token, value, count in [
        ("agents/core.md", b'"__AGY_PI_HOOKS__"', str(files["hooks/hooks.json"]), 1),
        ("hooks/hooks.json", b'"__AGY_PI_COMMAND__"', command, 2),
    ]:
        if after[name].count(token) != count:
            sys.exit(f"Unexpected template: {name}")
        after[name] = after[name].replace(token, json.dumps(value, ensure_ascii=False).encode())
    json.loads(after["hooks/hooks.json"])
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in after.items()}
    receipt = (json.dumps(hashes, indent=2) + "\n").encode()

# Write the receipt last. Undo completed changes if a later write fails.
with ExitStack() as rollback:
    for name, data in after.items():
        if data != before[name]:
            replace(files[name], data)
            rollback.callback(replace, files[name], before[name])
    if raw != receipt:
        replace(manifest, receipt)
    rollback.pop_all()
print(f"agy-pi-mode {'removed from' if uninstall else 'installed in'} {config} and {skills}")
PY
