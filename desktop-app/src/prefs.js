/* Agent preferences, shared by first-run setup and Settings. */
export const MODELS = ['Gemini 3.8 flash', 'qwen3.8-max', 'Other OpenAI-compatible model'];
export const PREFS_KEY = 'nelly-agent-prefs';
export const DEFAULT_PREFS = { dryRun: true, policy: 'standard', windowOnly: false, model: MODELS[0] };

export function loadPrefs() {
  try { return { ...DEFAULT_PREFS, ...JSON.parse(localStorage.getItem(PREFS_KEY)) }; } catch { return DEFAULT_PREFS; }
}
export function savePrefs(prefs) {
  try { localStorage.setItem(PREFS_KEY, JSON.stringify(prefs)); } catch { /* ignore */ }
}
