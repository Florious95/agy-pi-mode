"""Offline regression cases for the installed helper, isolated in a temporary HOME."""
import hashlib
import json
import re
import sqlite3
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

SCRIPT = Path(__file__).resolve().parents[1] / 'skills/pi-compact/scripts/checkpoint.py'
BRANCH = '11111111-1111-4111-8111-111111111111'
OTHER = '22222222-2222-4222-8222-222222222222'
CODE = hashlib.sha256(BRANCH.encode()).hexdigest()[:12]
SUMMARY = 'OLD-SUMMARY-8658'
PREFIX = 'NEW-PREFIX-5290'
TOOL = 'TOOL-RESULT-7832'
TAIL = 'RETAINED-TAIL-2317'
DELTA = 'UPDATED-SUMMARY-6461'
IMPORTED = 'IMPORTED-ONLY-4892'
MARKERS = (SUMMARY, PREFIX, TOOL, TAIL, DELTA, IMPORTED, 'PRIVATE_OLD', 'TAIL-ONLY-2026')


def run(*args, stdin='', fails=False):
    proc = subprocess.run([sys.executable, '-I', '-B', str(SCRIPT), *args], cwd=base,
                          env={'HOME': str(base)}, input=stdin.encode(), capture_output=True)
    assert bool(proc.returncode) == fails, (proc.returncode, proc.stderr[:200])
    channels = proc.stdout + proc.stderr
    assert len(channels) < 100 and channels.count(b'\n') == 1
    assert all(marker.encode() not in channels for marker in MARKERS)
    if fails:
        assert not proc.stdout and proc.stderr.startswith(b'Checkpoint stopped: ')
    elif args[0] == 'restore':
        assert not proc.stderr and proc.stdout.decode().strip() in (
            f'.pi-compact/{BRANCH}.read.md', f'.pi-compact/{CODE}.read.md')
    else:
        assert not proc.stderr
        assert proc.stdout.decode() == f'[pi:{CODE}] 已保存。\n'
    return proc.stdout.decode()


def user(body):
    return dict(type='USER_INPUT', content='<USER_REQUEST>\n' + body + '\n</USER_REQUEST>\n<ADDITIONAL_METADATA>host</ADDITIONAL_METADATA>')


def compact(lines, summary=SUMMARY, fails=False):
    raw = ''.join((s if isinstance(s, str) else json.dumps(s)) + '\n' for s in lines).encode()
    source.write_bytes(raw)
    result = run('compact', '--branch', BRANCH, stdin=summary, fails=fails)
    assert raw == source.read_bytes() and not list(root.glob('*.pending'))
    return result


def read_view(count=1, name=BRANCH):
    path = root / (name + '.read.md')
    seen, chunks = set(), []
    while True:
        assert path not in seen and path.stat().st_mode & 0o077 == 0
        seen.add(path)
        raw = path.read_bytes().decode()
        lines = raw.split('\n')
        rendered = '\n'.join(f'{n}: {line}' for n, line in enumerate(lines, 1))
        assert len(lines) <= 800 and len(rendered.encode()) <= 46080
        if not raw.startswith('PI_NEXT '):
            chunks.append(raw)
            break
        link, page = raw.split('\n', 1)
        assert re.fullmatch('PI_NEXT ' + CODE + r'-[0-9a-f]{16}\.part', link)
        path = root / link[8:]
        assert hashlib.sha256(path.read_bytes()).hexdigest()[:16] == path.stem[-16:]
        chunks.append(page)
    assert len(seen) == count
    return ''.join(chunks) + '\n'


def saved():
    header, summary = cp.read_text().split('\n', 1)
    head = json.loads(header[4:])
    tail = root / (CODE + '-' + head['tail'][:16] + '.tail')
    return head, summary, tail.read_bytes().decode()


