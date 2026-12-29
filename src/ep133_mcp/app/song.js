// From a song: pick a section, split it into parts, point at one sound, then build it or find sounds like it.
const PART_NAMES = { kick: ['Kick', '#E88B66'], snare: ['Snare', '#E88B66'], hat: ['Hat', '#E88B66'], bass: ['Bass', '#8FA0E6'],
  synth: ['Synths and samples', '#74C7B2'], both: ['Bass and synths', '#BFC76A'], vocals: ['Vocals', '#DB98BE'] };
const FROM = {           // the button, what it does, and what to say with answers and without
  build: ['Build this sound', 'Makes a synth sound like your pick, in about half a minute. It can last longer than the pick.',
    () => 'Built to sound like your pick. Say whether it is close.', 'No sound could be built from this. Pick another spot.'],
  library: ['Search your library', 'Looks through the sounds you saved on this Mac.',
    n => `The closest of the ${n} sounds in your library. Say which are close.`, 'Your library has nothing like this.'],
  freesound: ['Search Freesound', 'Looks for free sounds online. One or two words work best.',
    n => `The closest of ${n} free sounds. Say which are close.`, 'Freesound found nothing for this. Try one or two plain words.'],
};
const NEAR = 40, LONGEST = 30, SHORTEST = .05, PICK = 4;       // seconds shown in the close view, and the limits of a section and a pick
let song = null, from = 0, box = [0, 8], parts = [], section = null, part = null, spot = null, songBusy = false;
let origin = 'build', found = {};       // found: the rows and words of each origin, for this pick
let voice = null;       // what is sounding: {source, at, offset, length, loop, redraw, key}

const songInUse = () => songBusy || Boolean(voice) || !$('song').hidden && Boolean(song);
const songSay = text => { $('song-say').textContent = text; };
const clamp = (x, low, high) => Math.max(low, Math.min(high, x));
const clock = s => `${Math.floor(s / 60)}:${(s % 60).toFixed(1).padStart(4, '0')}`;
const decode = data => context.decodeAudioData(Uint8Array.from(atob(data), c => c.charCodeAt(0)).buffer);

function goTo(view) {
  hush();
  if (view === 'song' && playing) pause();
  for (const name of ['projects', 'song', 'sounds', 'pads']) {
    $(name).hidden = name !== view;
    if (name === view) $('go-' + name).setAttribute('aria-current', 'page');
    else $('go-' + name).removeAttribute('aria-current');
  }
  if (view === 'song') {
    drawSong();
    listRecent();
  }
}

async function listRecent() {
  const songs = await pywebview.api.recent_songs().catch(() => []);
  $('song-recent').hidden = !songs.length;
  $('song-recent').replaceChildren(new Option('Songs on this Mac', ''), ...songs.map(s => new Option(s.title, s.id)));
}

// --- sound ---------------------------------------------------------------------------------

function hush() {
  const old = voice;
  voice = null;
  if (old) {
    old.source.onended = null;
    old.source.stop();
    old.redraw?.();
  }
  marks();
}

function sound(buffer, offset, length, { loop = false, redraw = null, key = null } = {}) {
  hush();
  const source = context.createBufferSource();
  source.buffer = buffer;
  source.loop = loop;
  [source.loopStart, source.loopEnd] = [offset, offset + length];
  source.connect(context.destination);
  if (loop) source.start(0, offset);
  else source.start(0, offset, length);
  voice = { source, at: context.currentTime, offset, length, loop, redraw, key };
  source.onended = hush;
  marks();
  const tick = () => {
    if (voice?.source !== source) return;
    redraw?.();
    requestAnimationFrame(tick);
  };
  tick();
}

const toggle = (key, start) => (voice?.key === key ? hush() : start());

function head() {
  const t = context.currentTime - voice.at;
  return voice.offset + (voice.loop ? t % voice.length : Math.min(t, voice.length));
}

function marks() {
  for (const b of document.querySelectorAll('#song [data-key]'))
    b.textContent = (voice?.key === b.dataset.key ? '\u25A0' : '\u25B6') + (b.dataset.label ? ' ' + b.dataset.label : '');
}

// --- drawing -------------------------------------------------------------------------------

