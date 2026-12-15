"""Two-step, offline compaction of an explicitly identified text transcript."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile

ROOT = Path('.pi-compact')
BUDGET = 8000


def require(ok, message='unsupported or incomplete transcript'):
    if not ok:
        raise ValueError(message)


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), 'duplicate JSON key')
    return result


def decode(text):
    return json.loads(text, object_pairs_hook=unique, parse_constant=lambda _: require(False, 'invalid JSON number'))


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def label(value):
    require(isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_.:/+-]+', value))
    return value


def field(obj, *names, default=None):
    found = [obj[n] for n in names if n in obj]
    require(len(found) <= 1, 'ambiguous field')
    return found[0] if found else default


def text(value):
    if isinstance(value, list):
        require(value and all(isinstance(p, dict) and p.get('type', 'text') == 'text'
                              and set(p) <= {'type', 'text'} and isinstance(p.get('text'), str)
                              for p in value))
        return ''.join(p['text'] for p in value)
    require(isinstance(value, str))
    return value


# Each step has one cut position, even for several parallel calls. Headers and IDs
# aren't charged as message text. Never infer a pairing from adjacency or name.
def project(row, pending, seen):
    kind = row['type']
    if kind in ('SYSTEM', 'THINKING', 'CHECKPOINT'):
        require(not pending and not row.get('tool_calls'))
        return None
    require(row.get('status', 'DONE') in ('DONE', 'ERROR') and not row.get('truncated'))
    meta = {'step_index', 'type', 'created_at', 'conversation_id', 'status', 'truncated',
            'model', 'usage', 'metadata', 'thinking', 'source', 'id'}
    keys = set(row) - meta
    step = row['step_index']
    if kind in ('USER_INPUT', 'PLANNER_RESPONSE', 'AGENT_RESPONSE'):
        user = kind == 'USER_INPUT'
        require(not pending and keys <= {'content', 'text', 'tool_calls'} and row.get('status') != 'ERROR')
        calls = row.get('tool_calls', [])
        require(isinstance(calls, list) and not (user and calls))
        content = text(field(row, 'content', 'text', default='' if calls else None))
        require(content or calls)
        role = 'user' if user else 'assistant'
        parts = [(role, content)]
        size = len(content)
        for call in calls:
            require(isinstance(call, dict) and set(call) <= {'id', 'name', 'args', 'arguments'})
            cid, name = label(call['id']), label(call['name'])
            require(cid not in seen, 'duplicate tool call ID')
            seen.add(cid)
            pending[cid] = name
            args = field(call, 'args', 'arguments')
            require(isinstance(decode(args) if isinstance(args, str) else args, dict))
            args = args if isinstance(args, str) else encode(args)
            parts.append(('call ' + name + ' ' + cid, args))
            size += len(name) + len(args)
    else:
        require(keys <= {'tool_call_id', 'tool_name', 'name', 'result', 'content', 'error', 'is_error'})
        cid = label(row['tool_call_id'])
        require(cid in pending, 'unmatched tool result')
        name = pending.pop(cid)
        require(kind in ('TOOL_RESULT', 'TOOL_RESPONSE', name.upper()))
        require(field(row, 'tool_name', 'name', default=name) == name and type(row.get('is_error', False)) is bool)
        error = row.get('error', '')
        error = encode(error) if isinstance(error, dict) else text(error)
        result = text(field(row, 'content', 'result', default='' if error else None))
        failed = error or row.get('is_error') or row.get('status') == 'ERROR'
        role = 'tool'
        parts = [('tool ' + name + ' ' + cid + (' failed' if failed else ' result'), result)]
        if error:
            parts.append(('error ' + name + ' ' + cid, error))
        size = len(result) + len(error)
    return step, role, parts, (size + 3) // 4


def transcript(source, branch, through, old):
    rows, pending, seen = [], {}, set()
    fingerprint = hashlib.sha256()
    verified = not old
    terminal = None
    with source.open('rb') as f:
        for i, raw in enumerate(f):
            row = decode(raw.decode('utf-8'))
            require(isinstance(row, dict) and type(row.get('step_index')) is int and row['step_index'] == i,
                    'missing, repeated or out-of-order step')
            require(row.get('conversation_id', branch) == branch, 'different conversation')
            entry = project(row, pending, seen)
            # Older commands are history. Only a final literal command can
            # delimit an export without an explicit snapshot end.
            terminal = (fingerprint.hexdigest() if entry and entry[1] == 'user'
                        and entry[2][0][1] == '/pi-compact' else None)
            fingerprint.update(raw.rstrip(b'\r\n') + b'\n')
            if old and i == old['throughEntryId']:
                require(fingerprint.hexdigest() == old['prefix'], 'source prefix changed')
                verified = True
            if entry and (not old or i >= old['firstKeptEntryId']):
                rows.append(entry)
    require(verified and rows and not pending, 'missing history or pending tool calls')
    if terminal is not None:
        require(through in (None, i-1), 'unverified cutoff')
        rows.pop()
        i -= 1
    else:
        require(through == i, 'unverified cutoff')
        terminal = fingerprint.hexdigest()
    require(rows and rows[-1][0] == i and (old or rows[0][1] == 'user'), 'incomplete range')
    require(not old or (rows[0][0] == old['firstKeptEntryId'] and i >= old['throughEntryId']),
            'old boundary missing')
    return rows, terminal


def cut(rows):
    total = 0
    for i in reversed(range(len(rows))):
        total += rows[i][3]
        if total >= BUDGET:
            # Prefer the next legal start. At a terminal result, keep the call group.
            for j in range(i, len(rows)):
                if rows[j][1] != 'tool':
                    return j
            while rows[i][1] == 'tool':
                i -= 1
            return i
    return 0


def render(rows, marker, shorten=False):
    for step, role, parts, _ in rows:
        for title, body in parts:
            if shorten and role == 'tool' and len(body) > 2000:
                body = body[:2000] + '\n[omitted %d characters]' % (len(body) - 2000)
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
    require(sep and line.startswith('PI1 '), 'legacy checkpoint: preserve it and use manual boundaries')
    head = decode(line[4:])
    require(isinstance(head, dict) and head.pop('hash') == digest((encode(head) + '\n' + body).encode()),
            'checkpoint damaged or modified')
    return head, body


def pack(head, body):
    checksum = digest((encode(head) + '\n' + body).encode())
    return ('PI1 ' + encode(dict(head, hash=checksum)) + '\n' + body).encode()


def prepare(args):
    source = args.source
    require(source.is_file() and not source.is_symlink() and ROOT.resolve() not in source.resolve().parents,
            'expected a separate regular transcript file')
    branch = label(args.branch)
    code = digest(branch.encode())[:12]
    path = ROOT / (code + '.md')
    before = get(path)
    require(before or not path.exists(), 'empty checkpoint')
    old, summary = None, ''
    if before:
        old, body = unpack(before)
        require(old['branch'] == code, 'different checkpoint branch')
        summary = body[:old['summaryChars']]
    rows, fingerprint = transcript(source, branch, args.through, old)
    start = cut(rows)
    if not start:
        print('无需压缩。')
        return
    # Reserve a line prefix that cannot be confused with a label in the body.
    used = {len(m[0]) for _, _, parts, _ in rows for _, s in parts
            for m in re.finditer(r'^@+(?= )', s, re.M)}
    used.update(len(m[0]) for m in re.finditer(r'^@+(?= )', summary, re.M))
    marker = '@@'
    while len(marker) in used:
        marker += '@'
    split = start
    if rows[start][1] != 'user':
        while split and rows[split-1][1] != 'user':
            split -= 1
        split = max(0, split - 1)
    head = dict(branch=code, prefix=fingerprint, firstKeptEntryId=rows[start][0],
                throughEntryId=rows[-1][0], estimate=sum(r[3] for r in rows[start:]),
                marker=marker, split=split != start, previous=digest(before))
    draft = pack(head, ''.join(render(rows[start:], marker)))
    tmp = ROOT / ('.' + code + '.pending')
    require(not tmp.is_symlink(), 'refusing symlink')
    atomic(tmp, draft)
    print(f'key={code}-{digest(draft)[:16]} first={rows[start][0]} through={rows[-1][0]} '
          f'estimate={head["estimate"]} marker={marker}')
    if summary:
        print('Previous summary:\n' + summary)
    print(marker + ' Earlier turns:')
    sys.stdout.write(''.join(render(rows[:split], marker, True)))
    if split != start:
        print(marker + ' Turn Context (split turn):')
        sys.stdout.write(''.join(render(rows[split:start], marker, True)))
    print(marker + ' END')


def save(key):
    require(re.fullmatch(r'[0-9a-f]{12}-[0-9a-f]{16}', key), 'invalid draft key')
    code, expected = key.split('-')
    path, tmp = ROOT / (code + '.md'), ROOT / ('.' + code + '.pending')
    draft = get(tmp)
    require(digest(draft)[:16] == expected, 'missing or superseded draft')
    head, tail = unpack(draft)
    summary = sys.stdin.buffer.read().decode('utf-8').strip()
    sections = re.findall(r'^## (.+)$', summary, re.M)
    require(summary.startswith('## Goal\n') and sections[:6] == [
        'Goal', 'Constraints & Preferences', 'Progress', 'Key Decisions', 'Next Steps', 'Critical Context'
    ] and (not head['split'] or 'Turn Context (split turn)' in summary), 'incomplete summary')
    require('\n' + head['marker'] + ' ' not in summary, 'summary contains a reserved header')
    before = get(path)
    require((before or not path.exists()) and head['branch'] == code and digest(before) == head.pop('previous'),
            'checkpoint changed')
    head['title'] = summary[len('## Goal'):].strip().splitlines()[0][:60]
    head['summaryChars'] = len(summary)
    atomic(path, pack(head, summary + '\n' + tail))
    tmp.unlink()
    print(f'[pi:{code}] 已保存。请发送 /compact，完成后发送 /pi-resume。')


def restore(args):
    require(re.fullmatch('[0-9a-f]{12}', args.code), 'invalid checkpoint code')
    head, body = unpack(get(ROOT / (args.code + '.md')))
    require(head['branch'] == args.code, 'wrong branch')
    size, marker = head['summaryChars'], head['marker']
    summary, tail = body[:size], body[size+1:]
    offsets = list(re.finditer('^' + re.escape(marker) + r' (\d+) ', tail, re.M))
    steps = [int(m[1]) for m in offsets]
    require(steps and steps[0] == head['firstKeptEntryId'] and steps[-1] == head['throughEntryId']
            and set(args.present) <= set(steps), 'invalid checkpoint range')
    print(summary)
    for i, start in enumerate(offsets):
        if steps[i] not in args.present:
            end = offsets[i+1].start() if i+1 < len(offsets) else len(tail)
            sys.stdout.write(tail[start.start():end])
    print(marker + ' END')


def main():
    sys.stdout.reconfigure(encoding='utf-8', newline='')
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    p = commands.add_parser('prepare')
    p.add_argument('source', type=Path)
    p.add_argument('--branch', required=True, help='verified current conversation ID')
    p.add_argument('--through', type=int, help='verified last pre-command step of a complete snapshot')
    commands.add_parser('save').add_argument('key')
    p = commands.add_parser('restore')
    p.add_argument('code')
    p.add_argument('--present', type=int, nargs='+', default=[], help='steps already present verbatim')
    args = parser.parse_args()
    require(not ROOT.is_symlink(), 'refusing checkpoint directory symlink')
    if args.command == 'prepare':
        prepare(args)
    elif args.command == 'save':
        save(args.key)
    else:
        restore(args)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, OSError, TypeError, RecursionError) as exc:
        sys.exit('Checkpoint stopped: ' + str(exc))
