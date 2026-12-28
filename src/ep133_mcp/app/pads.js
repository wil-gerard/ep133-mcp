// Pads: read one project's pads, then change one pad's own settings.
{
  const MODES = [['oneshot', 'One shot'], ['key', 'Keys'], ['legato', 'Legato']];
  // key, name, lowest, highest, step: the limits params.py checks
  const NUMBERS = [['sample.start', 'Start', 0, null, 1], ['sample.end', 'End', 1, null, 1], ['sound.pitch', 'Pitch', -12, 12, .01],
    ['sound.amplitude', 'Volume', 0, 200, 1], ['sound.pan', 'Pan', -16, 16, 1]];
  const NAMES = { ...Object.fromEntries(NUMBERS.map(([key, name]) => [key, name])), 'sound.playmode': 'Play mode' };
  const shown = (key, value) => (key === 'sound.playmode' ? MODES.find(m => m[0] === value)?.[1] ?? value : value ?? 'not set');

  document.head.append(element('style', '', `
#pads{overflow:auto}
#pads .pill:disabled{opacity:.5;cursor:default}
#pads select,#pads input{height:44px;padding:0 16px;border-radius:22px;background:var(--panel)}
#pads .groups{display:flex;gap:6px}
#pads .groups button{width:44px;height:44px;border-radius:22px;text-align:center;font-weight:600;background:var(--panel)}
#pads .body{display:flex;flex-wrap:wrap;gap:24px;align-items:flex-start}
#pads .grid{width:440px;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}
#pads .grid button{height:84px;padding:10px 12px;border-radius:10px;display:flex;flex-direction:column;justify-content:space-between;background:var(--panel)}
#pads .grid button span{color:var(--mute);font-size:14px}
#pads .grid button b{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:600}
#pads .grid button[aria-pressed=true]{background:var(--ink);color:#1B1E25}
#pads .grid button[aria-pressed=true] span{color:#1B1E25}
#pads form{flex:1;min-width:260px;max-width:380px;display:flex;flex-direction:column;gap:10px}
#pads form h3{margin:0;font-size:22px;font-weight:600;overflow-wrap:anywhere}
#pads form p{margin:0;color:var(--mute);font-size:14px}
#pads form label{display:flex;align-items:center;gap:12px}
#pads form label span{width:90px;flex:none}
#pads form label input,#pads form label select{flex:1;min-width:0}
#pads .buttons{display:flex;flex-wrap:wrap;gap:10px}`));

  const make = (tag, className, props, ...children) => Object.assign(element(tag, className, ...children), props);
  const project = make('select', '', { ariaLabel: 'Project' });
  project.append(new Option('Open project', ''), ...Array.from({ length: 9 }, (_, i) => new Option(`Project ${i + 1}`, i + 1)));
  const read = make('button', 'pill light', { textContent: 'Read pads' });
  const status = make('p', '', { role: 'status' });
  const groups = make('div', 'groups', { role: 'group', ariaLabel: 'Group' });
  const grid = make('div', 'grid', {});
  const form = make('form', '', { hidden: true });
  const undo = make('button', 'pill', { type: 'button', textContent: 'Undo last change' });
  $('pads').append(element('div', 'top', element('h2', '', 'Pads'), element('span', ''), project, read),
    status, groups, element('div', 'body', grid, form), element('div', 'buttons', undo));

  let pads = [], from = null, group = 'A', chosen = null;

  groups.append(...[...'ABCD'].map(letter => make('button', '', {
    textContent: letter,
    onclick: () => { group = letter; chosen = null; draw(); },
  })));

  function draw() {
    for (const b of groups.children) b.setAttribute('aria-pressed', b.textContent === group);
    for (const b of groups.children) b.style.cssText = b.textContent === group ? 'background:var(--ink);color:#1B1E25' : '';
    grid.replaceChildren(...pads.filter(p => p.group === group).map(p => {
      const button = make('button', '', { type: 'button', onclick: () => { chosen = p; draw(); } },
        element('span', '', p.label), element('b', '', p.name || 'Empty'));
      button.setAttribute('aria-pressed', p === chosen);
      return button;
    }));
    drawPad();
  }

  function drawPad() {
    form.hidden = !chosen;
    if (!chosen) return;
    const title = element('h3', '', `Pad ${group}, ${chosen.label}`);
    if (!chosen.slot) return form.replaceChildren(title, element('p', '', 'There is no sound on this pad.'));
    const controls = NUMBERS.map(([key, name, min, max, step]) => {
      const trim = key.startsWith('sample.');
      const input = make('input', '', { type: 'number', name: key, step: step === 1 ? 1 : 'any', min, value: chosen.values[key] ?? '' });
      const most = max ?? chosen.frames;
      if (most !== null) input.max = most;
      const label = element('label', '', element('span', '', name), input);
      if (!trim || !chosen.rate) return label;
      const time = element('p', '');
      input.oninput = () => { time.textContent = input.value === '' ? '' : `${(input.value / chosen.rate).toFixed(3)} seconds`; };
      input.oninput();
      return element('div', '', label, time);
    });
    const mode = make('select', '', { name: 'sound.playmode' });
    mode.append(...MODES.map(([value, name]) => new Option(name, value)));
    mode.value = chosen.values['sound.playmode'];
    form.replaceChildren(title,
      element('p', '', chosen.name + (chosen.frames ? `. ${chosen.frames} frames long. Start and end count frames.` : '')),
      ...controls, element('label', '', element('span', '', NAMES['sound.playmode']), mode),
      element('p', '', 'These change this pad only.'),
      element('div', 'buttons', make('button', 'pill go', { textContent: 'Save' })));
  }

  // Only what was touched is sent.
  function changes() {
    const out = {};
    for (const input of form.querySelectorAll('[name]')) {
      const value = input.name === 'sound.playmode' ? input.value : input.value === '' ? null : Number(input.value);
      if (value !== null && value !== chosen.values[input.name]) out[input.name] = value;
    }
    return out;
  }

  // One thing at a time: the buttons wait while the EP-133 is busy.
  async function busy(words, call) {
    const buttons = () => $('pads').querySelectorAll('button, select');
    buttons().forEach(b => { b.disabled = true; });
    status.textContent = words;
    try {
      const answer = await call();
      status.textContent = answer.problem ?? '';
      return answer.problem ? null : answer;
    } catch {
      status.textContent = 'Something went wrong in this app. Try again.';
      return null;
    } finally {
      buttons().forEach(b => { b.disabled = false; });
    }
  }

  function replace(pad) {
    const at = pads.findIndex(p => p.group === pad.group && p.pad === pad.pad);
    pads[at] = chosen = pad;
    group = pad.group;
    draw();
  }

  read.onclick = async () => {
    const answer = await busy('Reading the pads. This takes a moment.', () => pywebview.api.read_pads(Number(project.value) || null));
    [pads, from, chosen] = [answer?.pads ?? [], answer?.project ?? null, null];
    if (from) status.textContent = `Project ${from}, as read just now.`;
    draw();
  };

  form.onsubmit = async e => {
    e.preventDefault();
    const change = changes(), pad = chosen, number = from;
    if (!Object.keys(change).length) { status.textContent = 'Nothing has changed.'; return; }
    const call = confirm => pywebview.api.set_pad(number, pad.group, pad.pad, change, confirm);
    const asked = await busy('Checking the pad.', () => call(null));
    if (!asked) return;
    const lines = Object.keys(change).map(key => `${NAMES[key]}: ${shown(key, asked.before[key])} to ${shown(key, asked.after[key])}`);
    const run = async confirm => {
      $('ask').close();
      const answer = await busy('Saving.', () => call(confirm));
      if (!answer) return;
      if (answer.confirm) { status.textContent = 'The pad changed on your EP-133. Read the pads and try again.'; return; }
      replace(answer.pad);
      status.textContent = answer.different.length
        ? 'Saved, but your EP-133 kept something different. The pad shows what it holds now.' : 'Saved.';
    };
    ask(`Change pad ${pad.group}, ${pad.label} in project ${number}`, lines, 'Save', () => run(asked.confirm));
  };

  undo.onclick = async () => {
    const answer = await busy('Undoing.', () => pywebview.api.undo_pad());
    if (!answer) return;
    const pad = answer.pad;
    if (answer.project === from) replace(pad);
    status.textContent = `Undid the last change, on pad ${pad.group}, ${pad.label} in project ${answer.project}.` +
      (answer.left.length ? ' Some settings had no value before, so they stay as they are.' : '');
  };

  $('go-pads').onclick = () => goTo('pads');
}
