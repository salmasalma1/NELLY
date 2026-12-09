/* Session status → dot colour and short label. */
export const statusDot = (status) => ({ running: 'run', waiting: 'wait', done: 'ok', stopped: 'stop', new: 'new', info: 'stop' }[status] || 'stop');
export const statusLabel = (status) => ({ running: 'Running', waiting: 'Needs you', done: 'Done', stopped: 'Stopped', new: 'New', info: 'Not run' }[status] || '');
