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
STORAGE = {'created_at', 'conversation_id', 'model', 'usage', 'metadata', 'thinking', 'source', 'id'}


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
    keys = set(row) - {'step_index', 'type', 'status', 'truncated'}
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
    return entry(step, role, parts)


def entry(step, role, parts):
    size = sum(len(s) + (len(title.split()[1]) if title.startswith('call ') else 0)
               for title, s in parts)
    return step, role, parts, (size + 3) // 4


def resolve(source, branch):
    # Only use the current host identity or an explicitly scoped source.
    require(source or branch, 'current conversation ID or scoped transcriptPath unavailable')
    if source is None:
        source = Path.home() / '.gemini/antigravity-cli/brain' / branch / '.system_generated/logs/transcript.jsonl'
    if source.parts[-3:] == ('.system_generated', 'logs', 'transcript.jsonl'):
        owner = source.parent.parent.parent
        require(owner.parent.name == 'brain' and branch in (None, owner.name), 'different conversation')
        branch = owner.name
        require(re.fullmatch(r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}', branch),
                'expected the current conversation UUID')
        require(not any(p.is_symlink() for p in list(source.parents)[:3]), 'unsafe transcript directory')
    require(branch, 'current conversation ID unavailable for this source')
    require(source.is_file() and not source.is_symlink() and ROOT.resolve() not in source.resolve().parents,
            'current conversation JSONL missing or unsafe')
    return source, label(branch)


def transcript(source, branch, through, prior, old):
    # Logical step IDs can be sparse and append order need not be logical order.
    records = {}
    with source.open('rb') as f:
        for n, raw in enumerate(f, 1):
            row = decode(raw.decode('utf-8'))
            require(isinstance(row, dict) and type(row.get('step_index')) is int, f'missing step ID at row {n}')
            step = row['step_index']
            require(step >= 0, f'invalid step {step}')
            require(row.get('conversation_id', branch) == branch, f'different conversation at step {step}')
            row = {k: row[k] for k in sorted(row.keys() - STORAGE)}
            require(step not in records or encode(records[step]) == encode(row), f'conflicting records at step {step}')
            records[step] = row
    require(records, 'empty transcript')
    steps = sorted(records)
    # Exclude the current command and any already logged helper invocation.
    user = next((s for s in reversed(steps) if records[s]['type'] == 'USER_INPUT'), None)
    if user is not None and text(field(records[user], 'content', 'text')) == '/pi-compact':
        del steps[steps.index(user):]
    else:
        require(through is not None, 'unverified cutoff')
    require(steps, 'no prior steps')
    require(through in (None, steps[-1]), f'cutoff mismatch at step {steps[-1]}')

    # Local positions need not match step IDs. Reuse the portion no longer
    # in the rolling source, including open calls if it begins at a result.
    first = steps[0]
    rows = [item for item in prior if item[0] < first]
    pending, seen = {}, set()
    for _, _, parts, _ in rows:
        for title, _ in parts:
            if title.startswith('call '):
                _, name, cid = title.split()
                pending[cid] = name
                seen.add(cid)
            elif title.startswith('tool '):
                pending.pop(title.split()[2])
    fingerprint = hashlib.sha256()
    prefix = None
    for step in steps:
        row = records[step]
        fingerprint.update(encode(row).encode() + b'\n')
        if old.get('origin') == first and step == old['throughEntryId']:
            require(fingerprint.hexdigest() == old['prefix'], f'source changed through step {step}')
        if prior and step < prior[0][0]:
            continue  # Already covered by the previous summary.
        try:
            projected = project(row, pending, seen)
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f'step {step}: {exc}') from None
        if projected:
            rows.append(projected)
            prefix = fingerprint.hexdigest()
    require(rows, 'no visible history')
    require(not pending, f'{len(pending)} pending calls through step {steps[-1]}')
    for i, saved in enumerate(prior):
        require(i < len(rows) and rows[i] == saved, f'saved overlap mismatch at step {saved[0]}')
    return rows, first, prefix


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
    require(sep and line.startswith(('PI1 ', 'PI2 ')), 'missing or legacy checkpoint; preserve original')
    head = decode(line[4:])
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
        raw = get(tail_path(code, head['tail']))
        require(digest(raw) == head['tail'], 'missing or damaged retained history')
        tail = raw.decode('utf-8')
    # Reuse the same unambiguous plain projection for old and new checkpoints.
    headers = list(re.finditer('^' + re.escape(head['marker']) + r' (\d+) ([^\n]+)\n', tail, re.M))
    parts = {}
    for i, h in enumerate(headers):
        end = headers[i+1].start() if i+1 < len(headers) else len(tail)
        parts.setdefault(int(h[1]), []).append((h[2], tail[h.end():end-1]))
    rows = [entry(step, items[0][0].split()[0], items) for step, items in parts.items()]
    require(rows and rows[0][0] == head['firstKeptEntryId'] and rows[-1][0] == head['throughEntryId'],
            'invalid checkpoint range')
    return summary, rows, head


def prepare(args):
    source, branch = resolve(args.source, args.branch)
    code = digest(branch.encode())[:12]
    path = ROOT / (code + '.md')
    before = get(path)
    summary, prior, old = load(before, code) if path.exists() else ('', [], {})
    rows, origin, fingerprint = transcript(source, branch, args.through, prior, old)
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
    head = dict(branch=code, origin=origin, prefix=fingerprint, firstKeptEntryId=rows[start][0],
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
    # Publish the small summary last. It references a complete, immutable
    # generation; until that point the previous generation remains usable.
    old = unpack(before)[0].get('tail') if before else None
    raw = tail.encode()
    head['tail'] = digest(raw)
    dest = tail_path(code, head['tail'])
    if dest.exists():
        require(get(dest) == raw, 'existing tail differs')
    else:
        require(not dest.is_symlink(), 'refusing symlink')
        atomic(dest, raw)
    atomic(path, pack(head, summary))
    tmp.unlink()
    if old and old != head['tail']:
        obsolete = tail_path(code, old)
        if not obsolete.is_symlink() and obsolete.is_file() and digest(get(obsolete)) == old:
            obsolete.unlink()
    print(f'[pi:{code}] 已保存。请发送 /compact，完成后发送 /pi-resume。')


def restore(args):
    code = args.code
    if args.branch:
        current = digest(label(args.branch).encode())[:12]
        require(code in (None, current), 'different conversation')
        code = current
    require(code and re.fullmatch('[0-9a-f]{12}', code), 'invalid checkpoint code')
    summary, rows, head = load(get(ROOT / (code + '.md')), code)
    marker = head['marker']
    require(set(args.present) <= {r[0] for r in rows}, 'invalid checkpoint range')
    print(summary)
    sys.stdout.writelines(render((r for r in rows if r[0] not in args.present), marker))
    print(marker + ' END')


def main():
    sys.stdout.reconfigure(encoding='utf-8', newline='')
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    p = commands.add_parser('prepare')
    p.add_argument('source', type=Path, nargs='?', help='authorized current transcriptPath')
    p.add_argument('--branch', help='verified current conversation ID')
    p.add_argument('--through', type=int, help='verified last pre-command step of a complete snapshot')
    commands.add_parser('save').add_argument('key')
    p = commands.add_parser('restore')
    p.add_argument('code', nargs='?')
    p.add_argument('--branch', help='verified current conversation ID')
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
    except (OSError, UnicodeError):
        sys.exit('Checkpoint stopped: file or encoding error')
    except (ValueError, KeyError, TypeError, RecursionError) as exc:
        sys.exit('Checkpoint stopped: ' + str(exc))
