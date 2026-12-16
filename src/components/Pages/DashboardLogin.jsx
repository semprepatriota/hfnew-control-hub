import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, KeyRound, Loader2, ShieldCheck, Sparkles } from 'lucide-react';
import { apiUrl } from '../../config/api';
import { passwordLogin } from '../Auth/passwordApi';
import './DashboardLogin.css';

const PENDING_AUTH_FLOW_KEY = 'alliance_dark_pending_auth_flow';
const AUTH_TOKEN_KEY = 'alliance_dark_auth_token';
const RECENT_AUTH_KEY = 'alliance_dark_recent_auth_at';
const OAUTH_ERROR_KEY = 'alliance_dark_oauth_error';
const OAUTH_CALLBACK_URL_KEY = 'alliance_dark_oauth_callback_url';

function DashboardLogin({ message = '' }) {
  const isLocalDev = typeof window !== 'undefined' && ['localhost', '127.0.0.1', '::1'].includes(window.location.hostname);
  const showLocalLogin = isLocalDev && String(import.meta.env.VITE_SHOW_LOCAL_LOGIN ?? 'false').toLowerCase() === 'true';
  const supportEmail = import.meta.env.VITE_SUPPORT_EMAIL || 'contato@hfnew.com.br';
  const [localLoginError, setLocalLoginError] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [passwordBusy, setPasswordBusy] = useState(false);
  const [passwordError, setPasswordError] = useState('');

  const handlePasswordLogin = async (event) => {
    event.preventDefault();
    setPasswordError('');
    setPasswordBusy(true);
    try {
      const data = await passwordLogin(email.trim(), password);
      window.localStorage.setItem(AUTH_TOKEN_KEY, data.auth_token);
      window.localStorage.setItem(RECENT_AUTH_KEY, String(Date.now()));
      window.localStorage.removeItem(PENDING_AUTH_FLOW_KEY);
      window.localStorage.removeItem(OAUTH_ERROR_KEY);
      window.location.href = '/painel';
    } catch (error) {
      if (error?.status === 404) {
        setPasswordError('O login por senha ainda não foi ativado no servidor. Use o Google por enquanto.');
      } else if (error?.status === 401 || error?.status === 429) {
        setPasswordError(error.message);
      } else {
        setPasswordError('Não foi possível falar com o servidor. Tente de novo em instantes.');
      }
      setPasswordBusy(false);
    }
  };

  const handleGoogleLogin = (event) => {
    window.localStorage.removeItem(AUTH_TOKEN_KEY);
    window.localStorage.removeItem(RECENT_AUTH_KEY);
    window.localStorage.removeItem(OAUTH_ERROR_KEY);
    window.sessionStorage.removeItem(OAUTH_CALLBACK_URL_KEY);
    window.localStorage.setItem(PENDING_AUTH_FLOW_KEY, 'dashboard');
    if (event?.currentTarget?.getAttribute('href')) {
      return;
    }
    window.location.href = apiUrl('/api/auth/google/login');
  };

  const handleLocalLogin = async () => {
    setLocalLoginError('');
    try {
      const response = await fetch(apiUrl('/api/auth/local/login'), {
        method: 'POST',
      });
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data?.detail || 'Falha ao abrir login local');
      }

      window.localStorage.setItem(AUTH_TOKEN_KEY, data.auth_token);
      window.localStorage.setItem(RECENT_AUTH_KEY, String(Date.now()));
      window.localStorage.removeItem(PENDING_AUTH_FLOW_KEY);
      window.location.href = '/painel';
    } catch (error) {
      setLocalLoginError(error?.message || 'Nao foi possivel falar com o backend local');
    }
  };

  const normalizedMessage = String(localLoginError || message || '').toLowerCase();
  const statusText = (() => {
    if (localLoginError) {
      return `Status: ${localLoginError}`;
    }

    if (!message || normalizedMessage.includes('autenticacao ausente') || normalizedMessage.includes('sessao encerrada')) {
      return 'Status: aguardando login.';
    }

    if (normalizedMessage.includes('nao autorizado') || normalizedMessage.includes('não autorizado') || normalizedMessage.includes('negad')) {
      return 'Status: acesso negado — conta não autorizada.';
    }

    if (normalizedMessage.includes('autorizad') || normalizedMessage.includes('validado') || normalizedMessage.includes('allowed')) {
      return 'Status: acesso autorizado.';
    }

    return message.startsWith('Status:') ? message : `Status: ${message}`;
  })();

  return (
    <main className="dashboard-login-page">
      <div className="dashboard-login-shell">
        <div className="dashboard-login-brand">
          <div className="dashboard-login-mark">
            <ShieldCheck size={28} />
          </div>
          <strong>HF New Control Hub</strong>
          <span>Painel interno da equipe HF New</span>
        </div>

        <section className="dashboard-login-card" aria-label="Login do dashboard">
          <div className="dashboard-login-copy">
            <h1>Acessar</h1>
            <p>Entre com o seu e-mail autorizado e a sua senha do HUB.</p>
          </div>

          <form className="dashboard-login-form" onSubmit={handlePasswordLogin}>
            <label className="dashboard-login-field">
              <span>E-mail</span>
              <input
                type="email"
                autoComplete="username"
                inputMode="email"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                required
              />
            </label>
            <label className="dashboard-login-field">
              <span>Senha</span>
              <input
                type="password"
                autoComplete="current-password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                required
              />
            </label>
            {passwordError && <p className="dashboard-login-error" role="alert">{passwordError}</p>}
            <button type="submit" className="dashboard-login-button" disabled={passwordBusy}>
              {passwordBusy ? <Loader2 size={17} className="dashboard-login-spin" /> : <KeyRound size={17} />}
              Entrar
            </button>
          </form>

          <div className="dashboard-login-status">
            <ShieldCheck size={24} />
            <div>
              <strong>{statusText}</strong>
              <span>Sem senha ainda? Peça ao administrador uma senha provisória.</span>
            </div>
          </div>

          <a
            className="dashboard-login-local"
            href={apiUrl('/api/auth/google/login')}
            onClick={handleGoogleLogin}
          >
            <ArrowRight size={15} />
            Entrar com Google
          </a>

          {showLocalLogin && (
            <button type="button" className="dashboard-login-local" onClick={handleLocalLogin}>
              Entrar localmente
            </button>
          )}

          <div className="dashboard-login-note">
            Acesso restrito a usuários autorizados pelo administrador do sistema.
          </div>

          <div className="dashboard-login-links" aria-label="Links publicos obrigatorios">
            <Link to="/sobre-dashboard">Sobre o dashboard</Link>
            <Link to="/politica-de-privacidade">Política de privacidade</Link>
            <Link to="/termos-de-uso">Termos de serviço</Link>
            <Link to="/revogar-acesso">Revogar acesso</Link>
          </div>

          {supportEmail ? (
            <a className="dashboard-login-support" href={`mailto:${supportEmail}`}>
              Suporte: {supportEmail}
            </a>
          ) : null}
        </section>

        {showLocalLogin ? (
          <button
            type="button"
            className="dashboard-login-limited dashboard-login-limited--button"
            onClick={handleLocalLogin}
            aria-label="Uso interno autorizado"
            title="Uso interno autorizado"
          >
            <span>
              <Sparkles size={17} />
            </span>
            <div>
              <strong>Uso interno autorizado</strong>
              <small>Este dashboard é privado e usado apenas para gerenciar publicações próprias ou autorizadas em canais conectados do YouTube.</small>
            </div>
            <ArrowRight size={17} />
          </button>
        ) : (
          <a className="dashboard-login-limited" href="/acesso-negado">
            <span>
              <Sparkles size={17} />
            </span>
            <div>
              <strong>Uso interno autorizado</strong>
              <small>Este dashboard é privado e usado apenas para gerenciar publicações próprias ou autorizadas em canais conectados do YouTube.</small>
            </div>
            <ArrowRight size={17} />
          </a>
        )}
      </div>
    </main>
  );
}

export default DashboardLogin;
