import React, { useEffect, useRef, useState } from "react";
import Lenis from "lenis";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { ChevronRight, Menu, Sun, Moon, X } from "lucide-react";
import PixelMark from "../../../brand/PixelMark";
import { LANDING } from "../strings/landing";

/* ═══════════════════════════════════════════════════════════
   LandingPage — one screen: what NELLY is, and where to go next.
   The detail (the loop, capabilities, architecture, results)
   lives in the docs, where it can be kept accurate.
   ═══════════════════════════════════════════════════════════ */

const EASE = [0.22, 1, 0.36, 1];


const heroContentVariants = {
  hidden: { opacity: 0 },
  visible: { opacity: 1, transition: { staggerChildren: 0.09, delayChildren: 0.05 } },
};

const heroItemVariants = {
  hidden: { opacity: 0, y: 18 },
  visible: { opacity: 1, y: 0, transition: { duration: 0.45, ease: EASE } },
};

const noMotion = { hidden: {}, visible: {} };



function Reveal({ children, className, delay = 0, reduced }) {
  return (
    <motion.div
      className={className}
      initial={reduced ? false : { opacity: 0, y: 22 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, margin: "-80px" }}
      transition={{ duration: 0.55, ease: EASE, delay }}
    >
      {children}
    </motion.div>
  );
}

