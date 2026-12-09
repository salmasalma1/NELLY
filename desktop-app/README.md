# NELLY — Desktop App

Vision-based, voice-first autonomous computer-use agent.

You say a goal out loud. NELLY reads your screen, breaks the goal into steps,
does the clicking and typing across your browser and native Windows apps, and
checks the result after every action. Routine steps run on their own; sending,
deleting, uploading or changing settings stop and wait for your approval.

This repository is the **desktop client** — the Electron + React interface.
The agent runtime (speech, vision, planning, execution) is a separate service;
see [Current state](#current-state) for what is wired up today.

Graduation project — Egyptian Chinese University, Faculty of Computers and
Information Systems, Artificial Intelligence & Data Science.

---

## Quick start

```bash
npm install
```

Run the UI on its own in a browser:

```bash
npm run dev
```

Run it as the desktop app (starts Vite and Electron together):

```bash
npm run electron
```

Build the production bundle into `dist/`:

```bash
npm run build
```

Electron loads `http://localhost:5173` in development and `dist/index.html`
once built. The window is frameless, 1400x900 by default, 800x600 minimum.

---

## How the app is put together

Five surfaces, in the order a new user meets them.

| Surface | Component | What it is |
| --- | --- | --- |
| Landing | `LandingPage.jsx` | Five paginated sections: overview, the 9-step loop, capabilities, a live architecture trace, thesis metrics |
| Sign in / sign up | `AuthPage.jsx` | Split screen — form on the left, artwork on the right |
| Onboarding | `onboarding/OnboardingPage.jsx` | Six-step wizard: profile, preferences, API keys, voice |
| Workspace | `AgentWorkspace.jsx` | The conversation: goals, agent runs, approval gates, composer |
| Mission control | `MissionControl.jsx` | Live desktop, task timeline, chat, tool log, runs, memory, knowledge |

`App.jsx` owns the state machine (`login → onboard → app`), the message thread,
the run simulation and the theme. Everything else is presentational.

### The run model

An execution is a message with a `run` attached:

```js
{
  id, role: 'agent', text,
  run: {
    status: 'running' | 'awaiting-approval' | 'done' | 'stopped',
    steps: [{ id, label, tool, status: 'queued' | 'active' | 'done' }],
    approval: { tier, action } | null,
    result: string | null,
    elapsed: string,
  }
}
```

Six steps mirror the perception → planning → action → verification loop, each
tagged with the tool that owns it. Step 5 is deliberately gated: the run pauses
at `awaiting-approval` and does not continue until you approve. Approving from
either the workspace or the dashboard resumes the same run.

Starting a run in Execute mode hands you to mission control, so you can watch
the timeline and approve while the desktop preview is in view.

---

## Design system

One set of tokens drives the whole product — landing page, app and modals — so
the light/dark switch is a single attribute on `<html>`.

```
--lp-paper     page ground        --lp-ink      primary text
--lp-paper-2   recessed surface   --lp-ink-2    secondary text
--lp-card      raised surface     --lp-ink-3    muted text
--lp-line      hairline           --lp-accent   burgundy accent
--lp-line-2    stronger hairline  --lp-mic      coral, mic only
```

Light mode is warm paper `#F0EFEB`; dark mode is a deep near-neutral `#100D0F`
with three steps of elevation. Saturated backgrounds were tried and rejected —
they flatten the accent and hurt text contrast. The accent carries the brand;
the ground stays quiet.

**Type.** DM Sans throughout the interface, sentence case. JetBrains Mono only
where fixed width earns its place — the terminal demo and log timestamps.
Silkscreen (pixel) only for the landing headline and thesis figures.

**Theme.** Stored in `localStorage` under `nelly-theme`, defaulting to the OS
preference. Toggles live in the workspace header, the dashboard top bar and
Settings → Appearance.

**Personalisation.** Settings → Appearance also carries two per-user choices,
defined in `src/appearance.js`:

- **Accent** — six presets, each with a light and a dark value so contrast holds
  on both grounds. Selecting one writes `--lp-accent` and `--lp-accent-soft`
  onto the document, so every highlight, approval gate and active step follows.
  Saved as `nelly-accent`.
- **Dashboard background** — none, ambient light, either ink clip, or an image
  the user uploads. Uploads are downscaled to 1600px and stored as JPEG in
  `nelly-dash-bg-image`; if the quota is exceeded the picture still applies for
  the session and the panel says so. Saved as `nelly-dash-bg`.

### The ink video treatment

`HeroInkVideo.jsx` renders a clip as ink on the page. The source clips are light
glyphs on black, so:

- **Light mode** — inverted and multiplied: the black field turns white and
  disappears against the paper, the glyphs become dark ink.
- **Dark mode** — screened without inversion: the black field drops out and the
  glyphs glow.

A few horizontal bands are redrawn at an x offset each frame, so the picture
tears like a dropped signal. All GPU compositing, no per-pixel work.

Used by the landing hero (`flower.mp4`) and the onboarding background
(`signup-steps.mp4`).

---

## Project layout

```
main.js                     Electron main process — frameless window, IPC, widget mode
preload.js                  Context-isolated bridge
index.html                  Entry, font links, favicon
src/
  main.jsx                  React root, local DM Sans
  appearance.js             Accent and background presets
  App.jsx                   State machine, message thread, run simulation, theme
  index.css                 The whole design system (~5.8k lines, sectioned)
  App.css                   Auth/onboarding wrapper only
  components/
    LandingPage.jsx         Five-section marketing page
    AuthPage.jsx            Split sign in / sign up
    AgentWorkspace.jsx      Thread, run cards, approval gates, composer, voice controls
    MissionControl.jsx      Dashboard: overview, runs, memory, knowledge, logs
    SettingsModal.jsx       Preferences
    SideBar.jsx             Navigation rail, chat list, system status
    TitleBar.jsx            Frameless window controls
    HeroInkVideo.jsx        Video → ink renderer
    AmbientBackdrop.jsx     Drifting light behind the workspace
    PixelMark.jsx           The N mark, currentColor
    ChatHistory.jsx         Session transcript viewer
    DraftPanel.jsx          Slide-out draft editor
    onboarding/             Six-step wizard and its steps
public/
  images/                   Auth artwork
  video/                    flower.mp4 (hero), signup-steps.mp4 (onboarding)
  nelly-logo.svg            Favicon
```

`index.css` is ordered by concern. The app shell and landing sections are
numbered in comments (29 onwards) so a section can be found by name.

---

## Current state

The interface is complete and interactive. The agent runtime is not connected.

**Working today**

- Full navigation: landing → auth → onboarding → workspace / dashboard
- Message thread with run cards, step progression and a real approval gate
- Approve or deny from either the workspace or the dashboard chat
- Light and dark themes across every surface, persisted
- Voice controls, mode switch, auto-growing composer

**Simulated**

- Run progression is driven by timers in `App.jsx` (`processSendText`,
  `handleApprove`). Message and run shapes are structured so a WebSocket feed
  can replace the timers without touching the UI.
- Dashboard metrics, tool log, memory and knowledge entries are fixed sample
  data at the top of `MissionControl.jsx`.
- The mic button toggles state only; no speech recognition is attached.
- OAuth buttons on the auth page are not wired to a provider.

**Known gaps**

- The Electron window icon in `main.js` points at `public/omen_icon.png`, which
  does not exist. It needs a PNG or ICO export of `nelly-logo.svg`; Electron
  does not accept SVG window icons.
- JetBrains Mono and Silkscreen load from Google Fonts, so first paint needs a
  network connection. DM Sans is already local via `@fontsource`. Adding
  `@fontsource/jetbrains-mono` and `@fontsource/silkscreen` would make the app
  fully offline-capable, which suits a product that advertises local operation.

---

## Accessibility

- Every interactive control has an accessible name; icon-only buttons carry
  `aria-label`.
- Focus is visible everywhere. Text fields show focus on their own edge rather
  than the global ring, because inputs match `:focus-visible` on mouse click.
- `prefers-reduced-motion` disables hover lifts, drifting backdrops and card
  entrances. Brand animations that are the point of a surface — the hero clip,
  the welcome mark — keep running.
- Landing sections respond to arrow keys; Escape closes dialogs.

---

## Conventions

- Components are presentational; state lives in `App.jsx` and flows down.
- Class prefixes map to surfaces: `lp-` landing, `aw-` workspace, `mc-` mission
  control, `set-` settings, `auth-` auth page, `ob-` onboarding.
- Colours come from tokens. A literal hex in a component rule is a bug unless it
  is deliberately theme-independent, like the coral mic.
- Sharp corners were replaced by a radius scale: `--app-r-lg` panels, `--app-r`
  cards, `--app-r-sm` controls, `999px` pills.
