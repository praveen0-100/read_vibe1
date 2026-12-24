// ─── Server-sent events ───────────────────────────────────────────────────────
/** Feed it the bytes of a `text/event-stream` as they arrive; it returns the JSON events completed so far. */
export function createSseParser() {
  const decoder = new TextDecoder();
  let buffer = '';
  return (bytes) => {
    buffer += decoder.decode(bytes, { stream: true });
    const blocks = buffer.split('\n\n');
    buffer = blocks.pop();
    return blocks
      .map((b) => b.split('\n').filter((l) => l.startsWith('data:')).map((l) => l.slice(5).trim()).join('\n'))
      .filter(Boolean)
      .map((d) => JSON.parse(d));
  };
}

/** Applies one streaming event to the text shown so far. */
export const applyDelta = (text, event) => (event.type === 'delta' ? text + event.text : event.type === 'reset' ? '' : text);
