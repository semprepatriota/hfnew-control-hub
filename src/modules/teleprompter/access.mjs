// The Teleprompter follows the workspace plan only once the backend knows the
// module (deploy/teleprompter installed); until then everyone keeps access.
// `moduleAccess` is null for the owner, who always has access.
export function canUseTeleprompter(moduleAccess, apiStatus) {
  if (!moduleAccess) return true;
  if (moduleAccess.teleprompter === true) return true;
  return !apiStatus?.modules?.teleprompter;
}
