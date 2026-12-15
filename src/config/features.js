// Recursos que dependem do Google Cloud (API do YouTube).
// O HUB não usa mais o YouTube: deixe false. Para religar no futuro, troque
// para true (o backend continua com as rotas, só o site esconde).
export const YOUTUBE_ENABLED = false;

// Módulos do menu que só existem por causa da API do YouTube.
export const YOUTUBE_ONLY_MODULES = ['intelligence', 'quota_monitor'];

export function isModuleHidden(moduleKey, youtubeEnabled = YOUTUBE_ENABLED) {
  return !youtubeEnabled && YOUTUBE_ONLY_MODULES.includes(moduleKey);
}
