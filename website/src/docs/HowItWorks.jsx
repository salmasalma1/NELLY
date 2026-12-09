import React from "react";
import { H2, Lead, Note, Table, Status, Flow } from "./blocks";

export function TheLoop() {
  return (
    <>
      <Lead>
        Every goal runs through the same graph, whatever the app. A planner splits the goal into
        sub-goals, a worker carries out each one, and nothing counts as done until it is checked.
      </Lead>

      <H2>From goal to report</H2>
      <Flow
        steps={[
          { title: "Gateway", text: "Turns your words into a task and detects the language" },
          { title: "Director", text: "Plans a short list of sub-goals" },
          { title: "Plan check", text: "Optional: does the plan cover exactly what you asked?" },
          { title: "Delegator", text: "Hands one sub-goal to a worker" },
          { title: "Worker", text: "Looks, acts, looks again until the sub-goal is met" },
          { title: "Verify", text: "Next sub-goal, re-plan, or ask you" },
          { title: "Finalize", text: "Writes the report in your language" },
        ]}
      />

      <H2>Each step</H2>
      <ol className="doc-steps">
        <li>
          <strong>Gateway.</strong> Turns your request into a task, detects its language, and
          handles <code>stop</code> and Ctrl+C. It also starts loading the vision models in the
          background so the first look is not the slow one.
        </li>
        <li>
          <strong>Director.</strong> Asks the planning model for a short list of sub-goals. Each
          has one app, a "done when" condition you could check on the screen, and a few hints. An
          invalid plan is corrected once; NELLY never falls back to a guessed plan. If the request
          is unclear, it asks you first.
        </li>
        <li>
          <strong>Plan check.</strong> Optional. Asks the model whether the plan covers exactly what
          you asked for.
        </li>
        <li>
          <strong>Delegator.</strong> Hands one sub-goal to a worker. It never plans and never
          judges.
        </li>
        <li>
          <strong>Worker.</strong> Runs a small loop for that sub-goal. See{" "}
          <a href="#/docs/worker">The worker</a>.
        </li>
        <li>
          <strong>Verify.</strong> Decides whether the sub-goal is finished, then moves to the next
          one, re-plans (at most twice), or asks you.
        </li>
        <li>
          <strong>Finalize.</strong> Writes the report: done, dry run, skipped, denied, failed or
          cancelled. It says "checked on the screen" only when a check on the screen confirmed
          every step.
        </li>
      </ol>

      <H2>The worker's inner loop</H2>
      <Flow
        loop
        steps={[
          { title: "Perceive", text: "Read the screen" },
          { title: "Decide", text: "Choose one action" },
          { title: "Safety", text: "Allow, ask you, or refuse" },
          { title: "Execute", text: "Click, type or press" },
          { title: "Perceive again", text: "Did the screen change as expected?" },
        ]}
      />

      <H2>Built on</H2>
      <p>
        The graph is a LangGraph state machine (<code>graph/builder.py</code>) with SQLite
        checkpoints, so a run keeps its state between steps. The worker loop lives in{" "}
        <code>graph/subgraphs/</code>.
      </p>
    </>
  );
}

export function Perception() {
  return (
    <>
      <Lead>
        NELLY reads the screen with a hybrid pipeline: it tries the fastest reliable source first
        and falls back to heavier ones only when needed. Whatever the source, the result is one
        structured description of the screen.
      </Lead>

      <H2>The pipeline</H2>
      <Flow
        steps={[
          { title: "Capture", text: "The whole screen, or only the window in front" },
          { title: "UI Automation", text: "Control names and positions straight from Windows" },
          { title: "OCR + detector", text: "Text and controls read from the pixels" },
          { title: "Fusion", text: "Merge into elements and find the click point" },
          { title: "Quality gate", text: "Reject stale or unclear looks" },
          { title: "Structured screen", text: "One shape for every source" },
        ]}
      />
      <p>
        If fusion is not confident, a vision-language model can take over. That fallback is off by
        default, so screenshots stay on the machine.
      </p>

      <H2>Stages</H2>
      <Table
        head={["Stage", "What it does", "Status"]}
        rows={[
          ["Screen capture", <>Whole screen, or only the foreground window (<code>NELLY_CAPTURE=window</code>), which makes OCR much faster</>, <Status s="built" />],
          ["Windows UI Automation", "Reads control names, roles and positions from Windows in milliseconds; read-only, never invokes a control or reads a password", <Status s="built" />],
          ["OCR", "Reads the text on the screen with PaddleOCR", <Status s="built" />],
          ["UI detector", "Finds icons and controls with a YOLOv9 model trained on interfaces (OmniParser v3 weights)", <Status s="built" />],
          ["Fusion and grounding", "Merges text and boxes into elements, finds the target, gives the click point", <Status s="built" />],
          ["Quality gate", "Rejects stale, unclear or low-quality looks before anything is clicked", <Status s="built" />],
          ["VLM fallback", "A vision-language model for ambiguous screens; screens with password fields are always refused", <Status s="progress" />],
          ["Structured screen", "ScreenObservation, contract version 0.3", <Status s="built" />],
        ]}
      />

      <H2>What the model sees</H2>
      <p>
        The worker shows the model only the elements most relevant to the current goal, 60 by
        default, each with a stable id. The model must answer with one of those ids, so it can
        never click something that is not on the screen.
      </p>

      <H2>Speed</H2>
      <p>
        On a GTX 1660 SUPER, one full look takes about 1 second, down from about 30 seconds on the
        CPU. Detector and OCR run at the same time, and the right app is brought to the front
        before the first look. <a href="#/docs/results">Results</a> has the full measurements.
      </p>
      <Note>
        <p>Without a GPU, OCR is the slow part: 12 to 30 seconds per look on the CPU.</p>
      </Note>
    </>
  );
}

