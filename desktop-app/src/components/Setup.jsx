import React, { useState } from 'react';
import { ArrowRight, ArrowLeft, Check, ShieldCheck, MousePointerClick, Eye, Cpu, Palette } from 'lucide-react';
import Wordmark from '../workspace/Wordmark';
import { ACCENTS } from '../appearance';
import { MODELS, loadPrefs, savePrefs } from '../prefs';

/* ═══════════════════════════════════════════════════════════
   Setup — first run on this PC, after the first sign-in.
   Every choice here is a real setting: it is saved where the
   workspace's Settings reads it, and can be changed there.
   ═══════════════════════════════════════════════════════════ */

const STEPS = ['Welcome', 'How NELLY acts', 'Model', 'Look'];

function Choice({ on, onClick, icon: Icon, title, detail }) {
  return (
    <button type="button" role="radio" aria-checked={on} className={`gate-choice${on ? ' on' : ''}`} onClick={onClick}>
      <span className="gate-choice-ic">{Icon && <Icon size={15} />}</span>
      <span className="gate-choice-txt"><strong>{title}</strong><small>{detail}</small></span>
      <span className="gate-choice-check">{on && <Check size={13} strokeWidth={3} />}</span>
    </button>
  );
}

export default function Setup({ userName, onComplete, theme, onTheme, accent, onAccent }) {
  const [step, setStep] = useState(0);
  const [prefs, setPrefs] = useState(loadPrefs);
  const set = (patch) => setPrefs((p) => ({ ...p, ...patch }));

  const next = () => {
    if (step < STEPS.length - 1) { setStep(step + 1); return; }
    savePrefs(prefs);
    onComplete?.({ userName });
  };
  const back = () => setStep((s) => Math.max(0, s - 1));

  return (
    <div className="gate">
      <div className="gate-glow" aria-hidden="true" />
      <div className="gate-card setup">
        <ol className="gate-steps" aria-label="Setup steps">
          {STEPS.map((label, i) => (
            <li key={label} className={i === step ? 'on' : i < step ? 'done' : ''} aria-current={i === step ? 'step' : undefined}>
              <span>{i < step ? <Check size={10} strokeWidth={3} /> : i + 1}</span>{label}
            </li>
          ))}
        </ol>

        <div className="gate-body" key={step}>
          {step === 0 && (
            <div className="gate-welcome">
              <Wordmark className="gate-word" height={44} />
              <h1 className="gate-title">{userName ? `Welcome, ${userName}` : 'Welcome'}</h1>
              <p className="gate-sub">You're signed in. Three quick choices set NELLY up on this PC. You can change all of them later in Settings.</p>
              <ul className="gate-facts">
                <li><Eye size={14} /> Reads your screen on this PC. Screens are not saved.</li>
                <li><MousePointerClick size={14} /> Plans the steps, then clicks and types for you.</li>
                <li><ShieldCheck size={14} /> Always asks before sending, deleting or buying.</li>
              </ul>
            </div>
          )}

          {step === 1 && (
            <>
              <h2 className="gate-h">How should NELLY act?</h2>
              <p className="gate-sub">Start with a dry run if you want to watch it plan before it touches anything.</p>
              <div className="gate-label">Input</div>
              <div className="gate-choices" role="radiogroup" aria-label="Input">
                <Choice on={prefs.dryRun} onClick={() => set({ dryRun: true })} icon={Eye} title="Dry run" detail="Reads the screen and plans, but clicks and types nothing." />
                <Choice on={!prefs.dryRun} onClick={() => set({ dryRun: false })} icon={MousePointerClick} title="Real input" detail="Clicks and types on your desktop." />
              </div>
              <div className="gate-label">Approvals</div>
              <div className="gate-choices" role="radiogroup" aria-label="Approvals">
                <Choice on={prefs.policy === 'standard'} onClick={() => set({ policy: 'standard' })} icon={ShieldCheck} title="Standard" detail="Asks before sending, deleting or buying." />
                <Choice on={prefs.policy === 'strict'} onClick={() => set({ policy: 'strict' })} icon={ShieldCheck} title="Strict" detail="Also asks before anything above low risk." />
              </div>
            </>
          )}

          {step === 2 && (
            <>
              <h2 className="gate-h">Which model should it use?</h2>
              <p className="gate-sub">NELLY plans and decides with a language model from any OpenAI-compatible provider.</p>
              <div className="gate-choices" role="radiogroup" aria-label="Model">
                {MODELS.map((m) => (
                  <Choice key={m} on={prefs.model === m} onClick={() => set({ model: m })} icon={Cpu} title={m}
                    detail={m.startsWith('Gemini') ? 'Fastest in our tests: about 2.6 s per decision.' : m.startsWith('qwen') ? 'About 10 s per decision in our tests.' : 'Set its address and name in the agent’s .env file.'} />
                ))}
              </div>
              <p className="gate-note">API keys stay in the agent's <code>.env</code> file for now. This app doesn't store them yet.</p>
            </>
          )}

          {step === 3 && (
            <>
              <h2 className="gate-h">Pick a look</h2>
              <p className="gate-sub">Backgrounds, including your own picture, are in Settings › Appearance.</p>
              <div className="gate-label">Theme</div>
              <div className="gate-choices two" role="radiogroup" aria-label="Theme">
                <Choice on={theme === 'dark'} onClick={() => onTheme('dark')} icon={Palette} title="Dark" detail="Maroon-black" />
                <Choice on={theme === 'light'} onClick={() => onTheme('light')} icon={Palette} title="Light" detail="Warm paper" />
              </div>
              <div className="gate-label">Accent</div>
              <div className="gate-swatches" role="radiogroup" aria-label="Accent">
                {Object.entries(ACCENTS).map(([k, a]) => (
                  <button key={k} type="button" role="radio" aria-checked={accent === k} title={a.label} aria-label={a.label}
                    className={`gate-swatch${accent === k ? ' on' : ''}`} style={{ '--sw': theme === 'dark' ? a.dark : a.light }} onClick={() => onAccent(k)} />
                ))}
              </div>
            </>
          )}
        </div>

        <div className="gate-nav">
          {step > 0 ? <button type="button" className="gate-btn ghost" onClick={back}><ArrowLeft size={13} /> Back</button> : <span />}
          <span className="gate-count">{step + 1} / {STEPS.length}</span>
          <button type="button" className="gate-btn primary" onClick={next} autoFocus>
            {step === 0 ? 'Set up' : step === STEPS.length - 1 ? 'Finish setup' : 'Continue'} {step === STEPS.length - 1 ? <Check size={13} /> : <ArrowRight size={13} />}
          </button>
        </div>
      </div>
    </div>
  );
}
