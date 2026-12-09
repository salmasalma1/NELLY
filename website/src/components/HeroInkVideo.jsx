import React, { useEffect, useRef } from "react";

/* ═══════════════════════════════════════════════════════════
   HeroInkVideo — the hero clip drawn as ink on paper

   The source is light glyphs on a near-black field. The canvas
   is inverted and multiplied into the page, so the black field
   turns white and disappears against the paper while the bright
   glyphs become dark ink. On top of that a few horizontal bands
   are redrawn at an x offset each frame, so the picture tears
   like a signal dropping frames.

   Because the CSS filter inverts everything, anything drawn here
   in WHITE lands on the page as black ink, and vice versa.
   ═══════════════════════════════════════════════════════════ */

const MAX_DPR = 2;
const FIT_BOOST = 1.3;   // >1 crops the empty margins of the frame
const MAX_BANDS = 4;

const rand = (a, b) => a + Math.random() * (b - a);

function HeroInkVideo({ src, className = "" }) {
  const canvasRef = useRef(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return undefined;
    const ctx = canvas.getContext("2d");

    const video = document.createElement("video");
    video.src = src;
    video.muted = true;
    video.loop = true;
    video.playsInline = true;
    video.preload = "auto";

    let raf = 0;
    let alive = true;
    let W = 0;
    let H = 0;
    let dpr = 1;
    let fit = null;
    let bands = [];
    let streaks = [];
    let nextShuffle = 0;

    const measure = () => {
      const rect = canvas.getBoundingClientRect();
      if (!rect.width || !rect.height) return false;
      dpr = Math.min(window.devicePixelRatio || 1, MAX_DPR);
      W = Math.max(1, Math.round(rect.width * dpr));
      H = Math.max(1, Math.round(rect.height * dpr));
      canvas.width = W;
      canvas.height = H;

      const vw = video.videoWidth || 1276;
      const vh = video.videoHeight || 720;
      const scale = Math.min(W / vw, H / vh) * FIT_BOOST;
      const dw = vw * scale;
      const dh = vh * scale;
      fit = { dx: (W - dw) / 2, dy: (H - dh) / 2, dw, dh };

      streaks = Array.from({ length: 6 }, () => ({
        y: Math.round(rand(0.05, 0.9) * H),
        a: rand(0.05, 0.14),
        x: rand(0, 0.4) * W,
      }));
      return true;
    };

    const shuffle = () => {
      const n = Math.random() < 0.3 ? 0 : Math.round(rand(1, MAX_BANDS));
      bands = Array.from({ length: n }, () => {
        const h = Math.round(rand(4, 40) * dpr);
        return {
          y: Math.round(rand(0, Math.max(1, H - h))),
          h,
          dx: Math.round(rand(-60, 60) * dpr),
        };
      });
    };

    const frame = (t) => {
      if (!alive) return;
      raf = requestAnimationFrame(frame);
      // layout can settle after the metadata event, so keep trying until sized
      if (!fit && !measure()) return;
      if (video.readyState < 2) return;

      ctx.clearRect(0, 0, W, H);
      ctx.drawImage(video, fit.dx, fit.dy, fit.dw, fit.dh);

      // hairlines that run off toward the edge (white here = ink on page)
      ctx.save();
      ctx.strokeStyle = "#fff";
      ctx.lineWidth = Math.max(1, dpr * 0.7);
      streaks.forEach((s) => {
        ctx.globalAlpha = s.a;
        ctx.beginPath();
        ctx.moveTo(s.x, s.y + 0.5);
        ctx.lineTo(W, s.y + 0.5);
        ctx.stroke();
      });
      ctx.restore();

      if (t > nextShuffle) {
        shuffle();
        nextShuffle = t + rand(110, 900);
      }

      bands.forEach((b) => {
        ctx.clearRect(0, b.y, W, b.h);
        ctx.save();
        ctx.beginPath();
        ctx.rect(0, b.y, W, b.h);
        ctx.clip();
        ctx.drawImage(video, fit.dx + b.dx, fit.dy, fit.dw, fit.dh);
        ctx.restore();
      });
    };

    // Drive the loop unconditionally: it measures and waits for frames on its
    // own, so a missed loadedmetadata event can never leave the canvas blank.
    const onMeta = () => { measure(); video.play().catch(() => {}); };
    video.addEventListener("loadedmetadata", onMeta);
    video.addEventListener("canplay", onMeta);

    measure();
    video.play().catch(() => {});
    raf = requestAnimationFrame(frame);

    const onResize = () => { measure(); };
    window.addEventListener("resize", onResize);

    const ro = new ResizeObserver(() => { measure(); });
    ro.observe(canvas);

    const onVisibility = () => {
      if (document.visibilityState === "hidden") video.pause();
      else video.play().catch(() => {});
    };
    document.addEventListener("visibilitychange", onVisibility);

    return () => {
      alive = false;
      cancelAnimationFrame(raf);
      ro.disconnect();
      video.removeEventListener("loadedmetadata", onMeta);
      video.removeEventListener("canplay", onMeta);
      window.removeEventListener("resize", onResize);
      document.removeEventListener("visibilitychange", onVisibility);
      video.pause();
      video.removeAttribute("src");
      video.load();
    };
  }, [src]);

  return <canvas ref={canvasRef} className={`lp-ink ${className}`} aria-hidden="true" />;
}

export default HeroInkVideo;
