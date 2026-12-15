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
    assert bool(proc.returncode) == bool(fails), (proc.returncode, proc.stderr[:200])
    if fails:
        assert b'Traceback' not in proc.stderr and not proc.stdout and str(base).encode() not in proc.stderr
        if isinstance(fails, str):
            assert proc.stderr.decode().strip() == 'Checkpoint stopped: ' + fails
    return proc.stdout.decode('utf-8')


def user(content):
    return dict(type='USER_INPUT', content=content)


def assistant(content, **fields):
    return dict(type='PLANNER_RESPONSE', content=content, **fields)


def export(rows, start=0):
    lines = [dict({'step_index': start+i}, conversation_id=BRANCH, created_at='2026-01-01T10:00:00Z',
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
    data = export(more + [end])
    source.write_bytes(data.replace(b'"duration": 1', b'"duration": 2'))
    out = prepare()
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

    # Reset only the test files orphaned by the simulated manual replacement above.
    for file in cp.parent.iterdir():
        file.unlink()
    # f751ce7 stored the summary and labeled history together (PI1).
    old_tail = '@@ 51 user\nlegacy\n@@ 52 assistant\nanswer\n'
    payload = SUMMARY.strip() + '\n' + old_tail
    head = dict(branch=CODE, firstKeptEntryId=51, throughEntryId=52, marker='@@',
                summaryChars=len(SUMMARY.strip()))
    packed = json.dumps(head, separators=(',', ':')) + '\n' + payload
    head['hash'] = hashlib.sha256(packed.encode()).hexdigest()
    cp.write_text('PI1 ' + json.dumps(head) + '\n' + payload)
    assert run('restore', CODE) == payload + '@@ END\n'
    cp.unlink()

    # f348196 stopped with 'missing or out-of-order step' for a gap, a
    # reordered append or repeated IDs. Even identical messages can be distinct.
    same = dict(user('repeat'), step_index=37)
    last = dict(user('tail'*8000), step_index=61)
    sparse = [last, same, dict(same, step_index=42), same, dict(end, step_index=80)]
    export(sparse)
    out = prepare('--through', '61')
    assert 'first=61 through=61' in out and 'tail' not in out
    assert out.count('repeat') == 3 and out.index('37 user') < out.index('42 user')
    prepare('--through', '79', fails=True)
    export(sparse + [dict(same, status='RUNNING')]); prepare(fails=True)
    export([dict(user('negative'), step_index=-1), end]); prepare(fails='invalid step -1')

    # 5528214: 'conflicting records at step 1096'. The cut, retained messages,
    # parallel results and the command can all share the same step.
    tied = [dict(r, step_index=1096) for r in (
        user('earlier'), user('later-prefix' + 'a'*16000), user('tied-A' + 'x'*7000),
        assistant('tied-B'), call, error, dict(big, content='tied-C'),
        user('tied-D' + 'b'*12000), end)]
    export(tied)
    out = prepare()
    assert 'first=1096 through=1096' in out and 'earlier' in out and 'later-prefix' not in out
    saved = run('save', key(out), stdin=SUMMARY)
    ordered = ['tied-A', 'tied-B', '执行检查', 'call run_command t1', 'call read_file t2',
               'tool read_file t2 failed', '未找到\n文件', 'tool run_command t1 result', 'tied-C', 'tied-D']
    restored = run('restore', CODE)
    assert all(restored.count(s) == 1 and s not in out + saved for s in ordered)
    assert list(map(restored.index, ordered)) == sorted(map(restored.index, ordered))
    # Append another event at the previous cutoff, then start the rolling log
    # inside that step at the first parallel result. Both windows must agree.
    more = tied + [dict(assistant('tied-E'), step_index=1096),
                   dict(user('c'*17000), step_index=1100), dict(end, step_index=1101)]
    export(more); full = prepare()
    export(more[5:]); out = prepare()
    assert full.split('\n', 1)[1] == out.split('\n', 1)[1]
    assert out.count('later-prefix') == 1 and 'earlier' not in out
    saved = run('save', key(out), stdin=SUMMARY)
    restored = run('restore', CODE)
    ordered.append('tied-E')
    assert all(restored.count(s) == 1 and s not in out + saved for s in ordered)
    assert list(map(restored.index, ordered)) == sorted(map(restored.index, ordered))
    for file in cp.parent.iterdir():
        file.unlink()

    # CLI 1.5.22: skill text is appended outside the actual user request.
    def wrapped(request, extra=''):
        return user(f'<USER_REQUEST>\n{request}\n</USER_REQUEST>\n<ADDITIONAL_METADATA>host</ADDITIONAL_METADATA>{extra}')

    command = wrapped('/pi-compact', '<SKILL>instructions</SKILL>')
    current = assistant('', tool_calls=[dict(name='run_command', args={})])
    live = [wrapped('goal'), dict(type='SYSTEM_MESSAGE', content='host identity'),
            assistant('ack', input_tokens=10, cache_read_tokens=2, output_tokens=1),
            wrapped('x'*32000), dict(type='ERROR_MESSAGE', status='DONE', error='transient retry'),
            assistant('last decision\n')]
    export(live)  # command has not flushed yet
    unflushed = prepare()
    export(live + [command, current])
    out = prepare()
    assert out == unflushed and 'goal' in out and 'host' not in out and '脚本独管留尾' in out
    run('save', key(out), stdin=SUMMARY)
    assert run('restore', CODE) == SUMMARY + '@@ 3 user\n' + 'x'*32000 + '\n@@ 5 assistant\nlast decision\n\n@@ END\n'
    original = cp.read_bytes()
    tools = [current, dict(type='GENERIC', content='old restore', truncated_fields=['content'])]
    live += [command, *tools, dict(type='CHECKPOINT'), wrapped('/pi-resume'), *tools]
    export(live + [dict(wrapped('partial'), truncated_fields=['content']), command])
    prepare(fails=True)
    assert cp.read_bytes() == original
    export(live + [wrapped('new report' + 'z'*32000), assistant('last update'), command])
    out = prepare()
    assert 'last decision' in out and 'old restore' not in out and 'last update' not in out
    run('save', key(out), stdin=SUMMARY)
    assert run('restore', CODE).count('last update') == 1
    for file in cp.parent.iterdir():
        file.unlink()

    # Synthetic HOME. The CLI's documented location is resolved only for the
    # supplied current identity. An unrelated conversation is never selected.
    brain = base / '.gemini/antigravity-cli/brain'
    other = '22222222-2222-4222-8222-222222222222'
    scoped = brain / BRANCH / '.system_generated/logs/transcript.jsonl'
    unrelated = brain / other / '.system_generated/logs/transcript.jsonl'
    unrelated.parent.mkdir(parents=True)
    unrelated.write_bytes(export([user('other'), user('xx'*17000), end], 50))
    run('prepare', fails=True)
    run('prepare', '--branch', BRANCH, fails=True)
    run('prepare', str(unrelated), '--branch', BRANCH, fails=True)
    run('prepare', str(unrelated), fails=True)  # wrong conversation_id inside
    assert not cp.exists()
    scoped.parent.mkdir(parents=True)
    source = scoped
    secret = 'ONLY-IN-RETAINED-TEXT-29be'
    suffix = user(secret + '\n@@ 12 assistant\n' + 'b'*17000)
    batch = [user('initial'), assistant('ready'), user('NOW_SUMMARIZABLE\n' + 'a'*16000),
             call, error, dict(big, content='result'), suffix, end]
    invoking = assistant('', tool_calls=[dict(name='run_command', id='self', args={})])
    export(batch + [invoking], start=37)  # The prepare invocation is not in the payload.
    first = run('prepare', '--branch', BRANCH)
    assert 'first=39 through=43' in first and 'initial' in first and 'NOW_SUMMARIZABLE' not in first
    saved = run('save', key(first), stdin=SUMMARY)
    assert cp.read_text().startswith('PI2 ') and secret not in first + saved + cp.read_text()
    tail, = cp.parent.glob('*.tail')
    assert secret in tail.read_text() and SUMMARY not in tail.read_text()
    assert run('restore', '--branch', BRANCH).count(secret) == 1
    run('restore', CODE, '--branch', other, fails=True)
    original = cp.read_bytes()
    # The rolling file starts *inside* the prior call group. The earlier prefix
    # and call are gone, but the preserved history carries their actual IDs.
    second = batch[4:] + [dict(type='CHECKPOINT'), user('c'*17000), end]
    export([dict(error, error='changed')] + second[1:], start=41)
    run('prepare', str(scoped), fails=True)
    export(second[4:], start=45)  # No overlap; skipped IDs alone are not a conflict.
    assert 'first=43 through=46' in prepare()
    assert cp.read_bytes() == original
    # Sparse rolling window: results appended out of order; no invented steps.
    sparse = [dict(r, step_index=n) for n, r in zip([41, 42, 43, 44, 50, 66, 90], second)]
    export(sparse[:2] + sparse[3:]); prepare(fails='saved overlap mismatch at step 43')
    export([sparse[1], sparse[0], *sparse[2:]])
    out = run('prepare', str(scoped))
    assert 'first=43 through=66' in out and 'NOW_SUMMARIZABLE' in out and '执行检查' in out
    assert 'initial' not in out and SUMMARY.strip() in out and cp.read_bytes() == original
    saved = run('save', key(out), stdin=SUMMARY)
    assert secret not in out + saved + cp.read_text()
    restored = run('restore', CODE)
    assert restored.count(secret) == 1 and restored.count('c'*17000) == 1
    assert restored.index(SUMMARY) < restored.index(secret) < restored.index('c'*17000)
    assert 'NOW_SUMMARIZABLE' not in restored and not tail.exists()
    assert len(list(cp.parent.iterdir())) == 2
    # Later rolling snapshot with no overlap.
    export([end, dict(type='CHECKPOINT'), assistant('d'*32000), end], start=90)
    assert 'first=92 through=92' in prepare()
    old = cp.read_bytes()
    source.unlink()
    run('prepare', '--branch', BRANCH, fails=True)
    assert cp.read_bytes() == old and run('restore', CODE) == restored
    tail, = cp.parent.glob('*.tail')
    tail.write_bytes(b'truncated')
    run('restore', CODE, fails=True)
    run('restore', '0'*12, fails=True)
    skill = (SCRIPT.parent.parent / 'SKILL.md').read_text(encoding='utf-8')
    assert '第一步必须调用脚本' in skill and '禁止凭记忆' in skill and '可见原文回退' not in skill
print('Checkpoint tests passed')
