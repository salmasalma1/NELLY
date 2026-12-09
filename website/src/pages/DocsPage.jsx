import React, { useEffect, useRef, useState } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import SiteHeader from "../components/SiteHeader";
import { DOC_GROUPS, DOC_PAGES } from "../docs/nav";

function DocsPage({ theme, onToggleTheme, session, sub }) {
  const index = Math.max(0, DOC_PAGES.findIndex((p) => p.slug === sub));
  const page = DOC_PAGES[index];
  const prev = DOC_PAGES[index - 1];
  const next = DOC_PAGES[index + 1];
  const articleRef = useRef(null);
  const [toc, setToc] = useState([]);
  const [activeId, setActiveId] = useState("");

  useEffect(() => { document.title = `${page.title} · NELLY docs`; }, [page]);

  // Build "On this page" from the section headings, and follow the reader.
  useEffect(() => {
    const heads = [...(articleRef.current?.querySelectorAll("h2[id]") || [])];
    setToc(heads.map((h) => ({ id: h.id, text: h.textContent })));
    setActiveId(heads[0]?.id || "");
    if (!heads.length) return undefined;
    const tocObserver = new IntersectionObserver((entries) => {
      const visible = entries.filter((e) => e.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top);
      if (visible[0]) setActiveId(visible[0].target.id);
    }, { rootMargin: "-80px 0px -65% 0px" });
    heads.forEach((h) => tocObserver.observe(h));
    return () => tocObserver.disconnect();
  }, [page]);

  const jump = (id) => document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
  const { Component } = page;

  return (
    <div className="site">
      <SiteHeader theme={theme} onToggleTheme={onToggleTheme} session={session} current="docs" />

      <div className="docs">
        <nav className="docs-side" aria-label="Documentation">
          <label className="docs-picker">
            <span>Page</span>
            <select value={page.slug} onChange={(e) => { window.location.hash = `/docs/${e.target.value}`; }}>
              {DOC_GROUPS.map((g) => (
                <optgroup key={g.title} label={g.title}>
                  {g.pages.map((p) => <option key={p.slug} value={p.slug}>{p.title}</option>)}
                </optgroup>
              ))}
            </select>
          </label>
          <div className="docs-groups">
            {DOC_GROUPS.map((g) => (
              <div key={g.title} className="docs-group">
                <span className="docs-group-title">{g.title}</span>
                {g.pages.map((p) => (
                  <a
                    key={p.slug}
                    href={`#/docs/${p.slug}`}
                    className={`docs-link${p.slug === page.slug ? " on" : ""}`}
                    aria-current={p.slug === page.slug ? "page" : undefined}
                  >
                    {p.title}
                  </a>
                ))}
              </div>
            ))}
          </div>
        </nav>

        <main id="main-content" className="docs-main">
          <article ref={articleRef} className="doc" key={page.slug}>
            <p className="doc-group">{page.group}</p>
            <h1 className="doc-title">{page.title}</h1>
            <Component />
          </article>

          <nav className="doc-pager" aria-label="Previous and next page">
            {prev ? (
              <a href={`#/docs/${prev.slug}`} className="doc-pager-link">
                <span><ChevronLeft size={14} /> Previous</span>
                <strong>{prev.title}</strong>
              </a>
            ) : <span />}
            {next && (
              <a href={`#/docs/${next.slug}`} className="doc-pager-link next">
                <span>Next <ChevronRight size={14} /></span>
                <strong>{next.title}</strong>
              </a>
            )}
          </nav>
        </main>

        <aside className="docs-toc" aria-label="On this page">
          {toc.length > 0 && (
            <>
              <span className="docs-group-title">On this page</span>
              {toc.map((t) => (
                <button key={t.id} type="button" className={`docs-toc-link${t.id === activeId ? " on" : ""}`} onClick={() => jump(t.id)}>
                  {t.text}
                </button>
              ))}
            </>
          )}
        </aside>
      </div>
    </div>
  );
}

export default DocsPage;
