/* ═══════════════════════════════════════════════════════════
   Agent adapter — the only place the interface talks to NELLY.

   NOT CONNECTED YET. The Python agent still runs from a terminal.
   Until a bridge exists (for example the main process starting
   the agent and passing its run events over IPC), `connected` is
   false and the interface offers a scripted demo run instead.

   A run reports events to `onEvent`; the workspace only reacts to
   these events, so swapping the demo for the real agent means
   rewriting this file, not the interface:

     { type: 'plan',   steps: [{ label, action, doneWhen }] }
     { type: 'step',   index, status: 'active' | 'done', time? }
     { type: 'screen', target }          which element it is looking at
     { type: 'log',    node, text }      gateway, director, worker, safety…
     { type: 'ask',    title, detail }   waiting for the user's OK
     { type: 'done',   result }
     { type: 'stopped', result }
   ═══════════════════════════════════════════════════════════ */

export const AGENT = {
  connected: false,
  terminalHint: (goal) => `python run.py --trace "${goal.replace(/"/g, "'")}"`,
};

export const DEMO_GOAL = 'Tell the team in Chat that the report is ready';
export const DEMO_MESSAGE = 'The report is ready';

const DEMO_STEPS = [
  { label: 'Open Chat', action: 'open_app "Chat"', doneWhen: 'Chat window is in front', target: 'app', time: '4.1s' },
  { label: 'Go to #team', action: 'click id 12 "#team"', doneWhen: '#team is the open channel', target: 'team', time: '3.6s' },
  { label: 'Type the message', action: `type "${DEMO_MESSAGE}"`, doneWhen: 'The message box shows the text', target: 'input', time: '4.4s' },
  { label: 'Send it', action: 'click id 28 "Send"', doneWhen: 'The message appears in #team', target: 'send', time: '1.2s' },
];

/* The scripted run. Returns a controller: approve(), deny(), stop(). */
export function startDemoRun(onEvent, { speed = 1 } = {}) {
  const timers = [];
  let finished = false;
  const at = (ms, fn) => timers.push(setTimeout(fn, ms / speed));
  const clear = () => { timers.forEach(clearTimeout); timers.length = 0; };

  at(300, () => onEvent({ type: 'log', node: 'gateway', text: 'Task received · English' }));
  at(1400, () => {
    onEvent({ type: 'plan', steps: DEMO_STEPS.map(({ label, action, doneWhen }) => ({ label, action, doneWhen })) });
    onEvent({ type: 'log', node: 'director', text: `Planned ${DEMO_STEPS.length} sub-goals` });
  });

  let t = 1900;
  DEMO_STEPS.slice(0, 3).forEach((s, i) => {
    at(t, () => { onEvent({ type: 'step', index: i, status: 'active' }); onEvent({ type: 'screen', target: s.target }); });
    at(t + 1500, () => {
      onEvent({ type: 'log', node: 'worker', text: s.action });
      onEvent({ type: 'step', index: i, status: 'done', time: s.time });
    });
    t += 1900;
  });

  at(t, () => {
    onEvent({ type: 'step', index: 3, status: 'active' });
    onEvent({ type: 'screen', target: 'send' });
    onEvent({ type: 'log', node: 'safety', text: 'Send always asks · waiting for you' });
    onEvent({ type: 'ask', title: 'Send a message to #team in Chat', detail: DEMO_MESSAGE });
  });

  const end = (event) => {
    finished = true; clear();
    onEvent({ type: 'log', node: 'finalize', text: 'Report written' });
    onEvent(event);
  };

  return {
    approve() {
      if (finished) return;
      onEvent({ type: 'log', node: 'executor', text: 'click id 28 "Send"' });
      at(900, () => {
        onEvent({ type: 'step', index: 3, status: 'done', time: DEMO_STEPS[3].time });
        onEvent({ type: 'screen', target: 'sent' });
        onEvent({ type: 'log', node: 'verify', text: 'Message visible in #team' });
        end({ type: 'done', result: `Sent “${DEMO_MESSAGE}” to #team. Checked on the screen.` });
      });
    },
    deny() {
      if (finished) return;
      onEvent({ type: 'log', node: 'safety', text: 'Denied by you · nothing sent' });
      end({ type: 'stopped', result: 'Not sent. Chat is open on #team with the message still in the box.' });
    },
    stop() {
      if (finished) return;
      onEvent({ type: 'log', node: 'gateway', text: 'Stopped by you' });
      end({ type: 'stopped', result: 'Stopped by you. Nothing else was clicked or typed.' });
    },
  };
}
