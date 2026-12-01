import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlignCenter,
  AlignLeft,
  FileUp,
  FlipHorizontal,
  Gauge,
  Mic,
  MicOff,
  Minus,
  Pause,
  Play,
  Plus,
  RotateCcw,
  ScrollText,
  Trash2,
  Type,
  X,
} from 'lucide-react';
import { advanceCursor, spokenWords, tokenizeScript } from '../voiceMatch.mjs';
import '../teleprompter.css';

const SCRIPTS_KEY = 'hf_teleprompter_scripts_v1';
const ACTIVE_KEY = 'hf_teleprompter_active_v1';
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
  };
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

export default function Teleprompter() {
  const [scripts, setScripts] = useState(() => {
    const stored = readJson(SCRIPTS_KEY, null);
    return Array.isArray(stored) && stored.length ? stored : [{ ...newScript(SAMPLE_TEXT), title: 'Meu primeiro roteiro' }];
  });
  const [activeId, setActiveId] = useState(() => readJson(ACTIVE_KEY, null));
  const [settings, setSettings] = useState(() => ({ ...defaultSettings(), ...readJson(SETTINGS_KEY, {}) }));
  const [stageOpen, setStageOpen] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [countdown, setCountdown] = useState(0);
  const [controlsVisible, setControlsVisible] = useState(true);
  const [cursor, setCursor] = useState(0);
  const [voiceError, setVoiceError] = useState('');
  const [progress, setProgress] = useState(0);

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
  playingRef.current = playing;
  cursorRef.current = cursor;
  parsedRef.current = parsed;

  useEffect(() => writeJson(SCRIPTS_KEY, scripts), [scripts]);
  useEffect(() => writeJson(ACTIVE_KEY, active?.id || null), [active?.id]);
  useEffect(() => writeJson(SETTINGS_KEY, settings), [settings]);

  const updateSettings = (patch) => setSettings((current) => ({ ...current, ...patch }));

  const updateActive = (patch) => {
    setScripts((current) => current.map((script) => (
      script.id === active.id ? { ...script, ...patch, updatedAt: Date.now() } : script
    )));
  };

  const addScript = () => {
    const script = newScript('');
    setScripts((current) => [script, ...current]);
    setActiveId(script.id);
  };

  const removeScript = (id) => {
    const target = scripts.find((script) => script.id === id);
    if (!target || !window.confirm(`Excluir o roteiro "${target.title}"?`)) return;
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
    setStageOpen(true);
    requestWakeLock();
    const element = document.documentElement;
    if (element.requestFullscreen) element.requestFullscreen().catch(() => {});
  };

  const closeStage = useCallback(() => {
    pause();
    setStageOpen(false);
    try { wakeLockRef.current?.release(); } catch { /* ignore */ }
    wakeLockRef.current = null;
    if (document.fullscreenElement && document.exitFullscreen) document.exitFullscreen().catch(() => {});
  }, [pause]);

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
  }, [stopListening]);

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
      };
      const handler = handlers[event.key];
      if (!handler) return;
      event.preventDefault();
      handler();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [stageOpen, togglePlay, changeSpeed, changeFont, jump, restart, closeStage]);

  const handleStageClick = (event) => {
    if (event.target.closest('.tp-controls, .tp-close')) return;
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
            <span>Salvo neste navegador</span>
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

          <button type="button" className="tp-start" onClick={openStage} disabled={!wordCount}>
            <Play size={18} /> Iniciar teleprompter
          </button>
          <p className="tp-hint keys">
            Teclado ou controle: Espaço inicia/pausa · ↑↓ velocidade · ←→ voltar/avançar · +/− letra · M espelha · Esc sai
          </p>
        </aside>
      </div>

      <button type="button" className="tp-start tp-start-floating" onClick={openStage} disabled={!wordCount}>
        <Play size={18} /> Iniciar
      </button>

      {stageOpen && (
        <div
          ref={stageRef}
          className={`tp-stage ${controlsVisible ? 'show-controls' : ''}`}
          style={stageStyle}
          onClick={handleStageClick}
          onMouseMove={pokeControls}
        >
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

          {voiceError && <div className="tp-voice-error">{voiceError}</div>}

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
            <button type="button" className={settings.mirror ? 'active' : ''} onClick={() => updateSettings({ mirror: !settings.mirror })} title="Espelhar"><FlipHorizontal size={20} /></button>
          </div>
        </div>
      )}
    </div>
  );
}
