// Plays the patterns of one saved project, looping each group on its own length.
// Levels, fades and choking are simple guesses, to be tuned by ear against the EP-133.
const AHEAD = 3;            // seconds of notes planned in advance: behind another window, timers run once a second
const CUT = .005;           // seconds to fade a sound that is cut short, so it does not click
const TICKS_PER_BEAT = 96;

class Player {
  constructor(context) {
    this.context = context;
    this.out = context.createDynamicsCompressor();      // only catches peaks
    for (const [name, value] of Object.entries({ threshold: -3, knee: 0, ratio: 20, attack: .002, release: .1 }))
      this.out[name].value = value;
    this.volume = context.createGain();
    this.volume.gain.value = .5;
    this.volume.connect(this.out).connect(context.destination);
    this.lanes = [];
  }

  // project: what Api.playback returned. The answer goes to use().
  async decode(project) {
    const sounds = await Promise.all(Object.entries(project.sounds).map(async ([slot, data]) => {
      const bytes = Uint8Array.from(atob(data), c => c.charCodeAt(0));
      return [slot, await this.context.decodeAudioData(bytes.buffer)];
    }));
    const ready = Object.fromEntries(sounds);
    for (const pad of Object.values(project.pads)) {
      if (!pad.stretched) continue;
      ready[pad.slot + ' ' + pad.stretched] = stretch(this.context, ready[pad.slot], pad);
      Object.assign(pad, { slot: pad.slot + ' ' + pad.stretched, start: 0, length: pad.stretched });
    }
    return { project, sounds: ready };
  }

  use({ project, sounds }) {
    this.stop();
    this.project = project;
    this.sounds = sounds;
  }

  // patterns: [[group, index], ...], one per group
  start(patterns) {
    this.stop();
    const from = this.context.currentTime + .05;
    this.lanes = patterns.map(([group, index]) => ({
      ...this.project.patterns.find(p => p.group === group && p.index === index), from, next: 0, voices: [] }));
    this.timer = setInterval(() => this.plan(), 200);
    this.plan();
  }

  stop() {
    clearInterval(this.timer);
    const now = this.context.currentTime;
    for (const lane of this.lanes) {
      for (const voice of lane.voices) {
        if (voice.at > now) voice.source.stop();
        else this.cut(voice, now);
      }
    }
    this.lanes = [];
  }

  plan() {
    const now = this.context.currentTime, tick = 60 / this.project.bpm / TICKS_PER_BEAT;
    for (const lane of this.lanes) {
      lane.voices = lane.voices.filter(voice => voice.end > now);
      for (;;) {
        const [at, pad, note, velocity, duration] = lane.notes[lane.next];
        const when = lane.from + at * tick;
        if (when > now + AHEAD) break;
        if (when >= now) this.play(lane, pad, note, velocity, when, duration * tick);
        if (++lane.next === lane.notes.length) {
          lane.next = 0;
          lane.from += lane.ticks * tick;
        }
      }
    }
  }

  play(lane, number, note, velocity, at, held) {
    const pad = this.project.pads[lane.group + number];
    if (!pad) return;                                   // its sound is missing
    // A one-shot or legato pad stops its own last note; pads in the mute group stop each other.
    for (const voice of lane.voices) {
      const same = voice.number === number && pad.play_mode !== 'key';
      if (voice.at < at && (same || (voice.pad.mute_group && pad.mute_group))) this.cut(voice, at);
    }
    const { context } = this, source = context.createBufferSource(), level = context.createGain(),
      gate = context.createGain(), pan = context.createStereoPanner();
    source.buffer = this.sounds[pad.slot];
    source.playbackRate.value = 2 ** ((note - pad.root_note + pad.pitch) / 12);
    pan.pan.value = Math.max(-1, Math.min(1, pad.pan / 16));
    const loud = pad.level / 100 * velocity / 100;
    level.gain.value = loud;
    if (pad.attack) {
      level.gain.setValueAtTime(0, at);
      level.gain.linearRampToValueAtTime(loud, at + (pad.attack / 255) ** 2);
    }
    let end = at + pad.length / source.playbackRate.value;
    if (pad.play_mode !== 'oneshot' && at + held < end) {
      const off = at + held, fade = Math.max(CUT, (pad.release / 255) ** 2);
      gate.gain.setValueAtTime(1, off);
      gate.gain.linearRampToValueAtTime(0, off + fade);
      end = Math.min(end, off + fade);
    }
    const cut = context.createGain();
    source.connect(level).connect(gate).connect(cut).connect(pan).connect(this.volume);
    source.start(at, pad.start, pad.length);
    source.stop(end);
    lane.voices.push({ source, cutter: cut.gain, number, pad, at, end });
  }

  cut(voice, at) {
    if (at >= voice.end) return;
    voice.cutter.setValueAtTime(1, at);
    voice.cutter.linearRampToValueAtTime(0, at + CUT);
    voice.source.stop(at + CUT);
    voice.end = at + CUT;
  }
}

// Change how long the trimmed sound lasts and keep its pitch: overlap short pieces of it, each taken
// from near its proper place, where it best continues the piece before.
function stretch(context, buffer, { start, length, stretched }) {
  const rate = buffer.sampleRate, first = Math.round(start * rate);
  const size = Math.min(Math.round(length * rate), buffer.length - first), total = Math.round(stretched * rate);
  const step = Math.round(.03 * rate), reach = Math.round(.01 * rate);
  const from = [], to = [], out = context.createBuffer(buffer.numberOfChannels, total, rate);
  for (let c = 0; c < buffer.numberOfChannels; c++) {
    from.push(buffer.getChannelData(c).subarray(first, first + size));
    to.push(out.getChannelData(c));
  }
  let last = 0;
  for (let at = 0; at < total; at += step) {
    const near = Math.round(at * size / total);
    let best = near, least = Infinity;
    for (let place = Math.max(0, near - reach); at && place <= near + reach; place += 4) {
      let off = 0;
      for (let i = 0; i < step; i += 8) off += Math.abs((from[0][place + i] ?? 0) - (from[0][last + step + i] ?? 0));
      if (off < least) [best, least] = [place, off];
    }
    for (let i = 0; i < 2 * step && at + i < total; i++) {
      const loud = at || i >= step ? .5 - .5 * Math.cos(Math.PI * i / step) : 1;     // keep the first hit sharp
      for (let c = 0; c < to.length; c++) to[c][at + i] += loud * (from[c][best + i] ?? 0);
    }
    last = best;
  }
  return out;
}