function LandingPage({ theme = "light", onToggleTheme, session, onNavigate, lang = "en", onToggleLang }) {
  const reduced = useReducedMotion();
  const t = LANDING[lang] || LANDING.en;
  const [menuOpen, setMenuOpen] = useState(false);
  const [scrolled, setScrolled] = useState(false);
  const scrollerRef = useRef(null);
  const contentRef = useRef(null);

  /* Smooth, weighted scrolling (Lenis), as on hermesagent.com. The page
     scrolls inside .lp-page-slide, so Lenis drives that box. Skipped when
     the visitor asks for reduced motion: then it is plain native scroll. */
  useEffect(() => {
    const wrapper = scrollerRef.current;
    if (!wrapper) return undefined;
    const onScroll = () => setScrolled(wrapper.scrollTop > 24);
    wrapper.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
    if (reduced) return () => wrapper.removeEventListener("scroll", onScroll);
    const lenis = new Lenis({ wrapper, content: contentRef.current, duration: 1.15, smoothWheel: true });
    let raf = requestAnimationFrame(function loop(t) { lenis.raf(t); raf = requestAnimationFrame(loop); });
    return () => { cancelAnimationFrame(raf); lenis.destroy(); wrapper.removeEventListener("scroll", onScroll); };
  }, [reduced]);

  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") setMenuOpen(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className="lp-root lp-root--paged" id="main-content">
      <header className={`nx-nav${scrolled ? " is-scrolled" : ""}`} role="banner">
        <nav className="nx-nav-left" aria-label={t.navLabel}>
          {t.nav.map((n) => (
            <a key={n.label} href={n.href} className="nx-nav-link">{n.label}</a>
          ))}
        </nav>

        <a href="#/" className="nx-nav-brand" aria-label={t.navHome}>
          <PixelMark size={scrolled ? 22 : 26} className="nx-nav-mark" />
          <span className="nx-nav-word" aria-hidden={scrolled}>NELLY</span>
        </a>

        <div className="nx-nav-right">
          <div className="nx-nav-tools">
            <button
              type="button"
              className="nx-nav-icon nx-nav-lang"
              onClick={onToggleLang}
              aria-label={t.langLabel}
              title={t.langLabel}
              lang={lang === "ar" ? "en" : "ar"}
            >
              {t.langButton}
            </button>
            <button
              type="button"
              className="nx-nav-icon"
              onClick={onToggleTheme}
              aria-label={theme === "dark" ? t.toLight : t.toDark}
              title={theme === "dark" ? t.light : t.dark}
            >
              {theme === "dark" ? <Sun size={14} /> : <Moon size={14} />}
            </button>
          </div>
          <button id="lp-signin-btn" className="nx-nav-link" onClick={() => onNavigate?.(session ? "/account" : "/signin")}>
            {session ? t.account : t.signIn}
          </button>
          <button id="lp-getstarted-btn" className="nx-nav-cta" onClick={() => onNavigate?.("/download")}>
            {t.downloadNav}
          </button>
          <button
            type="button"
            className="nx-nav-icon nx-nav-menu"
            onClick={() => setMenuOpen((o) => !o)}
            aria-label={menuOpen ? t.closeMenu : t.openMenu}
            aria-expanded={menuOpen}
          >
            {menuOpen ? <X size={18} /> : <Menu size={18} />}
          </button>
        </div>
      </header>

      <AnimatePresence>
        {menuOpen && (
          <motion.nav
            key="mobile-menu"
            className="lp-mobile-menu"
            aria-label={t.menuLabel}
            initial={{ opacity: 0, y: -8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            transition={{ duration: 0.2 }}
          >
            {[...t.nav, { label: t.download, href: "#/download" }].map((n) => (
              <a key={n.label} href={n.href} className="lp-mobile-nav-link">
                <span>{n.label}</span>
                <ChevronRight size={14} />
              </a>
            ))}
          </motion.nav>
        )}
      </AnimatePresence>

      <div className="lp-pages-viewport">
        <div className="lp-page-slide" ref={scrollerRef}>
         <div className="nx-scroll" ref={contentRef}>
          {/* ── Hero, Hermes-style: centred words over moving art, the app
               itself underneath. Always night, with a maroon glow and grain. ── */}
          <section className="hx" id="hero" aria-label={t.heroLabel}>
            <div className="nx-specks" aria-hidden="true" />
            <div className="hx-art" aria-hidden="true">
              <img className="hx-fig" src={theme === "dark" ? "./images/hero/figure.webp" : "./images/hero/figure-light.webp"} alt="" />
              <span className="hx-scan" />
            </div>

            <motion.div
              className="hx-copy"
              variants={reduced ? noMotion : heroContentVariants}
              initial="hidden"
              animate="visible"
            >
              <motion.h1 className="hx-title" variants={heroItemVariants}>
                {t.heroTitle[0]}<br />{t.heroTitle[1]}
              </motion.h1>
              <motion.p className="hx-lede" variants={heroItemVariants}>
                {t.heroLede}
              </motion.p>
              <motion.div className="hx-actions" variants={heroItemVariants}>
                <button className="hx-cta" onClick={() => onNavigate?.("/download")}>
                  {t.heroCta}
                </button>
                <button
                  type="button"
                  className="hx-ghost"
                  onClick={() => onNavigate?.("/download", { show: "demo" })}
                >
                  {t.heroLink} <ChevronRight size={14} className="hx-chev" />
                </button>
              </motion.div>
            </motion.div>

            <motion.figure
              className="hx-window"
              initial={reduced ? false : { opacity: 0, y: 40 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.8, ease: EASE, delay: 0.35 }}
            >
              <img
                src="./images/hero/app.webp"
                alt={t.appAlt}
              />
            </motion.figure>
          </section>

          {/* ── Features ── */}
          <section className="nx-band" aria-labelledby="nx-features">
            <Reveal reduced={reduced} className="nx-head">
              <h2 id="nx-features" className="nx-h2 nx-h2--big">{t.featuresTitle}</h2>
            </Reveal>
            <div className="nx-grid">
              {t.features.map((f, i) => (
                <Reveal key={f.n} reduced={reduced} className="nx-feature" delay={(i % 2) * 0.08}>
                  <p className="nx-tag">{f.n} {f.tag}</p>
                  <h3 className="nx-title">{f.title}</h3>
                  <p className="nx-text">{f.text}</p>
                  <figure className="nx-fig">
                    <img src={`./images/andalus/nelly/${f.img}.png`} alt={f.plate} loading="lazy" />
                  </figure>
                </Reveal>
              ))}
            </div>
          </section>

          {/* ── Closing call ── */}
          <section className="nx-cta" aria-labelledby="nx-cta-title">
            <img className="nx-cta-bg" src="./images/andalus/nelly/garden.png" alt="" loading="lazy" />
            <div className="nx-specks" aria-hidden="true" />
            <Reveal reduced={reduced} className="nx-cta-inner">
              <h2 id="nx-cta-title" className="nx-h2 nx-h2--big">{t.ctaTitle}</h2>
              <p className="nx-sub">{t.ctaSub}</p>
              <button className="lp-ed-cta" onClick={() => onNavigate?.("/download")}>{t.heroCta}</button>
            </Reveal>
          </section>

          <footer className="nx-foot">
            <span>{t.foot}</span>
            {/* CC BY 4.0 asks for this line: the Averroes engraving is from the Wellcome Collection. Full list: IMAGE-CREDITS.md */}
            <span className="nx-foot-credit">{t.footCredit}<a href="https://commons.wikimedia.org/wiki/File:Portrait_of_Averroes._Wellcome_L0015716.jpg" target="_blank" rel="noopener noreferrer">Wellcome Collection, CC BY 4.0</a></span>
            <a href="#/docs">{t.footDocs}</a>
          </footer>
         </div>
        </div>
      </div>
    </div>
  );
}

export default LandingPage;
