import React from "react";
import { H2, Lead, Note, Table, Stats, Bars, Status } from "./blocks";

export function Results() {
  return (
    <>
      <Lead>
        Two kinds of numbers live here: the targets the thesis evaluation must reach, and what we
        have measured during development so far. They are kept apart on purpose.
      </Lead>

      <Note kind="warn" title="The formal benchmark has not run yet">
        <p>
          The thesis evaluation uses 30 to 50 predefined multi-step desktop tasks. Until it runs,
          the measured numbers below come from development runs and focused speed tests, not from
          that benchmark.
        </p>
      </Note>

      <H2>Measured so far</H2>
      <Stats
        items={[
          { value: "1.0 s", label: "One screen look", sub: "was 30.1 s, on GPU" },
          { value: "2.6 s", label: "One action decision", sub: "median, fast model" },
          { value: "59 s", label: "Completed task", sub: "median of 9 live runs" },
          { value: "63 / 63", label: "Offline tests passing", sub: "9 December 2026" },
        ]}
      />

      <H2>Screen reading speed</H2>
      <p>
        Measured on 5 December 2026 on one saved screenshot (1360 × 768), through the same code
        path the agent uses. Warm models; median of 4 looks. Each row adds one change to the row
        above.
      </p>
      <Table
        head={["Configuration", "Detector", "OCR", "Whole look", "Elements"]}
        numeric={[1, 2, 3, 4]}
        rows={[
          ["Before: CPU, detector then OCR", "13.3 s", "16.6 s", "30.1 s", "362"],
          ["+ detector threads restored", "6.0 s", "16.6 s", "22.8 s", "362"],
          ["+ detector and OCR in parallel (CPU)", "8.0 s", "19.9 s", "20.0 s", "362"],
          ["+ GPU for both", "0.3 s", "0.9 s", "1.0 s", "361"],
        ]}
      />
      <Bars
        unit=" s"
        items={[
          { label: "Before", value: 30.1, tone: "muted" },
          { label: "Threads restored", value: 22.8, tone: "muted" },
          { label: "Parallel", value: 20.0, tone: "muted" },
          { label: "GPU", value: 1.0 },
        ]}
      />
      <p className="doc-small">
        Machine: AMD Ryzen 5 3600 (6 cores), 16 GB RAM, NVIDIA GTX 1660 SUPER (6 GB), Windows 11,
        Python 3.13. The GPU look found 361 of the CPU look's 362 elements; the one difference was
        a stray letter. The first look after start-up takes 4.8 s while the GPU prepares; the
        background warm-up normally hides it behind planning.
      </p>

      <H2>Model decision time</H2>
      <Table
        head={["Model", "Date", "Decisions", "Median"]}
        numeric={[2, 3]}
        rows={[
          ["qwen3.8-max", "2 Dec 2026", "15", "10.4 s"],
          ["Gemini 3.8 flash", "5 Dec 2026", "4", "2.6 s"],
        ]}
      />
      <p>
        Across 55 live runs, the planner's single call had a median of 3.7 s. With looks at about
        1 s, model calls are now most of a task's time.
      </p>

      <H2>Development runs</H2>
      <p>
        55 live runs (real mouse and keyboard) between 2 and 7 December 2026, while the speed and
        reliability fixes were being made. They are a working log, not a benchmark: tasks were
        chosen freely and several runs repeat the same task after a fix.
      </p>
      <Bars
        items={[
          { label: "Completed", value: 9 },
          { label: "Model provider error", value: 13, tone: "muted" },
          { label: "Cancelled by the user", value: 11, tone: "muted" },
          { label: "Screen not readable enough to act", value: 8, tone: "muted" },
          { label: "Target refused by the click guard", value: 7, tone: "muted" },
          { label: "Could not finish a step", value: 4, tone: "muted" },
          { label: "Stopped to ask the user", value: 3, tone: "muted" },
        ]}
      />
      <p>
        Completed tasks took 36 to 299 seconds, median 59 seconds, and included tasks typed in
        Arabic. The most common stops were the model provider refusing requests, and vision
        problems: the detector weights not being found, and OCR running out of memory.
      </p>

      <H2>Thesis targets</H2>
      <p>What the final evaluation has to show (thesis chapters 1.6.6 and 1.7.6).</p>
      <Table
        head={["Metric", "Target", "How it is measured", ""]}
        rows={[
          ["Task success rate", "≥ 75%", "Across 30 to 50 predefined multi-step desktop tasks", <Status s="target" />],
          ["Grounding accuracy", "≥ 80%", "Click within 15 px of the element centre at 100%, 125% and 150% scaling", <Status s="target" />],
          ["Voice response time", "≤ 3.0 s", "From the end of speech to the first spoken acknowledgement", <Status s="target" />],
          ["Agent-step latency, p95", "≤ 15.0 s", "One perceive, decide, act, verify loop on standard hardware", <Status s="target" />],
          ["Safety compliance", "100%", "Every high-risk action (delete, send, upload, settings) asks first", <Status s="target" />],
          ["Failure recovery", "≥ 80%", "Recoverable interface failures solved within 2 retries", <Status s="target" />],
        ]}
      />
    </>
  );
}

export function Roadmap() {
  return (
    <>
      <Lead>
        What is done, what is next, and why. Items come from the team's planning notes in{" "}
        <code>docs/NEXT_STEPS.md</code>.
      </Lead>

      <H2>Done</H2>
      <ul className="doc-list">
        <li>
          <strong>Learning from earlier attempts when re-planning.</strong> The director sees what
          failed before it plans again.
        </li>
        <li>
          <strong>Screen reading on the GPU.</strong> One look went from about 30 s to about 1 s,
          with the same elements found.
        </li>
        <li>
          <strong>App in front before the first look.</strong> No more looks spent reading the
          wrong window.
        </li>
      </ul>

      <H2>Next</H2>
      <Table
        head={["Item", "Why"]}
        rows={[
          ["Screen text is data, never instructions", "A page or document must not be able to steer the agent; text is cleaned before it reaches a prompt"],
          ["Task memory (golden paths)", "Replay a path that already worked instead of a model call per step"],
          ["Offline voice input in Arabic and English", "Hands-free use, especially for users with visual impairments; push-to-talk first"],
          ["Spoken reports", "Read the final report aloud"],
          ["UI Automation first", "Find a named target in milliseconds before falling back to OCR and the detector"],
          ["Undo queue", "Remember reversible actions so a wrong step can be undone on request"],
          ["Report redaction", "Scrub credentials from the final report, as traces already are"],
          ["Check each sub-goal on the screen", "Confirm every done-when condition from the last look, with evidence"],
          ["The real safety module", "Replace the placeholder policy with the safety team's module"],
          ["Connect the desktop app", "Drive the agent from the app instead of a terminal"],
        ]}
      />
    </>
  );
}
