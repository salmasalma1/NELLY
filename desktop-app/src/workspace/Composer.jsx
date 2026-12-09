import React, { useEffect, useRef } from 'react';
import { ArrowUp, Mic, Plus, ChevronDown } from 'lucide-react';

import { MODELS } from '../prefs';

export { MODELS };

export default function Composer({ value, onChange, onSubmit, mode, onMode, model, onModel, disabled, autoFocus, placeholder }) {
  const ref = useRef(null);
  useEffect(() => { if (autoFocus) ref.current?.focus(); }, [autoFocus]);
  // grow with the text, up to about six lines
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 140)}px`;
  }, [value]);

  const submit = () => { if (value.trim() && !disabled) onSubmit(value.trim()); };
  return (
    <div className="ws-composer">
      <div className={`ws-cbox${disabled ? ' busy' : ''}`}>
        <button type="button" className="ws-ib ws-attach" aria-label="Attach a file (coming soon)" title="Attach a file (coming soon)" aria-disabled="true"><Plus size={15} /></button>
        <label className="sr-only" htmlFor="ws-cmp">Message NELLY</label>
        <textarea
          id="ws-cmp"
          ref={ref}
          rows={1}
          value={value}
          disabled={disabled}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); submit(); } }}
          placeholder={disabled ? 'NELLY is working on this session…' : placeholder || (mode === 'execute' ? 'What should NELLY do on your desktop?' : 'Ask NELLY a question')}
        />
        <div className="ws-pick" title="Execute acts on your desktop and asks before risky steps. Ask only answers.">
          <label className="sr-only" htmlFor="ws-mode">Mode</label>
          <select id="ws-mode" value={mode} onChange={(e) => onMode(e.target.value)}>
            <option value="execute">Execute</option>
            <option value="ask">Ask</option>
          </select>
          <ChevronDown size={12} />
        </div>
        <div className="ws-pick">
          <label className="sr-only" htmlFor="ws-model">Model</label>
          <select id="ws-model" value={model} onChange={(e) => onModel(e.target.value)}>
            {MODELS.map((m) => <option key={m}>{m}</option>)}
          </select>
          <ChevronDown size={12} />
        </div>
        <button type="button" className="ws-ib ws-mic" aria-label="Voice input (coming soon)" title="Voice input (coming soon)" aria-disabled="true"><Mic size={14} /></button>
        <button type="button" className="ws-send" onClick={submit} disabled={!value.trim() || disabled} aria-label="Send"><ArrowUp size={14} /></button>
      </div>
    </div>
  );
}
