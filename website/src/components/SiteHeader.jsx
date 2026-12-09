import React from "react";
import { Sun, Moon } from "lucide-react";
import PixelMark from "../../../brand/PixelMark";

/* Header for the ordinary scrolling pages (download, account).
   The landing page keeps its own paged navigation. */
function SiteHeader({ theme, onToggleTheme, session, current }) {
  const link = (href, label, key) => (
    <a href={href} className={`site-nav-link${current === key ? " on" : ""}`} aria-current={current === key ? "page" : undefined}>
      {label}
    </a>
  );
  return (
    <header className="site-head">
      <a href="#/" className="site-brand" aria-label="NELLY home">
        <PixelMark size={19} />
        <span>NELLY</span>
      </a>
      <nav className="site-nav" aria-label="Primary">
        {link("#/", "Overview", "home")}
        {link("#/docs", "Docs", "docs")}
        {link("#/download", "Download", "download")}
        {session ? link("#/account", "Account", "account") : link("#/signin", "Sign in", "signin")}
        <button
          type="button"
          className="site-icon-btn"
          onClick={onToggleTheme}
          aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
        >
          {theme === "dark" ? <Sun size={15} /> : <Moon size={15} />}
        </button>
      </nav>
    </header>
  );
}

export default SiteHeader;
