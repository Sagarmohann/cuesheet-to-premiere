"""Builds a short film and sounds with known peaks, then checks where they land. Run: python tests/test_cuesheet.py"""
import json
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "skills", "cuesheet-to-premiere", "scripts", "cuesheet.py")
sys.path.insert(0, os.path.dirname(TOOL))
import cuesheet as cs  # noqa: E402

rng = np.random.default_rng(2)
with tempfile.TemporaryDirectory() as d:
    def sound(name, seconds, peak):
        t = np.arange(int(seconds * cs.SR)) / cs.SR
        x = 0.5 * np.exp(-((t - peak) / 0.02) ** 2) * np.sin(2 * np.pi * 700 * t)
        cs.save(os.path.join(d, name), np.stack([x, x], 1))
    sound("hit & run.wav", 1.0, 0.405)
    sound("tick.wav", 0.3, 0.105)
    cs.save(os.path.join(d, "bed.wav"), rng.normal(0, 0.02, (cs.SR * 9, 2)))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=24000/1001:d=6", "-pix_fmt", "yuv420p", os.path.join(d, "film.mp4")], check=True)
    cues = [("hit & run.wav", 1.0), ("tick.wav", 1.1), ("hit & run.wav", 1.5), ("tick.wav", 3.337), ("hit & run.wav", 0.2), ("tick.wav", 5.95)]
    with open(os.path.join(d, "cues.json"), "w") as f:
        json.dump({"picture": "film.mp4", "target_lufs": -20, "music": [{"file": "bed.wav", "at": 0, "end": 5, "gain_db": -6, "fade_out": 1, "auto": [[0, 0], [2, -6]]}],
                   "sfx": [{"file": a, "at": t} for a, t in cues]}, f)
    out = os.path.join(d, "out")
    print(subprocess.run([sys.executable, TOOL, "build", os.path.join(d, "cues.json"), "--out", out], check=True, capture_output=True, text=True).stdout)
    x = cs.load(os.path.join(out, "03 sfx.wav"))[:, 0]
    for _, t in cues:
        a = int((t - 0.03) * cs.SR)
        got = (a + np.abs(x[a:int((t + 0.03) * cs.SR)]).argmax()) / cs.SR
        assert abs(got - t) < 0.007, (t, got)
    I, TP = cs.loudness(os.path.join(out, "mix.wav"))
    assert abs(I + 20) < 1 and TP <= -0.9, (I, TP)
    seq = ET.parse(os.path.join(out, "timeline.xml")).getroot().find("sequence")
    assert seq.findtext("rate/timebase") == "24" and seq.findtext("rate/ntsc") == "TRUE"
    assert len(seq.findall("media/audio/track")) == 2 * (1 + 2 + 1), "bed, two lanes for the overlapping hits, one for ticks"
print("ok: every hit within 7 ms of its cue, loudness, tracks and null test")
