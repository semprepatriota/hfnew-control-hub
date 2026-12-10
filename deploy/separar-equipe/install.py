"""Separate Forge Max 3.0 videos and TOP 10 projects per team member.

- Asks which e-mail is the primary owner (keeps every existing video/project).
- Other e-mails of the internal workspace get private folders from now on.
- Replaces 3 files only if they are exactly the versions read by the
  diagnostic, adds services/member_storage.py and its test, waits for an idle
  server, backs up, runs every Forge Max / TOP 10 / workspace test on the VPS,
  restarts the API and rolls everything back on any failure.
- To undo later: python install.py --desativar  (everything goes back to shared).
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
PATCHED = ['services/forge_max/extractor_service.py', 'services/top10_service.py', 'services/top10_forge_max_bridge.py',
           'tests/test_forge_max_scene_cuts.py']
NEW = ['services/member_storage.py', 'tests/test_member_storage.py']
TESTS = ['tests.test_member_storage', 'tests.test_top10', 'tests.test_forge_max_extractor',
         'tests.test_forge_max_scene_motion_guard', 'tests.test_forge_max_archive_stream',
         'tests.test_forge_max_cut_precision', 'tests.test_forge_max_scene_cuts',
         'tests.test_workspace_storage', 'tests.test_workspace_module_paths', 'tests.test_workspace_auth']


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


def run_tests(names):
    """Return (set of failing test ids, stderr tail)."""
    result = subprocess.run([str(ROOT / 'venv/bin/python'), '-m', 'unittest', *names], cwd=ROOT,
                            env={**os.environ, 'PYTHONPATH': str(ROOT), 'TOP10_SKIP_MEDIA_TEST': '1'},
                            capture_output=True, text=True, timeout=1500)
    failing = {line.split(':', 1)[1].strip() for line in result.stderr.splitlines() if line.startswith(('FAIL:', 'ERROR:'))}
    if result.returncode != 0 and not failing:
        failing = {'execucao dos testes'}
    return failing, result.stderr[-3000:]


def settings():
    sys.path.insert(0, str(ROOT))
    os.chdir(ROOT)
    from config import settings as loaded
    return loaded


def storage_dir(config):
    return Path(config.STORAGE_DIR).expanduser().resolve()


def config_file(config):
    return storage_dir(config) / 'identity' / 'member_storage.json'


def internal_emails(config):
    norm = lambda value: (value or '').strip().lower()
    guests = {norm(e) for e in getattr(config, 'GUEST_USERS', []) or [] if norm(e)}
    ordered = []
    for email in list(getattr(config, 'OWNER_USERS', []) or []) + list(getattr(config, 'AUTHORIZED_USERS', []) or []):
        email = norm(email)
        if email and email not in guests and email not in ordered:
            ordered.append(email)
    return ordered


def choose_primary(config):
    emails = internal_emails(config)
    if not emails:
        raise RuntimeError('Nenhum e-mail do workspace interno encontrado na configuracao.')
    current = config_file(config)
    if current.is_file():
        saved = json.loads(current.read_text(encoding='utf-8')).get('primary_email', '')
        if saved in emails:
            print(f'\nDono principal ja configurado: {saved}', flush=True)
            return saved
    print('\nE-mails da sua equipe (workspace interno):', flush=True)
    for index, email in enumerate(emails, start=1):
        print(f'  {index}. {email}', flush=True)
    print('\nO DONO PRINCIPAL continua com TODOS os videos e projetos atuais.', flush=True)
    print('Cada outro e-mail passa a ter uma area propria, vazia no comeco.', flush=True)
    for _ in range(3):
        print(f'>>> Digite o NUMERO do SEU e-mail (1 a {len(emails)}) e aperte Enter:', flush=True)
        answer = input('').strip()
        if answer.isdigit() and 1 <= int(answer) <= len(emails):
            chosen = emails[int(answer) - 1]
            print(f'>>> Confirmar {chosen} como DONO PRINCIPAL? Digite S e aperte Enter:', flush=True)
            confirm = input('').strip().lower()
            if confirm in {'s', 'sim'}:
                return chosen
        print('Resposta nao reconhecida.', flush=True)
    raise RuntimeError('Dono principal nao confirmado. Nada foi alterado.')


def idle(config):
    if subprocess.run(['pgrep', '-x', 'ffmpeg'], capture_output=True).returncode == 0:
        raise RuntimeError('Ha video sendo processado agora. Nada foi alterado; tente daqui a pouco.')
    if subprocess.run(['pgrep', '-f', '[s]ervices/forge_max/scene_detector.py'], capture_output=True).returncode == 0:
        raise RuntimeError('Ha deteccao de cenas em andamento. Aguarde terminar.')
    base = storage_dir(config)
    for manifest in list(base.glob('forge_max_extractor/**/video.json')) + list(base.glob('users/*/forge_max_extractor/**/video.json')):
        data = json.loads(manifest.read_text())
        if data.get('status') == 'preparing' or data.get('analysis_status') == 'running' \
                or any(clip.get('status') == 'extracting' for clip in data.get('clips', [])):
            raise RuntimeError('Ha tarefa do Forge Max em andamento. Aguarde terminar.')
    for job in list(base.glob('top10/**/jobs/*.json')) + list(base.glob('users/*/top10/**/jobs/*.json')):
        try:
            status = json.loads(job.read_text()).get('status')
        except ValueError:
            continue
        if status in {'queued', 'running', 'cancelling'}:
            raise RuntimeError('Ha exportacao do TOP 10 em andamento. Aguarde terminar.')


def disable(config):
    path = config_file(config)
    if not path.is_file():
        print('A separacao ja estava desligada.', flush=True)
        return
    data = json.loads(path.read_text(encoding='utf-8'))
    data['enabled'] = False
    path.write_text(json.dumps(data, indent=2), encoding='utf-8')
    subprocess.run(['systemctl', 'restart', 'hfnew-api'], check=True)
    healthy()
    print('SEPARACAO=DESLIGADA (todos voltam a ver a pasta compartilhada; nada foi apagado)', flush=True)


def main():
    stage = Path(__file__).resolve().parent
    manifest = json.loads((stage / 'manifest.json').read_text(encoding='utf-8'))
    if sorted(manifest['files']) != sorted(PATCHED + NEW):
        raise RuntimeError('Pacote incompleto')
    for name, digest in manifest['files'].items():
        if sha(stage / 'backend' / name) != digest:
            raise RuntimeError('Pacote invalido: ' + name)
    for name in PATCHED:
        live = sha(ROOT / name)
        if live not in {manifest['baseline'][name], manifest['files'][name]}:
            raise RuntimeError(f'O arquivo {name} do servidor mudou desde o diagnostico. Nada foi alterado.')
    for name in NEW:
        if (ROOT / name).exists() and sha(ROOT / name) != manifest['files'][name]:
            raise RuntimeError(f'Ja existe um arquivo diferente em {name}. Nada foi alterado.')
    print('PACOTE=OK e VERSAO_DO_SERVIDOR=CONHECIDA', flush=True)

    config = settings()
    primary = choose_primary(config)
    team = [email for email in internal_emails(config) if email != primary]

    from redis import Redis
    redis = Redis.from_url(os.getenv('HFNEW_REDIS_URL', 'redis://127.0.0.1:6379/0'), socket_timeout=3)
    capacity = redis.lock('hfnew:render:capacity', timeout=900)
    if not capacity.acquire(blocking=True, blocking_timeout=60):
        raise RuntimeError('Ha render em uso. Nada foi alterado; tente daqui a pouco.')
    backup = Path('/root') / ('separar-equipe-backup-' + datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S'))
    originals = {}
    target_config = config_file(config)
    config_existed = target_config.is_file()
    restarted = False
    try:
        idle(config)
        tests = [name for name in TESTS if (ROOT / (name.replace('.', '/') + '.py')).is_file()]
        print(f'Rodando {len(tests)} grupos de testes ANTES da mudanca (1 a 2 minutos)...', flush=True)
        before, _ = run_tests(tests)
        if before:
            print('Testes que JA falhavam antes (nao bloqueiam):\n  ' + '\n  '.join(sorted(before)), flush=True)
        backup.mkdir(parents=True)
        for name in PATCHED + NEW:
            originals[name] = (ROOT / name).is_file()
            if originals[name]:
                saved = backup / name
                saved.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / name, saved)
        if config_existed:
            shutil.copy2(target_config, backup / 'member_storage.json')
        print('BACKUP=' + str(backup), flush=True)
        for name in PATCHED + NEW:
            target = ROOT / name
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_suffix(target.suffix + '.team-tmp')
            shutil.copy2(stage / 'backend' / name, temporary)
            os.replace(temporary, target)
            compile(target.read_text(encoding='utf-8-sig'), str(target), 'exec')
        tests = [name for name in TESTS if (ROOT / (name.replace('.', '/') + '.py')).is_file()]
        print(f'Rodando {len(tests)} grupos de testes DEPOIS da mudanca (1 a 2 minutos)...', flush=True)
        after, tail = run_tests(tests)
        new_failures = sorted(after - before)
        if new_failures:
            print(tail, flush=True)
            raise RuntimeError('A mudanca quebrou testes que passavam antes: ' + '; '.join(new_failures[:8]))
        print(f'TESTES: nenhuma falha nova ({len(after)} ja existentes antes, sem relacao).', flush=True)
        target_config.parent.mkdir(parents=True, exist_ok=True)
        target_config.write_text(json.dumps({'primary_email': primary, 'enabled': True,
                                             'configured_at': datetime.now(timezone.utc).isoformat()}, indent=2), encoding='utf-8')
        idle(config)
        subprocess.run(['systemctl', 'restart', 'hfnew-api'], check=True)
        restarted = True
        healthy()
        for path in ['/api/forge-max/extractor/videos', '/api/top10/projects']:
            if http(path)[0] != 401:
                raise RuntimeError('Falha na protecao de login: ' + path)
        print('\nDONO_PRINCIPAL=' + primary + ' (continua com todos os videos e projetos atuais)', flush=True)
        for email in team:
            print('AREA_PROPRIA=' + email, flush=True)
        print('TESTES=OK\nAPI=OK\nSEPARAR_EQUIPE_DEPLOY=OK', flush=True)
    except Exception:
        for name, existed in originals.items():
            if existed:
                shutil.copy2(backup / name, ROOT / name)
            else:
                (ROOT / name).unlink(missing_ok=True)
        if config_existed:
            shutil.copy2(backup / 'member_storage.json', target_config)
        else:
            target_config.unlink(missing_ok=True)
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
        if len(sys.argv) > 1 and sys.argv[1] == '--desativar':
            disable(settings())
        else:
            main()
    except Exception as error:
        print('\n' + '=' * 60 + '\nMOTIVO DA FALHA:\n' + str(error) + '\n' + '=' * 60, flush=True)
        sys.exit(1)
