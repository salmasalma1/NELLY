# NELLY — website

The public site: what NELLY is, where to download it, and the account people
sign in with. The agent itself lives in `../desktop-app/`; shared colours and
the logo live in `../brand/`.

```bash
npm install
npm run dev      # http://localhost:5174
npm run build    # static files in dist/, deployable to any static host
```

## Pages

Hash routes, so `dist/` works on any static host without rewrite rules.

| Route | File | What it is |
| --- | --- | --- |
| `#/` | `pages/LandingPage.jsx` | Five-section overview (moved from the desktop app) |
| `#/download` | `pages/DownloadPage.jsx` | Installer button, setup steps, requirements, release notes |
| `#/signup`, `#/signin` | `pages/AuthPage.jsx` | Create an account / sign in |
| `#/account` | `pages/AccountPage.jsx` | The signed-in account; needs a session |

## Things to fill in

- **`src/release.js`** — installer link, version, size, release notes and the
  requirements still marked "To be confirmed". The download button stays
  disabled until `windowsUrl` is set.
- **`src/auth.js`** — a placeholder: any email signs in and the session is kept
  in the browser only. Replace its functions with the real provider; no page
  needs to change.

## Signing in from the desktop app

1. The app opens `<site>/#/signin?from=app` in the browser.
2. After sign-in, the account page shows **Open NELLY**, a
   `nelly://auth/callback?token=…` link.
3. The app registers the `nelly://` protocol and reads the token from it.
   (Step 2 of the split wires up the app side.)
