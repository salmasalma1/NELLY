import React from "react";
import { H2, Lead, Note, Code, Table, Status } from "./blocks";

export function Introduction() {
  return (
    <>
      <Lead>
        NELLY is a desktop agent for Windows. You give it a goal in plain words, in English or
        Arabic. It reads the screen, breaks the goal into steps, does the clicking and typing in
        your apps, and checks the result after every action. Anything risky waits for your OK.
      </Lead>

      <H2>What it does</H2>
      <p>
        Ask for something like <em>open Notepad, type a note and save it to the Desktop</em>.
        NELLY plans a short list of sub-goals, one app each, then works through them by looking
        at the screen, choosing one action, acting and looking again. When a sub-goal is done it
        moves on; when something goes wrong it re-plans, or stops and asks you.
      </p>
      <p>
        In development runs NELLY has worked with Notepad, Paint, Discord, Spotify, a web browser
        and Word documents in File Explorer, with goals typed in both English and Arabic.
      </p>

      <H2>What works today</H2>
      <p>NELLY is a graduation project under active development. This is where each part stands.</p>
      <Table
        head={["Part", "Status", "Notes"]}
        rows={[
          ["Typed goals in English and Arabic", <Status s="built" />, "Language is detected; the report comes back in the same language"],
          ["Planning into sub-goals", <Status s="built" />, "Re-plans at most twice, learning from the failed attempt"],
          ["Reading the screen", <Status s="built" />, "Screen capture, UI Automation, OCR, a UI detector, fusion and grounding"],
          ["Mouse and keyboard actions", <Status s="built" />, "Eight action types, with a guard that refuses stale or off-window targets"],
          ["Approval before risky actions", <Status s="built" />, "Runs on a placeholder policy until the safety team's module is plugged in"],
          ["Run traces and viewer", <Status s="built" />, "Every run is saved as JSON and can be opened as one HTML page"],
          ["Desktop app", <Status s="progress" />, "Interface built; not yet connected to the agent"],
          ["Voice input", <Status s="planned" />, "Offline speech recognition in Arabic and English"],
          ["Spoken reports", <Status s="planned" />, "Read the final report aloud"],
          ["Task memory", <Status s="planned" />, "Replay paths that already worked instead of deciding every step again"],
        ]}
      />

      <H2>Who builds it</H2>
      <p>
        NELLY is a graduation project at the Egyptian Chinese University, Faculty of Computers and
        Information Systems, Artificial Intelligence and Data Science. Three teams build it around
        one loop: plan, delegate, perceive, act, verify, report. The orchestration, the vision
        package and the desktop executor each have their own owners and meet through shared
        contracts.
      </p>

      <Note title="Where to go next">
        <p>
          <a href="#/docs/quick-start">Quick start</a> runs NELLY from source on your PC.{" "}
          <a href="#/docs/the-loop">The loop</a> explains what happens after you enter a goal.{" "}
          <a href="#/docs/results">Results</a> has the measured numbers.
        </p>
      </Note>
    </>
  );
}

export function QuickStart() {
  return (
    <>
      <Lead>
        Run the agent from source on your own Windows PC. Start with a dry run: nothing is clicked
        or typed until you turn real input on.
      </Lead>

      <Note kind="warn" title="The desktop app is not connected yet">
        <p>For now NELLY runs from a terminal. The installer on the download page comes later.</p>
      </Note>

      <H2>Requirements</H2>
      <Table
        head={["You need", "Details"]}
        rows={[
          ["Windows", "10 or 11"],
          ["Python", "3.10 to 3.13 (PaddleOCR has no 3.14 build)"],
          ["Memory", "About 8 GB free RAM"],
          ["A model provider", "An API key for any OpenAI-compatible provider"],
          ["Detector weights", <>The file <code>best.pt</code>; it is not in git, ask the team</>],
          ["Graphics card (optional)", "An NVIDIA GPU with CUDA builds of PyTorch and Paddle makes each look about 30 times faster"],
        ]}
      />

      <H2>Install</H2>
      <Code>{`git clone https://github.com/salmasalma1/NELLY.
cd NELLY.
python -m venv .venv
.\\.venv\\Scripts\\activate
pip install -r requirements.txt
pip install -r requirements-vision.txt`}</Code>
      <p>The second file installs screen reading: capture, UI Automation, the detector and OCR. It is large.</p>

      <H2>Settings</H2>
      <Code>{`copy .env.example .env
notepad .env`}</Code>
      <p>
        Fill in <code>NELLY_LLM_API_KEY</code>, <code>NELLY_LLM_BASE_URL</code> and{" "}
        <code>NELLY_LLM_MODEL</code>. Put <code>best.pt</code> at{" "}
        <code>models\omniparser_v3\best.pt</code> inside the clone. <code>.env</code> is
        git-ignored: never commit it or paste the key anywhere.
      </p>
      <p>For Arabic in PowerShell, run this once per window:</p>
      <Code>{`chcp 65001
$env:PYTHONUTF8 = "1"`}</Code>

      <H2>Dry run first</H2>
      <Code>{`python run.py --trace "open Notepad and type hello"`}</Code>
      <p>
        The first run downloads the OCR models and takes a few minutes. Check the start-up lines:
        no warning about the detector weights, and the model name you set. The trace and an HTML
        viewer are written to <code>runs\</code>.
      </p>

      <H2>Real input</H2>
      <p>Only when you are at the machine:</p>
      <Code>{`$env:NELLY_LIVE_INPUT = "1"
python run.py --trace`}</Code>
      <p>
        Then type a task. Start with harmless ones such as Notepad or Calculator. Keep your hands
        off the mouse and keyboard while it works, and minimise other AI agent windows.
      </p>

      <H2>Stopping</H2>
      <ul className="doc-list">
        <li>Type <code>stop</code>.</li>
        <li>Press <kbd>Ctrl</kbd> + <kbd>C</kbd>.</li>
        <li>Move the mouse into a corner of the screen.</li>
      </ul>
    </>
  );
}
