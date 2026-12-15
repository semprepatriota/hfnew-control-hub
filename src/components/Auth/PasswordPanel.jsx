import React, { useCallback, useEffect, useState } from 'react';
import { CheckCircle2, Copy, KeyRound, Loader2, RefreshCw, ShieldCheck, X } from 'lucide-react';
import { changeMyPassword, generateTemporaryPassword, getMyPassword, getTeamPasswords, setTemporaryPassword } from './passwordApi.js';
import './PasswordPanel.css';

export function ChangePasswordForm({ hasPassword, forced = false, onDone, onCancel }) {
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [confirm, setConfirm] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const submit = async (event) => {
    event.preventDefault();
    setError('');
    if (next !== confirm) {
      setError('A confirmação não é igual à nova senha.');
      return;
    }
    setBusy(true);
    try {
      await changeMyPassword(current, next);
      onDone?.();
    } catch (caught) {
      setError(caught.message || 'Não foi possível salvar a senha.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="pw-form" onSubmit={submit}>
      <div className="pw-form-head">
        <KeyRound size={20} />
        <div>
          <strong>{forced ? 'Crie a sua senha pessoal' : hasPassword ? 'Trocar minha senha' : 'Criar minha senha'}</strong>
          <span>
            {forced
              ? 'Você entrou com uma senha provisória. Escolha uma senha só sua para continuar.'
              : 'Com ela você entra no HUB pelo e-mail, sem depender do Google.'}
          </span>
        </div>
        {onCancel && !forced && (
          <button type="button" className="pw-close" onClick={onCancel} aria-label="Fechar"><X size={18} /></button>
        )}
      </div>
      {hasPassword && (
        <label>
          <span>{forced ? 'Senha provisória' : 'Senha atual'}</span>
          <input type="password" autoComplete="current-password" value={current} onChange={(event) => setCurrent(event.target.value)} required />
        </label>
      )}
      <label>
        <span>Nova senha (mínimo 8 caracteres)</span>
        <input type="password" autoComplete="new-password" value={next} onChange={(event) => setNext(event.target.value)} minLength={8} required />
      </label>
      <label>
        <span>Repita a nova senha</span>
        <input type="password" autoComplete="new-password" value={confirm} onChange={(event) => setConfirm(event.target.value)} minLength={8} required />
      </label>
      {error && <p className="pw-error" role="alert">{error}</p>}
      <button type="submit" className="pw-primary" disabled={busy}>
        {busy ? <Loader2 size={16} className="pw-spin" /> : <ShieldCheck size={16} />} Salvar senha
      </button>
    </form>
  );
}

// Forces the change of a temporary password right after sign-in.
export function PasswordGate({ enabled }) {
  const [status, setStatus] = useState(null);
  useEffect(() => {
    if (!enabled) return undefined;
    let cancelled = false;
    getMyPassword().then((data) => { if (!cancelled) setStatus(data); }).catch(() => {});
    return () => { cancelled = true; };
  }, [enabled]);
  if (!status?.must_change) return null;
  return (
    <div className="pw-overlay" role="dialog" aria-modal="true" aria-label="Trocar senha provisória">
      <div className="pw-card">
        <ChangePasswordForm hasPassword forced onDone={() => setStatus({ ...status, must_change: false })} />
      </div>
    </div>
  );
}

export function MyPasswordModal({ onClose }) {
  const [status, setStatus] = useState(null);
  const [error, setError] = useState('');
  const [saved, setSaved] = useState(false);
  useEffect(() => {
    getMyPassword().then(setStatus).catch((caught) => setError(
      caught.status === 404 ? 'O login por senha ainda não foi instalado no servidor.' : caught.message,
    ));
  }, []);
  return (
    <div className="pw-overlay" role="dialog" aria-modal="true" aria-label="Minha senha">
      <div className="pw-card">
        {error && (
          <div className="pw-form">
            <p className="pw-error">{error}</p>
            <button type="button" className="pw-secondary" onClick={onClose}>Fechar</button>
          </div>
        )}
        {!error && !status && <div className="pw-loading"><Loader2 size={20} className="pw-spin" /> Carregando…</div>}
        {!error && status && !saved && (
          <ChangePasswordForm hasPassword={status.has_password} onCancel={onClose} onDone={() => setSaved(true)} />
        )}
        {saved && (
          <div className="pw-form">
            <p className="pw-ok"><CheckCircle2 size={18} /> Senha salva. Na próxima vez, entre com o seu e-mail e esta senha.</p>
            <button type="button" className="pw-primary" onClick={onClose}>Fechar</button>
          </div>
        )}
      </div>
    </div>
  );
}

export function TeamPasswords() {
  const [members, setMembers] = useState(null);
  const [error, setError] = useState('');
  const [drafts, setDrafts] = useState({});
  const [created, setCreated] = useState({});
  const [busy, setBusy] = useState('');
  const [forbidden, setForbidden] = useState(false);

  const load = useCallback(() => {
    setError('');
    getTeamPasswords().then((data) => setMembers(data.members || [])).catch((caught) => {
      if (caught.status === 403) {
        setForbidden(true);
        return;
      }
      setError(caught.status === 404 ? 'O login por senha ainda não foi instalado no servidor.' : caught.message);
    });
  }, []);
  useEffect(load, [load]);

  const define = async (email) => {
    const password = drafts[email] || '';
    setBusy(email);
    setError('');
    try {
      await setTemporaryPassword(email, password);
      setCreated((current) => ({ ...current, [email]: password }));
      setDrafts((current) => ({ ...current, [email]: '' }));
      load();
    } catch (caught) {
      setError(`${email}: ${caught.message}`);
    } finally {
      setBusy('');
    }
  };

  if (forbidden) return null;

  return (
    <section className="pw-team" aria-label="Senhas da equipe">
      <div className="pw-team-head">
        <div>
          <h2><KeyRound size={18} /> Senhas da equipe</h2>
          <p>Defina uma senha provisória para cada e-mail. No primeiro acesso a pessoa troca por uma senha só dela.</p>
        </div>
        <button type="button" className="pw-secondary" onClick={load}><RefreshCw size={15} /> Atualizar</button>
      </div>
      {error && <p className="pw-error" role="alert">{error}</p>}
      {!members && !error && <div className="pw-loading"><Loader2 size={18} className="pw-spin" /> Carregando…</div>}
      {members && (
        <ul className="pw-team-list">
          {members.map((member) => (
            <li key={member.email}>
              <div className="pw-team-who">
                <strong>{member.email}</strong>
                <span className={member.has_password ? (member.must_change ? 'warn' : 'ok') : 'muted'}>
                  {!member.has_password ? 'Sem senha (entra só pelo Google)' : member.must_change ? 'Senha provisória: falta trocar' : 'Senha própria definida'}
                </span>
                {created[member.email] && (
                  <span className="pw-created">
                    Passe para a pessoa: <code>{created[member.email]}</code>
                    <button type="button" onClick={() => navigator.clipboard?.writeText(created[member.email])} aria-label="Copiar senha"><Copy size={14} /></button>
                  </span>
                )}
              </div>
              <div className="pw-team-actions">
                <input
                  type="text"
                  placeholder="Senha provisória"
                  value={drafts[member.email] || ''}
                  onChange={(event) => setDrafts((current) => ({ ...current, [member.email]: event.target.value }))}
                  aria-label={`Senha provisória de ${member.email}`}
                />
                <button type="button" className="pw-secondary" onClick={() => setDrafts((current) => ({ ...current, [member.email]: generateTemporaryPassword() }))}>Gerar</button>
                <button type="button" className="pw-primary" disabled={!drafts[member.email] || busy === member.email} onClick={() => define(member.email)}>
                  {busy === member.email ? <Loader2 size={15} className="pw-spin" /> : null} Definir
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
