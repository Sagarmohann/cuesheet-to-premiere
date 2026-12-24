# cuesheet-to-premiere

Write your sound design as a short list. Get back stems, a mix at the right loudness, a preview, and a Premiere Pro timeline where every sound effect is still its own clip.

```json
{ "picture": "film.mp4", "target_lufs": -14,
  "music": [{"file": "track.wav", "at": 0, "end": 30, "gain_db": -8, "fade_out": 1}],
  "sfx": [{"file": "impact.wav", "at": 13.6, "gain_db": -6},
          {"file": "riser.wav", "at": 22.0}] }
```

```bash
python3 cuesheet.py build cues.json --out sound
```

The useful part: `at` is the moment the sound **hits**, not where the file starts. The tool finds the loudest point of each file and lines that up with the picture, so a riser starts early on its own.

You get:

- `01 dialogue.wav`, `02 music.wav`, `03 sfx.wav`
- `mix.wav` and `preview.mp4`
- `cues/`, one frame-aligned WAV per sound
- `timeline.xml`, for Premiere Pro's **File > Import**, with one sound per track

Every build checks itself. It rebuilds the effects from the timeline alone and subtracts the stem; in the test, what is left is about -138 dBFS, which is silence.

The [skill file](skills/cuesheet-to-premiere/SKILL.md) has every field, plus a few rules of taste.

## Install

As an agent skill, with the [skills CLI](https://skills.sh):

```bash
npx skills add sagarmohansingh02-cloud/cuesheet-to-premiere
```

Or clone it and use the script directly:

```bash
git clone https://github.com/sagarmohansingh02-cloud/cuesheet-to-premiere
```

It needs Python 3.9+, `numpy` (`pip install numpy`) and [ffmpeg](https://ffmpeg.org) on your PATH.

## Status and limits

- **This version's timeline has not been imported into Premiere Pro yet.** It is checked by reading the XML back. If an import goes wrong, please open an issue.
- Effects come in as separate clips with their gain baked in. Dialogue and music come in as one clip each.
- Clip level automation is rendered into the audio, not written as Premiere keyframes.

## Test

```bash
python3 tests/test_cuesheet.py
```

## License

[MIT](LICENSE)
