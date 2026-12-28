# Where synths, acid lines and pads land (`wwd2gjxa`)

2026-12-28, htdemucs, the model `analyze_reference` already uses. No new model was downloaded.

## Method

12 s mixes of real house drums (the drums stem of clip `9a6267822f49412d`) with generated synths: a
303-style acid line, a wide detuned pad, chord stabs and a sine sub bass. Because each source is known,
least squares per frequency gives the share of its energy in each stem. Shares can pass 100% where two
sources play the same notes. Scripts and the listening page are in
`~/.local/state/ep133-mcp/references/9a6267822f49412d/separation-test/`.

## Result, % of each sound's energy

| Mix | Sound | bass | other | bass + other |
|---|---|---|---|---|
| All together | pad | 1 | 86 | 99 |
| All together | stab | 1 | 100 | 99 |
| All together | sub bass | 97 | 0 | 98 |
| All together | acid | 17 | 56 | 96 |
| Drums, acid, sub | acid | 45 | 22 | 98 |
| Drums, acid | acid | 90 | 0 | 91 |
| All together, acid an octave up | acid | 0 | 95 | 96 |
| All together, acid an octave down | acid | 89 | 6 | 111 |

- Drums stay whole (99-101%) and at most 3% of a synth leaks into them. Nothing landed in vocals.
- A low acid line is torn between bass and other when a sub bass plays too. Adding the two stems puts it
  back together, along with everything else in them.
- Mono input, which `separate_demucs` uses, kept 69% of the wide pad in `other` against 85% in stereo.
  Little else changed.

## Limits

One pattern, one seed and generated synths. Shares say where a sound went, not how clean it is.
The six-part models and chopped breaks are untested. The owner has not listened yet.
