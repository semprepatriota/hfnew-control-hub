"""TOP 10: add the 'Espacial Vol 2' counter model (10 to 1). Additive only.

Copies assets/top10/counters/space_vol2/01..10.mp4 and adds one entry to the
live counters manifest.json; every existing model and file is left untouched.
The API is restarted (models are read at start-up) only when no render is
running. Any failure restores the manifest and removes the new folder.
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
COUNTERS = ROOT / 'assets/top10/counters'
MODEL = 'space_vol2'
ENTRY = {'label': 'Espacial Vol 2', 'frames': 30, 'frames_by_rank': {str(rank): 48 for rank in range(10, 0, -1)}}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def http(path, headers=None):
    request = urllib.request.Request('http://127.0.0.1:9000' + path, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


def healthy():
    for _ in range(45):
        try:
            code, body = http('/api/status')
            if code == 200 and json.loads(body).get('status') == 'operational':
                return json.loads(body)
        except (OSError, ValueError):
            pass
        time.sleep(1)
    raise RuntimeError('A API nao voltou a responder apos o reinicio')


def probe(path):
    data = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-show_streams', '-of', 'json', str(path)], timeout=60))
    return data['streams']


def main():
    stage = Path(__file__).resolve().parent
    manifest = json.loads((stage / 'manifest.json').read_text(encoding='utf-8'))
    expected = {f'{MODEL}/{rank:02d}.mp4' for rank in range(1, 11)}
    if set(manifest) != expected:
        raise RuntimeError('Pacote incompleto: precisa dos dez contadores de 10 a 1')
    for name, digest in manifest.items():
        path = stage / 'counters' / name
        if sha(path) != digest:
            raise RuntimeError('Pacote invalido: ' + name)
        streams = probe(path)
        video = next(s for s in streams if s['codec_type'] == 'video')
        if (video['width'], video['height'], video['pix_fmt'], int(video['nb_frames'])) != (1080, 1920, 'yuv420p', 48) \
                or not any(s['codec_type'] == 'audio' and s['codec_name'] == 'aac' for s in streams):
            raise RuntimeError('Contador fora do padrao do TOP 10: ' + name)
    print('PACOTE=OK (10 contadores, 1080x1920, 48 quadros, com audio)', flush=True)

    live_path = COUNTERS / 'manifest.json'
    live = json.loads(live_path.read_text(encoding='utf-8'))
    target_dir = COUNTERS / MODEL
    already = MODEL in live['models'] and target_dir.is_dir() and all(
        (COUNTERS / name).is_file() and sha(COUNTERS / name) == digest for name, digest in manifest.items())
    if already:
        print('O modelo Espacial Vol 2 ja estava instalado e identico.\nTOP10_ESPACIAL_VOL2_DEPLOY=OK', flush=True)
        return
    if MODEL in live['models'] or target_dir.exists():
        raise RuntimeError('Ja existe outro conteudo com o nome space_vol2. Nada foi alterado.')
    others = {str(p): sha(p) for p in COUNTERS.glob('*/*.mp4')}
    previous_models = json.loads(json.dumps(live['models']))

    from redis import Redis
    redis = Redis.from_url(os.getenv('HFNEW_REDIS_URL', 'redis://127.0.0.1:6379/0'), socket_timeout=3)
    capacity = redis.lock('hfnew:render:capacity', timeout=600)
    print('Aguardando nenhum video estar sendo gerado...', flush=True)
    if not capacity.acquire(blocking=True, blocking_timeout=60):
        raise RuntimeError('Ha video sendo gerado agora. Nada foi alterado; tente daqui a pouco.')
    backup = Path('/root') / ('top10-space-vol2-backup-' + datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S'))
    backup.mkdir(parents=True)
    shutil.copy2(live_path, backup / 'manifest.json')
    print('BACKUP=' + str(backup), flush=True)
    restarted = False
    created = False
    try:
        if subprocess.run(['pgrep', '-x', 'ffmpeg'], capture_output=True).returncode == 0:
            raise RuntimeError('Ha processamento de video ativo. Nada foi alterado; tente daqui a pouco.')
        temporary = COUNTERS / (MODEL + '.installing')
        shutil.rmtree(temporary, ignore_errors=True)
        temporary.mkdir()
        for name in manifest:
            shutil.copy2(stage / 'counters' / name, temporary / Path(name).name)
        os.replace(temporary, target_dir)
        created = True
        live['models'][MODEL] = ENTRY
        live['revision'] = hashlib.sha256(b''.join(p.read_bytes() for p in sorted(COUNTERS.glob('*/*.mp4')))).hexdigest()[:16]
        written = live_path.with_suffix('.json.tmp')
        written.write_text(json.dumps(live, indent=2) + '\n', encoding='utf-8')
        os.replace(written, live_path)
        check = json.loads(live_path.read_text(encoding='utf-8'))['models']
        if {key: value for key, value in check.items() if key != MODEL} != previous_models:
            raise RuntimeError('Os modelos existentes mudaram. Revertendo.')
        if subprocess.run(['pgrep', '-x', 'ffmpeg'], capture_output=True).returncode == 0:
            raise RuntimeError('Um video comecou a ser gerado. Revertendo antes de reiniciar.')
        subprocess.run(['systemctl', 'restart', 'hfnew-api'], check=True)
        restarted = True
        status = healthy()
        if not status.get('modules', {}).get('top10'):
            raise RuntimeError('TOP 10 nao registrado na API')
        for rank in range(1, 11):
            code, body = http(f'/api/top10/counters/{MODEL}/{rank}.mp4', {'Range': 'bytes=0-63'})
            if code != 206 or body != (target_dir / f'{rank:02d}.mp4').read_bytes()[:64]:
                raise RuntimeError(f'A API nao entregou o contador novo {rank}')
        for model in previous_models:
            if http(f'/api/top10/counters/{model}/10.mp4', {'Range': 'bytes=0-63'})[0] != 206:
                raise RuntimeError('Um modelo antigo deixou de responder: ' + model)
        if any(sha(path) != digest for path, digest in others.items()):
            raise RuntimeError('Um contador antigo mudou durante a instalacao.')
        print('CONTADORES_NOVOS=10\nMODELOS_ANTIGOS=INALTERADOS\nAPI=OK\nTOP10_ESPACIAL_VOL2_DEPLOY=OK', flush=True)
    except Exception:
        shutil.copy2(backup / 'manifest.json', live_path)
        if created:
            shutil.rmtree(target_dir, ignore_errors=True)
        shutil.rmtree(COUNTERS / (MODEL + '.installing'), ignore_errors=True)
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
