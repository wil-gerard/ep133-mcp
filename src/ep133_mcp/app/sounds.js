// Sounds: every sound on this Mac and on the EP-133, each once. Search, filter, play, put on a pad.
const MY_SOUNDS = 'My sounds';
let soundRows = [], soundsChecked = false, soundShow = 'all', checkingSounds = false;

document.head.append(element('style', '', `
#sounds .search input{width:100%}
#sounds-filter{display:flex;gap:8px;flex:none}
#sounds-filter button{height:36px;padding:0 16px;border-radius:18px;font-weight:600;background:var(--panel)}
#sounds-filter button[aria-pressed=true]{background:var(--ink);color:#1B1E25}
#sounds-filter button:disabled,#sounds-check:disabled{opacity:.4;cursor:default}
#sounds-list{flex:1;min-height:0;overflow:auto;display:flex;flex-direction:column;gap:2px}
#sounds-list>p{margin:0;color:var(--mute)}
.heard{flex:none;display:flex;align-items:center;gap:14px;padding:6px 12px;border-radius:10px}
.heard:hover,.heard[data-on]{background:var(--on)}
.heard>button:first-child{flex:1;min-width:0}
.heard b,.heard span{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.heard b{font-weight:600}
.heard span{color:var(--mute);font-size:14px}
.heard i{flex:none;font-style:normal;color:var(--mute);font-size:14px}
.heard .pill{height:34px;background:var(--panel)}`));

const soundSay = text => { $('sounds-say').textContent = text; };

function soundDetail(row) {
  const onEp = row.ep.map(s => `EP-133 sound ${s.slot}${s.projects.length ? `, project ${s.projects.join(', ')}` : ''}`);
  return [row.where, ...onEp].filter(Boolean).join(' \u00b7 ');
}

async function playSound(row, line) {
  if (!row.where) return soundSay('This sound is only on your EP-133, so it cannot play here.');
  soundSay('');
  if (voice?.key === row.key) return hush();
  if (playing) pause();
  wake();
  try {
    const buffer = await decode(await pywebview.api.sound_audio(row.key));
    sound(buffer, 0, buffer.duration, { key: row.key, redraw: () => line.toggleAttribute('data-on', voice?.key === row.key) });
  } catch {
    soundSay('That sound could not be played.');
  }
}

async function putSound(row) {
  hush();
  putOnPad(row.ep.length ? { name: row.name, slot: row.ep[0].slot }
    : { name: row.name, audio: await pywebview.api.sound_audio(row.key) });
}

function soundLine(row) {
  const main = element('button', '', element('b', '', row.name), element('span', '', soundDetail(row)));
  const line = element('div', 'heard', main,
    element('i', '', row.seconds === null ? '' : `${row.seconds} s`),
    element('i', '', !soundsChecked ? '' : row.ep.length ? 'On EP' : 'Only on this Mac'));
  main.onclick = () => playSound(row, line);
  if (row.where === MY_SOUNDS) {
    const show = element('button', 'pill', 'Show in Finder');
    show.onclick = () => pywebview.api.show_sound(row.name);
    line.append(show);
  }
  if (typeof putOnPad === 'function') {
    const put = element('button', 'pill', 'Put on pad');
    put.onclick = () => putSound(row);
    line.append(put);
  }
  line.toggleAttribute('data-on', voice?.key === row.key);
  return line;
}

function drawSounds() {
  const words = $('sounds-search').value.trim().toLowerCase();
  const shown = soundRows.filter(row =>
    (soundShow === 'all' || soundShow === 'mine' && row.where === MY_SOUNDS || soundShow !== 'mine' && (soundShow === 'ep') === Boolean(row.ep.length)) &&
    `${row.name} ${row.ep.map(s => s.name).join(' ')} ${soundDetail(row)}`.toLowerCase().includes(words));
  for (const b of $('sounds-filter').children) {
    b.setAttribute('aria-pressed', b.dataset.show === soundShow);
    b.disabled = ['ep', 'mac'].includes(b.dataset.show) && !soundsChecked;
  }
  $('sounds-count').textContent = plural(shown.length, 'sound');
  $('sounds-list').replaceChildren(...shown.map(soundLine));
  if (!shown.length) $('sounds-list').append(element('p', '', soundShow === 'mine' && !words ? 'Sounds you save from a song show up here.' : soundRows.length ? 'No sound matches.' : 'No sounds yet.'));
}

function takeSounds(answer) {
  soundRows = answer.sounds;
  soundsChecked = answer.checked;
  drawSounds();
}

async function openSounds() {
  goTo('sounds');
  if (!soundRows.length) soundSay('Reading your sounds\u2026');
  try {
    takeSounds(await pywebview.api.sound_list());
    if (!checkingSounds) soundSay('');
  } catch {
    soundSay('Your sounds could not be read. Quit and reopen this app.');
  }
}

// Ask for a name and keep a sound. done(name) is called once it is saved.
function saveSound(name, audio, done) {
  const title = 'Save this sound';
  ask(title, ['It goes to My sounds: on the Sounds screen, and in Documents, ep133-library, My sounds on this Mac.'], 'Save', async () => {
    const answer = await work(title, () => pywebview.api.save_sound($('ask-name').value.trim() || name, audio));
    if (answer.problem) return ask(title, [answer.problem]);
    ask('Saved', [`${answer.name} is in My sounds.`], 'Show it', () => {
      $('ask').close();
      showMine(answer.name);
    });
    done(answer.name);
  }, true);
  $('ask-name').value = name;
  $('ask-name').select();
}

function showMine(name) {
  soundShow = 'mine';
  $('sounds-search').value = name;
  openSounds();
}

async function checkSounds() {
  checkingSounds = $('sounds-check').disabled = true;
  soundSay('Reading your EP-133. This can take a while\u2026');
  const answer = await pywebview.api.check_sounds().catch(() => ({ problem: 'Your EP-133 could not be checked.' }));
  checkingSounds = $('sounds-check').disabled = false;
  if (!answer.problem) takeSounds(answer);
  soundSay(answer.problem ?? '');
}

$('go-sounds').onclick = openSounds;
$('sounds-check').onclick = checkSounds;
$('sounds-search').oninput = drawSounds;
for (const b of $('sounds-filter').children) b.onclick = () => { soundShow = b.dataset.show; drawSounds(); };
