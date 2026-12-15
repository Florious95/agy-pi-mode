"""Keep recent conversation text and a separate semantic summary."""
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
HIDDEN = ('SYSTEM', 'SYSTEM_MESSAGE', 'THINKING', 'CHECKPOINT')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':'))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list) and all(isinstance(p, dict) and isinstance(p.get('text'), str) for p in value):
        return ''.join(p['text'] for p in value)
    return encode(value)


def project(row, raw):
    """Render familiar messages. Unknown data is still history."""
    kind = row.get('type')
    role = {'USER_INPUT': 'user', 'PLANNER_RESPONSE': 'assistant',
            'AGENT_RESPONSE': 'assistant', 'GENERIC': 'tool',
            'TOOL_RESPONSE': 'tool', 'TOOL_RESULT': 'tool'}.get(kind, row.get('role'))
    if row.get('tool_call_id'):
        role = 'tool'
    if role not in ('user', 'assistant', 'tool'):
        return [('raw', raw)]
    body = text(row.get('content', row.get('text', row.get('result', ''))))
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
    parts = [(title, body)]
    for call in row.get('tool_calls') or []:
        name = ' '.join(str(s) for s in ('call', call.get('name'), call.get('id')) if s)
        parts.append((name, text(call.get('args', call.get('arguments', call)))))
    if row.get('error'):
        parts.append(('error', text(row['error'])))
    if any('\n' in name or '\r' in name for name, _ in parts) or parts == [(title, '')]:
        return [('raw', raw)]
    return parts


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
    return source, branch


def transcript(source, branch, summarized):
    rows, control = [], False
    prefix = hashlib.sha256()
    with source.open('r', encoding='utf-8', errors='replace', newline='') as f:
        for n, line in enumerate(f):
            raw = line.rstrip('\r\n')
            try:
                row = json.loads(raw)
            except (ValueError, RecursionError):
                row = None
            if not isinstance(row, dict):
                row = {}
            require(row.get('conversation_id', branch) == branch, 'different conversation')
            if row.get('type') in HIDDEN:
                continue
            try:
                parts = project(row, raw)
            except (AttributeError, TypeError, ValueError, RecursionError):
                parts = [('raw', raw)]
            role = parts[0][0].split()[0]
            if role == 'user':
                control = parts[0][1].strip() in ('/pi-compact', '/compact', '/pi-resume')
            if control:
                continue
            size = sum(len(body) for _, body in parts)
            rows.append((n, role, parts, (size + 3) // 4, prefix.hexdigest()))
            prefix.update(line.encode())
            if prefix.hexdigest() == summarized:
                rows.clear()
    return rows


def cut(rows):
    total = 0
    for i in reversed(range(len(rows))):
        total += rows[i][3]
        if total >= BUDGET:
            # Keep adjacent tools together without assigning synthetic IDs.
            while i and rows[i][1] == 'tool':
                i -= 1
            return i
    return 0


def render(rows, marker, shorten=False):
    for step, role, parts, _, _ in rows:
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
        raw = get(tail_path(code, head['tail']))
        require(digest(raw) == head['tail'], 'missing or damaged retained history')
        tail = raw.decode('utf-8')
    return summary, tail, head


def checkpoint(code):
    path = ROOT / (code + '.md')
    if path.exists() and not get(path).startswith((b'PI1 ', b'PI2 ')):
        return ROOT / (code + '.pi.md')
    return path


def prepare(args):
    source, branch = resolve(args.source, args.branch)
    code = digest(branch.encode())[:12]
    path = checkpoint(code)
    before = get(path)
    summary, old = '', {}
    if before:
        old, summary = unpack(before)
        if before.startswith(b'PI1 '):
            summary = summary[:old['summaryChars']]
    rows = transcript(source, branch, old.get('summarized'))
    start = cut(rows)
    if not start:
        print('无需压缩。')
        return
    # Reserve a line prefix that cannot be confused with a label in the body.
    used = {len(m[0]) for _, _, parts, _, _ in rows for _, s in parts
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
    head = dict(branch=code, firstKeptEntryId=rows[start][0], throughEntryId=rows[-1][0],
                estimate=sum(r[3] for r in rows[start:]), marker=marker, previous=digest(before),
                summarized=rows[start][4])
    draft = pack(head, ''.join(render(rows[start:], marker)))
    tmp = ROOT / ('.' + code + '.pending')
    require(not tmp.is_symlink(), 'refusing symlink')
    atomic(tmp, draft)
    print(f'key={code}-{digest(draft)[:16]} 脚本独管留尾（不在下文输出）：first={rows[start][0]} through={rows[-1][0]} '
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
    path, tmp = checkpoint(code), ROOT / ('.' + code + '.pending')
    draft = get(tmp)
    require(digest(draft)[:16] == expected, 'missing or superseded draft')
    head, tail = unpack(draft)
    summary = sys.stdin.buffer.read().decode('utf-8').strip()
    require(summary, 'empty summary')
    before = get(path)
    require((before or not path.exists()) and head['branch'] == code and digest(before) == head.pop('previous'),
            'checkpoint changed')
    head['title'] = summary.replace('## Goal\n', '', 1).splitlines()[0][:60]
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
        current = digest(args.branch.encode())[:12]
        require(code in (None, current), 'different conversation')
        code = current
    require(code and re.fullmatch('[0-9a-f]{12}', code), 'invalid checkpoint code')
    summary, tail, head = load(get(checkpoint(code)), code)
    marker = head['marker']
    print(summary)
    sys.stdout.write(tail)
    print(marker + ' END')


def main():
    sys.stdout.reconfigure(encoding='utf-8', newline='')
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    p = commands.add_parser('prepare')
    p.add_argument('source', type=Path, nargs='?', help='current transcriptPath')
    p.add_argument('--branch', help='verified current conversation ID')
    commands.add_parser('save').add_argument('key')
    p = commands.add_parser('restore')
    p.add_argument('code', nargs='?')
    p.add_argument('--branch', help='verified current conversation ID')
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
