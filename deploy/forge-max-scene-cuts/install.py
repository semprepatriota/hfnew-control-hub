"""Forge Max 3.0: scenes are cut on their own frames only.

Replaces the scene detector and the extractor (no other module is touched):
- short shots are no longer glued to the next scene;
- long videos are no longer grouped two-by-two above 600 scenes;
- dissolve/fade frames are removed from both neighbouring scenes;
- dark hard cuts are refined to the exact frame.

Only applies when the live files are a known version, the Forge is idle, and
every Forge Max test passes on the VPS. Any failure restores the backup.
"""
import difflib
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
FILES = ['services/forge_max/extractor_service.py', 'services/forge_max/scene_detector.py',
         'tests/test_forge_max_scene_cuts.py']
# Live versions this package may replace: the audited precision release and its baseline.
KNOWN_EXTRACTOR = {
    '4fbac6015dab052e53131d41c81b69c241548cf35528da0dd000410c306f0704',
    '1d43e3aeaab798c071b0b504c6153483a36cd1f1bd958549bdd43b06b92ee1f2',
}
KNOWN_DETECTOR = {
    '6d30991c82acea83ec66cc5a0f57498370e7f50a3dc735a098e12c4bc2bbaf27',
    'dcbae0cc24b56297bb0ab890dcb8b48b1e9da6f5aaa259e75a56133c952827c0',
}
PROTECTED = ['main.py', 'config.py', 'routes/forge.py', 'routes/forge2.py', 'routes/forge_5050.py',
             'routes/forge_max.py', 'routes/resumable_uploads.py', 'routes/top10.py', 'routes/teleprompter.py',
             'services/top10_service.py', 'services/forge_max/archive_service.py',
             'services/render_coordinator.py', 'services/forge_render_queue.py']
TESTS = ['tests.test_forge_max_extractor', 'tests.test_forge_max_scene_motion_guard',
         'tests.test_forge_max_archive_stream', 'tests.test_forge_max_cut_precision', 'tests.test_forge_max_scene_cuts']


def sha(path):
    digest = hashlib.sha256()
    with path.open('rb') as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def api(path):
    try:
        with urllib.request.urlopen('http://127.0.0.1:9000' + path, timeout=5) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def healthy():
    for _ in range(45):
        try:
            code, body = api('/api/status')
            if code == 200 and json.loads(body).get('status') == 'operational':
                return
        except (OSError, ValueError):
            pass
        time.sleep(1)
    raise RuntimeError('API nao voltou ao estado saudavel')


def idle():
    if subprocess.run(['pgrep', '-x', 'ffmpeg'], capture_output=True).returncode == 0:
        raise RuntimeError('Existe FFmpeg em uso. Aguarde a producao terminar; nada sera interrompido.')
    if subprocess.run(['pgrep', '-f', '[s]ervices/forge_max/scene_detector.py'], capture_output=True).returncode == 0:
        raise RuntimeError('Existe analise de cenas em andamento. Aguarde terminar.')
    code, body = api('/api/status')
    system = json.loads(body).get('render_system', {}) if code == 200 else {}
    if code != 200 or system.get('active_count', 0) or system.get('waiting_count', 0):
        raise RuntimeError('API ocupada ou com render em fila. Instalacao adiada.')
    storage = ROOT.parent / 'storage'
    folders = [storage / 'forge_max_extractor/videos', *storage.glob('users/*/forge_max_extractor/videos')]
    for folder in folders:
        for path in folder.glob('extractor_*/video.json'):
            data = json.loads(path.read_text())
            if data.get('status') == 'preparing' or data.get('analysis_status') == 'running' \
                    or data.get('thumbnail_status') == 'running' \
                    or any(clip.get('status') == 'extracting' for clip in data.get('clips', [])):
                raise RuntimeError('Existe tarefa ativa ou em fila no Forge Max. Aguarde terminar.')