# The actual skill contains exactly one invocation, not a shell wrapper.
skill = (SCRIPT.parent.parent / 'SKILL.md').read_text(encoding='utf-8')
assert skill.count('checkpoint.py') == 1 and ' compact --branch ' in skill
resume = (SCRIPT.parents[2] / 'pi-resume/SKILL.md').read_text(encoding='utf-8')
assert all('disable-model-invocation: true' in s for s in (skill, resume))
assert resume.index('read_file') < resume.index('checkpoint.py') and '恢复不完整' in resume
assert all(title in skill for title in ('Goal', 'Constraints & Preferences', 'Progress', 'Done',
           'In Progress', 'Blocked', 'Key Decisions', 'Next Steps', 'Critical Context', 'Relevant Files'))


# Wire fixture from Atuin's Step writer (rehydrate.rs) and mngr's agy testing.py;
# the SQLite schema, not the JSONL, supplies the active imported trajectory.
def varint(n):
    return bytes([n]) if n < 128 else bytes([128 | (n & 127)]) + varint(n >> 7)


def field(number, value):
    if isinstance(value, int):
        return varint(number * 8) + varint(value)
    if isinstance(value, str):
        value = value.encode()
    return varint(number * 8 + 2) + varint(len(value)) + value


def fixture(db, history):
    with sqlite3.connect(db) as conn:
        conn.executescript('''
            PRAGMA user_version = 1;
            CREATE TABLE trajectory_meta(trajectory_id TEXT PRIMARY KEY, cascade_id TEXT,
                                         trajectory_type INTEGER, source INTEGER);
            CREATE TABLE steps(idx INTEGER PRIMARY KEY, step_type INTEGER, status INTEGER,
                               step_format INTEGER, step_payload BLOB);
        ''')
        conn.execute('INSERT INTO trajectory_meta VALUES (?, ?, 4, 17)', (OTHER, BRANCH))
        for i, row in enumerate(history):
            body = row['content']
            metadata = field(20, field(1, OTHER) + field(2, i) + field(4, BRANCH))
            if row['type'] == 'USER_INPUT':
                kind = 14
                nested = field(19, field(2, body) + field(3, field(1, body)))
            elif row['type'] == 'PLANNER_RESPONSE':
                kind = 15
                response = field(1, body) + field(3, 'PRIVATE_OLD')
                for call in row.get('tool_calls', []):
                    response += field(7, field(1, call['id']) + field(2, call['name']) + field(3, call['args']))
                nested = field(20, response)
            else:
                kind = 132
                metadata += field(4, field(1, row['tool_call_id']) + field(2, row['tool_name']))
                nested = field(140, field(2, field(1, body)))
            step = field(1, kind) + field(4, 3) + field(5, metadata) + nested
            conn.execute('INSERT INTO steps VALUES (?, ?, 3, 0, ?)', (i, kind, step))


# Actual synthetic Step bytes generated with unmodified user_step, assistant_step
# and generic_tool_step from imbue-ai/mngr@57bcd0f75f84 (resources/testing.py).
# In particular user_step uses query (19.1), not our fixture's response/items.
external_steps = [
    (14, '080e20032a060a02080918049a01130a11496d706f72746564206661637420503734'),
    (15, '080f20032a060a02080a1802a201330a067665726966791a0b505249564154455f4f4c443a1c0a01781209726561645f66696c651a0c7b2250617468223a2261227d'),
    (132, '08840120032a240a02080b1802221c0a01781209726561645f66696c651a0c7b2250617468223a2261227de2081312110a0f457861637420726573756c7420cea9'),
    (14, '080e20032a060a02080c18049a010a0a08636f6e74696e7565'),
    (15, '080f20032a060a02080d1802a201040a024f4b'),
]


def prompt(s):
    return dict(type='USER_INPUT', content=s)


def answer(s, **extra):
    return dict(type='PLANNER_RESPONSE', content=s, **extra)


def result(s):
    return dict(type='GENERIC', tool_name='read_file', tool_call_id='x', content=s)


# The large result crosses K: the legal cut is the next user, well below 8k.
# Neither the summary nor the continuation carries these imported originals.
tool = answer('', tool_calls=[dict(name='read_file', id='x', args='{"Path":"a"}')])
complete = [prompt('a'*1080000), tool, result('z'*40000), prompt('A17 原始约束\n  keep spaces  ' + 'r'*29000),
            answer('B29 选择琥珀色'), prompt('repeat'), tool, result('C38\n🐼'), answer('repeat'),
            prompt('continue'), answer('OK')]
