# NELLY brand

Shared by `website/` and `desktop-app/` so both look like one product.

| File | What it is |
| --- | --- |
| `tokens.css` | Colour, type and radius tokens, light and dark (`<html data-theme="dark">`) |
| `PixelMark.jsx` | The N mark as a React component, drawn in `currentColor` |
| `nelly-logo.svg` | The N mark as a file, for favicons and icons |

Import from a Vite project with a relative path (`../../brand/tokens.css`).
Each project's `vite.config.js` sets `resolve.dedupe: ['react']` so
`PixelMark.jsx` uses that project's React, and `server.fs.allow` includes
the repo root so the dev server may serve these files.

Change a colour here, never in a project's own CSS.
