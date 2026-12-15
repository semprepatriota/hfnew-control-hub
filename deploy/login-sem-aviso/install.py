"""HUB login without Google's "unverified app" screen.

The daily login (flow 'dashboard') only reads e-mail/name/photo, yet it asked
Google for the YouTube scopes, which shows the unverified-app warning every
day. Now the login asks only for openid/email/profile; connecting a YouTube
channel (flow 'youtube_connection') keeps the YouTube scopes, so publishing is
unchanged. Replaces utils/oauth.py only if it matches the diagnostic version,
runs auth tests before/after, restarts the API, checks the live login link and
rolls back on any failure.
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
PATCHED = ['utils/oauth.py']
NEW = ['tests/test_login_scopes.py']
TEST_PATTERNS = ['test_login_scopes.py', 'test_workspace_*.py', 'test_*auth*.py', 'test_*oauth*.py']


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def content_sha(path):
    """Hash of the text as the diagnostic saw it: no BOM, Unix line endings."""
    text = Path(path).read_bytes().decode('utf-8-sig').replace('\r\n', '\n').replace('\r', '\n')
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def describe(path):
    raw = Path(path).read_bytes()
    bom = 'sim' if raw.startswith(b'\xef\xbb\xbf') else 'nao'
    crlf = raw.count(b'\r\n')
    return f"{len(raw)} bytes, BOM={bom}, CRLF={crlf}"


def http(path, follow=True):
    opener = urllib.request.build_opener() if follow else urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open('http://127.0.0.1:9000' + path, timeout=10) as response:
            return response.status, response.read(), dict(response.headers)
    except urllib.error.HTTPError as error:
        return error.code, error.read(), dict(error.headers or {})


def healthy():
    for _ in range(45):
        try:
            code, body, _ = http('/api/status')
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
    if not names:
        return set(), ''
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
        live = ROOT / name
        if content_sha(live) not in {manifest['baseline'][name], manifest['files'][name]}:
            raise RuntimeError(f'O conteudo de {name} no servidor e diferente do diagnostico ({describe(live)}). Nada foi alterado.')
        print(f'{name}: conteudo igual ao diagnostico ({describe(live)})', flush=True)
    for name in NEW:
        if (ROOT / name).exists() and sha(ROOT / name) != manifest['files'][name]:
            raise RuntimeError(f'Ja existe um arquivo diferente em {name}. Nada foi alterado.')
    settings()
    print('PACOTE=OK e VERSAO_DO_SERVIDOR=CONHECIDA', flush=True)

    from redis import Redis
    redis = Redis.from_url(os.getenv('HFNEW_REDIS_URL', 'redis://127.0.0.1:6379/0'), socket_timeout=3)
    capacity = redis.lock('hfnew:render:capacity', timeout=900)
    if not capacity.acquire(blocking=True, blocking_timeout=60):
        raise RuntimeError('Ha render em uso. Nada foi alterado; tente daqui a pouco.')
    backup = Path('/root') / ('login-sem-aviso-backup-' + datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S'))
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
            temporary = target.with_suffix(target.suffix + '.login-tmp')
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
        for path in ['/api/forge5050/projects', '/api/top10/projects']:
            if http(path)[0] != 401:
                raise RuntimeError('Falha na protecao de login: ' + path)
        code, _, headers = http('/api/auth/google/login', follow=False)
        location = headers.get('location') or headers.get('Location') or ''
        if code not in (302, 303, 307) or 'accounts.google.com' not in location:
            raise RuntimeError('O botao de login nao esta levando ao Google como antes.')
        from urllib.parse import parse_qs, urlsplit
        scopes = parse_qs(urlsplit(location).query).get('scope', [''])[0].split()
        if sorted(scopes) != ['email', 'openid', 'profile']:
            raise RuntimeError('O login ainda pede permissoes extras: ' + ' '.join(scopes))
        print('LOGIN_PEDE_SO=' + ' '.join(scopes), flush=True)
        print('CONECTAR_CANAL_YOUTUBE=inalterado (continua pedindo as permissoes do YouTube)', flush=True)
        print('API=OK\nLOGIN_SEM_AVISO_DEPLOY=OK', flush=True)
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
