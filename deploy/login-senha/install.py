"""HUB sign-in with e-mail and password (first step to leave Google Cloud).

Adds /api/auth/password/* (login, my password, team passwords). Google sign-in
keeps working unchanged. New files only, plus two lines in main.py that
register the new router right after the existing auth router. Runs tests
before/after, restarts the API, checks the live routes and rolls back on any
failure.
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
NEW = ['services/password_store.py', 'routes/password_auth.py', 'tests/test_password_auth.py']
MAIN = 'main.py'
MARKER = 'app.include_router(auth.router)'
ADDED = ['from routes import password_auth', 'app.include_router(password_auth.router)']
TEST_PATTERNS = ['test_password_auth.py', 'test_login_scopes.py', 'test_workspace_*.py', 'test_*auth*.py', 'test_*oauth*.py']


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def http(path, body=None, follow=True):
    opener = urllib.request.build_opener() if follow else urllib.request.build_opener(_NoRedirect)
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request('http://127.0.0.1:9000' + path, data=data,
                                     headers={'Content-Type': 'application/json'} if data else {})
    try:
        with opener.open(request, timeout=15) as response:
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


def patched_main(text):
    """main.py with the password router registered after the auth router.
    Keeps the file's own line endings; returns None if already registered."""
    if ADDED[1] in text:
        return None
    newline = '\r\n' if '\r\n' in text else '\n'
    lines = text.split(newline)
    hits = [index for index, line in enumerate(lines) if line.strip() == MARKER]
    if len(hits) != 1:
        raise RuntimeError(f'main.py: esperava 1 linha "{MARKER}", achei {len(hits)}. Nada foi alterado.')
    index = hits[0]
    indent = lines[index][:len(lines[index]) - len(lines[index].lstrip())]
    lines[index + 1:index + 1] = [indent + line for line in ADDED]
    return newline.join(lines)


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
    if sorted(manifest['files']) != sorted(NEW):
        raise RuntimeError('Pacote incompleto')
    for name, digest in manifest['files'].items():
        if sha(stage / 'backend' / name) != digest:
            raise RuntimeError('Pacote invalido: ' + name)
    for name in NEW:
        if (ROOT / name).exists() and sha(ROOT / name) != manifest['files'][name]:
            raise RuntimeError(f'Ja existe um arquivo diferente em {name}. Nada foi alterado.')
    main_text = (ROOT / MAIN).read_bytes().decode('utf-8')
    new_main = patched_main(main_text)
    if new_main is not None:
        compile(new_main, str(ROOT / MAIN), 'exec')
    loaded = settings()
    print('PACOTE=OK e main.py=PRONTO_PARA_REGISTRAR', flush=True)

    from redis import Redis
    redis = Redis.from_url(os.getenv('HFNEW_REDIS_URL', 'redis://127.0.0.1:6379/0'), socket_timeout=3)
    capacity = redis.lock('hfnew:render:capacity', timeout=900)
    if not capacity.acquire(blocking=True, blocking_timeout=60):
        raise RuntimeError('Ha render em uso. Nada foi alterado; tente daqui a pouco.')
    backup = Path('/root') / ('login-senha-backup-' + datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S'))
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
        for name in NEW + [MAIN]:
            originals[name] = (ROOT / name).is_file()
            if originals[name]:
                saved_copy = backup / name
                saved_copy.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / name, saved_copy)
        print('BACKUP=' + str(backup), flush=True)
        for name in NEW:
            target = ROOT / name
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_suffix(target.suffix + '.login-tmp')
            shutil.copy2(stage / 'backend' / name, temporary)
            os.replace(temporary, target)
            compile(target.read_text(encoding='utf-8-sig'), str(target), 'exec')
        if new_main is not None:
            temporary = ROOT / (MAIN + '.login-tmp')
            temporary.write_bytes(new_main.encode('utf-8'))
            shutil.copymode(ROOT / MAIN, temporary)
            os.replace(temporary, ROOT / MAIN)
            print('main.py: rota de senha registrada', flush=True)
        else:
            print('main.py: rota de senha ja estava registrada', flush=True)
        tests = test_names()
        print(f'Rodando {len(tests)} grupos de testes DEPOIS da mudanca...', flush=True)
        after, tail = run_tests(tests)
        new_failures = sorted(after - before)
        if new_failures:
            print(tail, flush=True)
            raise RuntimeError('A mudanca quebrou testes: ' + '; '.join(new_failures[:8]))
        print(f'TESTES: nenhuma falha nova ({len(after)} ja existentes antes, sem relacao).', flush=True)
        own, tail = run_tests(['tests.test_password_auth'])
        if own:
            print(tail, flush=True)
            raise RuntimeError('Os testes do login por senha falharam: ' + '; '.join(sorted(own)[:8]))
        print('TESTES_DO_LOGIN_POR_SENHA=OK', flush=True)
        idle(redis)
        subprocess.run(['systemctl', 'restart', 'hfnew-api'], check=True)
        restarted = True
        healthy()
        for path in ['/api/forge5050/projects', '/api/top10/projects', '/api/auth/password/me', '/api/auth/password/team']:
            if http(path)[0] != 401:
                raise RuntimeError('Falha na protecao de login: ' + path)
        code, _, _ = http('/api/auth/password/login', {'email': 'verificacao@instalador.invalid', 'password': 'nao-existe-123'})
        if code != 401:
            raise RuntimeError(f'A rota de login por senha nao respondeu como esperado (HTTP {code}).')
        print('LOGIN_POR_SENHA=ativo (senha errada recusada com 401)', flush=True)
        code, _, headers = http('/api/auth/google/login', follow=False)
        location = headers.get('location') or headers.get('Location') or ''
        if code not in (302, 303, 307) or 'accounts.google.com' not in location:
            raise RuntimeError('O login com Google deixou de funcionar.')
        print('LOGIN_COM_GOOGLE=continua funcionando', flush=True)
        try:
            from services.member_storage import primary_email
            admin = 'configurado' if primary_email() else 'NAO configurado'
        except Exception:
            admin = 'NAO configurado'
        print('ADMIN_DAS_SENHAS=' + admin + ' (o dono principal do HUB)', flush=True)
        print('E-MAILS_AUTORIZADOS=' + str(len(getattr(loaded, 'AUTHORIZED_USERS', []) or [])), flush=True)
        print('API=OK\nLOGIN_SENHA_DEPLOY=OK', flush=True)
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
