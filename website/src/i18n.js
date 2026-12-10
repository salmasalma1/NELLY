import { useState } from 'react';

/* Language: English or Arabic, remembered in this browser.
   Only the pages listed in TRANSLATED switch the document to Arabic and
   right-to-left; the rest stay English until they are translated. */

const KEY = 'nelly-lang';
export const TRANSLATED = ['/'];

export function useLang() {
  const [lang, setLang] = useState(() => {
    try {
      const saved = localStorage.getItem(KEY);
      if (saved === 'ar' || saved === 'en') return saved;
    } catch { /* storage unavailable */ }
    return navigator.language?.startsWith('ar') ? 'ar' : 'en';
  });

  const toggle = () => setLang((l) => {
    const next = l === 'ar' ? 'en' : 'ar';
    try { localStorage.setItem(KEY, next); } catch { /* ignore */ }
    return next;
  });
  return [lang, toggle];
}

/* Set <html lang dir> for the page being shown. */
export function applyLang(lang, path) {
  const ar = lang === 'ar' && TRANSLATED.includes(path);
  document.documentElement.lang = ar ? 'ar' : 'en';
  document.documentElement.dir = ar ? 'rtl' : 'ltr';
  return ar ? 'ar' : 'en';
}