function wave(canvas, buffer, start, end, color, chosen, key) {
  const wide = canvas.clientWidth, high = canvas.clientHeight, scale = devicePixelRatio;
  if (!wide) return;
  [canvas.width, canvas.height] = [wide * scale, high * scale];
  const c = canvas.getContext('2d'), rate = buffer.sampleRate, bars = Math.floor(wide / 4);
  const id = `${start} ${end} ${bars}`;
  if (canvas.peaksOf !== buffer || canvas.peaksId !== id) {       // the playhead redraws all the time; the shape does not change
    const data = buffer.getChannelData(0), each = (end - start) * rate / bars, skip = Math.max(1, Math.floor(each / 400));
    canvas.peaks = Array.from({ length: bars }, (_, i) => {
      let top = 0;
      for (let n = Math.floor(start * rate + i * each), last = n + each; n < last; n += skip) top = Math.max(top, Math.abs(data[n] ?? 0));
      return top;
    });
    [canvas.peaksOf, canvas.peaksId] = [buffer, id];
  }
  const most = Math.max(.02, ...canvas.peaks), x = t => (t - start) / (end - start) * wide;
  c.scale(scale, scale);
  c.fillStyle = color;
  canvas.peaks.forEach((top, i) => {
    const tall = Math.max(1, top / most * (high - 6));
    c.fillRect(i * 4, (high - tall) / 2, 2.4, tall);
  });
  if (chosen) {
    const [a, b] = chosen.map(x);
    c.fillStyle = 'rgba(227,190,98,.25)';
    c.fillRect(a, 0, b - a, high);
    c.fillStyle = '#E3BE62';
    c.fillRect(a - 2, 0, 4, high);
    c.fillRect(b - 2, 0, 4, high);
  }
  if (key && voice?.key === key) {
    c.fillStyle = '#E6E7EB';
    c.fillRect(x(head()), 0, 2, high);
  }
}

const until = () => Math.min(song.buffer.duration, from + NEAR);

function drawSong() {
  for (const id of ['song-whole', 'song-near', 'song-box']) $(id).hidden = !song;
  if (!song) return;
  const length = song.buffer.duration;
  wave($('song-whole'), song.buffer, 0, length, '#8A91A1', [from, until()]);
  wave($('song-near'), song.buffer, from, until(), '#8A91A1', box, 'section');
  $('song-times').textContent = `${clock(box[0])} to ${clock(box[1])}, ${(box[1] - box[0]).toFixed(1)} seconds${song.tempo && ` \u00b7 ${song.tempo}`}`;
}

function drawPart(p) {
  wave(p.canvas, p.buffer, 0, p.buffer.duration, PART_NAMES[p.part][1], p === part ? spot : null, 'part ' + p.part);
}

// Drag to choose [start, end] on a canvas: an edge, the whole box, or a new one. A plain click calls clicked(time).
function dragging(canvas, range, get, set, limits, clicked, done) {
  canvas.onpointerdown = e => {
    const [start, end] = range(), wide = canvas.clientWidth, perPixel = (end - start) / wide;
    const time = event => clamp(start + (event.clientX - canvas.getBoundingClientRect().left) * perPixel, start, end);
    const first = time(e), old = get(), near = 7 * perPixel;
    const edge = old && (Math.abs(first - old[0]) < near ? 0 : Math.abs(first - old[1]) < near ? 1 : null);
    const inside = old && edge === null && first > old[0] && first < old[1];
    let moved = false;
    canvas.setPointerCapture(e.pointerId);
    canvas.onpointermove = event => {
      const now = time(event);
      if (!moved && Math.abs(now - first) < 4 * perPixel) return;
      moved = true;
      const [least, most] = limits;
      if (inside && old[1] - old[0] < (end - start) * .98) {
        const shift = clamp(now - first, start - old[0], end - old[1]);
        set([old[0] + shift, old[1] + shift]);
      } else {
        const fixed = edge === 0 ? old[1] : edge === 1 ? old[0] : first;
        const other = clamp(now, fixed - most, fixed + most);
        const [a, b] = [Math.min(fixed, other), Math.max(fixed, other)];
        set(b - a < least ? [a, Math.min(end, a + least)] : [a, b]);
      }
    };
    canvas.onpointerup = canvas.onpointercancel = () => {
      canvas.onpointermove = canvas.onpointerup = canvas.onpointercancel = null;
      if (moved) done();
      else clicked(first);
    };
  };
}

// --- steps ---------------------------------------------------------------------------------

// Shows progress while Python works. Returns null after a problem, which is already on the page.
async function songWork(call) {
  if (songBusy) return null;
  songBusy = true;
  const controls = [...document.querySelectorAll('#song-open button, #song-recent, #song-split, #song-go')];
  controls.forEach(b => { b.disabled = true; });
  const timer = setInterval(async () => {
    const text = await pywebview.api.song_progress().catch(() => '');
    if (songBusy && text) songSay(text);
  }, 400);
  try {
    const answer = await call();
    if (!answer.problem) return answer;
    songSay(answer.problem);
  } catch {
    songSay('Something went wrong in this app. Try again.');
  } finally {
    songBusy = false;
    clearInterval(timer);
    controls.forEach(b => { b.disabled = false; });
  }
  return null;
}