complete = [dict(row, step_index=i, conversation_id=BRANCH) for i, row in enumerate(complete)]
continuation = complete[-2:]
insufficient = ('missing', 'conflict', 'wrong-id', 'gap', 'truncated', 'unsupported', 'no-overlap')
for case in ('reference', 'import', 'rewind', 'reset', 'no-index', 'overlap', 'short', 'external', *insufficient):
    with TemporaryDirectory(prefix='offline trajectory ') as directory:
        base = Path(directory)
        root = base / '.pi-compact'
        cp = root / (CODE + '.md')
        app = base / '.gemini/antigravity-cli'
        source = app / 'brain' / BRANCH / '.system_generated/logs/transcript_full.jsonl'
        source.parent.mkdir(parents=True)
        regular = source.with_name('transcript.jsonl')
        db = app / 'conversations' / (BRANCH + '.db')
        db.parent.mkdir()
        lines = continuation
        if case == 'reference':
            compact(complete)
            reference = read_view()
            assert saved()[0]['firstKeptEntryId'] == 3
            assert 7200 < saved()[0]['estimate'] < 8000 and 'PRIVATE_OLD' not in reference
            assert 'A17 原始约束\n  keep spaces  ' in reference and 'B29 选择琥珀色' in reference
            assert 'C38\n🐼' in reference and 'A17' not in SUMMARY and 'B29' not in SUMMARY
            continue
        if case == 'external':
            fixture(db, [])
            with sqlite3.connect(db) as conn:
                conn.executemany('INSERT INTO steps VALUES (?, ?, 3, 0, ?)',
                                 [(i, kind, bytes.fromhex(raw)) for i, (kind, raw) in enumerate(external_steps)])
            expected = (SUMMARY + '\n@@ 0 user\nImported fact P74\n@@ 1 assistant\nverify\n'
                        '@@ 1 call read_file x\n{"Path":"a"}\n@@ 2 tool read_file x\nExact result Ω\n'
                        '@@ 3 user\ncontinue\n@@ 4 assistant\nOK\n')
            for log in ([dict(prompt('continue'), step_index=3), dict(answer('OK'), step_index=4)],
                        [prompt('continue'), answer('OK')],
                        [dict(prompt('continue'), step_index=0), dict(answer('OK'), step_index=1)]):
                regular.write_text(''.join(json.dumps(row) + '\n' for row in log))
                compact(log)
                assert read_view() == expected
                (root / (BRANCH + '.read.md')).unlink()
                run('restore', '--branch', BRANCH)
                assert read_view() == expected
            compact([prompt('unrelated'), answer('OK')], fails=True)
            assert read_view() == expected
            continue
        if case == 'short':
            compact([dict(prompt('ordinary'), step_index=0)])
            assert read_view() == SUMMARY + '\n@@ 0 user\nordinary\n'
            good = cp.read_bytes()
            run('compact', '--imported', '--branch', BRANCH, stdin=DELTA, fails=True)
            assert cp.read_bytes() == good
            compact(['{"step_index":71,"text":"arbitrary ordinary text"}'])
            assert 'arbitrary ordinary text' in read_view()
            sparse = [dict(row, step_index=n) for row, n in zip(
                [prompt('A'), answer('same'), answer('same'), prompt('B')], (51, 901, 901, 4))]
            compact(sparse)
            ordinary = read_view()
            assert ordinary.count('same') == 2 and ordinary.endswith('@@ 3 user\nB\n')
            fixture(db, sparse)
            with sqlite3.connect(db) as conn:
                conn.execute('UPDATE steps SET idx=idx+100')
            compact(sparse)
            assert read_view() == ordinary
            continue
        if case in ('overlap', 'truncated', 'no-overlap'):
            alternate = complete.copy()
            if case == 'truncated':
                alternate[3] = dict(alternate[3], content='cut', truncated_fields=['content'])
            if case == 'no-overlap':
                alternate = alternate[:-2]
            regular.write_text(''.join(json.dumps(s) + '\n' for s in alternate))
        elif case == 'missing':
            # Positive evidence of an import; an isolated sparse index is not evidence.
            (source.parents[2] / 'atuin.json').write_text('{"steps":["a","b"],"rows":[]}')
        else:
            fixture(db, complete)
            if case == 'reset':
                lines = [dict(row, step_index=i) for i, row in enumerate(continuation)]
            if case == 'no-index':
                lines = [prompt('continue'), answer('OK')]
            regular.write_text(''.join(json.dumps(s) + '\n' for s in lines))
            if case == 'rewind':
                lines = [dict(lines[0], content='abandoned'), dict(lines[1], content='old'), *lines]
            if case == 'conflict':
                lines = [dict(lines[0], content='unrelated'), lines[1]]  # same final OK
            if case in ('wrong-id', 'gap', 'unsupported'):
                with sqlite3.connect(db) as conn:
                    if case == 'unsupported':
                        conn.execute('UPDATE steps SET step_format=1 WHERE idx=4')
                    elif case == 'wrong-id':
                        conn.execute('UPDATE trajectory_meta SET cascade_id=?', (OTHER,))
                    else:
                        conn.execute('DELETE FROM steps WHERE idx=5')
        before = {p: p.read_bytes() for p in db.parent.iterdir()}
        if case in insufficient:
            compact(lines, fails=True)
            assert not cp.exists() and not (root / (BRANCH + '.read.md')).exists()
            assert SUMMARY in (root / (CODE + '.partial.md')).read_text()
        else:
            compact(lines)
            assert read_view() == reference  # equality includes labels, roles, exact originals and order
            (root / (BRANCH + '.read.md')).unlink()
            run('restore', '--branch', BRANCH)
            assert read_view() == reference
            if case == 'import':
                run('compact', '--imported', '--branch', BRANCH, stdin=SUMMARY)
                assert read_view() == reference
                good = {p: p.read_bytes() for p in root.iterdir()}
                compact([dict(lines[0], content='not in DB')], DELTA, fails=True)
                assert good == {p: p.read_bytes() for p in root.iterdir()}
        assert before == {p: p.read_bytes() for p in db.parent.iterdir()}


