import React, { useEffect, useRef, useState } from "react";
import { Check, Loader2, MousePointer2, ShieldCheck, ArrowUp, Pause, Play } from "lucide-react";
import PixelMark from "../../../brand/PixelMark";

/* ═══════════════════════════════════════════════════════════
   AgentDemo — a scripted, looping run of NELLY inside a mock
   app window. Left: the conversation (goal, plan, approval,
   report). Right: the screen NELLY is reading, with the box it
   grounded on and the cursor it moves. Illustrative only: no
   agent runs behind it.

   Pauses when off-screen, when the tab is hidden, or when the
   visitor presses pause. With reduced motion the scenes still
   change, more slowly, but nothing slides or travels.
   ═══════════════════════════════════════════════════════════ */

const GOAL = "Tell the team in Chat that the report is ready";
const MESSAGE = "The report is ready";

const REPORT = `Sent “${MESSAGE}” to #team. Checked on the screen.`;

const PLAN = ["Open Chat", "Go to #team", "Type the message", "Send it"];

/* Targets on the screen, in % of the screen panel (centre x, centre y,
   and the box drawn around them). Kept in step with the CSS layout. */
const TARGETS = {
  app:   { x: 17, y: 24, box: [8, 12, 18, 24], label: "id 3 · icon “Chat”" },
  team:  { x: 15, y: 40, box: [3, 35, 24, 10], label: "id 12 · list item “#team”" },
  input: { x: 58, y: 87, box: [33, 81, 50, 12], label: "id 27 · edit “Message”" },
  send:  { x: 91, y: 87, box: [85, 81, 11, 12], label: "id 28 · button “Send”" },
};

/* The script: each scene lasts `ms`. */
const SCENES = [
  { id: "idle", ms: 900 },
  { id: "typeGoal", ms: 1900 },
  { id: "planning", ms: 1100 },
  { id: "plan", ms: 700 },
  { id: "app", ms: 1500 },      // sub-goal 1
  { id: "team", ms: 1400 },     // sub-goal 2
  { id: "input", ms: 2100 },    // sub-goal 3 (types)
  { id: "send", ms: 1700 },     // sub-goal 4: asks first
  { id: "approve", ms: 700 },
  { id: "done", ms: 3200 },
  { id: "reset", ms: 500 },
];

function useTyped(text, active, ms) {
  const [n, setN] = useState(0);
  useEffect(() => {
    if (!active) return undefined;
    setN(0);
    const step = Math.max(18, ms / text.length);
    const t = setInterval(() => setN((k) => (k >= text.length ? k : k + 1)), step);
    return () => clearInterval(t);
  }, [active, text, ms]);
  return text.slice(0, n);
}

