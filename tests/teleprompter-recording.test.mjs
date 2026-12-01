import assert from 'node:assert/strict';
import test from 'node:test';

import {
  baseMimeType,
  cameraConstraints,
  cameraErrorMessage,
  fileExtension,
  formatBytes,
  formatClock,
  pickMimeType,
  recordingFileName,
} from '../src/modules/teleprompter/recording.mjs';

test('pickMimeType prefers MP4 and falls back to WebM', () => {
  assert.equal(pickMimeType((type) => type.startsWith('video/mp4')), 'video/mp4;codecs=avc1.42E01E,mp4a.40.2');
  assert.equal(pickMimeType((type) => type === 'video/mp4'), 'video/mp4');
  assert.equal(pickMimeType((type) => type.startsWith('video/webm')), 'video/webm;codecs=vp9,opus');
  // Without H.264, WebM wins over a bare MP4 that would carry VP9.
  assert.equal(
    pickMimeType((type) => type === 'video/mp4' || type === 'video/webm;codecs=vp9,opus'),
    'video/webm;codecs=vp9,opus',
  );
  assert.equal(pickMimeType(() => false), '');
  assert.equal(pickMimeType(undefined), '');
  assert.equal(pickMimeType(() => { throw new Error('bad codec'); }), '');
});

test('file extension and base type follow the recorded format', () => {
  assert.equal(fileExtension('video/mp4;codecs=avc1'), 'mp4');
  assert.equal(fileExtension('video/webm;codecs=vp9'), 'webm');
  assert.equal(fileExtension(''), 'webm');
  assert.equal(baseMimeType('video/mp4;codecs=avc1'), 'video/mp4');
  assert.equal(baseMimeType(''), 'video/webm');
});

test('recording file name is safe and dated', () => {
  const date = new Date(2026, 11, 1, 9, 5);
  assert.equal(recordingFileName('Vídeo: Top 10 animes!', date, 'mp4'), 'teleprompter_video-top-10-animes_2026-12-01_09-05.mp4');
  assert.equal(recordingFileName('', date, 'webm'), 'teleprompter_gravacao_2026-12-01_09-05.webm');
});

test('formatBytes and formatClock are human readable', () => {
  assert.equal(formatBytes(2048), '2 KB');
  assert.equal(formatBytes(5.5 * 1024 * 1024), '5.5 MB');
  assert.equal(formatBytes(3 * 1024 * 1024 * 1024), '3.00 GB');
  assert.equal(formatClock(65), '1:05');
  assert.equal(formatClock(3725), '1:02:05');
});

test('camera constraints follow format and camera choice', () => {
  const vertical = cameraConstraints({ aspect: '9:16', facing: 'user' });
  assert.equal(vertical.video.height.ideal, 1920);
  assert.equal(vertical.video.facingMode, 'user');
  assert.equal(vertical.audio.echoCancellation, true);

  const horizontal = cameraConstraints({ aspect: '16:9', facing: 'environment' });
  assert.equal(horizontal.video.width.ideal, 1920);
  assert.equal(horizontal.video.facingMode, 'environment');

  const chosen = cameraConstraints({ deviceId: 'cam-2' });
  assert.deepEqual(chosen.video.deviceId, { exact: 'cam-2' });
  assert.equal(chosen.video.facingMode, undefined);
});

test('camera errors become clear messages', () => {
  assert.match(cameraErrorMessage({ name: 'NotAllowedError' }), /bloqueados/);
  assert.match(cameraErrorMessage({ name: 'NotReadableError' }), /outro aplicativo/);
  assert.match(cameraErrorMessage({ name: 'NotFoundError' }), /Nenhuma câmera/);
  assert.match(cameraErrorMessage(null), /Não foi possível/);
});
