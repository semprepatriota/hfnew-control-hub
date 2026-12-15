import React, { lazy, Suspense, useState, useEffect, useRef } from 'react';
import { BrowserRouter as Router, Navigate, Routes, Route, useLocation, useNavigate } from 'react-router-dom';
import { Menu, ShieldX } from 'lucide-react';
import AppErrorBoundary from './components/AppErrorBoundary';
import Sidebar from './components/Layout/Sidebar';
import Dashboard from './components/Pages/Dashboard';
import DashboardLogin from './components/Pages/DashboardLogin';
import { PasswordGate } from './components/Auth/PasswordPanel';
import { apiUrl } from './config/api';
import { normalizeRoutePath } from './utils/routePath';
import { canUseTeleprompter } from './modules/teleprompter/access.mjs';
import { isModuleHidden } from './config/features.js';
import { clearRetiredLeadsAndAgentsData } from './utils/retiredDataCleanup';
import './App.css';

if (typeof window !== 'undefined') {
  try {
    clearRetiredLeadsAndAgentsData(window.localStorage);
  } catch {
    // Private browsing may block localStorage; server-side data is cleared separately.
  }
}

const Conexoes = lazy(() => import('./components/Pages/Conexoes'));
const Billing = lazy(() => import('./components/Pages/Billing'));
const Admin = lazy(() => import('./components/Pages/Admin'));
const Intel = lazy(() => import('./components/Pages/Intel'));
const BulkDownload = lazy(() => import('./modules/bulk-download/pages/BulkDownload'));
const Top10 = lazy(() => import('./modules/top10/Top10'));
const RankingStudio = lazy(() => import('./modules/ranking-pilot/RankingPilot'));
const TheForge5050 = lazy(() => import('./modules/the-forge-50-50/pages/TheForge5050'));
const ForgeEasyEditor = lazy(() => import('./modules/forge-easy-editor/pages/ForgeEasyEditor'));
const Teleprompter = lazy(() => import('./modules/teleprompter/pages/Teleprompter'));
const ForgeMaxExtractor = lazy(() => import('./modules/forge-max/pages/ForgeMaxExtractor'));
const ResearchStudio = lazy(() => import('./modules/research-studio/pages/ResearchStudio'));
const Vault = lazy(() => import('./components/Pages/Vault'));
const Schedule = lazy(() => import('./components/Pages/Schedule'));
const QuotaMonitor = lazy(() => import('./components/Pages/QuotaMonitor'));
const Leads = lazy(() => import('./components/Pages/Leads'));
const OAuthCallback = lazy(() => import('./components/Pages/OAuthCallback'));
const PublicDashboard = lazy(() => import('./components/Pages/PublicDashboard'));
const PublicPrivacy = lazy(() => import('./components/Pages/PublicPrivacy'));
const PublicTerms = lazy(() => import('./components/Pages/PublicTerms'));
const PublicRevokeAccess = lazy(() => import('./components/Pages/PublicRevokeAccess'));
const PublicSupport = lazy(() => import('./components/Pages/PublicSupport'));
const AccessDenied = lazy(() => import('./components/Pages/AccessDenied'));

const AUTH_TOKEN_KEY = 'alliance_dark_auth_token';
const OAUTH_CALLBACK_URL_KEY = 'alliance_dark_oauth_callback_url';
const RECENT_AUTH_KEY = 'alliance_dark_recent_auth_at';
const PUBLIC_ROUTES = ['/sobre-dashboard', '/politica-de-privacidade', '/termos-de-uso', '/revogar-acesso', '/suporte', '/acesso-negado'];
const AUTH_BYPASS_ROUTES = ['/callback'];
const MOBILE_BREAKPOINT = 1024;
const RECENT_AUTH_WINDOW_MS = 30000;
const AUTH_STATUS_RETRY_LIMIT = 2;
const AUTH_STATUS_RETRY_DELAY_MS = 1200;

function ModuleGate({ allowed, label, children }) {
  if (allowed) {
    return children;
  }

  return (
    <section className="module-access-denied" role="alert">
      <ShieldX size={30} />
      <div>
        <h1>Módulo não liberado</h1>
        <p>{label} não faz parte do plano ativo deste workspace.</p>
      </div>
    </section>
  );
}

function OwnerGate({ currentUser, children }) {
  if (currentUser?.role === 'owner') {
    return children;
  }
  return <Navigate to="/painel" replace />;
}