function AgentDemo({ reduced }) {
  const rootRef = useRef(null);
  const [scene, setScene] = useState(0);
  const [visible, setVisible] = useState(false);
  const [paused, setPaused] = useState(false);
  const running = visible && !paused;

  // Run only while visible on screen and the tab is in front.
  useEffect(() => {
    let onScreen = false;
    const update = () => setVisible(onScreen && !document.hidden);
    const io = new IntersectionObserver(([e]) => { onScreen = e.isIntersecting; update(); }, { threshold: 0.25 });
    if (rootRef.current) io.observe(rootRef.current);
    document.addEventListener("visibilitychange", update);
    return () => { io.disconnect(); document.removeEventListener("visibilitychange", update); };
  }, []);

  useEffect(() => {
    if (!running) return undefined;
    const t = setTimeout(() => setScene((s) => (s + 1) % SCENES.length), SCENES[scene].ms * (reduced ? 1.5 : 1));
    return () => clearTimeout(t);
  }, [scene, running, reduced]);

  const id = SCENES[scene].id;
  const at = (name) => scene >= SCENES.findIndex((s) => s.id === name);

  // Typing is not motion, so it runs with reduced motion too.
  const goalTyped = useTyped(GOAL, id === "typeGoal", 1500);
  const msgTyped = useTyped(MESSAGE, id === "input", 1300);
  const reportTyped = useTyped(REPORT, id === "done", 1400);

  const sent = at("planning") && id !== "reset";
  const composer = id === "typeGoal" ? goalTyped : "";
  const chatOpen = at("app") && id !== "reset" && !(id === "app");
  const appClicking = id === "app";
  const teamOpen = at("team") && id !== "reset";
  const typedInScreen = at("done") ? "" : at("input") ? (id === "input" ? msgTyped : MESSAGE) : "";
  const messagePosted = at("done") && id !== "reset";
  const asking = id === "send";
  const approving = id === "approve";

  // Which sub-goal is active, and which are finished.
  const active = { app: 0, team: 1, input: 2, send: 3, approve: 3 }[id];
  const doneCount = at("done") ? 4 : active ?? 0;

  const target = TARGETS[id === "approve" ? "send" : id];
  const cursor = target || (at("done") ? TARGETS.send : { x: 70, y: 55 });

  return (
    <div ref={rootRef} className={`demo${id === "reset" ? " fading" : ""}`}>
      <div className="dl-window-bar">
        <i /><i /><i /><span className="demo-title">NELLY</span>
        <button
          type="button"
          className="demo-pause"
          onClick={() => setPaused((p) => !p)}
          aria-label={paused ? "Play the demo" : "Pause the demo"}
          title={paused ? "Play" : "Pause"}
        >
          {paused ? <Play size={11} /> : <Pause size={11} />}
        </button>
      </div>

      <div className="demo-body" aria-hidden="true">
        {/* ── Conversation ── */}
        <div className="demo-chat">
          <div className="demo-thread">
            {!sent && (
              <div className="demo-empty">
                <PixelMark size={34} />
                <span>What should I take off your hands?</span>
              </div>
            )}

            {sent && <div className="demo-user">{GOAL}</div>}

            {id === "planning" && (
              <div className="demo-status"><Loader2 size={12} className="demo-spin" /> Planning…</div>
            )}

            {at("plan") && sent && (
              <ol className="demo-plan">
                {PLAN.map((p, i) => {
                  const state = i < doneCount ? "done" : i === active ? "on" : "";
                  return (
                    <li key={p} className={state}>
                      <span className="demo-tick">
                        {state === "done" ? <Check size={10} strokeWidth={3} /> : state === "on" ? <Loader2 size={10} className="demo-spin" /> : null}
                      </span>
                      {p}
                    </li>
                  );
                })}
              </ol>
            )}

            {(asking || approving) && (
              <div className="demo-approve">
                <span className="demo-approve-head"><ShieldCheck size={12} /> Needs your OK</span>
                <span>Send a message to <b>#team</b>?</span>
                <span className="demo-approve-btns">
                  <i className={approving ? "pressed" : ""}>Approve</i>
                  <i className="ghost">Deny</i>
                </span>
              </div>
            )}

            {messagePosted && (
              <div className="demo-report">
                <b>Done.</b> {reportTyped}
                {reportTyped.length < REPORT.length && <i className="demo-caret" />}
              </div>
            )}
          </div>

          <div className="demo-composer">
            <span className={composer ? "" : "ph"}>{composer || "Ask NELLY to do something…"}</span>
            {id === "typeGoal" && <i className="demo-caret" />}
            <span className="demo-send"><ArrowUp size={11} /></span>
          </div>
        </div>

        {/* ── The screen NELLY is reading ── */}
        <div className="demo-screen">
          <span className="demo-screen-tag">{sent && !at("done") ? "Reading the screen" : "Your screen"}</span>

          {!chatOpen ? (
            <div className="demo-desktop">
              <span className={`demo-icon${appClicking ? " hit" : ""}`} style={{ left: "8%", top: "12%" }}><i className="c1" />Chat</span>
              <span className="demo-icon" style={{ left: "8%", top: "40%" }}><i className="c2" />Files</span>
              <span className="demo-icon" style={{ left: "8%", top: "68%" }}><i className="c3" />Notes</span>
            </div>
          ) : (
            <div className="demo-app">
              <div className="demo-app-side">
                <span className="demo-app-head">Chat</span>
                {["# general", "# team", "# design"].map((c) => (
                  <span key={c} className={`demo-chan${c === "# team" && teamOpen ? " on" : ""}`}>{c}</span>
                ))}
              </div>
              <div className="demo-app-main">
                <span className="demo-app-head">{teamOpen ? "# team" : "# general"}</span>
                <span className="demo-msg"><i />Draft is in the shared folder</span>
                <span className="demo-msg"><i />Nice, will read it today</span>
                {messagePosted && <span className="demo-msg mine"><i />{MESSAGE}</span>}
                <span className="demo-input">{typedInScreen || <em>Message</em>}{id === "input" && <i className="demo-caret" />}</span>
                <span className={`demo-sendbtn${approving ? " hit" : ""}`}>Send</span>
              </div>
            </div>
          )}

          {target && (
            <span
              key={id}
              className={`demo-box${target.box[0] > 60 ? " right" : ""}`}
              style={{ left: `${target.box[0]}%`, top: `${target.box[1]}%`, width: `${target.box[2]}%`, height: `${target.box[3]}%` }}
            >
              <span>{target.label}</span>
            </span>
          )}

          {sent && (
            <span
              className="demo-cursor-layer"
              style={{ transform: `translate(${cursor.x}%, ${cursor.y}%)` }}
            >
              {/* a ring where it clicks, once the pointer has arrived */}
              {target && !reduced && id !== "send" && <span key={id} className="demo-ripple" />}
              {id === "approve" && !reduced && <span key="approve" className="demo-ripple" style={{ "--click-at": "0.2s" }} />}
              <MousePointer2 className="demo-cursor" />
            </span>
          )}
        </div>
      </div>
    </div>
  );
}

export default AgentDemo;
