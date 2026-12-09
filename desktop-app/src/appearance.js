/* ═══════════════════════════════════════════════════════════
   Appearance presets

   Kept out of App.jsx so the settings panel can read them
   without importing the component that renders it.
   ═══════════════════════════════════════════════════════════ */

/* Each accent carries a light and a dark value, so the colour keeps
   enough contrast against both grounds. */
export const ACCENTS = {
  maroon:   { label: 'Maroon',   light: '#8f1d42', dark: '#d9577f' },
  blue:     { label: 'Blue',     light: '#3654c4', dark: '#7f9cff' },
  burgundy: { label: 'Burgundy', light: '#b01050', dark: '#ff5c93' },
  coral:    { label: 'Coral',    light: '#c2564a', dark: '#ff8a76' },
  amber:    { label: 'Amber',    light: '#96620f', dark: '#e0a44a' },
  teal:     { label: 'Teal',     light: '#0c6b60', dark: '#4ecdc4' },
  indigo:   { label: 'Indigo',   light: '#4340a8', dark: '#9a97f7' },
  slate:    { label: 'Slate',    light: '#4d4d57', dark: '#adadba' },
};

/* Workspace backgrounds. "custom" is a picture the user picks. */
/* The al-Andalus print collection (public/images/prints) plus a plain glow
   and the user's own picture. `print` = a drawn print, shown as an image. */
export const BACKGROUNDS = {
  none:      { label: 'None' },
  ember:     { label: 'Ember' },
  alhambra:  { label: 'The red fortress', print: './images/prints/alhambra.svg' },
  arches:    { label: 'Forest of arches', print: './images/prints/arches.svg' },
  garden:    { label: 'Garden of water', print: './images/prints/garden.svg' },
  astrolabe: { label: 'The astrolabe', print: './images/prints/astrolabe.svg' },
  custom:    { label: 'Your image' },
};

/* Shrink a picked image so it fits in local storage (about 0.3–0.8 MB). */
export function downscaleImage(file, maxSide = 1920, quality = 0.85) {
  return new Promise((resolve, reject) => {
    if (!file || !file.type.startsWith('image/')) { reject(new Error('Pick an image file (JPG, PNG or WebP).')); return; }
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      const scale = Math.min(1, maxSide / Math.max(img.width, img.height));
      const c = document.createElement('canvas');
      c.width = Math.round(img.width * scale);
      c.height = Math.round(img.height * scale);
      c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
      URL.revokeObjectURL(url);
      resolve(c.toDataURL('image/jpeg', quality));
    };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error('That image could not be read.')); };
    img.src = url;
  });
}

export const hexToRgb = (hex) => {
  const h = hex.replace('#', '');
  return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16)).join(', ');
};
