// Put one sound on a pad: putOnPad({ name, audio }) with base64 WAV or FLAC, or putOnPad({ name, slot }) for a sound on the EP-133.
// done(where) is called once it is there, with words such as 'project 4, A, pad 7'.
const PAD_KEYS = ['7', '8', '9', '4', '5', '6', '1', '2', '3', '.', '0', 'ENTER'];      // pad 1 to 12, as printed on the EP-133
document.head.append(element('style', '', `
.put{display:flex;flex-direction:column;gap:12px}
.put .slots{width:auto}
.put .groups{grid-template-columns:repeat(4,minmax(0,1fr))}
.put .pads{grid-template-columns:repeat(3,minmax(0,1fr))}
.put .slots button{background:var(--bg)}
.put .slots button[aria-pressed=true]{background:var(--ink)}
.put .pads button{height:48px;padding:0 10px;text-align:left;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.put .pads span{margin-left:8px;font-weight:400;font-size:14px}`));

function putOnPad(sound, done = () => {}) {
  const title = `Put ${sound.name} on a pad`, about = { name: sound.name, slot: sound.slot };
  let project = null, group = 'A', pad = null, pads = {};
  const label = () => `${group}, pad ${PAD_KEYS[pad - 1]}`;

  const look = async wanted => {
    const answer = await work(title, () => pywebview.api.put_on_pad(about, wanted));
    if (answer.problem) return ask(title, [answer.problem], 'Try again', () => look(wanted));
    show(answer);
  };

  const show = answer => {
    ({ project, pads } = answer);
    pad ??= PAD_KEYS.findIndex((_, i) => !pads[group + (i + 1)].name) + 1 || 1;
    draw(answer.changed);
  };

  const buttons = (kind, name, all, chosen, choose) => {
    const box = element('div', 'slots ' + kind, ...all.map(([value, ...inside]) => {
      const b = element('button', '', ...inside);
      b.type = 'button';
      b.setAttribute('aria-pressed', String(value === chosen));
      b.onclick = () => choose(value);
      return b;
    }));
    box.setAttribute('role', 'group');
    box.setAttribute('aria-label', name);
    return box;
  };

  const draw = changed => {
    const now = pads[group + pad].name;
    const lines = [now ? `This replaces ${now} on ${label()}.` : `Nothing is on ${label()} now.`];
    if (changed) lines.unshift('That pad changed on your EP-133, so please check again.');
    ask(title, lines, 'Put on pad', put);
    $('ask-text').prepend(element('div', 'put',
      element('b', '', 'Project'),
      buttons('', 'Project', PAD_KEYS.slice(0, 9).map((_, i) => [i + 1, String(i + 1)]), project, n => n !== project && look(n)),
      element('b', '', 'Group'),
      buttons('groups', 'Group', [...'ABCD'].map(g => [g, g]), group, g => { group = g; draw(); }),
      element('b', '', 'Pad'),
      buttons('pads', 'Pad', PAD_KEYS.map((key, i) => [i + 1, key, element('span', '', pads[group + (i + 1)].name)]), pad, n => { pad = n; draw(); }),
      element('p', '')));
  };

  const put = async () => {
    const answer = await work(title, () => pywebview.api.put_on_pad(
      { ...about, audio: sound.audio }, project, group, pad, pads[group + pad].confirm));
    if (answer.problem) return ask(title, [answer.problem], 'Try again', () => look(project));
    if (!answer.put) return show(answer);
    const where = `project ${project}, ${label()}`;
    ask('It is on your EP-133', [`${answer.put} is on ${where}. The app checked the pad.`]);
    done(where);
  };

  look(null);
}
