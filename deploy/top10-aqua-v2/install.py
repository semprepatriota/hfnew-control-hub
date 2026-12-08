"""TOP 10: replace the ten 'Azul e Dourado' (aqua_badge) counters with the new set.

Same model and name; only the videos (new background sound) and their length
(68 frames) change. Replaces only when the live files are exactly the previous
set, keeps a backup, restarts the API, checks every served file byte for byte,
and restores the previous files on any failure. Other models are untouched.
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
MODEL = 'aqua_badge'
FRAMES = 68
PREVIOUS = {
    "01.mp4": "f5f429554f1139eb4d18d87c5aff9cb2604cf9394e02d490c7773caeb31a9325",
    "02.mp4": "8e38be82302fdf00195e344d9ed66fa55fb9db0379fc2df094140c7ccf9ffea9",
    "03.mp4": "39dd8e7816305226d4ae37e933370689c123a61ccea7f69b675b56c2e6332490",
    "04.mp4": "2a2e43185c29b7ffdc7c025c404b3e3b38e2a6eb2447ddcced7b7fa074f84353",
    "05.mp4": "94e060983bf9ba663dc32c4c71a3646b0ad8fc9283d2b7970f57c92931f26b88",
    "06.mp4": "2cf2a9e26acac7cda0057b4532f52fdd60cf9c0f0e3ca6b7fa472318de2b5a28",
    "07.mp4": "70a44e75fcc1fd84c79bd19e73fc92efd4cf35c3084c55e7ab240596c1cd2ce6",
    "08.mp4": "f569635f16fced59b5668a691c798023d1df657b3810dd3e85e3128b5a1e49fd",
    "09.mp4": "a6c6eb304f32675a733523379326edd2568618a531a02e088b9db2150c27ff49",
    "10.mp4": "4ac6e7c89f3cff3dca501f79fa7f9cc4fd18984c8e6f3746d74a79bec0da91b7"
}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def http(path, headers=None):
    request = urllib.request.Request('http://127.0.0.1:9000' + path, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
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
    return json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-show_streams', '-of', 'json', str(path)], timeout=60))['streams']


def replace(source, target):
    temporary = target.with_suffix('.mp4.aqua-tmp')
    shutil.copy2(source, temporary)
    os.replace(temporary, target)


def main():
    stage = Path(__file__).resolve().parent
    manifest = json.loads((stage / 'manifest.json').read_text(encoding='utf-8'))
    files = [f'{rank:02d}.mp4' for rank in range(1, 11)]
    if set(manifest) != {f'{MODEL}/{name}' for name in files}:
        raise RuntimeError('Pacote incompleto: precisa dos dez contadores de 10 a 1')
    for name, digest in manifest.items():
        path = stage / 'counters' / name
        if sha(path) != digest:
            raise RuntimeError('Pacote invalido: ' + name)
        streams = probe(path)
        video = next(s for s in streams if s['codec_type'] == 'video')
        if (video['width'], video['height'], video['pix_fmt'], int(video['nb_frames'])) != (1080, 1920, 'yuv420p', FRAMES) \
                or not any(s['codec_type'] == 'audio' and s['codec_name'] == 'aac' for s in streams):
            raise RuntimeError('Contador fora do padrao do TOP 10: ' + name)
    print('PACOTE=OK (10 contadores novos, 68 quadros, com som)', flush=True)

    folder = COUNTERS / MODEL
    live_path = COUNTERS / 'manifest.json'
    live = json.loads(live_path.read_text(encoding='utf-8'))
    current = {name: sha(folder / name) for name in files}
    new = {name: manifest[f'{MODEL}/{name}'] for name in files}
    if current == new and all(int(value) == FRAMES for value in live['models'][MODEL]['frames_by_rank'].values()):
        print('Os contadores novos ja estavam instalados.\nTOP10_AZUL_DOURADO_DEPLOY=OK', flush=True)
        return
    if current != PREVIOUS:
        raise RuntimeError('Os contadores Azul e Dourado do servidor nao sao os esperados. Nada foi alterado.')
    others = {str(p): sha(p) for p in COUNTERS.glob('*/*.mp4') if p.parent.name != MODEL}
    previous_models = {key: value for key, value in live['models'].items() if key != MODEL}

    from redis import Redis
    redis = Redis.from_url(os.getenv('HFNEW_REDIS_URL', 'redis://127.0.0.1:6379/0'), socket_timeout=3)
    capacity = redis.lock('hfnew:render:capacity', timeout=600)
    print('Aguardando nenhum video estar sendo gerado...', flush=True)
    if not capacity.acquire(blocking=True, blocking_timeout=60):
        raise RuntimeError('Ha video sendo gerado agora. Nada foi alterado; tente daqui a pouco.')
    backup = Path('/root') / ('top10-aqua-v2-backup-' + datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S'))
    (backup / MODEL).mkdir(parents=True)
    shutil.copy2(live_path, backup / 'manifest.json')
    for name in files:
        shutil.copy2(folder / name, backup / MODEL / name)
    print('BACKUP=' + str(backup), flush=True)
    restarted = False
    changed = False
    try:
        if subprocess.run(['pgrep', '-x', 'ffmpeg'], capture_output=True).returncode == 0:
            raise RuntimeError('Ha processamento de video ativo. Nada foi alterado; tente daqui a pouco.')
        changed = True
        for name in files:
            replace(stage / 'counters' / MODEL / name, folder / name)
        live['models'][MODEL]['frames_by_rank'] = {str(rank): FRAMES for rank in range(10, 0, -1)}
        live['revision'] = hashlib.sha256(b''.join(p.read_bytes() for p in sorted(COUNTERS.glob('*/*.mp4')))).hexdigest()[:16]
        written = live_path.with_suffix('.json.tmp')
        written.write_text(json.dumps(live, indent=2) + '\n', encoding='utf-8')
        os.replace(written, live_path)
        check = json.loads(live_path.read_text(encoding='utf-8'))['models']
        if {key: value for key, value in check.items() if key != MODEL} != previous_models:
            raise RuntimeError('Outros modelos mudaram. Revertendo.')
        if subprocess.run(['pgrep', '-x', 'ffmpeg'], capture_output=True).returncode == 0:
            raise RuntimeError('Um video comecou a ser gerado. Revertendo antes de reiniciar.')
        subprocess.run(['systemctl', 'restart', 'hfnew-api'], check=True)
        restarted = True
        status = healthy()
        if not status.get('modules', {}).get('top10'):
            raise RuntimeError('TOP 10 nao registrado na API')
        for rank in range(1, 11):
            code, body = http(f'/api/top10/counters/{MODEL}/{rank}.mp4')
            if code != 200 or hashlib.sha256(body).hexdigest() != new[f'{rank:02d}.mp4']:
                raise RuntimeError(f'A API nao entregou o contador novo {rank}')
        for model in previous_models:
            if http(f'/api/top10/counters/{model}/10.mp4', {'Range': 'bytes=0-63'})[0] != 206:
                raise RuntimeError('Um modelo deixou de responder: ' + model)
        if any(sha(path) != digest for path, digest in others.items()):
            raise RuntimeError('Um contador de outro modelo mudou durante a troca.')
        print('CONTADORES_TROCADOS=10\nOUTROS_MODELOS=INALTERADOS\nAPI=OK\nTOP10_AZUL_DOURADO_DEPLOY=OK', flush=True)
    except Exception:
        if changed:
            for name in files:
                replace(backup / MODEL / name, folder / name)
            shutil.copy2(backup / 'manifest.json', live_path)
        if restarted:
            subprocess.run(['systemctl', 'restart', 'hfnew-api'], check=False)
            healthy()
        print('ROLLBACK=concluido (contadores antigos restaurados)\nBACKUP=' + str(backup), flush=True)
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
