import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  AlignCenter,
  AlignLeft,
  ArrowRight,
  Loader2,
  Scissors,
  Camera,
  Cloud,
  CloudOff,
  Sparkles,
  Undo2,
  Wand2,
  Download,
  Eye,
  EyeOff,
  FileUp,
  FlipHorizontal,
  Gauge,
  Mic,
  MicOff,
  Minus,
  Pause,
  Play,
  Plus,
  RefreshCcw,
  RotateCcw,
  ScrollText,
  Share2,
  Square,
  Star,
  Film,
  SwitchCamera,
  Trash2,
  Type,
  X,
} from 'lucide-react';
import { advanceCursor, spokenWords, tokenizeScript } from '../voiceMatch.mjs';
import {
  baseMimeType,
  cameraConstraints,
  cameraErrorMessage,
  fileExtension,
  formatBytes,
  formatClock,
  pickMimeType,
  recordingFileName,
} from '../recording.mjs';
import { uploadForgeMaxVideo } from '../../forge-max/services/forgeMaxApi.js';
import { applyServerScripts, outgoingScripts, sameScripts, toTombstone } from '../scriptSync.mjs';
import { generateTeleprompterScript, getTeleprompterBackend, syncTeleprompterScripts } from '../teleprompterApi.js';
import {
  deleteTake,
  deleteTakesForScript,
  listTakes,
  loadTake,
  newTakeId,
  nextTakeNumber,
  requestPersistentStorage,
  saveTake,
  sortTakes,
  storageEstimate,
  takeMetadata,
  updateTakeMeta,
} from '../takeStore.mjs';
import '../teleprompter.css';

const SCRIPTS_KEY = 'hf_teleprompter_scripts_v1';
const ACTIVE_KEY = 'hf_teleprompter_active_v1';
const TOMBSTONES_KEY = 'hf_teleprompter_deleted_v1';
const SYNC_DELAY_MS = 2500;

const AI_FORMATS = [
  ['livre', 'Livre'],
  ['gancho_cta', 'Gancho + chamada para ação'],
  ['top10', 'TOP 10'],
  ['top5', 'TOP 5'],
  ['noticia', 'Notícia'],
  ['tutorial', 'Tutorial passo a passo'],
  ['storytelling', 'História (storytelling)'],
];
const AI_TONES = [
  ['animado', 'Animado'],
  ['serio', 'Sério'],
  ['engracado', 'Engraçado'],
  ['inspirador', 'Inspirador'],
  ['didatico', 'Didático'],
  ['polemico', 'Polêmico'],
];
const AI_DURATIONS = [[30, '30 s'], [60, '1 min'], [90, '1 min 30'], [180, '3 min'], [300, '5 min'], [600, '10 min']];
const SETTINGS_KEY = 'hf_teleprompter_settings_v1';
const WORDS_PER_MINUTE = 150;
const MARKER_RATIO = 0.33;
const VOICE_JUMP_WORDS = 12;

const SAMPLE_TEXT = `Olá pessoal, sejam bem-vindos ao canal!

Cole aqui o seu roteiro. Ele fica salvo neste navegador.

Toque em Iniciar para abrir o teleprompter em tela cheia. No modo Voz, o texto acompanha a sua fala.`;

function readJson(key, fallback) {
  try {
    const raw = window.localStorage.getItem(key);
    return raw ? JSON.parse(raw) : fallback;
  } catch {
    return fallback;
  }
}

function writeJson(key, value) {
  try {
    window.localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // Private browsing or full storage: keep working in memory.
  }
}

function newScript(text = '') {
  return {
    id: `tp_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`,
    title: 'Novo roteiro',
    text,
    updatedAt: Date.now(),
  };
}

function defaultSettings() {
  const narrow = typeof window !== 'undefined' && window.innerWidth < 768;
  return {
    fontSize: narrow ? 34 : 56,
    speed: 3,
    lineHeight: 1.45,
    width: narrow ? 100 : 80,
    mirror: false,
    align: 'left',
    marker: true,
    countdown: true,
    mode: 'auto',
    lang: 'pt-BR',
    camera: false,
    cameraAspect: '9:16',
    cameraSource: 'facing:user',
    showCamera: true,
  };
}

function cameraSupported() {
  return typeof window !== 'undefined'
    && Boolean(navigator.mediaDevices?.getUserMedia)
    && typeof window.MediaRecorder === 'function';
}

function sourceToOptions(source) {
  const [kind, value] = String(source || 'facing:user').split(/:(.*)/s);
  return kind === 'device' ? { deviceId: value } : { facing: value || 'user' };
}

const clamp = (value, min, max) => Math.min(max, Math.max(min, value));

function formatDuration(seconds) {
  const total = Math.max(0, Math.round(seconds));
  const minutes = Math.floor(total / 60);
  const rest = String(total % 60).padStart(2, '0');
  return `${minutes}:${rest}`;
}

function getSpeechRecognition() {
  if (typeof window === 'undefined') return null;
  return window.SpeechRecognition || window.webkitSpeechRecognition || null;
}