function wake() {
  context ??= new AudioContext();
  return context.resume();
}

function tempoText(tempo) {
  if (!tempo) return '';
  return `${tempo.sure ? '' : 'about '}${tempo.bpm} BPM`;
}

async function openSong(link) {
  if (!link.trim()) return;
  wake();
  hush();
  const answer = await songWork(() => pywebview.api.open_song(link));
  if (!answer) return;
  try {
    song = { id: answer.id, title: answer.title, tempo: tempoText(answer.tempo), buffer: await decode(answer.audio) };
  } catch {
    return songSay('This song could not be played.');
  }
  from = 0;
  box = [0, Math.min(8, song.buffer.duration)];
  clearParts();
  drawSong();
  songSay(`${song.title}${song.tempo && `, ${song.tempo}`}. Drag over the section you want, up to ${LONGEST} seconds.`);
}

function clearParts() {
  [parts, section, part, spot] = [[], null, null, null];
  $('song-parts').replaceChildren();
  forget();
  $('song-find').hidden = true;
}

async function split() {
  wake();
  hush();
  const [a, b] = box, answer = await songWork(() => pywebview.api.split_song(song.id, a, b));
  if (!answer) return;
  clearParts();
  section = answer.section;
  parts = await Promise.all(answer.parts.map(async p => ({ ...p, buffer: await decode(p.audio), audio: null })));
  $('song-parts').replaceChildren(...parts.map(partRow));
  choosePartRow(parts.find(p => p.part === 'synth') ?? parts[0]);
  songSay((answer.missing ? 'The kick, snare and hat could not be split. ' : '') +
    'Click a part to choose it. Click its shape to listen from there, or drag over one note, from its start to the next one.');
}

function partRow(p) {
  const name = element('button', '', PART_NAMES[p.part][0]);
  p.canvas = document.createElement('canvas');
  p.row = element('div', 'part', name, p.canvas);
  name.onclick = () => {
    choosePartRow(p);
    playPart(p, 0);
  };
  dragging(p.canvas, () => [0, p.buffer.duration], () => (p === part ? spot : null),
    range => {
      if (p !== part) choosePartRow(p);
      spot = p.spot = range;
      forget();
      drawPart(p);
    }, [SHORTEST, PICK],
    time => {
      if (p !== part) choosePartRow(p);
      playPart(p, time);
    },
    playSpot);
  return p.row;
}

const playPart = (p, at) => sound(p.buffer, at, p.buffer.duration - at, { redraw: () => drawPart(p), key: 'part ' + p.part });

function playSpot() {
  sound(part.buffer, spot[0], spot[1] - spot[0], { key: 'spot' });
}

function choosePartRow(p) {
  if (p === part) return;
  hush();
  part = p;
  spot = p.spot ??= p.suggest;
  for (const other of parts) other.row.toggleAttribute('data-on', other === p);
  parts.forEach(drawPart);
  $('song-find').hidden = p.part === 'vocals';
  forget();
  chooseOrigin(origin);
}

// Another pick: what was found for the last one no longer fits.
function forget() {
  found = {};
  $('song-matches').replaceChildren();
}

function chooseOrigin(name) {
  hush();
  const drum = ['kick', 'snare', 'hat'].includes(part.part);        // only bass and synths can be built
  origin = name === 'build' && drum ? 'library' : name;
  for (const b of $('song-from').children) {
    b.hidden = b.dataset.from === 'build' && drum;
    b.setAttribute('aria-pressed', String(b.dataset.from === origin));
  }
  $('song-words').hidden = origin !== 'freesound';
  $('song-go').textContent = FROM[origin][0];
  $('song-matches').replaceChildren(...(found[origin]?.rows ?? []));
  songSay(found[origin]?.say ?? FROM[origin][1]);
}

async function find() {
  if (!spot) return songSay('Drag over the sound you want first.');
  wake();
  hush();
  const pick = found, asked = { from: origin, song: song.title, section, part: part.part, start: spot[0], end: spot[1], words: origin === 'freesound' ? $('song-words').value.trim() : '' };
  const answer = await songWork(() => pywebview.api.find_sounds(asked.from, section, asked.part, asked.start, asked.end, asked.words));
  if (!answer || pick !== found) return;        // another spot was picked meanwhile
  const target = await decode(answer.target);
  const rows = await Promise.all(answer.matches.map(async (m, i) => matchRow(m, i, await decode(m.audio), asked, m.audio)));
  if (pick !== found) return;
  const [, , some, none] = FROM[asked.from];
  found[asked.from] = { rows: rows.length ? [matchRow(null, -1, target, asked, answer.target), ...rows] : [], say: rows.length ? some(answer.searched) : none };
  if (asked.from !== origin) return;
  chooseOrigin(origin);
  $('song-matches').lastChild?.scrollIntoView({ behavior: 'smooth', block: 'end' });
}

