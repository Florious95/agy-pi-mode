"""Offline regression cases for the installed helper, isolated in a temporary HOME."""
import hashlib
import json
from pathlib import Path
import re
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
MARKERS = (SUMMARY, PREFIX, TOOL, TAIL, DELTA, 'PRIVATE_OLD', 'TAIL-ONLY-2026')


def run(*args, stdin='', fails=False):
    proc = subprocess.run([sys.executable, '-I', '-B', str(SCRIPT), *args], cwd=base,
                          env={'HOME': str(base)}, input=stdin.encode(), capture_output=True)
    assert bool(proc.returncode) == fails, (proc.returncode, proc.stderr[:200])
    if args[0] != 'restore' or fails:
        channels = proc.stdout + proc.stderr
        assert len(channels) < 100 and channels.count(b'\n') == 1
        assert all(marker.encode() not in channels for marker in MARKERS)
        if fails:
            assert not proc.stdout and proc.stderr.startswith(b'Checkpoint stopped: ')
        else:
            assert not proc.stderr
            if args[0] == 'save':
                assert proc.stdout.decode() == f'[pi:{CODE}] 已保存。\n'
            elif proc.stdout.decode() != '无需压缩。\n':
                assert re.fullmatch(rb'key=[0-9a-f]{12}-[0-9a-f]{16} summarize=\d+ keep=\d+\n', proc.stdout)
    return proc.stdout.decode()


def user(body):
    return dict(type='USER_INPUT', content='<USER_REQUEST>\n' + body + '\n</USER_REQUEST>\n<ADDITIONAL_METADATA>host</ADDITIONAL_METADATA>')


def prepare(lines):
    raw = ''.join((s if isinstance(s, str) else json.dumps(s)) + '\n' for s in lines).encode()
    source.write_bytes(raw)
    result = run('prepare', '--branch', BRANCH)
    assert raw == source.read_bytes()
    return result


def key(output):
    assert output.startswith('key=' + CODE + '-')
    return output.split()[0][4:]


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
    run('prepare', fails=True)
    run('prepare', '--branch', BRANCH, fails=True)
    run('prepare', str(source), '--branch', OTHER, fails=True)
    assert '无需压缩' in prepare([user('short')]) and not cp.exists()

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
    command = user('/pi-compact')
    command['content'] += '<SKILL>expanded instructions</SKILL>'
    out = prepare(business + [command, call])
    assert out == prepare(business)  # not yet flushed
    assert out.endswith(f' summarize=2 keep={len(business)-3}\n')
    assert 'checksum' not in out and marker not in out
    run('save', key(out), stdin='', fails=True)
    receipt = run('save', key(out), stdin=SUMMARY)
    assert '[pi:' + CODE + ']' in receipt and marker not in receipt + cp.read_text()
    assert legacy.read_bytes() == old and cp.stat().st_mode & 0o077 == 0
    tail, = root.glob('*.tail')
    restored = run('restore', '--branch', BRANCH)
    assert restored == SUMMARY + '\n' + tail.read_text() + '@@@ END\n'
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
    run('prepare', '--branch', BRANCH, fails=True)
    assert cp.read_bytes() == original

    # Incremental summary reuse and exclusions for the helper's own control turns.
    more = business + [command, call, dict(type='GENERIC', content='old helper output'),
                       user('/pi-resume'), call, user(PREFIX), call, dict(type='GENERIC', content=TOOL),
                       user('z'*32000), user(TAIL)]
    out = prepare(more)
    assert out.endswith(f' summarize={len(business)} keep=2\n')
    run('prepare', '--not-a-flag=' + PREFIX, fails=True)
    run('save', TOOL, stdin=DELTA, fails=True)
    stale = key(out)
    out = prepare(more + [user('superseded')])
    run('save', stale, stdin=SUMMARY, fails=True)
    assert cp.read_bytes() == original
    run('save', key(out), stdin=DELTA)
    again = run('restore', CODE)
    assert again.startswith(SUMMARY + '\n\n' + DELTA + '\n') and not tail.exists()
    assert again.count(TAIL) == 1 and TOOL not in again and PREFIX not in again
    source.unlink()
    run('prepare', '--branch', BRANCH, fails=True)
    assert 'superseded' in run('restore', CODE)

    # Matching call and result stay together even at a large terminal output.
    cp.write_bytes(old)  # even a legacy file colliding with our short name must survive
    out = prepare([user('plan'), dict(type='PLANNER_RESPONSE', content='run',
                   tool_calls=[dict(name='read_file', id='t1', arguments='{"Path":"a b"}')]),
                   dict(type='TOOL_RESPONSE', tool_call_id='t1', content='A'*32000, error='missing')])
    run('save', key(out), stdin=SUMMARY)
    assert cp.read_bytes() == legacy.read_bytes() == old
    restored = run('restore', CODE)
    assert 'call read_file t1\n{"Path":"a b"}' in restored and 'A'*32000 in restored and 'missing' in restored
    cp.unlink(); cp.symlink_to(source)
    source.write_text('test')
    run('prepare', '--branch', BRANCH, fails=True)
    cp.unlink()

    # PI1 combined files from previously installed releases are still readable.
    payload = SUMMARY + '\n@@ 51 user\nlegacy\n@@ 52 assistant\nanswer\n'
    head = dict(branch=CODE, marker='@@', summaryChars=len(SUMMARY))
    packed = json.dumps(head, separators=(',', ':')) + '\n' + payload
    head['hash'] = hashlib.sha256(packed.encode()).hexdigest()
    cp.write_text('PI1 ' + json.dumps(head) + '\n' + payload)
    assert run('restore', CODE) == payload + '@@ END\n'
print('Checkpoint tests passed')
