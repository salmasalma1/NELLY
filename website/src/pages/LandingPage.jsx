import React, { useEffect, useRef, useState } from "react";
import Lenis from "lenis";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { ChevronRight, Menu, Sun, Moon, X } from "lucide-react";
import PixelMark from "../../../brand/PixelMark";
import HeroInkVideo from "../components/HeroInkVideo";
import AgentDemo from "../components/AgentDemo";

/* ═══════════════════════════════════════════════════════════
   LandingPage — one screen: what NELLY is, and where to go next.
   The detail (the loop, capabilities, architecture, results)
   lives in the docs, where it can be kept accurate.
   ═══════════════════════════════════════════════════════════ */

const HERO_CLIP = "./video/flower.mp4";
const EASE = [0.22, 1, 0.36, 1];

const NAV = [
  { label: "Docs", href: "#/docs" },
  { label: "How it works", href: "#/docs/the-loop" },
  { label: "Results", href: "#/docs/results" },
];

const heroContentVariants = {
  hidden: { opacity: 0 },
  visible: { opacity: 1, transition: { staggerChildren: 0.09, delayChildren: 0.05 } },
};

const heroItemVariants = {
  hidden: { opacity: 0, y: 18 },
  visible: { opacity: 1, y: 0, transition: { duration: 0.45, ease: EASE } },
};

const noMotion = { hidden: {}, visible: {} };

/* Features, Hermes-style: numbered, short, each with a historical work from
   al-Andalus printed in NELLY's inks (maroon to bone halftone on night).
   Originals and licences: IMAGE-CREDITS.md. */
const FEATURES = [
  { n: "#1", tag: "READ", title: "Reads your screen", img: "read",
    text: "It looks at the windows, buttons and text on your PC to find what to click. Screens stay on your machine and are not saved.",
    plate: "A scholar at his reading, 16th-century woodcut" },
  { n: "#2", tag: "PLAN", title: "Plans the steps", img: "plan",
    text: "Before it acts, NELLY writes out the steps, so you see the route, not just the result. Like Toledo's astronomers charting the sky.",
    plate: "Toletum, Frans Hogenberg, 16th century" },
  { n: "#3", tag: "ASK", title: "Asks before risky steps", img: "ask",
    text: "It clicks and types across your apps, and stops to ask you before it sends, deletes or buys anything. Like the queen of al-Andalus who checked the stranger's face before she let him in.",
    plate: "Iskandar and Qaydafa, queen of al-Andalus, Persian manuscript" },
  { n: "#4", tag: "RECORD", title: "Keeps a written report", img: "record",
    text: "Every run ends with a report: what it saw, what it did, and where it stopped and why. Easy to check, easy to trust.",
    plate: "Averroes, engraving after Raphael, 1785" },
];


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