function matchRow(m, i, buffer, asked, audio) {
  // Built sounds are named after their song: 'Built sound' says nothing on the Sounds screen.
  const name = m && asked.from !== 'build' ? m.name : `${asked.song.replace(/^.* - |\(.*?\)/g, '').trim()} ${asked.part === 'both' ? 'bass and synth' : asked.part}${i > 0 ? ` ${i + 1}` : ''}`;
  const key = 'match ' + i, play = element('button', 'round');
  play.dataset.key = key;
  play.textContent = '\u25B6';
  play.setAttribute('aria-label', m ? `Play ${m.name}` : 'Play the sound from the song');
  play.onclick = () => toggle(key, () => sound(buffer, 0, buffer.duration, { key }));
  const put = element('button', 'pill', 'Put on pad');
  put.onclick = () => {
    hush();
    putOnPad({ name, audio }, where => went(`On your EP-133: ${where}`));
  };
  const save = element('button', 'pill', 'Save');
  save.onclick = () => {
    hush();
    saveSound(name, audio, saved => {
      const link = element('button', 'went', `Saved in My sounds as ${saved}`);
      link.onclick = () => showMine(saved);
      went(link);
    });
  };
  const about = element('div', '', element('b', '', m?.name ?? 'From the song'), element('span', '', m?.about ?? ''));
  const went = where => about.append(element('span', 'went', where));       // stays on the row, so it is clear where the sound is
  if (!m) return element('div', 'match', play, about, save, put);
  const row = element('div', 'match', play, about);
  const verdicts = [['Close', true], ['Not close', false]].map(([label, close]) => {
    const b = element('button', 'pill', label);
    b.setAttribute('aria-pressed', 'false');
    b.onclick = async () => {
      try {
        await pywebview.api.rate_sound({ ...asked, sound: m.id, name: m.name, distance: m.distance, place: i + 1, close });
        verdicts.forEach(o => o.setAttribute('aria-pressed', String(o === b)));
      } catch {
        songSay('Your answer could not be saved.');
      }
    };
    return b;
  });
  row.append(...verdicts, save, put);
  return row;
}

$('go-song').onclick = () => goTo('song');
$('go-projects').onclick = () => goTo('projects');
$('song-open').onsubmit = e => {
  e.preventDefault();
  openSong($('song-link').value);
};
$('song-recent').onchange = e => openSong(e.target.value);
$('song-split').onclick = split;
$('song-go').onclick = find;
for (const b of $('song-from').children) b.onclick = () => chooseOrigin(b.dataset.from);
$('song-play').dataset.key = 'section';
$('song-play').onclick = () => {
  wake();
  toggle('section', () => sound(song.buffer, box[0], box[1] - box[0], { loop: true, redraw: drawSong, key: 'section' }));
};
$('song-spot').dataset.key = 'spot';
$('song-spot').dataset.label = 'Your pick';
$('song-spot').onclick = () => toggle('spot', () => spot && playSpot());
dragging($('song-near'), () => [from, until()], () => box, range => { box = range; drawSong(); }, [1, LONGEST],
  time => sound(song.buffer, time, song.buffer.duration - time, { redraw: drawSong, key: 'section' }),
  () => sound(song.buffer, box[0], box[1] - box[0], { loop: true, redraw: drawSong, key: 'section' }));
$('song-whole').onpointerdown = e => {
  const canvas = $('song-whole');
  const move = event => {
    const at = (event.clientX - canvas.getBoundingClientRect().left) / canvas.clientWidth * song.buffer.duration;
    from = clamp(at - NEAR / 2, 0, Math.max(0, song.buffer.duration - NEAR));
    if (box[1] <= from || box[0] >= until()) box = [clamp(at - 4, 0, song.buffer.duration), Math.min(song.buffer.duration, clamp(at - 4, 0, song.buffer.duration) + 8)];
    drawSong();
  };
  canvas.setPointerCapture(e.pointerId);
  move(e);
  canvas.onpointermove = move;
  canvas.onpointerup = () => { canvas.onpointermove = null; };
};
window.addEventListener('resize', () => {
  if ($('song').hidden) return;
  drawSong();
  parts.forEach(drawPart);
});
