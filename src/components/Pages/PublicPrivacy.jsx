import React from 'react';
import PublicPageShell from './PublicPageShell';

function PublicPrivacy() {
  return (
    <PublicPageShell
      badge="Política de Privacidade"
      title="Política de Privacidade"
      lead="Esta política descreve como o HF New Control Hub e a extensão HF Bulk Explorer tratam dados pessoais, dados de integração e conteúdos públicos solicitados por usuários autorizados."
      sections={[
        {
          title: 'Uso dos Serviços de API do YouTube',
          body: 'O HF New Control Hub usa os Serviços de API do YouTube (YouTube API Services) para que usuários autorizados conectem seus próprios canais, leiam os dados básicos do canal e dos vídeos e enviem (publiquem) vídeos. Ao conectar um canal, o usuário concorda com os Termos de Serviço do YouTube. Os dados obtidos do Google também são regidos pela Política de Privacidade do Google.',
          links: [
            { label: 'Termos de Serviço do YouTube', href: 'https://www.youtube.com/t/terms' },
            { label: 'Política de Privacidade do Google', href: 'https://policies.google.com/privacy' },
          ],
        },
        {
          title: 'Dados do Google acessados e para que servem',
          body: 'Login no HUB: somente nome, e-mail e foto da Conta Google (escopos openid, email e profile), usados para identificar o usuário autorizado. Conectar canal do YouTube: youtube.readonly, para ler o nome e o identificador do canal e a lista e os dados dos vídeos do próprio canal; e youtube.upload, para enviar os vídeos que o próprio usuário preparou e mandou publicar. O HUB não apaga vídeos, não edita comentários e não acessa dados de outros canais.',
        },
        {
          title: 'Uso Limitado dos dados do Google',
          body: 'O uso e a transferência, para qualquer outro aplicativo, de informações recebidas das APIs do Google obedecem à Política de Dados do Usuário dos Serviços de API do Google, incluindo os requisitos de Uso Limitado. Os dados do Google não são vendidos, não são usados para publicidade e não são usados para treinar modelos de inteligência artificial.',
          links: [
            { label: 'Política de Dados do Usuário dos Serviços de API do Google', href: 'https://developers.google.com/terms/api-services-user-data-policy' },
          ],
        },
        {
          title: 'Armazenamento, compartilhamento e exclusão dos dados do Google',
          body: 'Os tokens de acesso do YouTube são guardados criptografados no servidor do HUB e usados apenas para as ações pedidas pelo usuário. Dados do YouTube (nome do canal, lista e dados de vídeos) são guardados só enquanto o canal estiver conectado e são atualizados ou removidos em até 30 dias. Esses dados não são compartilhados com terceiros, exceto com o próprio Google/YouTube para executar a ação pedida. O usuário pode revogar o acesso a qualquer momento nas configurações de segurança da Conta Google ou desconectar o canal no painel; após a revogação ou a pedido pelo e-mail de suporte, os tokens e os dados do YouTube daquele canal são apagados em até 7 dias.',
          links: [
            { label: 'Revogar acesso na Conta Google (configurações de segurança)', href: 'https://security.google.com/settings/security/permissions' },
          ],
        },
        {
          title: 'Armazenamento no seu navegador',
          body: 'O HUB guarda no navegador do usuário (armazenamento local) o token da sessão de login, preferências e, no Teleprompter, roteiros e gravações. Não são usados cookies de publicidade ou de rastreamento de terceiros.',
        },
        {
          title: 'Dados coletados ou acessados',
          body: 'O sistema pode tratar dados básicos da conta Google autorizada, como nome, e-mail e identificadores de perfil, além de informações de canais conectados, vídeos, metadados, status de publicação, filas, registros operacionais e tokens necessários para executar ações autorizadas.'
        },
        {
          title: 'Finalidades do tratamento',
          body: 'Os dados são usados para autenticação, controle de acesso, gerenciamento de canais autorizados, upload, agendamento, publicação, revisão de conteúdo, manutenção de sessão, auditoria operacional, segurança e suporte técnico.'
        },
        {
          title: 'HF Bulk Explorer - dados tratados',
          body: 'Quando o usuário inicia uma leitura na extensão ou no módulo Baixar em Massa, o HF Bulk Explorer trata a URL da página aberta e conteúdos públicos visíveis necessários à função solicitada, como links de publicações, endereços de mídia e miniaturas, títulos, datas, métricas públicas, tipo de mídia e ordem de itens de carrossel. A extensão também informa ao painel sua versão e se uma sessão do Instagram aparenta estar ativa. Ela não lê nem coleta senhas, cookies, tokens de autenticação, mensagens privadas, dados de pagamento ou histórico geral de navegação.'
        },
        {
          title: 'HF Bulk Explorer - uso, armazenamento e transmissão',
          body: 'Os resultados da leitura são mantidos temporariamente no armazenamento local do Chrome para comunicação entre a página suportada e o HF New Control Hub. Quando o usuário solicita a organização ou o download das mídias selecionadas, os links e metadados públicos necessários são enviados ao serviço do HF New Control Hub por conexão HTTPS para executar essa solicitação. A extensão não vende os dados, não os utiliza para publicidade, perfil comportamental, análise de crédito ou finalidade diferente da coleta e organização pedidas pelo usuário.'
        },
        {
          title: 'HF Bulk Explorer - controle do usuário',
          body: 'A leitura de conteúdo ocorre em páginas suportadas para uma função iniciada pelo usuário na extensão ou no módulo Baixar em Massa. Os dados locais podem ser removidos ao excluir os dados da extensão no Chrome ou ao desinstalá-la. O acesso da extensão pode ser revogado a qualquer momento nas configurações de extensões do navegador.'
        },
        {
          title: 'Base legal e acesso restrito',
          body: 'O tratamento ocorre para execução de funcionalidades solicitadas pelo usuário autorizado, cumprimento de obrigações legais ou regulatórias, legítimo interesse operacional e segurança do ambiente. O acesso é restrito a usuários previamente autorizados pelo administrador do sistema.'
        },
        {
          title: 'Compartilhamento com terceiros',
          body: 'Os dados não são vendidos. O compartilhamento pode ocorrer apenas com provedores necessários ao funcionamento da aplicação, como Google/YouTube, infraestrutura de hospedagem, serviços técnicos e ferramentas de segurança, sempre limitado à finalidade operacional autorizada.'
        },
        {
          title: 'Retenção, descarte e segurança',
          body: 'Dados operacionais e registros técnicos podem ser mantidos pelo tempo necessário para executar a solicitação, segurança, auditoria, suporte, cumprimento legal e exercício regular de direitos. A extensão usa armazenamento local do Chrome e transmite dados ao HF New Control Hub somente por HTTPS. Tokens e credenciais são protegidos e não são exibidos publicamente na interface.'
        },
        {
          title: 'Uso limitado de dados da Chrome Web Store',
          body: 'O uso e a transferência de informações recebidas das APIs do Chrome obedecem à Política de Dados do Usuário da Chrome Web Store, inclusive aos requisitos de Uso Limitado. Esses dados são usados somente para fornecer ou melhorar a finalidade única e visível da extensão, não são usados para publicidade personalizada e não são disponibilizados para leitura humana, salvo mediante consentimento específico do usuário, por necessidade de segurança, para cumprir a lei ou quando agregados e anonimizados para operação interna.'
        },
        {
          title: 'Direitos do titular',
          body: 'O usuário pode solicitar confirmação de tratamento, acesso, correção, anonimização, bloqueio, eliminação quando cabível, informação sobre compartilhamento e revogação de consentimento, observadas limitações legais, técnicas e necessidade de verificação de identidade.'
        },
        {
          title: 'Revogação de acesso',
          body: 'O usuário pode revogar permissões diretamente na página de permissões da Conta Google, desconectar canais pelo painel quando disponível ou solicitar apoio pelo e-mail de suporte.',
          links: [
            { label: 'Permissões da Conta Google', href: 'https://myaccount.google.com/permissions' },
          ],
        },
        {
          title: 'Summary in English (for Google review)',
          body: 'HF New Control Hub is a private dashboard for authorized team members. Sign-in uses only openid, email and profile. Connecting a YouTube channel uses youtube.readonly (read the connected channel and its videos) and youtube.upload (upload videos the user prepared and asked to publish). The app uses YouTube API Services; users agree to the YouTube Terms of Service, and Google data is also governed by the Google Privacy Policy. Use and transfer of information received from Google APIs adheres to the Google API Services User Data Policy, including the Limited Use requirements. Google data is not sold, not used for advertising and not used to train AI models. YouTube tokens are stored encrypted; YouTube data is kept only while the channel is connected and refreshed or deleted within 30 days. Users can revoke access at any time in Google security settings; tokens and YouTube data of that channel are deleted within 7 days after revocation or upon request to support.',
          links: [
            { label: 'YouTube Terms of Service', href: 'https://www.youtube.com/t/terms' },
            { label: 'Google Privacy Policy', href: 'https://policies.google.com/privacy' },
            { label: 'Google security settings (revoke access)', href: 'https://security.google.com/settings/security/permissions' },
          ],
        }
      ]}
      footerTitle="Suporte"
      footerBody="Solicitações relacionadas a privacidade, LGPD, revogação, correção ou exclusão de dados devem ser encaminhadas ao suporte."
    />
  );
}

export default PublicPrivacy;
