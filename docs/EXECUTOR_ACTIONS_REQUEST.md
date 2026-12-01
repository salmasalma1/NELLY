# Request to the execution module: new actions

Status: **requested, not implemented**. The orchestrator does not offer these actions to the decider until an
executor supports them (`supported_actions()` must list them). Until then they stay out of the prompt.

## Why

The decider can only click, double-click, type into an element, press keys, scroll, focus a window and open an
app. Some everyday tasks need more:

- context menus (right-click a file, a message or a chat),
- menus and tooltips that open only on hover,
- moving files or sliders (drag),
- typing into the field that already has the focus, after a shortcut opened it (for example a quick switcher
  opened with ctrl+k), without a slow look in between.

## Actions

All of them use the same ExecutionRequest as today (`action_type`, `parameters`, `target.bbox_norm`,
`observation_id`, ...). Element targets go through the same target guard and stale checks as `click`.

| action_type   | target            | parameters                                   | notes |
|---------------|-------------------|----------------------------------------------|-------|
| `right_click` | element           | none                                         | opens a context menu; the next look reads it |
| `hover`       | element           | `seconds` (0.2..3, default 0.8)              | move the pointer and stay; no click |
| `drag`        | element (start)   | `to_bbox_norm` [x1,y1,x2,y2] (end element)   | both points must be inside the app window; press, move in small steps, release |
| `type_focused`| none              | `text`                                       | types into the control that has the keyboard focus; refuses when the focused window is not the app's (`wrong_window`) |

## Rules (same as today)

- Dry run never moves anything: return `success` with `output.dry_run: true` and the point(s) that would be used.
- Live only with `NELLY_LIVE_INPUT=1`; the corner failsafe and Ctrl+C stop the action.
- A refused target uses the existing `reject_code` values (`stale`, `off_window`, `wrong_window`, ...).
- `type_focused` uses the same text path as `type` (clipboard paste for non-ASCII text such as Arabic).
- Safety classifies the new actions before they run: `right_click`, `hover` low; `drag`, `type_focused` medium.
  Dragging onto a "Recycle Bin" or "Delete" target counts as destructive and always asks.

## What the orchestrator adds once an executor supports them

- the actions in the decider prompt, only when `supported_actions()` lists them,
- `type_focused` allowed inside a "then" chain (ctrl+k, type the name, enter in one decision),
- risk entries in the safety port and tests with fakes.
