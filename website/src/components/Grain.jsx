import { useEffect, useRef } from "react";

/* Film grain over every page, done the way hermesagent.com does it: a fixed,
   full-screen canvas of per-pixel noise that changes every frame, kept at a
   very low opacity so it reads as texture, not as dots.
   A few noise tiles are made once and redrawn at random offsets (cheap).
   It stops when the tab is hidden, and stays still for reduced motion. */

const TILE = 256;
const FRAMES = 6;
const FPS = 18;

function makeTiles() {
  const tiles = [];
  for (let f = 0; f < FRAMES; f++) {
    const c = document.createElement("canvas");
    c.width = c.height = TILE;
    const ctx = c.getContext("2d");
    const img = ctx.createImageData(TILE, TILE);
    const d = img.data;
    for (let i = 0; i < d.length; i += 4) {
      const v = Math.random() * 255;
      d[i] = d[i + 1] = d[i + 2] = v;
      d[i + 3] = 255;
    }
    ctx.putImageData(img, 0, 0);
    tiles.push(c);
  }
  return tiles;
}

export default function Grain() {
  const ref = useRef(null);

  useEffect(() => {
    const canvas = ref.current;
    const ctx = canvas.getContext("2d");
    const tiles = makeTiles();
    const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    let raf = 0;
    let last = 0;
    let frame = 0;

    const size = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.ceil(window.innerWidth * dpr);
      canvas.height = Math.ceil(window.innerHeight * dpr);
    };
    const draw = () => {
      const pattern = ctx.createPattern(tiles[frame % FRAMES], "repeat");
      const ox = Math.floor(Math.random() * TILE);
      const oy = Math.floor(Math.random() * TILE);
      ctx.save();
      ctx.translate(-ox, -oy);
      ctx.fillStyle = pattern;
      ctx.fillRect(0, 0, canvas.width + TILE, canvas.height + TILE);
      ctx.restore();
      frame++;
    };
    const loop = (t) => {
      raf = requestAnimationFrame(loop);
      if (t - last < 1000 / FPS) return;
      last = t;
      draw();
    };
    const onResize = () => { size(); draw(); };
    const onVis = () => {
      cancelAnimationFrame(raf);
      if (!document.hidden && !still) raf = requestAnimationFrame(loop);
    };

    size();
    draw();
    if (!still) raf = requestAnimationFrame(loop);
    window.addEventListener("resize", onResize);
    document.addEventListener("visibilitychange", onVis);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", onResize);
      document.removeEventListener("visibilitychange", onVis);
    };
  }, []);

  return <canvas ref={ref} className="nx-grain" aria-hidden="true" />;
}
