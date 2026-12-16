"""TOP 10: troca o HQ Laranja pelo contador '5 Erros (FER)' (so 5 a 1).

Copia assets/top10/counters/fer_5_erros/01..05.mp4, adiciona o modelo no
manifest.json e marca o HQ Laranja (comic_pop) como escondido: ele some da
lista, mas os arquivos ficam, para os projetos antigos continuarem abrindo.
Ajusta o teste de contadores para respeitar modelos de 5 numeros. A API so
reinicia sem video sendo gerado. Qualquer falha desfaz tudo.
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
MODEL = 'fer_5_erros'
HIDE = 'comic_pop'
FRAMES = 42
RANKS = range(5, 0, -1)
ENTRY = {'label': '5 Erros (FER)', 'frames': FRAMES, 'max_rank': 5, 'frames_by_rank': {str(rank): FRAMES for rank in RANKS}}
TEST_FILE = ROOT / 'tests/test_top10.py'
TEST_OLD = ('            for rank in range(10, 0, -1):', '                path = studio.counter_path(model, rank)')
TEST_NEW = ("            for rank in range(int(metadata.get('max_rank', 10)), 0, -1):", TEST_OLD[1])
TEST_ID = 'tests.test_top10.Top10Tests.test_packaged_counters_have_the_exact_timeline_frame_counts'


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
    data = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-show_streams', '-of', 'json', str(path)], timeout=60))
    return data['streams']


def patched_test(text):
    """Teste de contadores respeitando modelos com menos de 10 numeros.
    Mantem as quebras de linha do arquivo; None se nao achar o trecho exato."""
    newline = '\r\n' if '\r\n' in text else '\n'
    old, new = newline.join(TEST_OLD), newline.join(TEST_NEW)
    if new in text:
        return text
    if text.count(old) != 1:
        return None
    return text.replace(old, new)


def run_test():
    result = subprocess.run([str(ROOT / 'venv/bin/python'), '-m', 'unittest', TEST_ID], cwd=ROOT,
                            env={**os.environ, 'PYTHONPATH': str(ROOT)}, capture_output=True, text=True, timeout=600)
    return result.returncode == 0, result.stderr[-2500:]


def main():
    stage = Path(__file__).resolve().parent
    manifest = json.loads((stage / 'manifest.json').read_text(encoding='utf-8'))
    expected = {f'{MODEL}/{rank:02d}.mp4' for rank in RANKS}
    if set(manifest) != expected:
        raise RuntimeError('Pacote incompleto: precisa dos cinco contadores de 5 a 1')
    for name, digest in manifest.items():
        path = stage / 'counters' / name
        if sha(path) != digest:
            raise RuntimeError('Pacote invalido: ' + name)
        streams = probe(path)
        video = next(s for s in streams if s['codec_type'] == 'video')
        if (video['width'], video['height'], video['pix_fmt'], int(video['nb_frames'])) != (1080, 1920, 'yuv420p', FRAMES) \
                or not any(s['codec_type'] == 'audio' and s['codec_name'] == 'aac' for s in streams):
            raise RuntimeError('Contador fora do padrao do TOP 10: ' + name)
    print(f'PACOTE=OK (5 contadores, 1080x1920, {FRAMES} quadros, com audio)', flush=True)

    live_path = COUNTERS / 'manifest.json'
    live = json.loads(live_path.read_text(encoding='utf-8'))
    target_dir = COUNTERS / MODEL
    if HIDE not in live['models']:
        raise RuntimeError('O modelo HQ Laranja nao foi encontrado no servidor. Nada foi alterado.')
    already = (MODEL in live['models'] and target_dir.is_dir() and live['models'][HIDE].get('hidden') is True
               and all((COUNTERS / name).is_file() and sha(COUNTERS / name) == digest for name, digest in manifest.items()))
    if already:
        print('O 5 Erros (FER) ja estava instalado e o HQ Laranja ja estava escondido.\nTOP10_5_ERROS_DEPLOY=OK', flush=True)
        return
    if MODEL in live['models'] or target_dir.exists():
        raise RuntimeError('Ja existe outro conteudo com o nome fer_5_erros. Nada foi alterado.')
    test_text = TEST_FILE.read_bytes().decode('utf-8') if TEST_FILE.is_file() else None
    new_test = patched_test(test_text) if test_text is not None else None
    if test_text is not None and new_test is None:
        print('AVISO: nao achei o trecho do teste de contadores; o teste nao sera ajustado.', flush=True)
    others = {str(p): sha(p) for p in COUNTERS.glob('*/*.mp4')}
    previous_models = json.loads(json.dumps(live['models']))

    from redis import Redis
    redis = Redis.from_url(os.getenv('HFNEW_REDIS_URL', 'redis://127.0.0.1:6379/0'), socket_timeout=3)
    capacity = redis.lock('hfnew:render:capacity', timeout=600)
    print('Aguardando nenhum video estar sendo gerado...', flush=True)
    if not capacity.acquire(blocking=True, blocking_timeout=60):
        raise RuntimeError('Ha video sendo gerado agora. Nada foi alterado; tente daqui a pouco.')
    backup = Path('/root') / ('top10-5-erros-backup-' + datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S'))
    backup.mkdir(parents=True)
    shutil.copy2(live_path, backup / 'manifest.json')
    if test_text is not None:
        shutil.copy2(TEST_FILE, backup / 'test_top10.py')
    print('BACKUP=' + str(backup), flush=True)
    restarted = False
    created = False
    test_changed = False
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
        live['models'][HIDE]['hidden'] = True
        live['revision'] = hashlib.sha256(b''.join(p.read_bytes() for p in sorted(COUNTERS.glob('*/*.mp4')))).hexdigest()[:16]
        written = live_path.with_suffix('.json.tmp')
        written.write_text(json.dumps(live, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        os.replace(written, live_path)
        check = json.loads(live_path.read_text(encoding='utf-8'))['models']
        expected_models = json.loads(json.dumps(previous_models))
        expected_models[HIDE]['hidden'] = True
        if {key: value for key, value in check.items() if key != MODEL} != expected_models:
            raise RuntimeError('Os modelos existentes mudaram alem do esperado. Revertendo.')
        if new_test is not None and new_test != test_text:
            temporary_test = TEST_FILE.with_suffix('.py.fer-tmp')
            temporary_test.write_bytes(new_test.encode('utf-8'))
            shutil.copymode(TEST_FILE, temporary_test)
            os.replace(temporary_test, TEST_FILE)
            test_changed = True
        if new_test is not None:
            ok, tail = run_test()
            if not ok:
                print(tail, flush=True)
                raise RuntimeError('O teste de contadores falhou com o modelo novo. Revertendo.')
            print('TESTE_DOS_CONTADORES=OK (todos os modelos, inclusive o 5 Erros)', flush=True)
        if subprocess.run(['pgrep', '-x', 'ffmpeg'], capture_output=True).returncode == 0:
            raise RuntimeError('Um video comecou a ser gerado. Revertendo antes de reiniciar.')
        subprocess.run(['systemctl', 'restart', 'hfnew-api'], check=True)
        restarted = True
        status = healthy()
        if not status.get('modules', {}).get('top10'):
            raise RuntimeError('TOP 10 nao registrado na API')
        for rank in RANKS:
            code, body = http(f'/api/top10/counters/{MODEL}/{rank}.mp4', {'Range': 'bytes=0-63'})
            if code != 206 or body != (target_dir / f'{rank:02d}.mp4').read_bytes()[:64]:
                raise RuntimeError(f'A API nao entregou o contador novo {rank}')
        for model in previous_models:
            if http(f'/api/top10/counters/{model}/1.mp4', {'Range': 'bytes=0-63'})[0] != 206:
                raise RuntimeError('Um modelo antigo deixou de responder: ' + model)
        if any(sha(path) != digest for path, digest in others.items()):
            raise RuntimeError('Um contador antigo mudou durante a instalacao.')
        print('CONTADORES_NOVOS=5 (5 a 1)\nHQ_LARANJA=escondido da lista (arquivos mantidos para projetos antigos)', flush=True)
        print('REVISAO=' + live['revision'], flush=True)
        print('MODELOS_ANTIGOS=INALTERADOS\nAPI=OK\nTOP10_5_ERROS_DEPLOY=OK', flush=True)
    except Exception:
        shutil.copy2(backup / 'manifest.json', live_path)
        if test_changed:
            shutil.copy2(backup / 'test_top10.py', TEST_FILE)
        if created:
            shutil.rmtree(target_dir, ignore_errors=True)
        shutil.rmtree(COUNTERS / (MODEL + '.installing'), ignore_errors=True)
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
