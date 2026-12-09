import React from "react";
import { H2, Lead, Note, Code, Table } from "./blocks";

export function Architecture() {
  return (
    <>
      <Lead>
        The agent is a Python program organised by responsibility. Each part has an owner and
        talks to the others through shared contracts, so the vision package or the executor can
        change without touching the planner.
      </Lead>

      <H2>Modules</H2>
      <Table
        head={["Folder", "Responsibility"]}
        rows={[
          [<code>gateway/</code>, "Turns a request into a task, detects the language, handles stop, writes run traces and timings"],
          [<code>graph/</code>, "The LangGraph state machine: director, plan check, delegator, worker, verify, escalate, and the safety port"],
          [<code>nelly_vision/</code>, "The vision package: capture, UI Automation, detector, OCR, fusion, grounding, privacy checks"],
          [<code>vision/</code>, "Adapter that calls the vision package the way the worker needs"],
          [<code>execution/</code>, "Executors that move the mouse and type: an interim one and the desktop executor, behind one bridge"],
          [<code>persistence/</code>, "SQLite checkpoints, the audit log and credential redaction"],
          [<><code>contracts/</code> <code>schemas/</code></>, "Shared shapes between teams: the screen observation, actions, execution results, safety requests"],
          [<code>tools/</code>, "Command-line checks for each part (see Tools and tests)"],
          [<code>desktop-app/</code>, "The Electron desktop interface, not yet connected"],
        ]}
      />

      <H2>Technology</H2>
      <Table
        head={["Area", "Used"]}
        rows={[
          ["Language", "Python 3.10 to 3.13"],
          ["Orchestration", "LangGraph 0.2 with SQLite checkpoints"],
          ["Models", "Any OpenAI-compatible provider; separate optional planning model"],
          ["Text on screen", "PaddleOCR"],
          ["Controls on screen", "YOLOv9 detector with OmniParser v3 weights (MIT-licensed)"],
          ["Windows structure", "UI Automation, read-only"],
          ["Input", "PyAutoGUI and pywin32; pyperclip for Arabic text"],
          ["Acceleration", "CUDA builds of PyTorch and Paddle, optional"],
          ["Desktop app", "Electron and React"],
        ]}
      />

      <H2>Contracts</H2>
      <p>
        The most important contract is the <strong>ScreenObservation</strong> (version 0.3): one
        description of the screen, whichever source produced it. Each element has a stable id, a
        kind, its text, a box and a confidence. The planner and worker read only this shape.
      </p>

      <H2>Run traces</H2>
      <p>
        With <code>--trace</code>, every run is saved to <code>runs\run_&lt;id&gt;.json</code>{" "}
        (schema <code>nelly.run_trace.v1</code>): the task, the plan, every sub-goal and action, the
        final status, and a timing for each stage. Traces are redacted before they are written.
        Turn one into a single HTML page with:
      </p>
      <Code>{`python tools/run_viewer.py runs/run_<id>.json`}</Code>
    </>
  );
}

export function Configuration() {
  return (
    <>
      <Lead>
        Everything is set with environment variables, all optional. Keep secrets in{" "}
        <code>.env</code>, which is never committed. The full list with defaults is in{" "}
        <code>docs/ENVIRONMENT.md</code> in the repository.
      </Lead>

      <H2>Model</H2>
      <Table
        head={["Variable", "What it does"]}
        rows={[
          [<code>NELLY_LLM_API_KEY</code>, "Key for the model provider"],
          [<code>NELLY_LLM_BASE_URL</code>, "The provider's OpenAI-compatible address"],
          [<code>NELLY_LLM_MODEL</code>, "The fast model that decides each action"],
          [<code>NELLY_PLAN_MODEL</code>, "Optional stronger model, used only for planning"],
          [<code>NELLY_LLM_MAX_TOKENS</code>, "Longest answer; raise it for reasoning models that cut their JSON"],
        ]}
      />

      <H2>Safety</H2>
      <Table
        head={["Variable", "What it does"]}
        rows={[
          [<code>NELLY_LIVE_INPUT</code>, "1 = real mouse and keyboard; unset = dry run"],
          [<code>NELLY_DRY_RUN</code>, "1 = force a dry run"],
          [<code>NELLY_POLICY_MODE</code>, "standard or strict"],
          [<code>NELLY_APP_ALLOWLIST</code>, "Apps that need no approval"],
          [<code>NELLY_SAFETY_MODULE</code>, "Module that provides the real check"],
        ]}
      />

      <H2>Vision</H2>
      <Table
        head={["Variable", "What it does"]}
        rows={[
          [<code>NELLY_CAPTURE</code>, "window = read only the foreground window (much faster OCR)"],
          [<code>NELLY_OMNIPARSER_V3_WEIGHTS</code>, "Path to the detector weights; without them NELLY refuses to act"],
          [<code>NELLY_WARMUP</code>, "Load the vision models while the planner thinks (on by default)"],
          [<code>NELLY_TOP_ELEMENTS</code>, "Elements the model sees, 10 to 200 (default 60)"],
          [<code>NELLY_MAX_OBS_AGE</code>, "Oldest look a click may use, in seconds (default 15)"],
          [<code>NELLY_UIA_ENABLED</code>, "0 = do not read UI Automation"],
          [<code>NELLY_ALLOW_REMOTE_VLM</code>, "1 = allow screenshots to go to a remote vision model (off by default)"],
        ]}
      />

      <H2>Worker</H2>
      <Table
        head={["Variable", "What it does"]}
        rows={[
          [<code>NELLY_MAX_ACTIONS</code>, "Actions per sub-goal (default 8)"],
          [<code>NELLY_REGROUND_RETRIES</code>, "Fresh looks after the screen changed (default 2)"],
        ]}
      />
    </>
  );
}

export function ToolsAndTests() {
  return (
    <>
      <Lead>
        Each part of the agent has a command that checks it on its own, so a problem can be traced
        to vision, the model or the executor without running a whole task.
      </Lead>

      <H2>Tools</H2>
      <Table
        head={["Command", "What it answers"]}
        rows={[
          [<code>python tools/time_breakdown.py</code>, "Where does the time go, vision or model? (no clicks)"],
          [<code>python tools/vision_check.py --target "Save"</code>, "Does the vision find a target and give a click point?"],
          [<code>python tools/executor_check.py</code>, "Does the executor move the mouse and type on this machine?"],
          [<code>python tools/test_planning.py</code>, "Does the planner break tasks down well?"],
          [<code>python tools/llm_bench.py --list</code>, "Which models does my provider serve?"],
          [<code>python tools/llm_bench.py --models a,b</code>, "Which model should decide actions and which should plan?"],
          [<code>python tools/run_viewer.py runs/run_X.json</code>, "Turn a run trace into one HTML page"],
        ]}
      />

      <H2>Tests</H2>
      <Code lang="bash">{`python tests/run_all.py              # offline: no key, no network, no screen
python tests/run_without_vision.py    # the same checks without the vision package`}</Code>
      <p>
        Every test fakes the model and drives the real nodes and routing. A test that cannot run
        on a machine, for example when the vision package is missing, reports <code>SKIP</code>{" "}
        and does not count as a failure.
      </p>
      <Note title="Current state">
        <p>All 63 offline tests pass (9 December 2026).</p>
      </Note>
    </>
  );
}