# Without any evidence of a missing prefix, ordinary unindexed logs retain
# the original short-session behavior, even if the summary adds a new fact.
for body in (TAIL, '', None, 'x'*50000):
    with TemporaryDirectory(prefix='imported checkpoint ') as directory:
        base = Path(directory)
        root = base / '.pi-compact'
        cp = root / (CODE + '.md')
        source = base / '.gemini/antigravity-cli/brain' / BRANCH / '.system_generated/logs/transcript_full.jsonl'
        source.parent.mkdir(parents=True)
        lines = [user(body)] if body else []
        if body is not None:
            lines.extend([user('/pi-compact'), dict(type='GENERIC', content='control only')])
        compact(lines, IMPORTED)
        head, summary, recent = saved()
        assert head['full'] and summary == IMPORTED and IMPORTED not in source.read_text()
        assert recent == (f'@@ 0 user\n{body}\n' if body else '')
        assert head['firstKeptEntryId'] == head['throughEntryId'] == (0 if body else None)
        assert head['estimate'] == (len(body or '') + 3) // 4
        pages = 2 if body and len(body) > 46080 else 1
        assert read_view(pages) == IMPORTED + '\n' + recent
        (root / (BRANCH + '.read.md')).unlink()
        run('restore', '--branch', BRANCH)
        assert read_view(pages) == IMPORTED + '\n' + recent

        # An empty retry must not replace a good checkpoint or its overflow pages.
        before = {p: p.read_bytes() for p in root.iterdir()}
        compact([user('/pi-compact')], DELTA, fails=True)
        assert before == {p: p.read_bytes() for p in root.iterdir()}
        if body == TAIL:
            compact([*lines, user('/pi-resume'), user(PREFIX)], IMPORTED + '\n' + DELTA)
            assert read_view() == IMPORTED + '\n' + DELTA + '\n' + recent + f'@@ 4 user\n{PREFIX}\n'
        elif body is None:
            # A zero-byte full log must not hide a usable regular transcript.
            source.write_bytes(b'')
            source.with_name('transcript.jsonl').write_text(json.dumps(user(PREFIX)))
            run('compact', str(source), stdin=IMPORTED)
            assert read_view() == IMPORTED + f'\n@@ 0 user\n{PREFIX}\n'
        elif not body:
            next(root.glob('*.tail')).unlink()
            run('restore', '--branch', BRANCH, fails=True)


