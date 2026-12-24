---
name: cuesheet-to-premiere
description: Do the sound design for a video from a JSON cue sheet. Places music and sound effects so their loudest point lands exactly on the picture, renders stems, a loudness-matched mix and a preview, and writes a timeline Premiere Pro can import with every sound as its own clip. Use for trailers, reels, launch films and any edit that needs sound effects an editor can still move.
---

# Cue sheet to Premiere

```bash
python3 <skill>/scripts/cuesheet.py peak sounds/*.wav                 # where each sound hits
python3 <skill>/scripts/cuesheet.py build cues.json --out sound       # stems, mix, preview, timeline.xml
```

Needs ffmpeg and numpy. Everything stays on this machine.

## Cue sheet

```json
{ "picture": "film.mp4", "name": "sound v1", "target_lufs": -14, "ceiling_dbtp": -1,
  "dialogue": {"gain_db": 0},
  "music": [{"file": "track.wav", "src_in": 12.0, "at": 0, "end": 47, "gain_db": -8, "fade_out": 1.0,
             "auto": [[0, 0], [9.8, 0], [10.0, -6]]}],
  "sfx": [{"name": "title hit", "file": "impact.wav", "at": 13.6, "gain_db": -6},
          {"name": "riser", "file": "riser.wav", "at": 22.0, "peak": 2.9, "trim": 1.0, "dur": 2.0, "fade_in": 0.3}] }
```

- `at` is when the sound's loudest point lands on the picture, not when the file starts. A riser therefore starts early by itself.
- `peak` (seconds into the file) overrides the measured loudest point.
- `auto` is level automation: `[time on the picture, dB]`, straight lines between points.
- `track` groups sounds. By default each file gets its own track, and overlaps open a second one.
- Paths may be relative to the cue sheet. The picture's own audio is the dialogue unless `dialogue.file` is set. Video frame rate is read from the picture.

## Taste

1. Read the picture first. List what physically happens, then give a sound only to moments a viewer should feel.
2. Speech wins. Pull music down before a line, not on it. Keep long low booms away from fast speech.
3. Silence before a hit makes it bigger than more gain does.
4. Start or end music on a measured beat, and put the splice where the track is quiet.
5. Don't fire the same file repeatedly at the same level. Change the take, the level or both.
6. Check on small speakers. If a sound lives below 250 Hz, it will vanish there.
7. Use sounds and music you hold a licence for, and keep the licence with the project.

After building, check the `null` line. It rebuilds the effects from the timeline alone and subtracts the stem. "ok" means the clips in Premiere are placed exactly as in the mix.

Gain is baked into each clip, so clips sit at 0 dB and the editor can still adjust them. The music and dialogue arrive as one clip each.