export default function Teleprompter({ canSendToForgeMax = false }) {
  const navigate = useNavigate();
  const [scripts, setScripts] = useState(() => {
    const stored = readJson(SCRIPTS_KEY, null);
    return Array.isArray(stored) && stored.length ? stored : [{ ...newScript(SAMPLE_TEXT), title: 'Meu primeiro roteiro', sample: true }];
  });
  const [activeId, setActiveId] = useState(() => readJson(ACTIVE_KEY, null));
  const [settings, setSettings] = useState(() => ({ ...defaultSettings(), ...readJson(SETTINGS_KEY, {}) }));
  const [tombstones, setTombstones] = useState(() => {
    const stored = readJson(TOMBSTONES_KEY, []);
    return Array.isArray(stored) ? stored : [];
  });
  const [backend, setBackend] = useState({ checked: false, available: false, aiConfigured: false, reason: '' });
  const [syncState, setSyncState] = useState('local');
  const [aiOpen, setAiOpen] = useState(false);
  const [aiForm, setAiForm] = useState({ mode: 'new', topic: '', format: 'gancho_cta', tone: 'animado', duration: 60, notes: '', instruction: '' });
  const [aiBusy, setAiBusy] = useState(false);
  const [aiError, setAiError] = useState('');
  const [aiUndo, setAiUndo] = useState(null);
  const [stageOpen, setStageOpen] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [countdown, setCountdown] = useState(0);
  const [controlsVisible, setControlsVisible] = useState(true);
  const [cursor, setCursor] = useState(0);
  const [voiceError, setVoiceError] = useState('');
  const [progress, setProgress] = useState(0);
  const [cameraStream, setCameraStream] = useState(null);
  const [cameraBusy, setCameraBusy] = useState(false);
  const [cameraError, setCameraError] = useState('');
  const [cameraDevices, setCameraDevices] = useState([]);
  const [recording, setRecording] = useState(false);
  const [recordSeconds, setRecordSeconds] = useState(0);
  const [take, setTake] = useState(null);
  const [takes, setTakes] = useState([]);
  const [takesBlocked, setTakesBlocked] = useState(false);
  const [storageInfo, setStorageInfo] = useState(null);
  const [forgeUpload, setForgeUpload] = useState({ status: 'idle', progress: 0, videoId: '', error: '' });
  const forgeUploadRef = useRef(null);
  const forgeCancelledRef = useRef(false);

  const videoRef = useRef(null);
  const streamRef = useRef(null);
  const recorderRef = useRef(null);
  const chunksRef = useRef([]);
  const recordStartRef = useRef(0);
  const takeRef = useRef(null);
  const takesRef = useRef([]);
  const scrollerRef = useRef(null);
  const textRef = useRef(null);
  const stageRef = useRef(null);
  const positionRef = useRef(0);
  const settingsRef = useRef(settings);
  const playingRef = useRef(false);
  const cursorRef = useRef(0);
  const recognitionRef = useRef(null);
  const wantListeningRef = useRef(false);
  const wakeLockRef = useRef(null);
  const hideTimerRef = useRef(null);
  const fileInputRef = useRef(null);

  const active = scripts.find((script) => script.id === activeId) || scripts[0];
  const parsed = useMemo(() => tokenizeScript(active?.text || ''), [active?.text]);
  const parsedRef = useRef(parsed);
  const SpeechRecognition = getSpeechRecognition();
  const voiceSupported = Boolean(SpeechRecognition);
  const voiceMode = settings.mode === 'voice' && voiceSupported;

  settingsRef.current = settings;
  takesRef.current = takes;
  playingRef.current = playing;
  cursorRef.current = cursor;
  parsedRef.current = parsed;

  useEffect(() => writeJson(SCRIPTS_KEY, scripts), [scripts]);
  useEffect(() => writeJson(TOMBSTONES_KEY, tombstones), [tombstones]);

  // ---------- Sync between devices (needs the teleprompter backend package) ----------
  const scriptsRef = useRef(scripts);
  const tombstonesRef = useRef(tombstones);
  scriptsRef.current = scripts;
  tombstonesRef.current = tombstones;
  const syncBusyRef = useRef(false);
  const syncAgainRef = useRef(false);

  const syncNow = useCallback(async () => {
    if (syncBusyRef.current) {
      syncAgainRef.current = true;
      return;
    }
    syncBusyRef.current = true;
    setSyncState('syncing');
    try {
      const response = await syncTeleprompterScripts(outgoingScripts(scriptsRef.current, tombstonesRef.current));
      const result = applyServerScripts(scriptsRef.current, tombstonesRef.current, response.scripts);
      const nextScripts = result.scripts.length ? result.scripts : [newScript('')];
      if (!sameScripts(nextScripts, scriptsRef.current)) setScripts(nextScripts);
      setTombstones(result.tombstones);
      setSyncState('synced');
    } catch (error) {
      if (error?.status === 403 || error?.status === 404) {
        setBackend((current) => ({ ...current, available: false, reason: error.status === 403 ? 'forbidden' : 'not-installed' }));
        setSyncState('local');
      } else {
        setSyncState('error');
      }
    } finally {
      syncBusyRef.current = false;
      if (syncAgainRef.current) {
        syncAgainRef.current = false;
        window.setTimeout(() => syncNow(), 0);
      }
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    getTeleprompterBackend().then((result) => {
      if (cancelled) return;
      setBackend({ checked: true, ...result });
      if (result.available) syncNow();
    });
    return () => { cancelled = true; };
  }, [syncNow]);

  useEffect(() => {
    if (!backend.available) return undefined;
    const timer = window.setTimeout(syncNow, SYNC_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [scripts, tombstones, backend.available, syncNow]);

  useEffect(() => {
    if (!backend.available) return undefined;
    // Pick up edits made on another device when coming back to this tab.
    const onVisible = () => { if (document.visibilityState === 'visible') syncNow(); };
    document.addEventListener('visibilitychange', onVisible);
    return () => document.removeEventListener('visibilitychange', onVisible);
  }, [backend.available, syncNow]);
  useEffect(() => writeJson(ACTIVE_KEY, active?.id || null), [active?.id]);
  useEffect(() => writeJson(SETTINGS_KEY, settings), [settings]);

  const refreshStorageInfo = useCallback(() => {
    storageEstimate().then(setStorageInfo);
  }, []);

  useEffect(() => {
    if (!active?.id) return undefined;
    let cancelled = false;
    listTakes(active.id)
      .then((items) => { if (!cancelled) { setTakes(sortTakes(items)); setTakesBlocked(false); } })
      .catch(() => { if (!cancelled) { setTakes([]); setTakesBlocked(true); } });
    refreshStorageInfo();
    return () => { cancelled = true; };
  }, [active?.id, refreshStorageInfo]);

  const updateSettings = (patch) => setSettings((current) => ({ ...current, ...patch }));

  const updateActive = (patch) => {
    setScripts((current) => current.map((script) => (
      script.id === active.id ? { ...script, ...patch, sample: false, updatedAt: Date.now() } : script
    )));
  };

  const addScript = () => {
    const script = newScript('');
    setScripts((current) => [script, ...current]);
    setActiveId(script.id);
  };

  const removeScript = (id) => {
    const target = scripts.find((script) => script.id === id);
    if (!target || !window.confirm(`Excluir o roteiro "${target.title}" e as gravações dele guardadas neste aparelho?`)) return;
    deleteTakesForScript(id).catch(() => {}).finally(refreshStorageInfo);
    setTombstones((current) => [...current.filter((item) => item.id !== id), toTombstone(target)]);
    setScripts((current) => {
      const next = current.filter((script) => script.id !== id);
      return next.length ? next : [newScript('')];
    });
    if (id === active.id) setActiveId(null);
  };

  const importFile = async (event) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    const text = await file.text();
    const script = { ...newScript(text), title: file.name.replace(/\.[^.]+$/, '') || 'Roteiro importado' };
    setScripts((current) => [script, ...current]);
    setActiveId(script.id);
  };

  // ---------- Script writing with ChatGPT ----------
  const openAi = (mode) => {
    setAiError('');
    setAiForm((current) => ({ ...current, mode }));
    setAiOpen(true);
  };

  const runAi = async () => {
    if (aiBusy) return;
    const improving = aiForm.mode === 'improve';
    if (!improving && !aiForm.topic.trim()) {
      setAiError('Escreva o tema do vídeo.');
      return;
    }
    if (improving && !active?.text.trim()) {
      setAiError('O roteiro atual está vazio. Use “Novo roteiro com ChatGPT”.');
      return;
    }
    setAiBusy(true);
    setAiError('');
    try {
      const result = await generateTeleprompterScript({
        topic: improving ? '' : aiForm.topic,
        format: aiForm.format,
        tone: aiForm.tone,
        duration_seconds: Number(aiForm.duration),
        language: settings.lang === 'en-US' || settings.lang === 'es-ES' ? settings.lang : 'pt-BR',
        notes: aiForm.notes,
        base_text: improving ? active.text : '',
        instruction: improving ? aiForm.instruction : '',
      });
      if (improving) {
        setAiUndo({ scriptId: active.id, text: active.text });
        updateActive({ text: result.text });
      } else {
        const script = { ...newScript(result.text), title: result.title || aiForm.topic.slice(0, 80) };
        setScripts((current) => [script, ...current]);
        setActiveId(script.id);
        setAiUndo(null);
      }
      setAiOpen(false);
    } catch (error) {
      setAiError(error?.message || 'Não foi possível gerar o roteiro agora.');
    } finally {
      setAiBusy(false);
    }
  };

  const undoAi = () => {
    if (!aiUndo) return;
    setScripts((current) => current.map((script) => (
      script.id === aiUndo.scriptId ? { ...script, text: aiUndo.text, updatedAt: Date.now() } : script
    )));
    setActiveId(aiUndo.scriptId);
    setAiUndo(null);
  };

  const aiReady = backend.available && backend.aiConfigured;
  const aiHint = !backend.checked
    ? 'Verificando…'
    : !backend.available
      ? (backend.reason === 'forbidden'
        ? 'O Teleprompter não está liberado no plano deste workspace.'
        : 'Disponível depois da instalação do pacote do Teleprompter no servidor.')
      : !backend.aiConfigured
        ? 'Configure a chave do ChatGPT no Painel de APIs.'
        : '';

  // ---------- Controls visibility ----------
  const pokeControls = useCallback(() => {
    setControlsVisible(true);
    window.clearTimeout(hideTimerRef.current);
    hideTimerRef.current = window.setTimeout(() => {
      if (playingRef.current) setControlsVisible(false);
    }, 3000);
  }, []);

  // ---------- Voice recognition ----------
  const stopListening = useCallback(() => {
    wantListeningRef.current = false;
    const recognition = recognitionRef.current;
    recognitionRef.current = null;
    if (recognition) {
      recognition.onend = null;
      try { recognition.abort(); } catch { /* already stopped */ }
    }
  }, []);

  const startListening = useCallback(() => {
    if (!SpeechRecognition) return;
    wantListeningRef.current = true;
    setVoiceError('');

    const launch = () => {
      if (!wantListeningRef.current) return;
      const recognition = new SpeechRecognition();
      recognition.lang = settingsRef.current.lang;
      recognition.continuous = true;
      recognition.interimResults = true;
      recognition.maxAlternatives = 1;
      recognition.onresult = (event) => {
        let text = '';
        for (let i = Math.max(0, event.results.length - 3); i < event.results.length; i += 1) {
          text += ` ${event.results[i][0].transcript}`;
        }
        const heard = spokenWords(text, 8);
        setCursor((current) => advanceCursor(parsedRef.current.words, heard, current));
      };
      recognition.onerror = (event) => {
        if (event.error === 'not-allowed' || event.error === 'service-not-allowed') {
          wantListeningRef.current = false;
          setVoiceError('O microfone foi bloqueado. Libere o acesso ao microfone nas permissões do navegador.');
          setPlaying(false);
        } else if (event.error === 'network') {
          setVoiceError('Sem conexão com o serviço de voz. Tentando de novo…');
        }
      };
      recognition.onend = () => {
        // Browsers stop recognition after silences; restart while still wanted.
        if (wantListeningRef.current) window.setTimeout(launch, 250);
      };
      recognitionRef.current = recognition;
      try {
        recognition.start();
      } catch {
        window.setTimeout(launch, 500);
      }
    };

    launch();
  }, [SpeechRecognition]);

  // ---------- Play / pause ----------
  const beginPlaying = useCallback(() => {
    setPlaying(true);
    if (settingsRef.current.mode === 'voice' && SpeechRecognition) startListening();
  }, [SpeechRecognition, startListening]);

  const pause = useCallback(() => {
    setPlaying(false);
    setCountdown(0);
    stopListening();
    setControlsVisible(true);
  }, [stopListening]);

  const play = useCallback(() => {
    if (settingsRef.current.countdown) setCountdown(3);
    else beginPlaying();
  }, [beginPlaying]);

  const togglePlay = useCallback(() => {
    if (playingRef.current || countdown > 0) pause();
    else play();
  }, [countdown, pause, play]);

  useEffect(() => {
    if (countdown <= 0) return undefined;
    const timer = window.setTimeout(() => {
      if (countdown === 1) {
        setCountdown(0);
        beginPlaying();
      } else {
        setCountdown(countdown - 1);
      }
    }, 1000);
    return () => window.clearTimeout(timer);
  }, [countdown, beginPlaying]);

  useEffect(() => {
    if (playing) pokeControls();
  }, [playing, pokeControls]);

  // ---------- Camera ----------
  const refreshCameraDevices = useCallback(async () => {
    try {
      const devices = await navigator.mediaDevices.enumerateDevices();
      // Labels only appear after the user has allowed the camera once.
      setCameraDevices(devices.filter((device) => device.kind === 'videoinput' && device.label));
    } catch {
      setCameraDevices([]);
    }
  }, []);

  const closeCamera = useCallback(() => {
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    setCameraStream(null);
  }, []);

  const openCamera = useCallback(async (source = settingsRef.current.cameraSource) => {
    if (!cameraSupported()) {
      setCameraError('Este navegador não consegue gravar vídeo. Use o Chrome, o Edge ou o Safari atualizados.');
      return;
    }
    closeCamera();
    setCameraBusy(true);
    setCameraError('');
    const options = { aspect: settingsRef.current.cameraAspect, ...sourceToOptions(source) };
    try {
      let stream;
      try {
        stream = await navigator.mediaDevices.getUserMedia(cameraConstraints(options));
      } catch (error) {
        // A camera chosen earlier may be gone: fall back to the front camera.
        if (!options.deviceId || (error?.name !== 'OverconstrainedError' && error?.name !== 'NotFoundError')) throw error;
        stream = await navigator.mediaDevices.getUserMedia(cameraConstraints({ aspect: options.aspect, facing: 'user' }));
      }
      streamRef.current = stream;
      setCameraStream(stream);
      refreshCameraDevices();
    } catch (error) {
      setCameraError(cameraErrorMessage(error));
    } finally {
      setCameraBusy(false);
    }
  }, [closeCamera, refreshCameraDevices]);

  useEffect(() => {
    if (videoRef.current) videoRef.current.srcObject = cameraStream;
  }, [cameraStream, stageOpen]);

  useEffect(() => {
    if (cameraSupported()) refreshCameraDevices();
  }, [refreshCameraDevices]);

  const switchCamera = () => {
    if (recording) return;
    const current = settingsRef.current.cameraSource;
    let next;
    if (cameraDevices.length > 1) {
      const activeId = streamRef.current?.getVideoTracks()[0]?.getSettings?.().deviceId;
      const index = cameraDevices.findIndex((device) => device.deviceId === activeId);
      next = `device:${cameraDevices[(index + 1) % cameraDevices.length].deviceId}`;
    } else {
      next = current === 'facing:environment' ? 'facing:user' : 'facing:environment';
    }
    updateSettings({ cameraSource: next });
    openCamera(next);
    pokeControls();
  };

  // ---------- Recording ----------
  const cancelForgeUpload = useCallback(() => {
    const upload = forgeUploadRef.current;
    forgeUploadRef.current = null;
    forgeCancelledRef.current = true;
    if (upload) upload.abort(true).catch(() => {});
    setForgeUpload({ status: 'idle', progress: 0, videoId: '', error: '' });
  }, []);

  // Closes the review window. A take kept on the device stays in the list.
  const discardTake = useCallback(() => {
    cancelForgeUpload();
    if (takeRef.current?.url) URL.revokeObjectURL(takeRef.current.url);
    takeRef.current = null;
    setTake(null);
  }, [cancelForgeUpload]);

  const patchTakeMeta = (id, patch) => {
    setTakes((current) => sortTakes(current.map((item) => (item.id === id ? { ...item, ...patch } : item))));
    if (takeRef.current?.id === id) {
      Object.assign(takeRef.current, patch);
      setTake((current) => (current?.id === id ? { ...current, ...patch } : current));
    }
    updateTakeMeta(id, patch).catch(() => {});
  };

  const toggleStar = (item) => patchTakeMeta(item.id, { starred: !item.starred });

  const openStoredTake = async (item) => {
    try {
      const record = await loadTake(item.id);
      if (!record?.blob) throw new Error('missing');
      if (takeRef.current?.url) URL.revokeObjectURL(takeRef.current.url);
      const next = { ...record, url: URL.createObjectURL(record.blob), stored: true };
      takeRef.current = next;
      setTake(next);
      setForgeUpload({ status: 'idle', progress: 0, videoId: '', error: '' });
    } catch {
      window.alert('Não foi possível abrir esta gravação. Ela pode ter sido apagada pelo navegador.');
      setTakes((current) => current.filter((entry) => entry.id !== item.id));
    }
  };

  const removeStoredTake = async (item) => {
    if (!window.confirm(`Apagar a tomada ${item.number} deste aparelho?`)) return;
    try { await deleteTake(item.id); } catch { /* already gone */ }
    setTakes((current) => current.filter((entry) => entry.id !== item.id));
    if (takeRef.current?.id === item.id) discardTake();
    refreshStorageInfo();
  };

  const startRecording = () => {
    const stream = streamRef.current;
    if (!stream || recorderRef.current) return;
    const mimeType = pickMimeType((type) => window.MediaRecorder.isTypeSupported(type));
    let recorder;
    try {
      recorder = new window.MediaRecorder(stream, mimeType ? { mimeType, videoBitsPerSecond: 8_000_000 } : undefined);
    } catch {
      setCameraError('Este navegador não conseguiu iniciar a gravação.');
      return;
    }
    chunksRef.current = [];
    recorder.ondataavailable = (event) => {
      if (event.data && event.data.size > 0) chunksRef.current.push(event.data);
    };
    recorder.onstop = () => {
      const type = baseMimeType(recorder.mimeType || mimeType);
      const blob = new Blob(chunksRef.current, { type });
      chunksRef.current = [];
      recorderRef.current = null;
      if (!blob.size) {
        setCameraError('A gravação ficou vazia. Tente de novo.');
        return;
      }
      const duration = (performance.now() - recordStartRef.current) / 1000;
      const name = recordingFileName(active?.title, new Date(), fileExtension(type));
      const next = {
        id: newTakeId(),
        scriptId: active?.id || '',
        scriptTitle: active?.title || '',
        number: nextTakeNumber(takesRef.current),
        createdAt: Date.now(),
        starred: false,
        blob,
        url: URL.createObjectURL(blob),
        type,
        name,
        size: blob.size,
        duration,
        saved: false,
        stored: false,
      };
      if (takeRef.current?.url) URL.revokeObjectURL(takeRef.current.url);
      takeRef.current = next;
      setTake(next);
      setForgeUpload({ status: 'idle', progress: 0, videoId: '', error: '' });
      // Keep every take on the device so nothing is lost if the page closes.
      const { url: _url, stored: _stored, ...record } = next;
      saveTake(record)
        .then(() => {
          if (takeRef.current?.id === next.id) {
            takeRef.current.stored = true;
            setTake((current) => (current?.id === next.id ? { ...current, stored: true } : current));
          }
          setTakes((current) => sortTakes([takeMetadata(record), ...current]));
          setTakesBlocked(false);
          requestPersistentStorage();
          refreshStorageInfo();
        })
        .catch(() => setTakesBlocked(true));
    };
    recorderRef.current = recorder;
    recordStartRef.current = performance.now();
    setRecordSeconds(0);
    recorder.start(1000);
    setRecording(true);
    // Recording starts first, so the countdown becomes a natural lead-in.
    positionRef.current = 0;
    setCursor(0);
    if (!playingRef.current) play();
  };

  const stopRecording = useCallback(() => {
    const recorder = recorderRef.current;
    if (recorder && recorder.state !== 'inactive') {
      try { recorder.stop(); } catch { /* already stopped */ }
    }
    setRecording(false);
    pause();
  }, [pause]);

  const toggleRecording = () => {
    if (recording) stopRecording();
    else if (streamRef.current) startRecording();
  };
  const toggleRecordingRef = useRef(toggleRecording);
  toggleRecordingRef.current = toggleRecording;

  useEffect(() => {
    if (!recording) return undefined;
    const timer = window.setInterval(() => {
      setRecordSeconds((performance.now() - recordStartRef.current) / 1000);
    }, 250);
    return () => window.clearInterval(timer);
  }, [recording]);

  const markTakeSaved = () => {
    const current = takeRef.current;
    if (!current) return;
    if (current.stored) patchTakeMeta(current.id, { saved: true });
    else {
      current.saved = true;
      setTake((value) => (value ? { ...value, saved: true } : value));
    }
  };

  const downloadTake = () => {
    if (!take) return;
    const link = document.createElement('a');
    link.href = take.url;
    link.download = take.name;
    document.body.appendChild(link);
    link.click();
    link.remove();
    markTakeSaved();
  };

  const takeFile = take ? new File([take.blob], take.name, { type: take.type }) : null;
  const canShareTake = Boolean(takeFile && navigator.canShare?.({ files: [takeFile] }));

  const shareTake = async () => {
    if (!takeFile) return;
    try {
      await navigator.share({ files: [takeFile], title: active?.title || 'Gravação' });
      markTakeSaved();
    } catch {
      // The user closed the share sheet.
    }
  };

  const sendToForgeMax = async () => {
    if (!take || forgeUpload.status === 'uploading') return;
    const file = new File([take.blob], take.name, { type: take.type });
    setForgeUpload({ status: 'uploading', progress: 0, videoId: '', error: '' });
    forgeCancelledRef.current = false;
    try {
      const uploaded = await uploadForgeMaxVideo(file, {
        onUploadReady: (upload) => { forgeUploadRef.current = upload; },
        onProgress: (sent, total) => {
          const progress = total ? Math.min(100, Math.round((sent / total) * 100)) : 0;
          setForgeUpload((current) => (current.status === 'uploading' ? { ...current, progress } : current));
        },
      });
      forgeUploadRef.current = null;
      if (forgeCancelledRef.current) return;
      markTakeSaved();
      setForgeUpload({ status: 'done', progress: 100, videoId: uploaded?.id || '', error: '' });
    } catch (error) {
      forgeUploadRef.current = null;
      if (forgeCancelledRef.current) return; // cancelled by the user
      setForgeUpload({ status: 'error', progress: 0, videoId: '', error: error?.message || 'Falha ao enviar para o Forge Max.' });
    }
  };

  const openInForgeMax = () => {
    const videoId = forgeUpload.videoId;
    closeStage();
    discardTake();
    navigate(videoId ? `/forge-max?video=${encodeURIComponent(videoId)}` : '/forge-max');
  };

  const confirmDiscard = () => (
    !takeRef.current
    || takeRef.current.saved
    || takeRef.current.stored
    || window.confirm('Este vídeo não foi guardado neste aparelho nem baixado. Descartar mesmo assim?')
  );

  const recordAgain = () => {
    if (forgeUpload.status === 'uploading' && !window.confirm('O envio para o Forge Max ainda não terminou. Cancelar o envio?')) return;
    if (!confirmDiscard()) return;
    discardTake();
    positionRef.current = 0;
    setCursor(0);
    setControlsVisible(true);
  };

  const closeTake = () => {
    if (forgeUpload.status === 'uploading' && !window.confirm('O envio para o Forge Max ainda não terminou. Cancelar o envio?')) return;
    if (!confirmDiscard()) return;
    discardTake();
  };

  // ---------- Stage open / close ----------
  const requestWakeLock = useCallback(async () => {
    try {
      if ('wakeLock' in navigator && document.visibilityState === 'visible') {
        wakeLockRef.current = await navigator.wakeLock.request('screen');
      }
    } catch {
      // Not supported or refused: the prompter still works.
    }
  }, []);

  const openStage = () => {
    positionRef.current = 0;
    setCursor(0);
    setProgress(0);
    setVoiceError('');
    setControlsVisible(true);
    setCameraError('');
    setStageOpen(true);
    requestWakeLock();
    const element = document.documentElement;
    if (element.requestFullscreen) element.requestFullscreen().catch(() => {});
    if (settingsRef.current.camera) openCamera();
  };

  const closeStage = useCallback(() => {
    if (recorderRef.current) stopRecording();
    pause();
    closeCamera();
    setStageOpen(false);
    try { wakeLockRef.current?.release(); } catch { /* ignore */ }
    wakeLockRef.current = null;
    if (document.fullscreenElement && document.exitFullscreen) document.exitFullscreen().catch(() => {});
  }, [pause, stopRecording, closeCamera]);

  useEffect(() => {
    if (!stageOpen) return undefined;
    const onVisibility = () => {
      if (document.visibilityState === 'visible') requestWakeLock();
    };
    document.addEventListener('visibilitychange', onVisibility);
    return () => document.removeEventListener('visibilitychange', onVisibility);
  }, [stageOpen, requestWakeLock]);

  useEffect(() => () => {
    stopListening();
    window.clearTimeout(hideTimerRef.current);
    try { wakeLockRef.current?.release(); } catch { /* ignore */ }
    const recorder = recorderRef.current;
    if (recorder) {
      recorder.onstop = null;
      try { recorder.stop(); } catch { /* ignore */ }
    }
    streamRef.current?.getTracks().forEach((track) => track.stop());
    if (takeRef.current?.url) URL.revokeObjectURL(takeRef.current.url);
    forgeUploadRef.current?.abort().catch(() => {});
  }, [stopListening]);

  // Warn before leaving the page with an unsaved recording.
  useEffect(() => {
    if (!recording && !(take && !take.saved && !take.stored)) return undefined;
    const onBeforeUnload = (event) => {
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, [recording, take]);

  // ---------- Scrolling loop ----------
  useEffect(() => {
    if (!stageOpen) return undefined;
    let frame = 0;
    let last = performance.now();

    const tick = (now) => {
      const dt = Math.min(0.1, (now - last) / 1000);
      last = now;
      const scroller = scrollerRef.current;
      if (scroller) {
        const current = settingsRef.current;
        const max = scroller.scrollHeight - scroller.clientHeight;
        if (current.mode === 'voice' && getSpeechRecognition()) {
          const word = textRef.current?.querySelector(`[data-i="${Math.max(0, cursorRef.current - 1)}"]`);
          if (word && cursorRef.current > 0) {
            const target = clamp(word.offsetTop - scroller.clientHeight * MARKER_RATIO + current.fontSize * 0.5, 0, max);
            positionRef.current += (target - positionRef.current) * Math.min(1, dt * 5);
          }
        } else if (playingRef.current) {
          positionRef.current += current.speed * current.fontSize * 0.2 * dt;
          if (positionRef.current >= max) {
            positionRef.current = max;
            setPlaying(false);
            setControlsVisible(true);
          }
        }
        positionRef.current = clamp(positionRef.current, 0, Math.max(0, max));
        if (Math.abs(scroller.scrollTop - positionRef.current) >= 0.5) scroller.scrollTop = positionRef.current;
        const ratio = max > 0 ? positionRef.current / max : 0;
        setProgress((previous) => (Math.abs(previous - ratio) > 0.005 ? ratio : previous));
      }
      frame = requestAnimationFrame(tick);
    };

    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [stageOpen]);

  // Manual scrolling (finger, mouse wheel) moves the reading position.
  const handleScroll = () => {
    const scroller = scrollerRef.current;
    if (!scroller) return;
    if (Math.abs(scroller.scrollTop - positionRef.current) > 2) positionRef.current = scroller.scrollTop;
  };

  // ---------- Jumps ----------
  const jump = useCallback((direction) => {
    const scroller = scrollerRef.current;
    if (settingsRef.current.mode === 'voice' && getSpeechRecognition()) {
      setCursor((current) => clamp(current + direction * VOICE_JUMP_WORDS, 0, parsedRef.current.words.length));
    } else if (scroller) {
      positionRef.current += direction * scroller.clientHeight * 0.3;
    }
    pokeControls();
  }, [pokeControls]);

  const restart = useCallback(() => {
    positionRef.current = 0;
    setCursor(0);
    pokeControls();
  }, [pokeControls]);

  const changeSpeed = useCallback((delta) => {
    setSettings((current) => ({ ...current, speed: clamp(Math.round((current.speed + delta) * 10) / 10, 0.5, 20) }));
    pokeControls();
  }, [pokeControls]);

  const changeFont = useCallback((delta) => {
    setSettings((current) => ({ ...current, fontSize: clamp(current.fontSize + delta, 18, 160) }));
    pokeControls();
  }, [pokeControls]);

  // ---------- Keyboard and presentation remotes ----------
  useEffect(() => {
    if (!stageOpen) return undefined;
    const onKey = (event) => {
      const handlers = {
        ' ': togglePlay,
        Enter: togglePlay,
        ArrowUp: () => changeSpeed(0.5),
        ArrowDown: () => changeSpeed(-0.5),
        ArrowLeft: () => jump(-1),
        PageUp: () => jump(-1),
        ArrowRight: () => jump(1),
        PageDown: () => jump(1),
        '+': () => changeFont(4),
        '=': () => changeFont(4),
        '-': () => changeFont(-4),
        Home: restart,
        Escape: closeStage,
        m: () => updateSettings({ mirror: !settingsRef.current.mirror }),
        M: () => updateSettings({ mirror: !settingsRef.current.mirror }),
        r: () => toggleRecordingRef.current?.(),
        R: () => toggleRecordingRef.current?.(),
      };
      // The review window has its own buttons; keep keys from acting behind it.
      if (takeRef.current) return;
      const handler = handlers[event.key];
      if (!handler) return;
      event.preventDefault();
      handler();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [stageOpen, togglePlay, changeSpeed, changeFont, jump, restart, closeStage]);

  const handleStageClick = (event) => {
    if (event.target.closest('.tp-controls, .tp-close, .tp-camera-bar')) return;
    const wordIndex = event.target.dataset?.i;
    if (voiceMode && wordIndex !== undefined) {
      setCursor(Number(wordIndex) + 1);
      pokeControls();
      return;
    }
    if (!voiceMode) togglePlay();
    pokeControls();
  };

  // ---------- Derived values ----------
  const wordCount = parsed.words.length;
  const estimatedSeconds = (wordCount / WORDS_PER_MINUTE) * 60;
  const stageStyle = {
    '--tp-font': `${settings.fontSize}px`,
    '--tp-line': settings.lineHeight,
    '--tp-width': `${settings.width}%`,
  };

  return (
    <div className="tp-page">
      <header className="tp-header">
        <div>
          <span className="tp-kicker"><ScrollText size={15} /> GRAVAÇÃO COM ROTEIRO</span>
          <h1>Teleprompter</h1>
          <p>Leia o roteiro olhando para a câmera, no computador, celular ou tablet.</p>
        </div>
      </header>

      <div className="tp-layout">
        <aside className="tp-panel tp-library">
          <div className="tp-panel-title">
            <strong>Roteiros</strong>
            <div className="tp-library-actions">
              <button type="button" onClick={() => fileInputRef.current?.click()} title="Importar arquivo .txt"><FileUp size={16} /></button>
              <button type="button" onClick={addScript} title="Novo roteiro"><Plus size={16} /></button>
            </div>
            <input ref={fileInputRef} type="file" accept=".txt,.md,text/plain" hidden onChange={importFile} />
          </div>
          <ul>
            {scripts.map((script) => (
              <li key={script.id} className={script.id === active.id ? 'active' : ''}>
                <button type="button" className="tp-library-item" onClick={() => setActiveId(script.id)}>
                  <span>{script.title || 'Sem título'}</span>
                  <small>{tokenizeScript(script.text).words.length} palavras</small>
                </button>
                <button type="button" className="tp-library-delete" onClick={() => removeScript(script.id)} aria-label={`Excluir ${script.title}`}><Trash2 size={14} /></button>
              </li>
            ))}
          </ul>
        </aside>

        <section className="tp-panel tp-editor">
          <div className="tp-ai-bar">
            <button type="button" className="tp-ai-button" onClick={() => openAi('new')} disabled={!aiReady} title={aiHint || 'Escrever um roteiro novo com o ChatGPT'}>
              <Sparkles size={16} /> Novo roteiro com ChatGPT
            </button>
            <button type="button" className="tp-ai-button ghost" onClick={() => openAi('improve')} disabled={!aiReady || !wordCount} title={aiHint || 'Reescrever o roteiro aberto com o ChatGPT'}>
              <Wand2 size={16} /> Melhorar este roteiro
            </button>
            {aiUndo && aiUndo.scriptId === active.id && (
              <button type="button" className="tp-ai-button ghost" onClick={undoAi}><Undo2 size={16} /> Desfazer</button>
            )}
            {aiHint && backend.checked && <small className="tp-ai-hint">{aiHint}</small>}
          </div>
          <input
            className="tp-title-input"
            value={active.title}
            onChange={(event) => updateActive({ title: event.target.value })}
            placeholder="Título do roteiro"
            aria-label="Título do roteiro"
          />
          <textarea
            value={active.text}
            onChange={(event) => updateActive({ text: event.target.value })}
            placeholder="Cole ou escreva o seu roteiro aqui…"
            aria-label="Texto do roteiro"
          />
          <div className="tp-editor-meta">
            <span>{wordCount} palavras</span>
            <span>≈ {formatDuration(estimatedSeconds)} de leitura</span>
            <span className={`tp-sync ${syncState}`}>
              {syncState === 'synced' && <><Cloud size={13} /> Sincronizado entre aparelhos</>}
              {syncState === 'syncing' && <><Cloud size={13} /> Sincronizando…</>}
              {syncState === 'error' && <><CloudOff size={13} /> Sem conexão: salvo neste aparelho, sincroniza depois</>}
              {syncState === 'local' && <>Salvo neste navegador</>}
            </span>
          </div>

          <div className="tp-takes">
            <div className="tp-takes-head">
              <strong><Film size={16} /> Gravações deste roteiro {takes.length > 0 && <small>({takes.length})</small>}</strong>
              {storageInfo?.quota > 0 && (
                <small>{formatBytes(storageInfo.usage)} usados de {formatBytes(storageInfo.quota)} neste aparelho</small>
              )}
            </div>
            {takesBlocked && (
              <p className="tp-hint warn">Este navegador não deixa guardar gravações (modo anônimo?). Baixe cada vídeo ao terminar.</p>
            )}
            {!takesBlocked && takes.length === 0 && (
              <p className="tp-hint">Nenhuma gravação ainda. Ative “Gravar com a câmera” nos ajustes: cada tomada fica guardada aqui.</p>
            )}
            {takes.length > 0 && (
              <ul>
                {takes.map((item) => (
                  <li key={item.id} className={item.starred ? 'starred' : ''}>
                    <button type="button" className={`tp-star ${item.starred ? 'on' : ''}`} onClick={() => toggleStar(item)} aria-label={item.starred ? 'Desmarcar melhor tomada' : 'Marcar como melhor tomada'}>
                      <Star size={16} fill={item.starred ? 'currentColor' : 'none'} />
                    </button>
                    <button type="button" className="tp-take-open" onClick={() => openStoredTake(item)}>
                      <strong>Tomada {item.number}</strong>
                      <small>
                        {formatClock(item.duration)} · {formatBytes(item.size)} · {new Date(item.createdAt).toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })}
                        {item.saved ? ' · baixada/enviada' : ''}
                      </small>
                    </button>
                    <button type="button" className="tp-take-icon" onClick={() => openStoredTake(item)} aria-label={`Assistir tomada ${item.number}`}><Play size={16} /></button>
                    <button type="button" className="tp-take-icon danger" onClick={() => removeStoredTake(item)} aria-label={`Apagar tomada ${item.number}`}><Trash2 size={16} /></button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </section>

        <aside className="tp-panel tp-settings">
          <strong className="tp-panel-title">Ajustes</strong>

          <div className="tp-mode">
            <button type="button" className={settings.mode === 'auto' ? 'active' : ''} onClick={() => updateSettings({ mode: 'auto' })}>
              <Gauge size={16} /> Rolagem automática
            </button>
            <button
              type="button"
              className={settings.mode === 'voice' ? 'active' : ''}
              onClick={() => updateSettings({ mode: 'voice' })}
              disabled={!voiceSupported}
            >
              <Mic size={16} /> Seguir a voz
            </button>
          </div>
          {!voiceSupported && (
            <p className="tp-hint warn">Este navegador não reconhece voz. Use o Chrome ou o Edge para o modo “Seguir a voz”.</p>
          )}
          {voiceSupported && settings.mode === 'voice' && (
            <p className="tp-hint">O texto rola conforme você fala. Precisa de internet e de permissão do microfone.</p>
          )}

          {settings.mode === 'auto' && (
            <label className="tp-range">
              <span>Velocidade <b>{settings.speed.toFixed(1)}</b></span>
              <input type="range" min="0.5" max="20" step="0.5" value={settings.speed} onChange={(event) => updateSettings({ speed: Number(event.target.value) })} />
            </label>
          )}
          <label className="tp-range">
            <span>Tamanho da letra <b>{settings.fontSize}px</b></span>
            <input type="range" min="18" max="160" step="2" value={settings.fontSize} onChange={(event) => updateSettings({ fontSize: Number(event.target.value) })} />
          </label>
          <label className="tp-range">
            <span>Espaço entre linhas <b>{settings.lineHeight.toFixed(2)}</b></span>
            <input type="range" min="1.1" max="2.2" step="0.05" value={settings.lineHeight} onChange={(event) => updateSettings({ lineHeight: Number(event.target.value) })} />
          </label>
          <label className="tp-range">
            <span>Largura do texto <b>{settings.width}%</b></span>
            <input type="range" min="40" max="100" step="5" value={settings.width} onChange={(event) => updateSettings({ width: Number(event.target.value) })} />
          </label>

          <div className="tp-toggles">
            <button type="button" className={settings.align === 'left' ? 'active' : ''} onClick={() => updateSettings({ align: 'left' })} title="Alinhar à esquerda"><AlignLeft size={16} /></button>
            <button type="button" className={settings.align === 'center' ? 'active' : ''} onClick={() => updateSettings({ align: 'center' })} title="Centralizar"><AlignCenter size={16} /></button>
            <button type="button" className={settings.mirror ? 'active' : ''} onClick={() => updateSettings({ mirror: !settings.mirror })} title="Espelhar (para vidro de teleprompter)"><FlipHorizontal size={16} /> Espelhar</button>
          </div>
          <label className="tp-check">
            <input type="checkbox" checked={settings.marker} onChange={(event) => updateSettings({ marker: event.target.checked })} />
            Linha guia de leitura
          </label>
          <label className="tp-check">
            <input type="checkbox" checked={settings.countdown} onChange={(event) => updateSettings({ countdown: event.target.checked })} />
            Contagem regressiva de 3 segundos
          </label>

          <div className="tp-camera-settings">
            <label className="tp-check tp-check-strong">
              <input
                type="checkbox"
                checked={settings.camera}
                disabled={!cameraSupported()}
                onChange={(event) => updateSettings({ camera: event.target.checked })}
              />
              <Camera size={16} /> Gravar com a câmera
            </label>
            {!cameraSupported() && (
              <p className="tp-hint warn">Este navegador não grava vídeo. Use o Chrome, o Edge ou o Safari atualizados.</p>
            )}
            {settings.camera && cameraSupported() && (
              <>
                <div className="tp-mode">
                  <button type="button" className={settings.cameraAspect === '9:16' ? 'active' : ''} onClick={() => updateSettings({ cameraAspect: '9:16' })}>
                    Vertical 9:16
                  </button>
                  <button type="button" className={settings.cameraAspect === '16:9' ? 'active' : ''} onClick={() => updateSettings({ cameraAspect: '16:9' })}>
                    Horizontal 16:9
                  </button>
                </div>
                <label className="tp-select">
                  <span>Câmera</span>
                  <select value={settings.cameraSource} onChange={(event) => updateSettings({ cameraSource: event.target.value })}>
                    <option value="facing:user">Frontal (selfie)</option>
                    <option value="facing:environment">Traseira</option>
                    {cameraDevices.map((device) => (
                      <option key={device.deviceId} value={`device:${device.deviceId}`}>{device.label}</option>
                    ))}
                  </select>
                </label>
                <p className="tp-hint">
                  O vídeo é gravado só no seu aparelho; o texto não aparece na gravação. Na tela de leitura, toque no botão vermelho para gravar.
                  {settings.mode === 'voice' ? ' Em alguns celulares Android, gravar e seguir a voz ao mesmo tempo pode falhar; se acontecer, use a rolagem automática.' : ''}
                </p>
              </>
            )}
          </div>

          <button type="button" className="tp-start" onClick={openStage} disabled={!wordCount}>
            {settings.camera ? <Camera size={18} /> : <Play size={18} />} {settings.camera ? 'Abrir câmera e teleprompter' : 'Iniciar teleprompter'}
          </button>
          <p className="tp-hint keys">
            Teclado ou controle: Espaço inicia/pausa · ↑↓ velocidade · ←→ voltar/avançar · +/− letra · M espelha{settings.camera ? ' · R grava' : ''} · Esc sai
          </p>
        </aside>
      </div>

      <button type="button" className="tp-start tp-start-floating" onClick={openStage} disabled={!wordCount}>
        <Play size={18} /> Iniciar
      </button>

      {stageOpen && (
        <div
          ref={stageRef}
          className={`tp-stage ${controlsVisible ? 'show-controls' : ''} ${settings.camera && settings.showCamera && cameraStream ? 'over-camera' : ''}`}
          style={stageStyle}
          onClick={handleStageClick}
          onMouseMove={pokeControls}
        >
          {settings.camera && (
            <>
              <video
                ref={videoRef}
                className={`tp-camera ${sourceToOptions(settings.cameraSource).facing === 'user' ? 'selfie' : ''} ${settings.showCamera ? '' : 'hidden'}`}
                autoPlay
                muted
                playsInline
              />
              {settings.showCamera && cameraStream && <div className="tp-camera-dim" aria-hidden="true" />}
            </>
          )}
          <div className="tp-progress"><span style={{ width: `${progress * 100}%` }} /></div>
          <div ref={scrollerRef} className="tp-stage-scroll" onScroll={handleScroll}>
            <div
              ref={textRef}
              className={`tp-stage-text align-${settings.align} ${settings.mirror ? 'mirror' : ''} ${voiceMode ? 'voice' : ''}`}
            >
              {parsed.paragraphs.map((paragraph, index) => (
                <p key={index}>
                  {paragraph.length === 0 ? ' ' : paragraph.map((word) => (
                    <span key={word.index} data-i={word.index} className={voiceMode && word.index < cursor ? 'read' : ''}>
                      {word.display}{' '}
                    </span>
                  ))}
                </p>
              ))}
            </div>
          </div>

          {settings.marker && <div className="tp-marker" aria-hidden="true" />}

          {countdown > 0 && <div className="tp-countdown">{countdown}</div>}

          {(voiceError || cameraError) && <div className="tp-voice-error">{cameraError || voiceError}</div>}

          {settings.camera && (
            <div className="tp-camera-bar">
              {recording && (
                <span className="tp-rec-badge"><span className="tp-rec-dot" /> REC {formatClock(recordSeconds)}</span>
              )}
              {cameraBusy && <span className="tp-rec-badge muted">Abrindo câmera…</span>}
              {!cameraBusy && !cameraStream && !recording && (
                <button type="button" className="tp-camera-retry" onClick={() => openCamera()}><RefreshCcw size={16} /> Abrir câmera</button>
              )}
              {cameraStream && !recording && (
                <button type="button" onClick={switchCamera} title="Trocar câmera" aria-label="Trocar câmera"><SwitchCamera size={20} /></button>
              )}
              {cameraStream && (
                <button
                  type="button"
                  className={settings.showCamera ? '' : 'active'}
                  onClick={() => { updateSettings({ showCamera: !settings.showCamera }); pokeControls(); }}
                  title={settings.showCamera ? 'Esconder imagem da câmera (continua gravando)' : 'Mostrar imagem da câmera'}
                  aria-label={settings.showCamera ? 'Esconder imagem da câmera' : 'Mostrar imagem da câmera'}
                >
                  {settings.showCamera ? <Eye size={20} /> : <EyeOff size={20} />}
                </button>
              )}
            </div>
          )}

          <button type="button" className="tp-close" onClick={closeStage} aria-label="Sair do teleprompter"><X size={22} /></button>

          <div className="tp-controls" role="toolbar" aria-label="Controles do teleprompter">
            <button type="button" onClick={restart} title="Voltar ao início"><RotateCcw size={20} /></button>
            {!voiceMode && (
              <>
                <button type="button" onClick={() => changeSpeed(-0.5)} title="Mais devagar"><Minus size={20} /></button>
                <span className="tp-controls-value"><Gauge size={14} />{settings.speed.toFixed(1)}</span>
                <button type="button" onClick={() => changeSpeed(0.5)} title="Mais rápido"><Plus size={20} /></button>
              </>
            )}
            <button type="button" className="tp-play" onClick={togglePlay} title={playing ? 'Pausar' : 'Iniciar'}>
              {voiceMode
                ? (playing ? <MicOff size={24} /> : <Mic size={24} />)
                : (playing || countdown > 0 ? <Pause size={24} /> : <Play size={24} />)}
            </button>
            <button type="button" onClick={() => changeFont(-4)} title="Letra menor"><Type size={15} /><Minus size={12} /></button>
            <button type="button" onClick={() => changeFont(4)} title="Letra maior"><Type size={20} /><Plus size={12} /></button>
            {settings.camera ? (
              <button
                type="button"
                className={`tp-record ${recording ? 'recording' : ''}`}
                onClick={toggleRecording}
                disabled={!cameraStream && !recording}
                title={recording ? 'Parar gravação' : 'Gravar'}
                aria-label={recording ? 'Parar gravação' : 'Gravar'}
              >
                {recording ? <Square size={18} fill="currentColor" /> : <span className="tp-record-dot" />}
              </button>
            ) : (
              <button type="button" className={settings.mirror ? 'active' : ''} onClick={() => updateSettings({ mirror: !settings.mirror })} title="Espelhar"><FlipHorizontal size={20} /></button>
            )}
          </div>
        </div>
      )}

      {aiOpen && (
        <div className="tp-review" role="dialog" aria-modal="true" aria-label="Roteiro com ChatGPT">
          <div className="tp-review-card tp-ai-card">
            <div className="tp-review-head">
              <strong><Sparkles size={18} /> {aiForm.mode === 'improve' ? 'Melhorar roteiro com ChatGPT' : 'Novo roteiro com ChatGPT'}</strong>
              <button type="button" className="tp-review-close" onClick={() => !aiBusy && setAiOpen(false)} aria-label="Fechar"><X size={20} /></button>
            </div>
            {aiForm.mode === 'new' ? (
              <label className="tp-field">
                <span>Tema do vídeo</span>
                <textarea
                  rows={3}
                  value={aiForm.topic}
                  onChange={(event) => setAiForm({ ...aiForm, topic: event.target.value })}
                  placeholder="Ex.: 5 animes que todo mundo deveria assistir em 2026"
                  maxLength={1500}
                  autoFocus
                />
              </label>
            ) : (
              <label className="tp-field">
                <span>O que melhorar? (opcional)</span>
                <input
                  value={aiForm.instruction}
                  onChange={(event) => setAiForm({ ...aiForm, instruction: event.target.value })}
                  placeholder="Ex.: mais curto, gancho mais forte, linguagem mais simples"
                  maxLength={500}
                  autoFocus
                />
              </label>
            )}
            <div className="tp-ai-grid">
              <label className="tp-field">
                <span>Formato</span>
                <select value={aiForm.format} onChange={(event) => setAiForm({ ...aiForm, format: event.target.value })}>
                  {AI_FORMATS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                </select>
              </label>
              <label className="tp-field">
                <span>Tom</span>
                <select value={aiForm.tone} onChange={(event) => setAiForm({ ...aiForm, tone: event.target.value })}>
                  {AI_TONES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                </select>
              </label>
              <label className="tp-field">
                <span>Duração</span>
                <select value={aiForm.duration} onChange={(event) => setAiForm({ ...aiForm, duration: Number(event.target.value) })}>
                  {AI_DURATIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                </select>
              </label>
            </div>
            <label className="tp-field">
              <span>Observações (opcional)</span>
              <input
                value={aiForm.notes}
                onChange={(event) => setAiForm({ ...aiForm, notes: event.target.value })}
                placeholder="Ex.: falar do meu canal HF, público jovem, terminar pedindo para comentar"
                maxLength={1500}
              />
            </label>
            {aiError && <p className="tp-hint warn">{aiError}</p>}
            <div className="tp-review-actions">
              <button type="button" className="primary" onClick={runAi} disabled={aiBusy}>
                {aiBusy ? <Loader2 size={18} className="tp-spin" /> : <Sparkles size={18} />}
                {aiBusy ? 'Escrevendo…' : aiForm.mode === 'improve' ? 'Reescrever roteiro' : 'Gerar roteiro'}
              </button>
            </div>
            <p className="tp-hint">
              {aiForm.mode === 'improve'
                ? 'O texto atual será substituído; você pode desfazer depois.'
                : 'O roteiro novo aparece na lista para você revisar antes de gravar.'} Usa os créditos da API do ChatGPT configurada no HUB.
            </p>
          </div>
        </div>
      )}

      {take && (
        <div className="tp-review" role="dialog" aria-modal="true" aria-label="Revisar gravação">
          <div className="tp-review-card">
            <div className="tp-review-head">
              <strong>{take.number ? `Tomada ${take.number}` : 'Gravação pronta'}</strong>
              <div className="tp-review-head-actions">
                {take.stored && (
                  <button
                    type="button"
                    className={`tp-star ${take.starred ? 'on' : ''}`}
                    onClick={() => toggleStar(take)}
                    title={take.starred ? 'Desmarcar como melhor tomada' : 'Marcar como melhor tomada'}
                    aria-label={take.starred ? 'Desmarcar como melhor tomada' : 'Marcar como melhor tomada'}
                  >
                    <Star size={18} fill={take.starred ? 'currentColor' : 'none'} />
                  </button>
                )}
                <button type="button" className="tp-review-close" onClick={closeTake} aria-label="Fechar"><X size={20} /></button>
              </div>
            </div>
            <video className="tp-review-video" src={take.url} controls playsInline />
            <div className="tp-review-meta">
              <span>{formatClock(take.duration)}</span>
              <span>{formatBytes(take.size)}</span>
              <span>{fileExtension(take.type).toUpperCase()}</span>
              {take.stored && <span className="ok">Guardada neste aparelho</span>}
              {take.saved && <span className="ok">Baixada/enviada</span>}
              {!take.stored && takesBlocked && <span className="warn">Não foi possível guardar no aparelho: baixe para não perder</span>}
            </div>
            {canSendToForgeMax && (
              <div className={`tp-forge ${forgeUpload.status}`}>
                {forgeUpload.status === 'idle' && (
                  <button type="button" className="tp-forge-send" onClick={sendToForgeMax}>
                    <Scissors size={18} /> Enviar para o Forge Max
                  </button>
                )}
                {forgeUpload.status === 'uploading' && (
                  <div className="tp-forge-progress">
                    <div className="tp-forge-progress-row">
                      <span><Loader2 size={16} className="tp-spin" /> Enviando para o Forge Max… {forgeUpload.progress}%</span>
                      <button type="button" onClick={cancelForgeUpload}>Cancelar</button>
                    </div>
                    <div className="tp-forge-bar"><span style={{ width: `${forgeUpload.progress}%` }} /></div>
                  </div>
                )}
                {forgeUpload.status === 'done' && (
                  <div className="tp-forge-progress-row">
                    <span className="ok">Vídeo enviado para o Forge Max.</span>
                    <button type="button" className="tp-forge-send" onClick={openInForgeMax}>Abrir no Forge Max <ArrowRight size={16} /></button>
                  </div>
                )}
                {forgeUpload.status === 'error' && (
                  <div className="tp-forge-progress-row">
                    <span className="err">{forgeUpload.error}</span>
                    <button type="button" onClick={sendToForgeMax}>Tentar de novo</button>
                  </div>
                )}
              </div>
            )}
            <div className="tp-review-actions">
              <button type="button" className="primary" onClick={downloadTake}><Download size={18} /> Baixar vídeo</button>
              {canShareTake && (
                <button type="button" onClick={shareTake}><Share2 size={18} /> Salvar ou compartilhar</button>
              )}
              {stageOpen && (
                <button type="button" onClick={recordAgain}><RotateCcw size={18} /> Gravar outra tomada</button>
              )}
              <button type="button" className="danger" onClick={() => (take.stored ? removeStoredTake(take) : closeTake())}>
                <Trash2 size={18} /> {take.stored ? 'Apagar tomada' : 'Descartar'}
              </button>
            </div>
            {fileExtension(take.type) === 'webm' && (
              <p className="tp-hint">Este navegador grava em WebM. YouTube e o HUB aceitam; para Instagram ou TikTok, pode ser preciso converter para MP4.</p>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
