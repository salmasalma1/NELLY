import React, { useEffect, useRef } from "react";
import { useReducedMotion } from "framer-motion";
import { Download, MessageSquare, LogIn, ShieldCheck } from "lucide-react";
import SiteHeader from "../components/SiteHeader";
import AgentDemo from "../components/AgentDemo";
import { RELEASE, REQUIREMENTS } from "../release";

const STEPS = [
  { icon: Download, title: "Install", text: "Run the installer and open NELLY from the Start menu." },
  { icon: LogIn, title: "Sign in", text: "The app opens this site in your browser. Sign in once and you're sent straight back." },
  { icon: MessageSquare, title: "Give it a goal", text: "Type what you want done. NELLY reads the screen, plans the steps and gets to work. Voice input is on the way." },
  { icon: ShieldCheck, title: "Approve what matters", text: "Sending, deleting, uploading or changing settings always waits for your OK." },
];

function DownloadPage({ theme, onToggleTheme, session, showDemo }) {
  const ready = Boolean(RELEASE.windowsUrl);
  const reduced = useReducedMotion();
  const demoRef = useRef(null);

  // Arriving from "See it work" on the landing page: bring the demo into view.
  useEffect(() => {
    if (!showDemo) return undefined;
    const id = setTimeout(() => demoRef.current?.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "center" }), 120);
    return () => clearTimeout(id);
  }, [showDemo, reduced]);
  const meta = [RELEASE.version && `Version ${RELEASE.version}`, RELEASE.date, RELEASE.sizeLabel].filter(Boolean).join(" · ");

  return (
    <div className="site">
      <SiteHeader theme={theme} onToggleTheme={onToggleTheme} session={session} current="download" />

      <main id="main-content">
        <section className="dl-hero">
          <div className="dl-copy">
            <p className="site-kicker">NELLY for Windows</p>
            <h1 className="site-title">Download the desktop agent</h1>
            <p className="site-lede">
              The app is where NELLY does its work: it reads your screen, plans the steps, and acts
              on your desktop. It runs on your own Windows PC.
            </p>
            <div className="dl-actions">
              {ready ? (
                <a className="site-btn primary" href={RELEASE.windowsUrl}>
                  <Download size={16} /> Download for Windows
                </a>
              ) : (
                <button className="site-btn primary" disabled aria-describedby="dl-status">
                  <Download size={16} /> Download for Windows
                </button>
              )}
              {RELEASE.storeUrl && (
                <a className="site-btn" href={RELEASE.storeUrl} target="_blank" rel="noreferrer">Get it from Microsoft Store</a>
              )}
            </div>
            <p className="dl-status" id="dl-status">
              {ready ? meta : "The installer is not published yet. This button goes live with the first release."}
            </p>
            {!session && (
              <p className="dl-account">
                You'll sign in when the app first opens. <a href="#/signup">Create an account now</a>
              </p>
            )}
          </div>

          <div className="dl-visual" id="demo" ref={demoRef}>
            <div style={{ width: "100%", display: "flex", justifyContent: "center" }}>
              <AgentDemo reduced={reduced} />
            </div>
            <p className="demo-caption">Illustrative demo of a run. Not a recording.</p>
          </div>
        </section>

        <section className="site-band">
          <h2 className="site-h2">From install to first task</h2>
          <ol className="dl-steps">
            {STEPS.map(({ icon: Icon, title, text }, i) => (
              <li key={title} className="site-card">
                <span className="dl-step-num">{i + 1}</span>
                <Icon size={18} className="dl-step-icon" />
                <h3>{title}</h3>
                <p>{text}</p>
              </li>
            ))}
          </ol>
        </section>

        <section className="site-band dl-lower">
          <div>
            <h2 className="site-h2">System requirements</h2>
            <table className="dl-req">
              <tbody>
                {REQUIREMENTS.map(([k, v]) => (
                  <tr key={k}>
                    <th scope="row">{k}</th>
                    <td className={v ? "" : "tbc"}>{v || "To be confirmed"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div>
            <h2 className="site-h2">What's new</h2>
            {RELEASE.notes.length ? (
              <ul className="dl-notes">{RELEASE.notes.map((n) => <li key={n}>{n}</li>)}</ul>
            ) : (
              <p className="site-muted">Release notes appear here with the first version.</p>
            )}
          </div>
        </section>
      </main>

      <footer className="site-foot">
        <span>NELLY · Graduation project, Egyptian Chinese University</span>
        <a href="#/docs">Documentation</a>
      </footer>
    </div>
  );
}

export default DownloadPage;