function AppShell() {
  const [sidebarOpen, setSidebarOpen] = useState(() => {
    if (typeof window === 'undefined') {
      return true;
    }
    return window.innerWidth > MOBILE_BREAKPOINT;
  });
  const [isMobileViewport, setIsMobileViewport] = useState(() => {
    if (typeof window === 'undefined') {
      return false;
    }
    return window.innerWidth <= MOBILE_BREAKPOINT;
  });
  const [apiStatus, setApiStatus] = useState(null);
  const [workspaceAccess, setWorkspaceAccess] = useState(null);
  const [authAttempt, setAuthAttempt] = useState(0);
  const [authStatus, setAuthStatus] = useState({
    checked: false,
    loading: false,
    allowed: false,
    message: '',
    email: '',
    name: '',
    role: 'owner',
    scope: '',
    userId: '',
    workspaceId: '',
    tenantId: '',
    workspaceName: '',
    platformRole: ''
  });
  const authRequestStarted = useRef(false);
  const authRetryCount = useRef(0);
  const authRetryTimeout = useRef(null);
  const location = useLocation();
  const navigate = useNavigate();
  const currentPath = normalizeRoutePath(location.pathname);
  const isPublicRoute = PUBLIC_ROUTES.includes(currentPath);
  const isAuthBypassRoute = AUTH_BYPASS_ROUTES.includes(currentPath);
  const pendingOAuthCallbackUrl = typeof window !== 'undefined'
    ? window.sessionStorage.getItem(OAUTH_CALLBACK_URL_KEY) || ''
    : '';
  const hasPendingOAuthCallback = Boolean(pendingOAuthCallbackUrl);
  const requiresAuth = !isPublicRoute && !isAuthBypassRoute && !hasPendingOAuthCallback;

  useEffect(() => () => {
    if (authRetryTimeout.current) {
      window.clearTimeout(authRetryTimeout.current);
    }
  }, []);

  useEffect(() => {
    if (typeof window === 'undefined') return undefined;
    const nativeFetch = window.fetch.bind(window);
    window.fetch = (input, init = {}) => {
      const requestUrl = typeof input === 'string' ? input : input?.url || '';
      const isApiRequest = requestUrl.includes('/api/');
      const token = window.localStorage.getItem(AUTH_TOKEN_KEY);
      if (!isApiRequest || !token) {
        return nativeFetch(input, init);
      }

      const headers = new Headers(init.headers || (typeof input !== 'string' ? input.headers : undefined));
      if (!headers.has('Authorization')) {
        headers.set('Authorization', `Bearer ${token}`);
      }
      return nativeFetch(input, { ...init, headers });
    };
    return () => {
      window.fetch = nativeFetch;
    };
  }, []);

  useEffect(() => {
    if (typeof window === 'undefined') {
      return;
    }

    if ('scrollRestoration' in window.history) {
      window.history.scrollRestoration = 'manual';
    }

    window.scrollTo(0, 0);
    const mainContent = document.querySelector('.main-content');
    if (mainContent) {
      mainContent.scrollTo({ top: 0, left: 0 });
    }
  }, [location.pathname]);

  useEffect(() => {
    const syncViewport = () => {
      const mobile = window.innerWidth <= MOBILE_BREAKPOINT;
      setIsMobileViewport(mobile);
      if (mobile) {
        setSidebarOpen(false);
      }
    };

    syncViewport();
    window.addEventListener('resize', syncViewport);
    return () => window.removeEventListener('resize', syncViewport);
  }, []);

  useEffect(() => {
    if (!isMobileViewport || isPublicRoute) {
      return;
    }
    setSidebarOpen(false);
  }, [isMobileViewport, isPublicRoute, location.pathname]);

  useEffect(() => {
    if (!pendingOAuthCallbackUrl || location.pathname === '/callback') {
      return;
    }

    try {
      const pendingUrl = new URL(pendingOAuthCallbackUrl);
      const callbackPath = `${pendingUrl.pathname}${pendingUrl.search}${pendingUrl.hash}`;
      navigate(callbackPath, { replace: true });
    } catch (error) {
      window.sessionStorage.removeItem(OAUTH_CALLBACK_URL_KEY);
    }
  }, [location.pathname, navigate, pendingOAuthCallbackUrl]);

  useEffect(() => {
    // Verificar status da API
    fetch(apiUrl('/api/status'))
      .then(res => res.json())
      .then(data => setApiStatus(data))
      .catch(err => console.log('API offline'));
  }, []);

  useEffect(() => {
    async function verifyAccess() {
      if (!requiresAuth || authStatus.checked || authRequestStarted.current) {
        return;
      }

      authRequestStarted.current = true;
      const authToken = window.localStorage.getItem(AUTH_TOKEN_KEY);

      if (!authToken) {
        setWorkspaceAccess(null);
        setAuthStatus({
          checked: true,
          loading: false,
          allowed: false,
          message: 'Autenticacao ausente',
          email: '',
          name: '',
          role: 'owner',
          scope: ''
        });
        return;
      }

      setAuthStatus((prev) => ({ ...prev, loading: true }));

      try {
        const scheduleAuthRetry = () => {
          if (authRetryCount.current >= AUTH_STATUS_RETRY_LIMIT) {
            return false;
          }

          authRetryCount.current += 1;
          authRequestStarted.current = false;
          if (authRetryTimeout.current) {
            window.clearTimeout(authRetryTimeout.current);
          }
          setAuthStatus({
            checked: false,
            loading: true,
            allowed: false,
            message: 'Finalizando validacao do login...',
            email: '',
            name: '',
            role: 'owner',
            scope: ''
          });
          authRetryTimeout.current = window.setTimeout(() => {
            setAuthAttempt((current) => current + 1);
          }, AUTH_STATUS_RETRY_DELAY_MS);
          return true;
        };

        const isHardAuthFailure = (value) => {
          const normalized = String(value || '').toLowerCase();
          return (
            normalized.includes('usuario nao autorizado')
            || normalized.includes('usuário não autorizado')
            || normalized.includes('sessao invalida')
            || normalized.includes('sessão inválida')
            || normalized.includes('expirada')
          );
        };

        const headers = authToken ? { Authorization: `Bearer ${authToken}` } : {};
        const controller = new AbortController();
        const timeoutId = window.setTimeout(() => controller.abort(), 5000);
        const response = await fetch(apiUrl('/api/auth/status'), { headers, signal: controller.signal });
        window.clearTimeout(timeoutId);
        if (!response.ok) {
          throw new Error(`auth_status_http_${response.status}`);
        }
        const data = await response.json();
        const recentAuthAt = Number(window.localStorage.getItem(RECENT_AUTH_KEY) || '0');
        const hasRecentAuth = recentAuthAt > 0 && (Date.now() - recentAuthAt) <= RECENT_AUTH_WINDOW_MS;
        const hardFailure = isHardAuthFailure(data.message);

        if (data.authorized) {
          authRetryCount.current = 0;
          window.localStorage.removeItem(RECENT_AUTH_KEY);
          try {
            const workspaceResponse = await fetch(apiUrl('/api/workspaces/current'), {
              headers,
              cache: 'no-store',
            });
            if (!workspaceResponse.ok) {
              throw new Error(`workspace_access_http_${workspaceResponse.status}`);
            }
            const workspaceData = await workspaceResponse.json();
            setWorkspaceAccess({
              ...(workspaceData.access || {}),
              billing: workspaceData.billing || null,
            });
          } catch (workspaceError) {
            console.warn('Não foi possível carregar os módulos do workspace:', workspaceError);
            setWorkspaceAccess(data.role === 'owner' ? null : {
              modules: { dashboard: true },
              billing: { entitled: false, status: 'unavailable', status_label: 'Indisponível' },
              unavailable: true,
            });
          }
        } else if (authToken && hasRecentAuth && !hardFailure && scheduleAuthRetry()) {
          return;
        } else if (!data.authorized && authToken && hardFailure) {
          window.localStorage.removeItem(AUTH_TOKEN_KEY);
          window.localStorage.removeItem(RECENT_AUTH_KEY);
          setWorkspaceAccess(null);
        }

        setAuthStatus({
          checked: true,
          loading: false,
          allowed: Boolean(data.authorized),
          message: data.message || '',
          email: data.email || '',
          name: data.name || '',
          role: data.role || 'owner',
          scope: data.scope || '',
          userId: data.user_id || '',
          workspaceId: data.workspace_id || '',
          tenantId: data.tenant_id || data.workspace_id || '',
          workspaceName: data.workspace_name || '',
          platformRole: data.platform_role || ''
        });
      } catch (error) {
        const recentAuthAt = Number(window.localStorage.getItem(RECENT_AUTH_KEY) || '0');
        const hasRecentAuth = recentAuthAt > 0 && (Date.now() - recentAuthAt) <= RECENT_AUTH_WINDOW_MS;

        if (authToken && hasRecentAuth && authRetryCount.current < AUTH_STATUS_RETRY_LIMIT) {
          authRetryCount.current += 1;
          authRequestStarted.current = false;
          if (authRetryTimeout.current) {
            window.clearTimeout(authRetryTimeout.current);
          }
          setAuthStatus({
            checked: false,
            loading: true,
            allowed: false,
            message: 'Finalizando validacao do login...',
            email: '',
            name: '',
            role: 'owner',
            scope: ''
          });
          authRetryTimeout.current = window.setTimeout(() => {
            setAuthAttempt((current) => current + 1);
          }, AUTH_STATUS_RETRY_DELAY_MS);
          return;
        }

        if (authToken) {
          setAuthStatus({
            checked: true,
            loading: false,
            allowed: false,
            message: error?.name === 'AbortError'
              ? 'A API demorou para responder. Atualize a pagina para validar sua sessao.'
              : 'Nao foi possivel validar sua sessao com seguranca.',
            email: '',
            name: '',
            role: 'owner',
            scope: ''
          });
          return;
        }

        setAuthStatus({
          checked: true,
          loading: false,
          allowed: false,
          message: error?.name === 'AbortError'
            ? 'Tempo limite ao validar a sessao do dashboard'
            : 'Falha ao verificar acesso',
            email: '',
            name: '',
            role: 'owner',
            scope: ''
        });
      }
    }

    verifyAccess();
  }, [requiresAuth, authStatus.checked, authAttempt]);

  if (requiresAuth && (authStatus.loading || !authStatus.checked)) {
    return (
      <div className="auth-loading-screen">
        <div className="auth-loading-card">
          <p>Verificando acesso...</p>
          <span>Validando sessao do dashboard</span>
        </div>
      </div>
    );
  }

  if (requiresAuth && authStatus.checked && !authStatus.allowed) {
    return <DashboardLogin message={authStatus.message} />;
  }

  const handleLogout = async () => {
    const authToken = window.localStorage.getItem(AUTH_TOKEN_KEY);
    if (authToken) {
      const controller = new AbortController();
      const timeoutId = window.setTimeout(() => controller.abort(), 2500);
      try {
        await fetch(apiUrl('/api/auth/logout'), {
          method: 'POST',
          headers: { Authorization: `Bearer ${authToken}` },
          cache: 'no-store',
          keepalive: true,
          signal: controller.signal,
        });
      } catch (error) {
        console.warn('A sessão local foi encerrada antes da confirmação remota.');
      } finally {
        window.clearTimeout(timeoutId);
      }
    }
    window.localStorage.removeItem(AUTH_TOKEN_KEY);
    window.localStorage.removeItem(RECENT_AUTH_KEY);
    window.localStorage.removeItem('alliance_dark_pending_auth_flow');
    authRequestStarted.current = false;
    setWorkspaceAccess(null);
    setAuthStatus({
      checked: true,
      loading: false,
      allowed: false,
      message: 'Sessao encerrada',
      email: '',
      name: ''
    });
    navigate('/painel', { replace: true });
  };

  const billingAccess = workspaceAccess?.billing || null;
  const billingEntitled = authStatus.role === 'owner' || billingAccess?.entitled !== false;
  const moduleAccess = authStatus.role === 'owner'
    ? null
    : (billingEntitled ? (workspaceAccess?.modules || { dashboard: true }) : { dashboard: true });
  const canUseModule = (moduleKey) => !moduleAccess || moduleAccess[moduleKey] === true;
  const teleprompterAllowed = canUseTeleprompter(moduleAccess, apiStatus);

  return (
    <div className="alliance-dark-app">
      {!isPublicRoute && <PasswordGate enabled={Boolean(authStatus.allowed && authStatus.email)} />}
      {!isPublicRoute && (
        <Sidebar
          isOpen={sidebarOpen}
          setIsOpen={setSidebarOpen}
          onLogout={handleLogout}
          currentUser={{
            email: authStatus.email,
            name: authStatus.name,
            role: authStatus.role,
            scope: authStatus.scope,
            userId: authStatus.userId,
            workspaceId: authStatus.workspaceId,
            tenantId: authStatus.tenantId,
            workspaceName: authStatus.workspaceName,
            platformRole: authStatus.platformRole,
            billing: billingAccess,
          }}
          moduleAccess={moduleAccess}
          teleprompterAllowed={teleprompterAllowed}
        />
      )}

      {!isPublicRoute && isMobileViewport && !sidebarOpen && (
        <button
          type="button"
          className="mobile-menu-trigger"
          onClick={() => setSidebarOpen(true)}
          aria-label="Abrir menu"
        >
          <Menu size={20} />
        </button>
      )}

      <main className={`main-content ${isPublicRoute ? 'public-page' : (sidebarOpen ? 'sidebar-open' : 'sidebar-closed')} ${location.pathname === '/administracao' ? 'admin-route' : ''}`}>
        <Suspense fallback={<div className="module-loading" role="status">Carregando módulo...</div>}>
        <Routes>
          <Route path="/" element={<Dashboard moduleAccess={moduleAccess} />} />
          <Route path="/painel" element={<Dashboard moduleAccess={moduleAccess} />} />
          <Route path="/assinatura" element={<Billing currentUser={authStatus} />} />
          <Route path="/administracao" element={<OwnerGate currentUser={authStatus}><Admin /></OwnerGate>} />
          <Route path="/conexoes" element={<ModuleGate allowed={canUseModule('connections')} label="Conexões"><Conexoes currentUser={authStatus} /></ModuleGate>} />
          <Route path="/intel" element={isModuleHidden('intelligence') ? <Navigate to="/painel" replace /> : <ModuleGate allowed={canUseModule('intelligence')} label="YouTube Radar"><Intel /></ModuleGate>} />
          <Route path="/baixar-em-massa" element={<ModuleGate allowed={canUseModule('bulk_download')} label="Baixar em Massa"><BulkDownload /></ModuleGate>} />
          <Route path="/teleprompter" element={<ModuleGate allowed={teleprompterAllowed} label="Teleprompter"><Teleprompter canSendToForgeMax={canUseModule('forge_max')} /></ModuleGate>} />
          <Route path="/top-10" element={<ModuleGate allowed={canUseModule('top10')} label="TOP 10"><Top10 /></ModuleGate>} />
          <Route path="/forge" element={<ModuleGate allowed={canUseModule('forge_7030')} label="Ranking Multimídia"><RankingStudio key={authStatus.workspaceId} production workspaceId={authStatus.workspaceId} /></ModuleGate>} />
          <Route path="/the-forge" element={<ModuleGate allowed={canUseModule('forge_5050')} label="The Forge 50/50"><TheForge5050 /></ModuleGate>} />
          <Route path="/the-forge-50-50" element={<ModuleGate allowed={canUseModule('forge_5050')} label="The Forge 50/50"><TheForge5050 /></ModuleGate>} />
          <Route path="/the-forge/editor" element={<ModuleGate allowed={canUseModule('forge_5050')} label="Editor Forge"><ForgeEasyEditor /></ModuleGate>} />
          <Route path="/forge-max" element={<ModuleGate allowed={canUseModule('forge_max')} label="Forge Max 3.0"><ForgeMaxExtractor /></ModuleGate>} />
          <Route path="/research-studio" element={<ModuleGate allowed={canUseModule('research_studio')} label="HF Research Studio"><ResearchStudio /></ModuleGate>} />
          <Route path="/agenda" element={<ModuleGate allowed={canUseModule('schedule')} label="Agenda"><Schedule /></ModuleGate>} />
          <Route path="/monitoramento-cota" element={isModuleHidden('quota_monitor') ? <Navigate to="/painel" replace /> : <ModuleGate allowed={canUseModule('quota_monitor')} label="Monitoramento de Cota"><QuotaMonitor /></ModuleGate>} />
          <Route path="/leads" element={<ModuleGate allowed={canUseModule('leads')} label="Leads"><Leads /></ModuleGate>} />
          <Route path="/instagram" element={<Navigate to="/painel" replace />} />
          <Route path="/facebook" element={<Navigate to="/painel" replace />} />
          <Route path="/vault" element={<ModuleGate allowed={canUseModule('vault')} label="The Vault"><Vault /></ModuleGate>} />
          <Route path="/callback" element={<OAuthCallback />} />
          <Route path="/sobre-dashboard" element={<PublicDashboard />} />
          <Route path="/politica-de-privacidade" element={<PublicPrivacy />} />
          <Route path="/termos-de-uso" element={<PublicTerms />} />
          <Route path="/revogar-acesso" element={<PublicRevokeAccess />} />
          <Route path="/suporte" element={<PublicSupport />} />
          <Route path="/acesso-negado" element={<AccessDenied />} />
        </Routes>
        </Suspense>
      </main>

      {!isPublicRoute && apiStatus && (
        <div className="api-status-indicator">
          <span className={`status-dot ${apiStatus.status === 'operational' ? 'online' : 'offline'}`}></span>
          <span className="status-text">{apiStatus.status === 'operational' ? 'Online' : 'Offline'}</span>
        </div>
      )}
    </div>
  );
}

function App() {
  return (
    <AppErrorBoundary>
      <Router>
        <AppShell />
      </Router>
    </AppErrorBoundary>
  );
}

export default App;