def main():
    stage = Path(__file__).resolve().parent
    manifest = json.loads((stage / 'manifest.json').read_text(encoding='utf-8'))
    if sorted(manifest) != sorted(FILES):
        raise RuntimeError('Manifesto do pacote nao confere')
    for name, digest in manifest.items():
        path = (stage / 'backend' / name).resolve()
        if not path.is_relative_to((stage / 'backend').resolve()) or sha(path) != digest:
            raise RuntimeError('Pacote invalido: ' + name)
    extractor = ROOT / 'services/forge_max/extractor_service.py'
    detector = ROOT / 'services/forge_max/scene_detector.py'
    unknown = []
    if sha(extractor) not in KNOWN_EXTRACTOR | {manifest[FILES[0]]}:
        unknown.append((extractor, stage / 'backend/reference/extractor_service.precision.py'))
    if sha(detector) not in KNOWN_DETECTOR | {manifest[FILES[1]]}:
        unknown.append((detector, stage / 'backend/reference/scene_detector.precision.py'))
    if unknown:
        # Show what changed on the server so the fix can be adapted; nothing is written.
        for live, reference in unknown:
            print(f'\n----- DIFERENCAS em {live.name} (servidor x versao conhecida) -----', flush=True)
            if reference.is_file():
                diff = list(difflib.unified_diff(reference.read_text(encoding='utf-8').splitlines(),
                                                 live.read_text(encoding='utf-8-sig').splitlines(),
                                                 'conhecida', 'servidor', lineterm='', n=2))
                print('\n'.join(diff[:400]) + ('\n... (cortado)' if len(diff) > 400 else ''), flush=True)
        raise RuntimeError('O Forge Max no servidor e uma versao diferente da esperada. Nenhum arquivo foi '
                           'substituido. Envie o arquivo forge-max-resultado.txt da Area de Trabalho.')
    if shutil.disk_usage(ROOT).free < 256 * 1024 ** 2:
        raise RuntimeError('Espaco livre abaixo da reserva segura.')
    print('VERSAO_ATUAL=CONHECIDA', flush=True)
    protected = {name: sha(ROOT / name) for name in PROTECTED if (ROOT / name).is_file()}
    tests = [name for name in TESTS if (ROOT / (name.replace('.', '/') + '.py')).is_file() or name.endswith('scene_cuts')]

    from redis import Redis
    redis = Redis.from_url(os.getenv('HFNEW_REDIS_URL', 'redis://127.0.0.1:6379/0'), socket_timeout=3)
    capacity = redis.lock('hfnew:render:capacity', timeout=900)
    if not capacity.acquire(blocking=True, blocking_timeout=10):
        raise RuntimeError('Existe render em uso. Nenhuma alteracao aplicada.')
    backup = Path('/root') / ('forge-max-scene-cuts-backup-' + datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S'))
    originals = {}
    restarted = False
    try:
        idle()
        backup.mkdir(parents=True, exist_ok=True)
        for name in FILES:
            path = ROOT / name
            originals[name] = path.is_file()
            if path.is_file():
                saved = backup / name
                saved.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, saved)
        print('BACKUP=' + str(backup), flush=True)
        for name in FILES:
            path = ROOT / name
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(path.suffix + '.scenecuts-tmp')
            shutil.copy2(stage / 'backend' / name, temporary)
            os.replace(temporary, path)
            compile(path.read_text(encoding='utf-8-sig'), str(path), 'exec')
        print('Rodando os testes do Forge Max na VPS (cerca de 1 minuto)...', flush=True)
        environment = {**os.environ, 'PYTHONPATH': str(ROOT)}
        result = subprocess.run([str(ROOT / 'venv/bin/python'), '-m', 'unittest', *tests],
                                cwd=ROOT, env=environment, capture_output=True, text=True, timeout=900)
        print(result.stderr[-6000:], flush=True)
        if result.returncode != 0:
            failed = [line for line in result.stderr.splitlines() if line.startswith(('FAIL:', 'ERROR:'))]
            raise RuntimeError('Teste do Forge Max falhou na VPS: ' + ('; '.join(failed[:8]) or result.stderr[-800:]))
        if any(sha(ROOT / name) != digest for name, digest in manifest.items()):
            raise RuntimeError('Os arquivos publicados mudaram durante a validacao.')
        if any(sha(ROOT / name) != digest for name, digest in protected.items()):
            raise RuntimeError('Arquivo de outro modulo alterado.')
        idle()
        subprocess.run(['systemctl', 'restart', 'hfnew-api'], check=True)
        restarted = True
        healthy()
        for path in ['/api/forge-max/extractor/health', '/api/forge5050/health', '/api/top10/projects']:
            if api(path)[0] != 401:
                raise RuntimeError('Falha na protecao de autenticacao: ' + path)
        if subprocess.check_output(['systemctl', 'is-active', 'hfnew-api'], text=True).strip() != 'active':
            raise RuntimeError('API inativa.')
        print('TESTES=OK\nAPI=OK\nOUTROS_MODULOS=INALTERADOS\nFORGE_MAX_CENAS_DEPLOY=OK', flush=True)
    except Exception:
        for name, existed in originals.items():
            if existed:
                shutil.copy2(backup / name, ROOT / name)
            else:
                (ROOT / name).unlink(missing_ok=True)
        if restarted:
            subprocess.run(['systemctl', 'restart', 'hfnew-api'], check=False)
            healthy()
        print('ROLLBACK=concluido\nBACKUP=' + str(backup), flush=True)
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
