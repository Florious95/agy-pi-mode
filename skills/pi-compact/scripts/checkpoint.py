"""Keep recent conversation text and a separate semantic summary."""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from tempfile import NamedTemporaryFile

ROOT = Path('.pi-compact')
BUDGET = 8000
COMPACT_COMMAND = '/' + Path(__file__).parents[1].name
CONTROL = (COMPACT_COMMAND, COMPACT_COMMAND.replace('pi-compact', 'pi-resume'), '/compact')
HIDDEN = ('SYSTEM', 'SYSTEM_MESSAGE', 'THINKING', 'CHECKPOINT')
PRIVATE = {'thinking', 'thought', 'reasoning', 'reasoning_content', 'metadata', 'usage', 'system_prompt'}


def require(ok, message):
    if not ok:
        sys.exit('Checkpoint stopped: ' + message)


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':'))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def text(value):
    if isinstance(value, list) and all(isinstance(p, dict) and isinstance(p.get('text'), str) for p in value):
        return visible(value)
    return value if isinstance(value, str) else encode(value)


def visible(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return ''.join(visible(item) for item in value)
    if isinstance(value, dict) and value.get('type', 'text') in ('text', 'output_text') and not value.get('thought'):
        return visible(value.get('text'))
    return ''


def assistant(row):
    return (str(row.get('source')).upper() == 'MODEL' or str(row.get('role')).lower() == 'assistant'
            or re.search('ASSISTANT|PLANNER|AGENT_RESPONSE', str(row.get('type')), re.I))


def project(row, raw):
    """Render familiar messages. Unknown data is still history."""
    kind = row.get('type')
    role = {'USER_INPUT': 'user', 'PLANNER_RESPONSE': 'assistant',
            'AGENT_RESPONSE': 'assistant', 'GENERIC': 'tool',
            'TOOL_RESPONSE': 'tool', 'TOOL_RESULT': 'tool'}.get(kind, row.get('role'))
    if row.get('tool_call_id'):
        role = 'tool'
    if role not in ('user', 'assistant', 'tool'):
        if assistant(row):
            role = 'assistant'
        elif row.keys() & PRIVATE:
            body = visible(row.get('content') or row.get('text') or row.get('result'))
            return [('raw', body)] if body else []
        else:
            return [('raw', raw)]
    value = row.get('content') or row.get('text') or row.get('result') or ''
    body = visible(value) if role == 'assistant' else text(value)
    if role == 'user':
        wrapped = re.fullmatch(r'<USER_REQUEST>\n(.*)\n</USER_REQUEST>(?:\s*<ADDITIONAL_METADATA>.*)?', body, re.S)
        if wrapped:
            body = wrapped[1]
    title = role
    if role == 'tool':
        title = ' '.join(str(s) for s in ('tool', row.get('tool_name') or row.get('name') or kind,
                                         row.get('tool_call_id')) if s)
        if row.get('is_error') or row.get('status') == 'ERROR' or row.get('error'):
            title += ' failed'
    if row.get('status') == 'RUNNING':
        title += ' RUNNING'
    parts = [(title, body)]
    for call in row.get('tool_calls') or []:
        if not isinstance(call, dict):
            parts.append(('call', visible(call)))
            continue
        name = ' '.join(str(s) for s in ('call', call.get('name'), call.get('id')) if s)
        parts.append((name, text(call.get('args', call.get('arguments', visible(call))))))
    if row.get('error'):
        parts.append(('error', text(row['error'])))
    if parts == [(title, '')] and not (role == 'tool' and row.get('status')):
        return [] if role == 'assistant' or row.keys() & PRIVATE else [('raw', raw)]
    return parts


def resolve(source, branch):
    # Only use the current host identity or an explicitly scoped source.
    require(source or branch, 'current conversation ID or scoped transcriptPath unavailable')
    if source is None:
        source = Path.home() / '.gemini/antigravity-cli/brain' / branch / '.system_generated/logs/transcript.jsonl'
    if source.parts[-3:-1] == ('.system_generated', 'logs') and source.name in ('transcript.jsonl', 'transcript_full.jsonl'):
        owner = source.parent.parent.parent
        require(owner.parent.name == 'brain' and branch in (None, owner.name), 'different conversation')
        branch = owner.name
        require(re.fullmatch(r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}', branch),
                'expected the current conversation UUID')
        require(not any(p.is_symlink() for p in list(source.parents)[:5]), 'unsafe transcript directory')
        full = source.with_name('transcript_full.jsonl')
        if not full.is_symlink() and full.is_file() and os.access(full, os.R_OK):
            regular = source.with_name('transcript.jsonl')
            source = full if full.stat().st_size or not regular.exists() else regular
    require(branch, 'current conversation ID unavailable for this source')
    require(source.is_file() and not source.is_symlink() and ROOT.resolve() not in source.resolve().parents,
            'current conversation JSONL missing or unsafe')
    return source, branch


def estimate(row, parts):
    # JS string.length counts UTF-16 code units. Pi counts call names, not IDs.
    strings = [body for _, body in parts]
    calls = row.get('tool_calls')
    if isinstance(calls, list):
        strings.extend(call['name'] for call in calls
                       if isinstance(call, dict) and isinstance(call.get('name'), str))
    units = sum(len(s.encode('utf-16-le')) // 2 for s in strings)
    return (units + 3) // 4


def fields(data):
    """Read the public Step fixture's protobuf wire types, not arbitrary text in the blob."""
    pos = 0

    def number():
        nonlocal pos
        value = 0
        for shift in range(0, 70, 7):
            byte = data[pos]
            pos += 1
            value |= (byte & 127) << shift
            if byte < 128:
                return value
        raise ValueError

    values = {}
    while pos < len(data):
        key, wire = divmod(number(), 8)
        if not key:
            raise ValueError
        if wire == 0:
            value = number()
        else:
            size = number() if wire == 2 else {1: 8, 5: 4}[wire]
            value = data[pos:pos+size]
            if len(value) != size:
                raise ValueError
            pos += size
        values.setdefault(key, []).append(value)
    return values


def string(data, key):
    return data.get(key, [b''])[0].decode('utf-8')


def step_row(kind, payload, index, branch, trajectory):
    # gemini_coder.Step fields verified against Atuin's writer and mngr's fixtures.
    step = fields(payload)
    if step[1] != [kind]:
        raise ValueError
    metadata = fields(step.get(5, [b''])[0])
    if 20 in metadata:
        info = fields(metadata[20][0])
        if ((1 in info and string(info, 1) != trajectory) or (4 in info and string(info, 4) != branch)
                or (2 in info and info[2] != [index])):
            raise ValueError
    if kind == 14:
        user = fields(step[19][0])
        body = string(user, 1) or string(user, 2) or '\n'.join(string(fields(i), 1) for i in user[3])
        if not body:
            raise ValueError
        return dict(type='USER_INPUT', content=body)
    if kind == 15:
        answer = fields(step[20][0])
        calls = [dict(id=string(call, 1), name=string(call, 2), args=string(call, 3))
                 for call in map(fields, answer.get(7, []))]
        return dict(type='PLANNER_RESPONSE', content=string(answer, 1), tool_calls=calls)
    if kind == 132:
        call = fields(metadata[4][0])
        result = fields(fields(step[140][0])[2][0])
        return dict(type='GENERIC', content=string(result, 1),
                    tool_name=string(call, 2), tool_call_id=string(call, 1))
    raise ValueError


def records(source, branch):
    result = []
    with source.open('r', encoding='utf-8', errors='replace', newline='') as f:
        for line in f:
            try:
                row = json.loads(line)
            except (ValueError, RecursionError):
                row = None
            if not isinstance(row, dict):
                row = {}
            require(row.get('conversation_id', branch) == branch, 'different conversation')
            result.append((row, line))
    return result


def database(path, branch, minimum):
    # The conversation's own active trajectory, never a parent, summary index or a sibling.
    for suffix in ('', '-wal', '-shm', '-journal'):
        require(not Path(str(path) + suffix).is_symlink(), 'unsafe conversation database')
    require(not any(p.is_symlink() for p in list(path.parents)[:3]), 'unsafe conversation directory')
    # Do not create a WAL or SHM file next to an offline snapshot.
    wal = Path(str(path) + '-wal')
    uri = path.absolute().as_uri() + '?mode=ro'
    if Path(str(path) + '-journal').exists():
        raise ValueError
    if not wal.exists():
        uri += '&immutable=1'
    elif not Path(str(path) + '-shm').is_file():
        raise ValueError
    result = []
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute('PRAGMA trusted_schema = OFF')
        db.execute('PRAGMA query_only = ON')
        db.execute('BEGIN')
        meta = db.execute('SELECT cascade_id, trajectory_id, trajectory_type FROM trajectory_meta').fetchall()
        if len(meta) != 1 or meta[0][0] != branch or not meta[0][1] or meta[0][2] != 4:
            raise ValueError
        # A shorter store cannot add a prefix. Do not impose its wire format
        # or index layout on a self-contained ordinary log.
        if minimum and db.execute('SELECT count(*) FROM steps').fetchone()[0] <= minimum:
            return []
        control = False
        for i, kind, status, fmt, payload in db.execute(
                'SELECT idx, step_type, status, step_format, step_payload FROM steps ORDER BY idx'):
            if i != len(result):
                raise ValueError
            if kind in (23, 101) or (control and kind != 14):
                row = dict(type='SYSTEM_MESSAGE')
            else:
                if fmt != 0 or status != 3:
                    raise ValueError
                row = step_row(kind, payload, i, branch, meta[0][1])
                if kind == 14:
                    control = is_control(project(row, '')[0][1])
            row['step_index'] = i
            result.append((row, encode(row) + '\n'))
    return result


def is_control(body):
    words = body.split(maxsplit=1)
    return bool(words) and words[0] in CONTROL


def verify_suffix(entries, observed, current):
    if not observed:
        raise ValueError
    # A converter may restart or omit indices. Require the entire projected
    # log to equal the terminal DB slice; never search for a matching turn.
    tail = list(current.values())[-len(observed):]
    if len(tail) == len(observed) and all(a[1:3] == b[1:3] for a, b in zip(observed, tail)):
        return tail[0][0], tail[-1][0]
    # Rewinds can reuse a step index. Only the DB-verified active suffix counts.
    boundary = None
    for n, role, parts, _, _ in reversed(observed):
        i = entries[n][0].get('step_index')
        if type(i) is not int:
            raise ValueError
        if boundary is not None and i >= boundary:
            break
        if (i not in current or role != current[i][1] or
                [s for _, s in parts] != [s for _, s in current[i][2]]):
            raise ValueError
        boundary = i
    return boundary, entries[observed[-1][0]][0]['step_index']


def history(source, branch, imported):
    log = records(source, branch)
    if (source.name not in ('transcript.jsonl', 'transcript_full.jsonl') or
            source.parts[-3:-1] != ('.system_generated', 'logs')):
        if imported:
            raise ValueError
        return log
    owner = source.parents[2]
    ids = [row.get('step_index') for row, _ in log]
    regular = source.with_name('transcript.jsonl')
    older = []
    if source != regular and not regular.is_symlink() and regular.is_file() and os.access(regular, os.R_OK):
        older = records(regular, branch)
    other = [row.get('step_index') for row, _ in older]
    native = log and log[0][0].get('type') in (*HIDDEN, 'USER_INPUT', 'PLANNER_RESPONSE', 'AGENT_RESPONSE', 'GENERIC')
    gap = native and type(ids[0]) is int and ids[0] > 0
    longer = native and other and type(ids[-1]) is int and type(other[-1]) is int and other[-1] > ids[-1]
    db = owner.parents[1] / 'conversations' / (branch + '.db')
    imported = imported or (owner / 'atuin.json').is_file()
    if db.is_file() or db.is_symlink():
        observed = transcript(log, None)
        optional = not (imported or longer)
        if optional and (any(row[1] == 'raw' for row in observed) or
                         (not gap and sum(row[3] for row in observed) >= BUDGET)):
            return log
        active = database(db, branch, len(observed) if optional else 0)
        current = {row[0]: row for row in transcript(active, None)}
        if optional and len(current) <= len(observed):
            return log
        boundary, end = verify_suffix(log, observed, current)
        if longer:
            _, end = verify_suffix(older, transcript(older, None), current)
        if end != max(current) or (imported and boundary <= min(current)):
            raise ValueError
        return active

    # Sparse/repeated IDs alone do not establish that anything is missing.
    if not (imported or longer or (gap and other and other[0] == 0)):
        return log
    # Only an unbroken, untruncated alternate log with an exact shared
    # boundary can supply missing rows without an active trajectory.
    if not gap or other != list(range(len(other))) or ids != list(range(ids[0], ids[0] + len(ids))):
        raise ValueError
    start = ids[0]
    shared = older[start:min(len(other), ids[-1]+1)]
    if not any(a.get('type') in ('USER_INPUT', 'PLANNER_RESPONSE') for a, _ in shared):
        raise ValueError
    if any(project(a, s) != project(b, t) for (a, s), (b, t) in zip(shared, log)):
        raise ValueError
    merged = older[:start] + log + older[ids[-1]+1:]
    if any(row.get('truncated_fields') for row, _ in merged):
        raise ValueError
    return merged


def transcript(entries, summarized):
    rows, control = [], False
    prefix = hashlib.sha256()
    for n, (row, line) in enumerate(entries):
        raw = line.rstrip('\r\n')
        if row.get('type') in HIDDEN:
            continue
        try:
            parts = project(row, raw)
        except (AttributeError, TypeError, ValueError, RecursionError):
            if assistant(row) or row.keys() & PRIVATE:
                body = visible(row.get('content') or row.get('text'))
                parts = [('assistant', body)] if body else []
            else:
                parts = [('raw', raw)]
        if not parts:
            continue
        role = parts[0][0].split()[0]
        if role == 'user':
            control = is_control(parts[0][1])
        if control:
            continue
        rows.append((n, role, parts, estimate(row, parts), prefix.hexdigest()))
        prefix.update(line.encode())
        if prefix.hexdigest() == summarized:
            rows.clear()
    return rows


def cut(rows):
    total, candidate = 0, None
    for i in reversed(range(len(rows))):
        if rows[i][1] != 'tool':
            candidate = i
        total += rows[i][3]
        if total >= BUDGET:
            # Pi: first legal cut at or after crossing; back up only for trailing results.
            if candidate is not None:
                return candidate
            while i and rows[i][1] == 'tool':
                i -= 1
            return i
    return 0


def render(rows, marker):
    for step, _, parts, _, _ in rows:
        for title, body in parts:
            yield f'{marker} {step} {title}\n{body}\n'


def get(path):
    require(not path.is_symlink(), 'refusing symlink')
    return path.read_bytes() if path.exists() else b''


def atomic(path, data):
    ROOT.mkdir(mode=0o700, exist_ok=True)
    with NamedTemporaryFile(dir=ROOT, delete=False) as tmp:
        try:
            tmp.write(data)
            tmp.close()
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def unpack(data):
    line, sep, body = data.decode('utf-8').partition('\n')
    require(sep and line.startswith(('PI1 ', 'PI2 ')), 'missing or legacy checkpoint; preserve original')
    head = json.loads(line[4:])
    require(isinstance(head, dict) and head.pop('hash') == digest((encode(head) + '\n' + body).encode()),
            'checkpoint damaged or modified')
    return head, body


def pack(head, body):
    checksum = digest((encode(head) + '\n' + body).encode())
    return ('PI2 ' + encode(dict(head, hash=checksum)) + '\n' + body).encode()


def tail_path(code, checksum):
    require(re.fullmatch('[0-9a-f]{64}', checksum), 'invalid tail digest')
    return ROOT / f'{code}-{checksum[:16]}.tail'


def load(data, code):
    head, summary = unpack(data)
    require(head['branch'] == code, 'different checkpoint branch')
    if data.startswith(b'PI1 '):
        n = head['summaryChars']
        summary, tail = summary[:n], summary[n+1:]
    else:
        path = tail_path(code, head['tail'])
        raw = get(path)
        require(path.is_file() and digest(raw) == head['tail'], 'missing or damaged retained history')
        tail = raw.decode('utf-8')
    return summary, tail, head


def checkpoint(code):
    path = ROOT / (code + '.md')
    if path.exists() and not get(path).startswith((b'PI1 ', b'PI2 ')):
        return ROOT / (code + '.pi.md')
    return path


def compact(args):
    source, branch = resolve(args.source, args.branch)
    code = digest(branch.encode())[:12]
    path = checkpoint(code)
    before = get(path)
    previous = unpack(before)[0] if before else {}
    require(previous.get('branch', code) == code, 'different checkpoint branch')
    summary = sys.stdin.buffer.read().decode('utf-8').strip()
    require(summary, 'empty summary')
    try:
        entries = history(source, branch, args.imported)
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, sqlite3.Error, OSError):
        partial = ROOT / (code + '.partial.md')
        if not before and not partial.exists() and not partial.is_symlink():
            atomic(partial, ('INCOMPLETE: summary only\n' + summary).encode())
            sys.exit('Checkpoint stopped: summary only; originals unverified; do not run /compact')
        sys.exit('Checkpoint stopped: originals unverified; existing files kept; do not run /compact')
    rows = transcript(entries, previous.get('summarized'))
    # A zero cut keeps every row; it is not a test for a complete source.
    rows = rows[cut(rows):]
    require(rows or not previous, 'no visible history; prior checkpoint kept; do not run /compact')
    # Reserve a line prefix that cannot be confused with a label in the body.
    used = {len(m[0]) for _, _, parts, _, _ in rows for _, s in parts
            for m in re.finditer(r'^@+(?= )', s, re.M)}
    marker = '@@'
    while len(marker) in used:
        marker += '@'
    head = dict(branch=code, full=source.name == 'transcript_full.jsonl',
                firstKeptEntryId=rows[0][0] if rows else None, throughEntryId=rows[-1][0] if rows else None,
                estimate=sum(r[3] for r in rows), marker=marker, summarized=rows[0][4] if rows else None,
                title=summary.replace('## Goal\n', '', 1).splitlines()[0][:60])
    raw = ''.join(render(rows, marker)).encode()
    head['tail'] = digest(raw)
    dest = tail_path(code, head['tail'])
    if dest.exists():
        require(get(dest) == raw, 'existing tail differs')
    else:
        require(not dest.is_symlink(), 'refusing symlink')
        atomic(dest, raw)
    view, first, parts = read_view(branch, code, summary, raw)
    if parts:
        head['parts'] = parts
    require(get(path) == before, 'checkpoint changed')
    atomic(path, pack(head, summary))
    try:
        atomic(view, first)
    except OSError:
        if before:
            atomic(path, before)
        else:
            path.unlink()
        raise
    for key in previous.get('parts', []):
        if key not in parts and re.fullmatch('[0-9a-f]{64}', key):
            part = ROOT / f'{code}-{key[:16]}.part'
            if not part.is_symlink() and part.is_file() and digest(get(part)) == key:
                part.unlink()
    old = previous.get('tail')
    if old and old != head['tail']:
        obsolete = tail_path(code, old)
        if not obsolete.is_symlink() and obsolete.is_file() and digest(get(obsolete)) == old:
            obsolete.unlink()
    print(f'[pi:{code}] 已保存。')


def read_end(data, start, header=b''):
    # Native read_file counts UTF-8 including "N: " prefixes and newlines.
    pos, left = start, 46080 - (len(header) + 3 if header else 0)
    for n in range(2 if header else 1, 801):
        left -= len(f'{n}: ')
        if left <= 0:
            break
        end = data.find(b'\n', pos, pos + left)
        if end < 0:
            end = min(len(data), pos + left)
            while end < len(data) and data[end] & 0xc0 == 0x80:
                end -= 1
            return end
        left -= end + 1 - pos
        pos = end + 1
        if pos == len(data):
            break
    return pos


def read_view(branch, code, summary, raw):
    require(re.fullmatch('[a-zA-Z0-9_-]+', branch), 'invalid conversation ID')
    path = ROOT / (branch + '.read.md')
    require(not path.is_symlink(), 'refusing symlink')
    data = summary.encode() + b'\n' + raw
    if data.endswith(b'\n'):
        data = data[:-1]

    def link(key):
        return f'PI_NEXT {code}-{key[:16]}.part\n'.encode()

    pages, start = [], 0
    while read_end(data, start) < len(data):
        end = read_end(data, start, link('0' * 16))
        # Avoid a spurious 801st empty line in readers that retain trailing LF.
        if data[end-1:end] == b'\n':
            end -= 1
        pages.append(data[start:end])
        start = end
    # Link immutable overflow pages backwards. Only the first path is stable.
    first, parts = data[start:], []
    for page in reversed(pages):
        key = digest(first)
        dest = ROOT / f'{code}-{key[:16]}.part'
        if dest.exists():
            require(get(dest) == first, 'existing read part differs')
        else:
            require(not dest.is_symlink(), 'refusing symlink')
            atomic(dest, first)
        parts.append(key)
        first = link(key) + page
    return path, first, parts


def restore(args):
    code = args.code
    if args.branch:
        current = digest(args.branch.encode())[:12]
        require(code in (None, current), 'different conversation')
        code = current
    require(code and re.fullmatch('[0-9a-f]{12}', code), 'invalid checkpoint code')
    path = checkpoint(code)
    summary, tail, _ = load(get(path), code)
    view, first, _ = read_view(args.branch or code, code, summary, tail.encode())
    atomic(view, first)
    print(view)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        sys.exit('Checkpoint stopped: invalid command')


def main():
    sys.stdout.reconfigure(encoding='utf-8', newline='')
    parser = Parser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    p = commands.add_parser('compact')
    p.add_argument('--imported', action='store_true', help='require verified pre-conversion history')
    p.add_argument('source', type=Path, nargs='?', help='current transcriptPath')
    p.add_argument('--branch', help='verified current conversation ID')
    p = commands.add_parser('restore')
    p.add_argument('code', nargs='?')
    p.add_argument('--branch', help='verified current conversation ID')
    args = parser.parse_args()
    require(not ROOT.is_symlink(), 'refusing checkpoint directory symlink')
    if args.command == 'compact':
        compact(args)
    else:
        restore(args)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        # Exception strings can contain source text, command arguments or paths.
        sys.exit('Checkpoint stopped: file or data error')
