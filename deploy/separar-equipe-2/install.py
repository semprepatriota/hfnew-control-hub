"""Separate Ranking Multimidia, Forge 50/50 and Teleprompter per team member.

Uses the separation already installed for Forge Max 3.0 / TOP 10
(services/member_storage.py and the primary owner chosen then). The primary
owner keeps every existing project, render and script; other e-mails of the
internal workspace get private folders. Bulk download is already per e-mail.

Replaces 3 files only if they match the diagnostic versions, waits for an idle
server (no FFmpeg, empty render queue), runs the related tests before and after
and rolls back if the change breaks a test that passed before.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

ROOT = Path('/root/ALLIANCE-DARK/backend')
PATCHED = ['services/ranking_service.py', 'routes/forge_5050.py', 'services/teleprompter_service.py']
NEW = ['tests/test_member_storage_modules.py']
TEST_PATTERNS = ['test_member_storage*.py', 'test_ranking*.py', 'test_teleprompter*.py', 'test_forge5050*.py',
                 'test_forge_5050*.py', 'test_workspace_*.py']


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def http(path):
    try:
        with urllib.request.urlopen('http://127.0.0.1:9000' + path, timeout=10) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def healthy():
    for _ in range(45):
        try:
            code, body = http('/api/status')
            if code == 200 and json.loads(body).get('status') == 'operational':
                return
        except (OSError, ValueError):
            pass
        time.sleep(1)
    raise RuntimeError('A API nao voltou a responder apos o reinicio')


def settings():
    sys.path.insert(0, str(ROOT))
    os.chdir(ROOT)
    from config import settings as loaded
    return loaded


def test_names():
    names = set()
    for pattern in TEST_PATTERNS:
        names.update('tests.' + path.stem for path in (ROOT / 'tests').glob(pattern))
    return sorted(names)


def run_tests(names):
    result = subprocess.run([str(ROOT / 'venv/bin/python'), '-m', 'unittest', *names], cwd=ROOT,
                            env={**os.environ, 'PYTHONPATH': str(ROOT)}, capture_output=True, text=True, timeout=1500)
    failing = {line.split(':', 1)[1].strip() for line in result.stderr.splitlines() if line.startswith(('FAIL:', 'ERROR:'))}
    if result.returncode != 0 and not failing:
        failing = {'execucao dos testes'}
    return failing, result.stderr[-3000:]


def idle(redis):
    if subprocess.run(['pgrep', '-x', 'ffmpeg'], capture_output=True).returncode == 0:
        raise RuntimeError('Ha video sendo processado agora. Nada foi alterado; tente daqui a pouco.')
    from rq import Queue, Worker
    queue = Queue(os.getenv('HFNEW_FORGE_RENDER_QUEUE') or 'hfnew-forge-renders', connection=redis)
    busy = any(str(getattr(worker.get_state(), 'value', worker.get_state())).lower() == 'busy'
               for worker in Worker.all(connection=redis))
    if queue.count or busy:
        raise RuntimeError('Ha render na fila (Ranking/Forge). Nada foi alterado; tente quando a fila esvaziar.')


def main():
    stage = Path(__file__).resolve().parent
    manifest = json.loads((stage / 'manifest.json').read_text(encoding='utf-8'))
    if sorted(manifest['files']) != sorted(PATCHED + NEW):
        raise RuntimeError('Pacote incompleto')
    for name, digest in manifest['files'].items():
        if sha(stage / 'backend' / name) != digest:
            raise RuntimeError('Pacote invalido: ' + name)
    for name in PATCHED:
        if sha(ROOT / name) not in {manifest['baseline'][name], manifest['files'][name]}:
            raise RuntimeError(f'O arquivo {name} do servidor mudou desde o diagnostico. Nada foi alterado.')
    for name in NEW:
        if (ROOT / name).exists() and sha(ROOT / name) != manifest['files'][name]:
            raise RuntimeError(f'Ja existe um arquivo diferente em {name}. Nada foi alterado.')
    if not (ROOT / 'services/member_storage.py').is_file():
        raise RuntimeError('A separacao do Forge Max 3.0 / TOP 10 precisa estar instalada antes. Nada foi alterado.')
    config = settings()
    config_file = Path(config.STORAGE_DIR).expanduser().resolve() / 'identity' / 'member_storage.json'
    try:
        saved = json.loads(config_file.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        saved = {}
    if not saved.get('primary_email') or not saved.get('enabled', True):
        raise RuntimeError('A separacao por pessoa esta desligada. Nada foi alterado.')
    print('PACOTE=OK e VERSAO_DO_SERVIDOR=CONHECIDA', flush=True)
    print('DONO_PRINCIPAL=' + saved['primary_email'] + ' (o mesmo escolhido antes)', flush=True)

    from redis import Redis
    redis = Redis.from_url(os.getenv('HFNEW_REDIS_URL', 'redis://127.0.0.1:6379/0'), socket_timeout=3)
    capacity = redis.lock('hfnew:render:capacity', timeout=900)
    if not capacity.acquire(blocking=True, blocking_timeout=60):
        raise RuntimeError('Ha render em uso. Nada foi alterado; tente daqui a pouco.')
    backup = Path('/root') / ('separar-equipe-2-backup-' + datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S'))
    originals = {}
    restarted = False
    try:
        idle(redis)
        tests = test_names()
        print(f'Rodando {len(tests)} grupos de testes ANTES da mudanca...', flush=True)
        before, _ = run_tests(tests)
        if before:
            print('Testes que JA falhavam antes (nao bloqueiam):\n  ' + '\n  '.join(sorted(before)), flush=True)
        backup.mkdir(parents=True)
        for name in PATCHED + NEW:
            originals[name] = (ROOT / name).is_file()
            if originals[name]:
                saved_copy = backup / name
                saved_copy.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / name, saved_copy)
        print('BACKUP=' + str(backup), flush=True)
        for name in PATCHED + NEW:
            target = ROOT / name
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_suffix(target.suffix + '.team2-tmp')
            shutil.copy2(stage / 'backend' / name, temporary)
            os.replace(temporary, target)
            compile(target.read_text(encoding='utf-8-sig'), str(target), 'exec')
        tests = test_names()
        print(f'Rodando {len(tests)} grupos de testes DEPOIS da mudanca...', flush=True)
        after, tail = run_tests(tests)
        new_failures = sorted(after - before)
        if new_failures:
            print(tail, flush=True)
            raise RuntimeError('A mudanca quebrou testes que passavam antes: ' + '; '.join(new_failures[:8]))
        print(f'TESTES: nenhuma falha nova ({len(after)} ja existentes antes, sem relacao).', flush=True)
        idle(redis)
        subprocess.run(['systemctl', 'restart', 'hfnew-api'], check=True)
        restarted = True
        healthy()
        for path in ['/api/forge5050/projects', '/api/teleprompter/scripts']:
            if http(path)[0] != 401:
                raise RuntimeError('Falha na protecao de login: ' + path)
        print('SEPARADOS_AGORA=Ranking Multimidia, Forge 50/50, Teleprompter', flush=True)
        print('JA_ERA_SEPARADO=Baixar em Massa', flush=True)
        print('API=OK\nSEPARAR_EQUIPE_2_DEPLOY=OK', flush=True)
    except Exception:
        for name, existed in originals.items():
            if existed:
                shutil.copy2(backup / name, ROOT / name)
            else:
                (ROOT / name).unlink(missing_ok=True)
        if restarted:
            subprocess.run(['systemctl', 'restart', 'hfnew-api'], check=False)
            healthy()
        print('ROLLBACK=concluido (tudo voltou como estava)\nBACKUP=' + str(backup), flush=True)
        raise
    finally:
        try:
            capacity.release()
        except Exception:
            pass


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print('\n' + '=' * 60 + '\nMOTIVO DA FALHA:\n' + str(error) + '\n' + '=' * 60, flush=True)
        sys.exit(1)
