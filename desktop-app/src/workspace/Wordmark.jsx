import React from 'react';

/* NELLY drawn on a 5x7 pixel grid, so it needs no web font. */
const GLYPHS = {
  N: ['X...X', 'XX..X', 'XX..X', 'X.X.X', 'X..XX', 'X..XX', 'X...X'],
  E: ['XXXXX', 'X....', 'X....', 'XXXX.', 'X....', 'X....', 'XXXXX'],
  L: ['X....', 'X....', 'X....', 'X....', 'X....', 'X....', 'XXXXX'],
  Y: ['X...X', 'X...X', '.X.X.', '..X..', '..X..', '..X..', '..X..'],
};

export default function Wordmark({ text = 'NELLY', height = 64, className = '' }) {
  const letters = text.split('');
  const W = letters.length * 6 - 1;
  return (
    <svg className={className} height={height} viewBox={`0 0 ${W} 7`} role="img" aria-label={text} shapeRendering="crispEdges" fill="currentColor">
      {letters.map((ch, i) => (GLYPHS[ch] || []).map((row, y) => row.split('').map((c, x) => (
        c === 'X' ? <rect key={`${i}-${x}-${y}`} x={i * 6 + x} y={y} width="1.02" height="1.02" /> : null
      ))))}
    </svg>
  );
}
