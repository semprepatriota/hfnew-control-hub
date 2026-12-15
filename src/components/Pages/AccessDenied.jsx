import React from 'react';
import { Link } from 'react-router-dom';
import { ArrowLeft, ShieldOff } from 'lucide-react';
import PublicPageShell from './PublicPageShell';
import { apiUrl } from '../../config/api';

const PENDING_AUTH_FLOW_KEY = 'alliance_dark_pending_auth_flow';

function AccessDenied() {
  const isLocalDev = typeof window !== 'undefined' && ['localhost', '127.0.0.1', '::1'].includes(window.location.hostname);
  const showLocalLogin = isLocalDev && String(import.meta.env.VITE_SHOW_LOCAL_LOGIN ?? 'false').toLowerCase() === 'true';

  const handleLocalLogin = async () => {
    const response = await fetch(apiUrl('/api/auth/local/login'), {
      method: 'POST',
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data?.detail || 'Falha ao abrir login local');
    }

    window.localStorage.setItem('alliance_dark_auth_token', data.auth_token);
    window.localStorage.removeItem(PENDING_AUTH_FLOW_KEY);
    window.location.href = '/painel';
  };

  return (
    <PublicPageShell
      badge="Acesso negado"
      title="Acesso negado"
      lead="Este e-mail não está autorizado a usar o HUB, ou a sessão expirou."
      sections={[
        {
          title: 'O que aconteceu',
          body: 'O e-mail usado não está na lista de acesso do HUB, ou a sessão expirou.'
        },
        {
          title: 'Como resolver',
          body: 'Entre de novo com o seu e-mail e senha. Se não tiver senha, peça ao administrador do HUB uma senha provisória.'
        },
        {
          title: 'Páginas públicas',
          body: 'As paginas institucionais continuam abertas sem login e podem ser consultadas normalmente.'
        }
      ]}
      actions={[
        showLocalLogin ? (
          <button
            key="local"
            type="button"
            className="public-page-shell__button secondary"
            onClick={() => handleLocalLogin().catch(() => {})}
          >
            Entrar localmente
          </button>
        ) : null,
        <Link key="painel" to="/painel" className="public-page-shell__button">
          <ArrowLeft size={16} />
          Voltar ao login
        </Link>,
        <Link key="sobre" to="/sobre-dashboard" className="public-page-shell__button secondary">
          <ShieldOff size={16} />
          Ver paginas publicas
        </Link>
      ]}
      footerTitle="Referencia"
      footerBody="Se o acesso deveria funcionar, fale com o administrador do HUB."
    />
  );
}

export default AccessDenied;
