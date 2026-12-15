"""Offline synthetic transcript tests. All state, including HOME, is temporary."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

SCRIPT = Path(__file__).resolve().parents[1] / 'skills/pi-compact/scripts/checkpoint.py'
BRANCH = '11111111-1111-4111-8111-111111111111'
CODE = hashlib.sha256(BRANCH.encode()).hexdigest()[:12]
SUMMARY = '''## Goal
Preserve original text.
## Constraints & Preferences
Offline only.
## Progress
### Done
- inspected
### In Progress
- review
### Blocked
- none
## Key Decisions
- keep IDs
## Next Steps
- review
## Critical Context
- exact output
'''


def run(*args, stdin='', fails=False):
    proc = subprocess.run([sys.executable, '-I', '-B', str(SCRIPT), *args], cwd=base,
                          env={'HOME': str(base)}, input=stdin.encode(), capture_output=True)
    assert bool(proc.returncode) == fails, (proc.returncode, proc.stderr[:200])
    if fails:
        assert b'Traceback' not in proc.stderr and not proc.stdout
    return proc.stdout.decode('utf-8')


def user(content):
    return dict(type='USER_INPUT', content=content)


def assistant(content, **fields):
    return dict(type='PLANNER_RESPONSE', content=content, **fields)


def export(rows):
    lines = [dict(step_index=i, conversation_id=BRANCH, created_at='2026-01-01T10:00:00Z',
                  metadata={'duration': 1, 'model': 'test'}, **row) for i, row in enumerate(rows)]
    data = ''.join(json.dumps(row) + '\n' for row in lines).encode()
    source.write_bytes(data)
    return data


def prepare(*extra, fails=False):
    before = source.read_bytes()
    result = run('prepare', str(source), '--branch', BRANCH, *extra, fails=fails)
    assert source.read_bytes() == before
    return result


def key(out):
    assert out.startswith('key=' + CODE + '-') and out.endswith(' END\n')
    return out.split()[0][4:]


with TemporaryDirectory(prefix='offline checkpoint ') as directory:
    base = Path(directory)
    source = base / 'synthetic.jsonl'
    cp = base / '.pi-compact' / (CODE + '.md')
    end = user('/pi-compact')
    export([user('short'), assistant('done'), end])
    assert '无需压缩' in prepare() and not cp.exists()
    banner = '  中文\r\n@@ 92 user\n### [msg-3] role: assistant\n\n\t"\\  \n'
    args = {'CommandLine': 'echo "例"\nmore', 'WaitMsBeforeAsync': 5000}
    call = assistant([{'type': 'text', 'text': '执行'}, {'text': '检查'}],
                     tool_calls=[dict(name='run_command', id='t1', args=args),
                                 dict(name='read_file', id='t2', arguments='{"Path":"a b"}')])
    error = dict(type='TOOL_RESPONSE', tool_call_id='t2', result='', error='未找到\n文件')
    big = dict(type='RUN_COMMAND', tool_call_id='t1', content=banner * 850)
    rows = [user('目标'), assistant('第一步', thinking='NEVER PRINT THIS'), call, error, big]
    data = export(rows + [end])
    out = prepare()
    assert 'first=2 through=4' in out and 'Turn Context (split turn)' in out
    assert '目标' in out and not any(s in out for s in ('NEVER PRINT', '执行检查', '中文', 'created_at'))
    token = key(out)
    run('save', token, stdin=SUMMARY, fails=True)
    assert not cp.exists()
    summary = SUMMARY + '\n**Turn Context (split turn):**\nOriginal Request / Progress So Far / Context Needed to Continue'
    assert '[pi:' + CODE + ']' in run('save', token, stdin=summary)
    assert cp.stat().st_mode & 0o077 == 0
    old = cp.read_bytes()
    restored = run('restore', CODE)
    assert restored.startswith(summary) and '执行检查' in restored
    assert '@@@ 2 call run_command t1\n' + json.dumps(args, ensure_ascii=False, separators=(',', ':')) in restored
    assert '@@@ 2 call read_file t2\n{"Path":"a b"}' in restored
    assert '@@@ 3 tool read_file t2 failed\n\n@@@ 3 error read_file t2\n未找到\n文件\n' in restored
    assert restored.endswith('@@@ 4 tool run_command t1 result\n' + big['content'] + '\n@@@ END\n')
    assert '中文' not in run('restore', CODE, '--present', '4')
    run('restore', CODE, '--present', '7', fails=True)
    original = sum(map(len, data.splitlines(keepends=True)[2:5]))
    plain = len(restored.split(summary + '\n', 1)[1].encode())
    print('Retained excerpt bytes: ASCII-escaped JSONL', original, 'projected', plain)
    assert plain < original

    # Incremental: verify the historical prefix, omit already summarized rows,
    # and never splice a new prefix onto an unrelated/revised branch.
    more = rows + [end, dict(type='CHECKPOINT'), user('乙'*32000)]
    export([user('changed')] + more[1:] + [end]); prepare(fails=True)
    export(more + [end]); out = prepare()
    assert 'first=7 through=7 estimate=8000' in out and summary in out and '目标' not in out
    assert '乙' not in out and 'omitted ' in out and '执行检查' in out
    assert cp.read_bytes() == old
    token = key(out)
    cp.write_bytes(old + b'X')
    run('save', token, stdin=SUMMARY, fails=True)
    run('restore', CODE, fails=True)
    assert cp.read_bytes() == old + b'X'
    cp.write_bytes(old)
    run('save', token, stdin=SUMMARY)
    assert run('restore', CODE) == SUMMARY + '@@@ 7 user\n' + '乙'*32000 + '\n@@@ END\n'
    export(more + [end]); assert '无需压缩' in prepare()
    valid = cp.read_bytes()
    for invalid in (b'', b'{', b'{"step_index":0,"step_index":0}\n'):
        source.write_bytes(invalid); prepare(fails=True)
    for bad in ([call], [error], [call, error, error], [call, error, dict(big, name='wrong')],
                [dict(user('x'), truncated=True)], [user([{'type':'image'}])],
                [dict(type='UNKNOWN')], [assistant('x', status='ACTIVE')]):
        export(more + bad + [end]); prepare(fails=True)
    data = export(more + [end])
    for mismatch in (data.replace(BRANCH.encode(), b'other', 1), data.replace(b'"step_index": 2', b'"step_index": 9')):
        source.write_bytes(mismatch); prepare(fails=True)
    assert cp.read_bytes() == valid
    legacy = b'# Legacy\nfirstKeptEntryId: 1\nthroughEntryId: 10\n'
    cp.write_bytes(legacy); export(rows + [end]); prepare(fails=True)
    assert cp.read_bytes() == legacy
    cp.unlink(); cp.symlink_to(source); prepare(fails=True); cp.unlink()

    # Explicit snapshot cutoff. Crossing in a result with a newer user is a
    # legal cut after the result; crossing at the first entry is not a cut.
    export(rows + [user('next')]); prepare(fails=True); prepare('--through', '3', fails=True)
    out = prepare('--through', '5')
    assert 'first=5 through=5' in out and 'omitted ' in out and 'next' not in out
    stale = key(out)
    export([user('start'), user('x'*32000), end]); key(prepare())
    run('save', stale, stdin=SUMMARY, fails=True)
    assert not cp.exists()
    export([user('x'*32000), end]); assert '无需压缩' in prepare()
print('Checkpoint tests passed')
