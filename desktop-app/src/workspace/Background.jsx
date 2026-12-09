import { useCallback, useEffect, useState } from 'react';
import React from 'react';
import { BACKGROUNDS } from '../appearance';

const KEY = 'nelly-bg';
const IMG_KEY = 'nelly-bg-image';
const DEFAULT = { kind: 'alhambra', dim: 0.45, blur: false };

/* Background choice, saved on this PC. The picture itself is stored apart. */
export function useBackground() {
  const [bg, setBg] = useState(() => {
    try { return { ...DEFAULT, ...JSON.parse(localStorage.getItem(KEY)) }; } catch { return DEFAULT; }
  });
  const [image, setImageState] = useState(() => {
    try { return localStorage.getItem(IMG_KEY) || ''; } catch { return ''; }
  });

  useEffect(() => { try { localStorage.setItem(KEY, JSON.stringify(bg)); } catch { /* ignore */ } }, [bg]);

  // returns false if the picture was too big to keep after a restart
  const setImage = useCallback((dataUrl) => {
    setImageState(dataUrl);
    setBg((b) => ({ ...b, kind: dataUrl ? 'custom' : DEFAULT.kind }));
    try {
      if (dataUrl) localStorage.setItem(IMG_KEY, dataUrl);
      else localStorage.removeItem(IMG_KEY);
      return true;
    } catch { return false; }
  }, []);

  // A preset that no longer exists (older versions had more) falls back to the default.
  const known = BACKGROUNDS[bg.kind] ? bg.kind : DEFAULT.kind;
  const kind = known === 'custom' && !image ? 'none' : known;
  return { bg: { ...bg, kind }, setBg, image, setImage };
}

/* The layer behind the whole workspace. */
export function BackgroundLayer({ bg, image }) {
  if (bg.kind === 'none') return null;
  return (
    <div className="ws-bg" aria-hidden="true">
      {bg.kind === 'custom' && (
        <div className={`ws-bg-img${bg.blur ? ' blur' : ''}`} style={{ backgroundImage: `url("${image}")` }} />
      )}
      {BACKGROUNDS[bg.kind]?.print && (
        <div className="ws-bg-img ws-bg-print" style={{ backgroundImage: `url("${BACKGROUNDS[bg.kind].print}")` }} />
      )}
      {bg.kind === 'ember' && <div className="ws-bg-fill ws-bg-ember" />}
      <div className="ws-bg-dim" style={{ opacity: bg.dim }} />
    </div>
  );
}

