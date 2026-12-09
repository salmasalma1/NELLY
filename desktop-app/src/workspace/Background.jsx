import { useCallback, useEffect, useState } from 'react';
import React from 'react';

const KEY = 'nelly-bg';
const IMG_KEY = 'nelly-bg-image';
const DEFAULT = { kind: 'ember', dim: 0.3, blur: false };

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
    setBg((b) => ({ ...b, kind: dataUrl ? 'custom' : 'ember' }));
    try {
      if (dataUrl) localStorage.setItem(IMG_KEY, dataUrl);
      else localStorage.removeItem(IMG_KEY);
      return true;
    } catch { return false; }
  }, []);

  const kind = bg.kind === 'custom' && !image ? 'none' : bg.kind;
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
      {bg.kind === 'flower' && (
        <video className={`ws-bg-video${bg.blur ? ' blur' : ''}`} src="./video/flower.mp4" autoPlay muted loop playsInline />
      )}
      {['ember', 'dusk', 'grid'].includes(bg.kind) && <div className={`ws-bg-fill ws-bg-${bg.kind}`} />}
      <div className="ws-bg-dim" style={{ opacity: bg.dim }} />
    </div>
  );
}
