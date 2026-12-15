import React from 'react';
import PublicPageShell from './PublicPageShell';

function PublicDashboard() {
  return (
    <PublicPageShell
      badge="Dashboard interno"
      title="HF New Control Hub"
      lead="Dashboard interno para publicação autorizada no YouTube. Este sistema é privado e usado apenas para gerenciar publicações próprias ou autorizadas em canais conectados."
      sections={[
        {
          title: 'O que este dashboard faz',
          body: 'Centraliza captura, organização de ativos, edição, renderização, metadados, revisão, agendamento, fila e publicação de conteúdo autorizado.'
        },
        {
          title: 'Uso interno autorizado',
          body: 'O acesso é restrito a contas previamente autorizadas. O dashboard não é uma ferramenta pública aberta a terceiros e não deve ser usado para automação abusiva, spam ou manipulação artificial de alcance.'
        },
        {
          title: 'Integração com YouTube',
          body: 'O login usa apenas nome, e-mail e foto da Conta Google. Ao conectar um canal, o HUB usa OAuth 2.0 e a YouTube Data API v3 (Serviços de API do YouTube) somente para ler os dados do próprio canal e dos seus vídeos e para enviar os vídeos que o usuário mandou publicar. O uso segue os Termos de Serviço do YouTube e a Política de Privacidade do Google.',
          links: [
            { label: 'Política de Privacidade do HF New Control Hub', href: '/politica-de-privacidade' },
            { label: 'Termos de Uso do HF New Control Hub', href: '/termos-de-uso' },
            { label: 'Termos de Serviço do YouTube', href: 'https://www.youtube.com/t/terms' },
            { label: 'Política de Privacidade do Google', href: 'https://policies.google.com/privacy' },
          ],
        },
        {
          title: 'Controle e revogação',
          body: 'Usuários autorizados podem revogar permissões pela Conta Google, solicitar suporte ou desconectar canais quando a funcionalidade estiver disponível no painel.'
        },
        {
          title: 'Posicionamento do produto',
          body: 'O produto é apresentado como dashboard editorial e operacional, não como serviço de distribuição em massa, ferramenta de spam ou mecanismo de crescimento artificial.'
        }
      ]}
      footerTitle="Canal de suporte"
      footerBody="Para duvidas de acesso, conformidade ou revisao documental, use a pagina publica de suporte."
      contactHref="/suporte"
      contactLabel="https://app.hfnew.com.br/suporte"
    />
  );
}

export default PublicDashboard;
