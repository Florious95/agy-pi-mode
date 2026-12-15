"""Offline installer and hook smoke test. No agy, account, or real home required."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')


with TemporaryDirectory(prefix='agy-pi test ') as tmp:
    base = Path(tmp).resolve()
    home, repo, work, artifacts = [base / name for name in ('home dir', 'package', 'work', 'artifacts')]
    for directory in (home, work, artifacts):
        directory.mkdir()
    env = dict(HOME=str(home), PATH=os.environ['PATH'], TMPDIR=tmp)
    config = home / '.gemini/config'
    skills = home / '.gemini/antigravity-cli/skills'
    core = config / 'agents/core.md'
    hooks = config / 'agy-pi/hooks'
    script = 'skills/pi-compact/scripts/checkpoint.py'
    helper = skills / 'pi-compact/scripts/checkpoint.py'
    receipt = config / 'agy-pi/installed.json'
    for name in ('install.sh', 'LICENSE', 'THIRD_PARTY_NOTICES.md', 'agents/core.md', script,
                 'hooks/hooks.json', 'hooks/context.py', 'skills/pi-compact/SKILL.md', 'skills/pi-resume/SKILL.md'):
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, repo / name)

    def install(*args, conflict=False):
        result = subprocess.run(['sh', str(repo / 'install.sh'), *args], cwd=work, env=env, capture_output=True)
        assert (result.returncode != 0) == conflict, (result.stdout, result.stderr)

    def files():
        return {p: p.read_bytes() for p in home.rglob('*') if p.is_file()}

    install()
    install()
    assert not (config / 'skills').exists()
    assert helper.read_bytes() == (repo / script).read_bytes()
    install('--uninstall')
    assert not files()

    def prior_install():
        install()
        old = json.loads(receipt.read_bytes())
        del old[script]  # Exact set of managed files before the helper was added.
        helper.unlink()
        put(receipt, json.dumps(old))

    prior_install()
    put(helper, 'unmanaged')
    install(conflict=True)
    install('--uninstall')
    assert files() == {helper: b'unmanaged'}
    helper.unlink()
    prior_install()
    helper.symlink_to(repo / script)
    install(conflict=True)
    helper.unlink()
    install()
    assert helper.read_bytes() == (repo / script).read_bytes()
    put(helper, 'edited')
    install('--uninstall', conflict=True)
    helper.unlink()
    install('--uninstall')
    assert not files()
    put(config / 'hooks.json', '{"user-hook":{"SessionStart":[{"type":"command","command":"echo OK"}]}}\n')
    put(home / '.gemini/GEMINI.md', 'GLOBAL_RULE')
    put(work / 'GEMINI.md', 'PROJECT_RULE')
    put(work / '.agents/skills/demo/SKILL.md', '---\nname: demo\ndescription: VISIBLE_META\n---\nPRIVATE_BODY')
    put(work / '.agents/skills/hidden/SKILL.md', '---\nname: hidden\ndescription: HIDDEN_META\ndisable-model-invocation: true\n---\n')
    put(work / '.agents/skills/pi-resume/SKILL.md', '---\nname: pi-resume\ndescription: SHADOW_META\n---\n')
    original = files()
    manual = skills / 'pi-resume/SKILL.md'
    for path in (manual, core):
        put(path, 'manual install')
        before = files()
        install(conflict=True)
        assert files() == before
        path.unlink()
    install()
    put(repo / 'skills/pi-resume/SKILL.md', manual.read_text(encoding='utf-8') + '\nNEW_VERSION\n')
    install()
    assert 'NEW_VERSION' in manual.read_text(encoding='utf-8')
    assert files().items() >= original.items()
    for name in ('pi-compact', 'pi-resume'):
        assert 'disable-model-invocation: true' in (skills / name / 'SKILL.md').read_text(encoding='utf-8')
    assert str(hooks / 'hooks.json') in core.read_text(encoding='utf-8')
    spec = json.loads((hooks / 'hooks.json').read_text(encoding='utf-8'))
    log = artifacts / 'synthetic.jsonl'
    put(log, '')

    current_id = '11111111-2222-4333-8444-555555555555'
    parent_id = 'eeeeeeee-aaaa-4bbb-8ccc-dddddddddddd'

    def fire(event, identity=current_id):
        payload = dict(hookEventName=event, cwd=str(work), workspacePaths=[str(work)],
                       transcriptPath=str(log), artifactDirectoryPath=str(artifacts),
                       conversationId=identity, rootConversationId=parent_id)
        command = spec['core-session-context'][event][0]['command']
        python, *args = shlex.split(command)
        assert Path(python).is_absolute() and Path(python).samefile(shutil.which('python3'))
        assert args == ['-I', str(hooks / 'context.py')]
        output = subprocess.check_output(['sh', '-c', command], cwd=work, env=env, input=json.dumps(payload).encode())
        return json.loads(output)

    def restored(event, rule):
        text = fire(event)['injectSteps'][0]['systemMessage']['systemMessage']
        assert text.count(current_id) == 1 and parent_id not in text
        for value in ('GLOBAL_RULE', rule, 'VISIBLE_META', str(work / '.agents/skills/demo/SKILL.md')):
            assert value in text, value
        for value in ('PRIVATE_BODY', 'HIDDEN_META', 'SHADOW_META', 'pi-compact', 'pi-resume'):
            assert value not in text, value

    no_id = fire('SessionStart', None)['injectSteps'][0]['systemMessage']['systemMessage']
    assert 'Current conversationId' not in no_id and parent_id not in no_id
    restored('SessionStart', 'PROJECT_RULE')
    assert fire('PreInvocation') == {}
    put(work / 'GEMINI.md', 'UPDATED_RULE')
    put(log, '{"type":"CHECKPOINT","step_index":5,"created_at":"T1"}\n')
    restored('PreInvocation', 'UPDATED_RULE')
    assert fire('PreInvocation') == {}
    core.unlink()
    install()
    put(core, core.read_text(encoding='utf-8') + '\nUSER_EDIT')
    before = files()
    install(conflict=True)
    install('--uninstall', conflict=True)
    assert files() == before
    core.unlink()
    install('--uninstall')
    install('--uninstall')
    assert files() == original
print('Offline smoke passed')
