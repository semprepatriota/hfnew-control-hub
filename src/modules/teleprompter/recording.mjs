// Camera recording helpers for the teleprompter.
// Pure functions so they can be tested in Node without a browser.

// Preferred formats, best first. MP4 with H.264 plays everywhere (phones,
// editors, social networks). WebM comes next. A bare 'video/mp4' is last: in
// browsers without an H.264 encoder it produces VP9 inside MP4, which iPhones
// and many editors cannot open; Safari still lands on it when it rejects the
// codec strings above.
export const MIME_CANDIDATES = [
  'video/mp4;codecs=avc1.42E01E,mp4a.40.2',
  'video/mp4;codecs=avc1.4D401F,mp4a.40.2',
  'video/mp4;codecs=avc1,mp4a',
  'video/mp4;codecs=avc1',
  'video/webm;codecs=vp9,opus',
  'video/webm;codecs=vp8,opus',
  'video/webm',
  'video/mp4',
];

export function pickMimeType(isTypeSupported) {
  if (typeof isTypeSupported !== 'function') return '';
  for (const candidate of MIME_CANDIDATES) {
    try {
      if (isTypeSupported(candidate)) return candidate;
    } catch {
      // Some browsers throw for unknown codec strings.
    }
  }
  return '';
}

export function fileExtension(mimeType) {
  return String(mimeType || '').startsWith('video/mp4') ? 'mp4' : 'webm';
}

export function baseMimeType(mimeType) {
  return String(mimeType || 'video/webm').split(';')[0];
}

export function slugify(text) {
  const slug = String(text || '')
    .toLowerCase()
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 50);
  return slug || 'gravacao';
}

export function recordingFileName(title, date, extension) {
  const pad = (value) => String(value).padStart(2, '0');
  const stamp = `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}_${pad(date.getHours())}-${pad(date.getMinutes())}`;
  return `teleprompter_${slugify(title)}_${stamp}.${extension}`;
}

export function formatBytes(bytes) {
  const value = Number(bytes) || 0;
  if (value < 1024 * 1024) return `${Math.max(1, Math.round(value / 1024))} KB`;
  if (value < 1024 * 1024 * 1024) return `${(value / (1024 * 1024)).toFixed(1)} MB`;
  return `${(value / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export function formatClock(seconds) {
  const total = Math.max(0, Math.floor(seconds));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const rest = String(total % 60).padStart(2, '0');
  return hours ? `${hours}:${String(minutes).padStart(2, '0')}:${rest}` : `${minutes}:${rest}`;
}

// getUserMedia constraints. `aspect` is '9:16' (vertical, Reels/Shorts/TikTok)
// or '16:9' (horizontal, YouTube). A chosen deviceId wins over facingMode.
export function cameraConstraints({ aspect = '9:16', facing = 'user', deviceId = '' } = {}) {
  const vertical = aspect === '9:16';
  const video = {
    width: { ideal: vertical ? 1080 : 1920 },
    height: { ideal: vertical ? 1920 : 1080 },
    aspectRatio: { ideal: vertical ? 9 / 16 : 16 / 9 },
    frameRate: { ideal: 30 },
  };
  if (deviceId) video.deviceId = { exact: deviceId };
  else video.facingMode = facing;
  return {
    video,
    audio: {
      echoCancellation: true,
      noiseSuppression: true,
      autoGainControl: true,
    },
  };
}

export function cameraErrorMessage(error) {
  const name = error?.name || '';
  if (name === 'NotAllowedError' || name === 'SecurityError') {
    return 'A câmera ou o microfone foram bloqueados. Libere o acesso nas permissões do navegador e tente de novo.';
  }
  if (name === 'NotFoundError' || name === 'OverconstrainedError') {
    return 'Nenhuma câmera compatível foi encontrada neste aparelho.';
  }
  if (name === 'NotReadableError' || name === 'AbortError') {
    return 'A câmera está sendo usada por outro aplicativo. Feche-o e tente de novo.';
  }
  return 'Não foi possível abrir a câmera neste navegador.';
}