export function Worker() {
  return (
    <>
      <Lead>
        A worker owns one sub-goal. It looks at the screen, picks exactly one action, passes it
        through safety, acts, and looks again, until the sub-goal's "done when" condition is met
        or it runs out of attempts.
      </Lead>

      <H2>Actions</H2>
      <Table
        head={["Action", "What it does"]}
        rows={[
          [<code>click</code>, "Click an element by its id"],
          [<code>double_click</code>, "Double-click an element"],
          [<code>type</code>, "Type text, including Arabic"],
          [<code>press</code>, "Press a key or shortcut"],
          [<code>scroll</code>, "Scroll the window"],
          [<code>open_app</code>, "Start an application"],
          [<code>focus_window</code>, "Bring a window to the front"],
          [<code>finish</code>, "Report the sub-goal as done"],
        ]}
      />

      <H2>Limits</H2>
      <p>Each limit stops a loop that is not making progress, then hands the decision back.</p>
      <Table
        head={["Limit", "Default", "Setting"]}
        numeric={[1]}
        rows={[
          ["Actions per sub-goal", "8", <code>NELLY_MAX_ACTIONS</code>],
          ["Re-plans per task", "2", "fixed"],
          ["Fresh looks after the screen changed under it", "2", <code>NELLY_REGROUND_RETRIES</code>],
          ["Oldest look a click may use", "15 s", <code>NELLY_MAX_OBS_AGE</code>],
          ["Elements shown to the model", "60", <code>NELLY_TOP_ELEMENTS</code>],
          ["Longest a single look may take", "180 s", <code>NELLY_VISION_TIMEOUT</code>],
        ]}
      />

      <H2>When things change</H2>
      <ul className="doc-list">
        <li>If the screen changed under it, the worker looks again before acting.</li>
        <li>If focus moved to another window, it brings the right window back.</li>
        <li>If the target is outside the window it read, or the look is too old, the click is refused.</li>
        <li>
          When a sub-goal fails, the director re-plans with the failed attempt in view, so the
          next plan avoids the same mistake.
        </li>
      </ul>

      <H2>Models</H2>
      <p>
        Any OpenAI-compatible provider works. A fast model decides each action
        (<code>NELLY_LLM_MODEL</code>); an optional stronger model is used only for planning,
        once per task (<code>NELLY_PLAN_MODEL</code>). <code>tools/llm_bench.py</code> compares
        models on synthetic screens.
      </p>
    </>
  );
}

export function Safety() {
  return (
    <>
      <Lead>
        NELLY acts on a real computer, so it is built to do nothing by default, ask before
        anything that matters, and stop the moment you tell it to.
      </Lead>

      <H2>Dry run by default</H2>
      <p>
        Unless <code>NELLY_LIVE_INPUT=1</code> is set, nothing is clicked or typed: NELLY plans,
        looks and decides, and reports what it would have done. <code>NELLY_DRY_RUN=1</code>{" "}
        forces a dry run even when live input is on.
      </p>

      <H2>Approvals</H2>
      <p>
        Every action passes through a safety port before it runs. Sending, deleting, buying and
        similar actions always ask you first.
      </p>
      <Table
        head={["Setting", "Effect"]}
        rows={[
          [<><code>NELLY_POLICY_MODE=standard</code></>, "Ask only for the always-ask list (default)"],
          [<><code>NELLY_POLICY_MODE=strict</code></>, "Also ask for anything above low risk"],
          [<code>NELLY_APP_ALLOWLIST</code>, "Apps that need no approval"],
          [<code>NELLY_SAFETY_MODULE</code>, "The module that makes the decision"],
        ]}
      />
      <Note kind="warn" title="Placeholder policy">
        <p>
          Until the safety team's module is plugged in, a built-in placeholder policy makes these
          decisions.
        </p>
      </Note>

      <H2>Risk tiers</H2>
      <p>The thesis design sorts every action into one of four tiers:</p>
      <Table
        head={["Tier", "Examples", "Approval"]}
        rows={[
          ["Read-only", "Reading the screen, scrolling", "Never"],
          ["Reversible", "Typing into a document, creating a file", "Depends on policy"],
          ["High-risk", "Sending, uploading, deleting", "Always"],
          ["Critical", "Changing system settings, payments", "Always"],
        ]}
      />

      <H2>Guards on every click</H2>
      <ul className="doc-list">
        <li>A look older than 15 seconds cannot be used for a click.</li>
        <li>A target outside the window that was read is refused.</li>
        <li>The model can only pick an element that is on the screen, by its id.</li>
      </ul>
      <p>
        In development, these guards stopped 7 of 55 live runs before a click on an outdated or
        off-window target.
      </p>

      <H2>Stopping</H2>
      <p>
        Type <code>stop</code>, press <kbd>Ctrl</kbd> + <kbd>C</kbd>, or move the mouse into a
        corner of the screen.
      </p>

      <H2>Privacy</H2>
      <ul className="doc-list">
        <li>Screenshots are read on your PC. Sending one to a remote vision model is off by default (<code>NELLY_ALLOW_REMOTE_VLM</code>).</li>
        <li>Screens with password fields are never sent to a vision model.</li>
        <li>UI Automation never reads password values.</li>
        <li>Run traces are scrubbed of credentials before they are saved.</li>
        <li>The model provider you choose receives the goal and the list of screen elements for each decision.</li>
      </ul>

      <H2>Next: screen text is data</H2>
      <p>
        Planned: text read from the screen will be cleaned before it reaches a prompt, and the
        model will be told that screen text is never an instruction. This closes the door on a web
        page that says "ignore your instructions".
      </p>
    </>
  );
}
