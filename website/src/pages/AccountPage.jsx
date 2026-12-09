import React from "react";
import { Download, ExternalLink, LogOut, Monitor } from "lucide-react";
import SiteHeader from "../components/SiteHeader";
import { appCallbackUrl, signOut } from "../auth";

function AccountPage({ theme, onToggleTheme, session, fromApp, onSignedOut }) {
  const since = new Date(session.createdAt).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" });

  return (
    <div className="site">
      <SiteHeader theme={theme} onToggleTheme={onToggleTheme} session={session} current="account" />

      <main id="main-content" className="acct">
        {fromApp && (
          <section className="acct-return" aria-live="polite">
            <Monitor size={20} />
            <div>
              <h2>You're signed in</h2>
              <p>Go back to the NELLY app to finish. If your browser asks, allow it to open NELLY.</p>
            </div>
            <a className="site-btn primary" href={appCallbackUrl(session)}>
              Open NELLY <ExternalLink size={14} />
            </a>
          </section>
        )}

        <div className="acct-head">
          <span className="acct-avatar" aria-hidden="true">{session.name.charAt(0).toUpperCase()}</span>
          <div>
            <h1 className="site-title acct-title">{session.name}</h1>
            <p className="site-muted">{session.email} · member since {since}</p>
          </div>
        </div>

        <div className="acct-grid">
          <section className="site-card">
            <h2 className="acct-h">Desktop app</h2>
            <p className="site-muted">
              No devices yet. Install NELLY and sign in from the app; your PC will show up here.
            </p>
            <a className="site-btn" href="#/download"><Download size={15} /> Download for Windows</a>
          </section>

          <section className="site-card">
            <h2 className="acct-h">Privacy</h2>
            <p className="site-muted">
              NELLY does its work in the app on your PC. This account is used for
              signing in.
            </p>
          </section>

          <section className="site-card">
            <h2 className="acct-h">Sign out</h2>
            <p className="site-muted">Signs you out of this browser. The desktop app stays signed in.</p>
            <button className="site-btn" onClick={() => { signOut(); onSignedOut?.(); }}>
              <LogOut size={15} /> Sign out
            </button>
          </section>
        </div>

        <p className="acct-note">Preview: sign-in is not connected to a server yet, so this account exists only in this browser.</p>
      </main>
    </div>
  );
}

export default AccountPage;