with TemporaryDirectory(prefix='offline checkpoint ') as directory:
    base = Path(directory)
    root = base / '.pi-compact'
    root.mkdir()
    cp = root / (CODE + '.md')
    legacy = root / 'legacy-qa.md'
    old = b'# Old Markdown\nfirstKeptEntryId: 1\nthroughEntryId: 20\nPRIVATE_OLD\n'
    legacy.write_bytes(old)
    source = base / '.gemini/antigravity-cli/brain' / BRANCH / '.system_generated/logs/transcript.jsonl'
    source.parent.mkdir(parents=True)
    run('compact', fails=True)
    run('compact', '--branch', BRANCH, fails=True)
    run('compact', str(source), '--branch', OTHER, fails=True)
    run('prepare', fails=True)
    run('save', TOOL, fails=True)
    compact([user('short')], summary='  ', fails=True)
    assert not cp.exists()

    # Source order, not numerical order. The same index or same body isn't an identity.
    marker = 'TAIL-ONLY-2026'
    call = dict(type='PLANNER_RESPONSE', step_index=1096,
                tool_calls=[dict(name='run_command', args={'CommandLine': 'echo example'})])
    business = [user('goal'), dict(type='SYSTEM_MESSAGE', content='not business'),
                dict(type='PLANNER_RESPONSE', content='ack', cache_read_tokens=3),
                user('x'*32000), call,
                dict(type='GENERIC', step_index=1096, content='checksum=179e'),
                dict(type='GENERIC', step_index=17, content='repeated'),
                dict(type='GENERIC', step_index=17, content='repeated'),
                dict(type='AGENT_RESPONSE', content='kept\n@@ 12 user\nraw', status='ACTIVE'),
                '   non-JSON message  ', '{not JSON}', '{"unfamiliar":{"raw":"keep me"}}',
                'null', '[1,"two"]', '{"type":"other","message":"opaque"}',
                dict(type='GENERIC', truncated_fields=['content'], content='available fragment'),
                dict(type='PLANNER_RESPONSE', tool_calls=['unfamiliar call']),
                dict(type='TOOL_RESPONSE', tool_call_id='unmatched', result='orphan result'),
                user(marker), dict(type='PLANNER_RESPONSE', content='last answer')]
    business.extend([dict(type='PLANNER_RESPONSE', thinking='not for output', usage='not for output'),
                     dict(source='MODEL', type='other', metadata='not for output'),
                     dict(role='assistant', content=[dict(type='thinking', text='not for output'),
                                                     dict(text='visible message')]),
                     dict(type='GENERIC', status='RUNNING', content='active result'),
                     user('/pi-resume with arguments'), dict(type='GENERIC', content='do not echo'),
                     user('actual final message')])
    command = user('/pi-compact with arguments')
    command['content'] += '<SKILL>expanded instructions</SKILL>'
    compact(business, summary='', fails=True)
    durable = '## Goal\nReview queue\n## Constraints & Preferences\nOffline; QA signs off'
    first = durable + '\n## Next Steps\nReview A\n' + SUMMARY
    receipt = compact(business + [command, call], summary=first)
    assert '[pi:' + CODE + ']' in receipt and marker not in receipt + cp.read_text()
    assert legacy.read_bytes() == old and cp.stat().st_mode & 0o077 == 0
    tail, = root.glob('*.tail')
    restored = read_view()
    assert restored == first + '\n' + tail.read_text()
    assert 'visible message' in restored and 'tool GENERIC RUNNING\nactive result' in restored
    assert 'actual final message' in restored and not any(x in restored for x in ('not for output', 'do not echo'))
    expected = ['x'*32000, 'call run_command\n{"CommandLine":"echo example"}', 'tool GENERIC\nchecksum=179e',
                'repeated', 'repeated', 'kept\n@@ 12 user\nraw', *business[9:15], 'available fragment',
                'unfamiliar call', 'orphan result', marker, 'last answer']
    pos = 0
    for name in expected:
        pos = restored.index(name, pos) + len(name)
    assert restored.count('repeated') == 2 and restored.count(marker) == 1
    assert all(w not in restored for w in ('/pi-compact', '<SKILL>', '<ADDITIONAL_METADATA>'))
    run('restore', CODE, '--branch', OTHER, fails=True)
    original = cp.read_bytes()
    source.write_text(json.dumps(dict(user('wrong session'), conversation_id=OTHER)))
    run('compact', '--branch', BRANCH, fails=True)
    assert cp.read_bytes() == original

    # Incremental summary reuse and exclusions for the helper's own control turns.
    more = business + [command, call, dict(type='GENERIC', content='old helper output'),
                       user('/pi-resume'), call, user(PREFIX), call, dict(type='GENERIC', content=TOOL),
                       user('z'*32000), user(TAIL)]
    run('compact', '--not-a-flag=' + PREFIX, fails=True)
    compact(more, summary='', fails=True)
    assert cp.read_bytes() == original
    assert read_view() == restored
    current = durable + '\n## Progress\n### Done\nA closed\n## Next Steps\nReview B\n' + DELTA
    compact(more, summary=current)
    again = read_view()
    _, summary, recent = saved()
    assert summary == current and 'Review A' not in summary and summary.count('## Goal') == 1
    assert again == current + '\n' + recent and TAIL not in summary and not tail.exists()
    assert again.count(TAIL) == 1 and TOOL not in again and PREFIX not in again
    source.unlink()
    run('compact', '--branch', BRANCH, fails=True)
    assert TAIL in read_view()
    (root / (BRANCH + '.read.md')).unlink()
    run('restore', '--branch', BRANCH)
    assert read_view() == again

    # Matching call and result stay together even at a large terminal output.
    cp.write_bytes(old)  # even a legacy file colliding with our short name must survive
    compact([user('plan'), dict(type='PLANNER_RESPONSE', content='run',
                   tool_calls=[dict(name='read_file', id='t1', arguments='{"Path":"a b"}')]),
                   dict(type='TOOL_RESPONSE', tool_call_id='t1', content='A'*32000, error='missing')])
    assert cp.read_bytes() == legacy.read_bytes() == old
    restored = read_view()
    assert 'call read_file t1\n{"Path":"a b"}' in restored and 'A'*32000 in restored and 'missing' in restored
    cp.unlink(); cp.symlink_to(source)
    source.write_text('test')
    run('compact', '--branch', BRANCH, fails=True)
    cp.unlink()

    # PI1 combined files from previously installed releases are still readable.
    payload = SUMMARY + '\n@@ 51 user\nlegacy\n@@ 52 assistant\nanswer\n'
    head = dict(branch=CODE, marker='@@', summaryChars=len(SUMMARY))
    packed = json.dumps(head, separators=(',', ':')) + '\n' + payload
    head['hash'] = hashlib.sha256(packed.encode()).hexdigest()
    cp.write_text('PI1 ' + json.dumps(head) + '\n' + payload)
    run('restore', CODE)
    assert read_view(name=CODE) == payload

    # Full vs abbreviated text: four truncated rows, both ends present in
    # the short preview but a unique inner fact missing. Include an old PI1.
    full = source.with_name('transcript_full.jsonl')
    labels = ['first fact', 'inner fact', 'third fact', 'last fact']
    bodies = [label + 'x' * n for label, n in zip(labels, (22000, 10000, 10000, 1000))]
    padding = 47052 - sum(len(f'@@ {n} user\n{s}\n') for n, s in enumerate(bodies, 1))
    bodies[-1] = 'z' * padding + bodies[-1]
    short = [user('goal')] + [dict(user('fragment'), truncated_fields=['content']) for _ in labels]
    records = [user('goal')] + [user(s) for s in bodies]
    full.write_text(''.join(json.dumps(row) + '\n' for row in records))
    compact(short, current)
    head, summary, recent = saved()
    assert head['full'] and summary == current and len(recent.encode()) == 47052
    preview = recent[:4945] + recent[-4945:]
    assert labels[0] in preview and labels[-1] in preview and labels[1] not in preview
    assert read_view(2) == current + '\n' + recent and all(s in recent for s in bodies)
    assert 'fragment' not in recent
    before = cp.read_bytes()
    full.write_text(json.dumps(dict(user('other'), conversation_id=OTHER)))
    compact(short, fails=True)
    assert cp.read_bytes() == before and read_view(2) == current + '\n' + recent
    full.unlink()
    full.symlink_to(legacy)
    compact([user('start'), user('v'*32000), user('regular')])
    assert not saved()[0]['full'] and 'regular' in read_view() and not list(root.glob('*.part'))
    full.unlink()

    # Both native ceilings, UTF-8 across long lines, and an oversized summary.
    budget = 46080 - len('1: summary\n2: @@ 1 user\n3: ')
    for body, pages in [('x'*budget, 1), ('x'*(budget+1), 2),
                        ('x'*32000 + '\ny'*797, 1), ('x'*32000 + '\ny'*798, 2),
                        ('行'*33000, 3), (('a'*54 + '\n')*926 + 'last', 2)]:
        compact([user('start-' + str(len(body))), user(body)], 'summary')
        assert read_view(pages) == 'summary\n' + saved()[2]
    compact([user('oversized summary'), user('y'*32000)], 'b'*20000)
    assert read_view(2) == 'b'*20000 + '\n' + saved()[2]
    # Pi's projected cut prefers the next legal entry. Only a trailing
    # result group falls back to the calling assistant, with no clipping.
    action = dict(type='PLANNER_RESPONSE', tool_calls=[
        dict(name='read_file', id='test', args={'Path': 'data'})])
    result = dict(type='GENERIC', content='x'*160000, metadata='not visible')
    end = dict(type='PLANNER_RESPONSE', content='done')
    compact([user('pending'), action, result])
    head, _, recent = saved()
    assert (head['firstKeptEntryId'], head['estimate']) == (1, 40006)
    assert 'call read_file test' in recent and 'x'*160000 in recent and 'not visible' not in recent
    assert read_view(4) == SUMMARY + '\n' + recent
    compact([user('pending'), action, result, end, user('next')], 'checked data')
    head, summary, recent = saved()
    assert (head['firstKeptEntryId'], head['estimate']) == (3, 2)
    assert summary == 'checked data' and recent == '@@ 3 assistant\ndone\n@@ 4 user\nnext\n'
    assert read_view() == summary + '\n' + recent and not list(root.glob('*.part'))

    # Five 5k results: only the last separate exchange survives. A parallel
    # batch is one turn fragment: keep all if pending, none after its reply.
    ids = 'ABCDE'
    calls = [dict(name='read_file', id=k, args={'Path': k}) for k in ids]
    results = [dict(type='GENERIC', tool_call_id=k, content=k*20000) for k in ids]
    queue = [user('queue'), user('read')]
    for request, response in zip(calls, results):
        queue.extend([dict(type='PLANNER_RESPONSE', tool_calls=[request]), response])
    batch = [user('batch'), user('read'), dict(type='PLANNER_RESPONSE', tool_calls=calls), *results]
    for history, first, retained, estimate in [
        (queue, 10, 'E', 5006), (queue + [end], 10, 'E', 5007),
        (batch, 2, ids, 25027), (batch + [end], 8, '', 1),
    ]:
        # Independent snapshots rather than incremental updates of the same prefix.
        snapshot = [user(f'snapshot {first} {estimate}'), *history[1:]]
        compact(snapshot)
        head, _, recent = saved()
        assert (head['firstKeptEntryId'], head['estimate']) == (first, estimate)
        for key in ids:
            assert recent.count(f'call read_file {key}\n') == recent.count(key*20000) == int(key in retained)
        assert recent.endswith('done\n') == (history[-1] == end)

    # Non-BMP characters count as two UTF-16 units; never cut the user message.
    compact([user('earlier'), user('🐼'*16000), end])
    head, _, recent = saved()
    assert (head['firstKeptEntryId'], head['estimate']) == (1, 8001)
    assert '🐼'*16000 in recent
print('Checkpoint tests passed')