function LandingPage({ theme = "light", onToggleTheme, session, onNavigate }) {
  const reduced = useReducedMotion();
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
        <nav className="nx-nav-left" aria-label="Primary navigation">
          {NAV.map((n) => (
            <a key={n.label} href={n.href} className="nx-nav-link">{n.label}</a>
          ))}
        </nav>

        <a href="#/" className="nx-nav-brand" aria-label="NELLY home">
          <PixelMark size={scrolled ? 22 : 26} className="nx-nav-mark" />
          <span className="nx-nav-word" aria-hidden={scrolled}>NELLY</span>
        </a>

        <div className="nx-nav-right">
          <button
            type="button"
            className="nx-nav-icon"
            onClick={onToggleTheme}
            aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
            title={theme === "dark" ? "Light mode" : "Dark mode"}
          >
            {theme === "dark" ? <Sun size={14} /> : <Moon size={14} />}
          </button>
          <button id="lp-signin-btn" className="nx-nav-link" onClick={() => onNavigate?.(session ? "/account" : "/signin")}>
            {session ? "Account" : "Sign in"}
          </button>
          <button id="lp-getstarted-btn" className="nx-nav-cta" onClick={() => onNavigate?.("/download")}>
            Download NELLY
          </button>
          <button
            type="button"
            className="nx-nav-icon nx-nav-menu"
            onClick={() => setMenuOpen((o) => !o)}
            aria-label={menuOpen ? "Close menu" : "Open menu"}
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
            aria-label="Menu"
            initial={{ opacity: 0, y: -8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            transition={{ duration: 0.2 }}
          >
            {[...NAV, { label: "Download", href: "#/download" }].map((n) => (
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
          <section className="lp-hero lp-hero--paged lp-hero--edit" id="hero" aria-label="Overview">
            <div className="lp-ed-art">
              <HeroInkVideo src={HERO_CLIP} />
            </div>

            <motion.div
              className="lp-ed-headline"
              variants={reduced ? noMotion : heroContentVariants}
              initial="hidden"
              animate="visible"
            >
              <motion.h1 className="lp-ed-title" variants={heroItemVariants}>
                NELLY<br />
                DESKTOP AGENT
              </motion.h1>
              <motion.p className="lp-ed-desc" variants={heroItemVariants}>
                Give it a goal in plain words. NELLY reads your screen, does the
                clicking and typing across your apps, and asks you first before
                anything risky runs. Built for Windows, in English and Arabic.
              </motion.p>
              <motion.div className="lp-ed-headline-actions" variants={heroItemVariants}>
                <button className="lp-ed-cta" onClick={() => onNavigate?.("/download")}>
                  Download for Windows
                </button>
                <a className="lp-ed-textlink" href="#/docs/the-loop">
                  See how it works <ChevronRight size={13} />
                </a>
              </motion.div>
            </motion.div>

            <motion.div
              className="lp-ed-meta"
              initial={reduced ? false : { opacity: 0 }}
              animate={{ opacity: 1 }}
              transition={{ duration: 0.6, delay: 0.55 }}
            >
              <span><i className="lp-ed-meta-dot" /> English &amp; Arabic</span>
              <span>Reads the screen &middot; asks before risky steps</span>
            </motion.div>
          </section>

          {/* ── The product, right under the hero ── */}
          <section className="nx-band nx-demo" aria-labelledby="nx-demo-title">
            <Reveal reduced={reduced} className="nx-head">
              <h2 id="nx-demo-title" className="nx-h2">See it work</h2>
              <p className="nx-sub">A scripted demo of one task, start to finish. Illustrative: no agent runs on this page.</p>
            </Reveal>
            <Reveal reduced={reduced} className="nx-demo-frame" delay={0.05}>
              <AgentDemo reduced={reduced} />
            </Reveal>
          </section>

          {/* ── Features ── */}
          <section className="nx-band" aria-labelledby="nx-features">
            <Reveal reduced={reduced} className="nx-head">
              <h2 id="nx-features" className="nx-h2 nx-h2--big">Features</h2>
            </Reveal>
            <div className="nx-grid">
              {FEATURES.map((f, i) => (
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
            <Reveal reduced={reduced} className="nx-cta-inner">
              <h2 id="nx-cta-title" className="nx-h2 nx-h2--big">Bring NELLY to your desk</h2>
              <p className="nx-sub">For Windows, in English and Arabic.</p>
              <button className="lp-ed-cta" onClick={() => onNavigate?.("/download")}>Download for Windows</button>
            </Reveal>
          </section>

          <footer className="nx-foot">
            <span>NELLY · Graduation project, Egyptian Chinese University</span>
            {/* CC BY 4.0 asks for this line: the Averroes engraving is from the Wellcome Collection. Full list: IMAGE-CREDITS.md */}
            <span className="nx-foot-credit">Images: works from al-Andalus, public domain. Averroes engraving: <a href="https://commons.wikimedia.org/wiki/File:Portrait_of_Averroes._Wellcome_L0015716.jpg" target="_blank" rel="noopener noreferrer">Wellcome Collection, CC BY 4.0</a></span>
            <a href="#/docs">Documentation</a>
          </footer>
         </div>
        </div>
      </div>
    </div>
  );
}

export default LandingPage;
