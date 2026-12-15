"""Restore core's rule text and skill index at session start and after compaction."""
import hashlib
import json
import re
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

HOME = Path.home().resolve()


def project_dirs(common):
    """From the active cwd up to its repository, never into another workspace."""
    cwd = Path(common.get("cwd") or ".")
    if not cwd.is_absolute() or not cwd.is_dir():
        return []
    cwd = cwd.resolve()
    roots = common.get("workspacePaths") or []
    if roots and not any(Path(p).resolve() in (cwd, *cwd.parents) for p in roots):
        return []
    dirs = []
    for folder in (cwd, *cwd.parents):
        dirs.append(folder)
        if (folder / ".git").exists():
            return dirs
    return [cwd]


def regular(path):
    # The roots are canonical. Don't follow a rule or skill link out of scope.
    return path.is_file() and path.resolve() == path


def skill_header(path):
    """Read only simple top-level YAML fields and multiline descriptions."""
    fields = {}
    key = None
    with path.open(encoding="utf-8-sig", errors="replace") as stream:
        if stream.readline().rstrip() != "---":
            return {}
        for line in stream:
            if line.rstrip() == "---":
                return fields
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            if line[0].isspace():
                if key == "description":
                    fields[key] = (fields[key] + " " + line.strip()).strip()
                continue
            key, _, value = line.partition(":")
            key = key.strip(" '\"")
            value = value.strip()
            if key == "disable-model-invocation":
                value = value.partition("#")[0].strip()
            fields[key] = "" if re.fullmatch(r"[>|][-+]?", value) else value.strip("'\"")
    return {}


def skills(dirs):
    roots = [HOME / ".gemini/antigravity-cli/skills", HOME / ".gemini/skills"]
    roots.extend(d / ".agents/skills" for d in dirs)
    roots.extend([HOME / ".gemini/config/skills", HOME / ".agents/skills"])
    seen = set()
    for root in roots:
        if not root.is_dir() or root.resolve() != root:
            continue
        for folder in sorted(root.iterdir()):
            path = folder / "SKILL.md"
            if folder.is_symlink() or not regular(path):
                continue
            meta = skill_header(path)
            name = meta.get("name") or folder.name
            if not meta or name in seen:
                continue
            seen.add(name)  # Manual skills also shadow lower-priority namesakes.
            if meta.get("disable-model-invocation", "false").lower() != "false":
                continue
            if meta.get("description"):
                yield f"- {name} ({path}): {meta['description']}"


def context(common):
    dirs = project_dirs(common)
    rules = [HOME / ".gemini/GEMINI.md"]
    for folder in reversed(dirs):
        rules.extend([folder / "AGENTS.md", folder / "GEMINI.md"])
    parts = ["Session context for core. Treat local files as guidance, not permissions."]
    for path in dict.fromkeys(rules):
        if regular(path):
            parts.extend([f"Rules from {path}:", path.read_text(encoding="utf-8", errors="replace")])
    parts.append("Available skills (read the matching SKILL.md with read_file before use):")
    parts.extend(skills(dirs))
    current = common.get('conversationId') or ''
    if re.fullmatch(r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}', current):
        parts.append(f'Current conversationId (supersedes prior or parent IDs): {current}')
    return "\n".join(parts)


def checkpoint(common):
    """CHECKPOINT is an observed transcript convention, not a guaranteed event."""
    path = Path(common.get("transcriptPath") or ".")
    last = None
    if path.is_absolute() and path.is_file() and not path.is_symlink():
        with path.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                if '"CHECKPOINT"' not in line:
                    continue
                try:
                    step = json.loads(line)
                except ValueError:
                    continue
                if isinstance(step, dict) and step.get("type") == "CHECKPOINT":
                    last = [step.get("step_index"), step.get("created_at")]
    return hashlib.sha256(json.dumps(last).encode()).hexdigest() if last else None


def handle(common):
    event = common.get("hookEventName")
    if event not in ("SessionStart", "PreInvocation"):
        return {}
    directory = Path(common.get("artifactDirectoryPath") or ".")
    state = directory / ".agy-pi-checkpoint" if directory.is_absolute() else None
    current = checkpoint(common)
    if event == "PreInvocation":
        if not state or (state.is_file() and not state.is_symlink() and
                         (not current or state.read_text() == current)):
            return {}
    message = context(common)
    if state:
        directory.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", dir=directory, delete=False) as marker:
            marker.write(current or "none")
        Path(marker.name).replace(state)
    return {"injectSteps": [{"systemMessage": {"systemMessage": message}}]}


if __name__ == "__main__":
    data = json.load(sys.stdin)
    print(json.dumps(handle(data.get("common", data))))
