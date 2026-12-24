#!/usr/bin/env python3
"""Turn a cue sheet (JSON) into stems, a mix, a preview and a Premiere Pro timeline.

  cuesheet.py build cues.json --out DIR     stems, mix, preview, one WAV per cue, timeline.xml
  cuesheet.py peak FILE...                  where each sound hits, to choose "peak" by hand

A cue's "at" is the moment on the picture where the sound's loudest point lands, not where the file starts.
Needs ffmpeg, ffprobe and numpy. Everything runs locally.
"""
import argparse
import json
import math
import os
import re
import subprocess
import sys
import urllib.parse
import xml.etree.ElementTree as ET
from fractions import Fraction
from xml.sax.saxutils import escape

import numpy as np

SR = 48000


def run(cmd, data=None):
    p = subprocess.run(cmd, input=data, capture_output=True)
    if p.returncode:
        sys.exit(cmd[0] + " failed: " + p.stderr.decode(errors="replace")[-800:])
    return p


def load(path):
    raw = run(["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-map", "0:a:0", "-ac", "2", "-ar", str(SR), "-f", "f32le", "-"]).stdout
    x = np.frombuffer(raw, np.float32).reshape(-1, 2).astype(np.float64)
    if not len(x):
        sys.exit("no audio in " + path)
    return x


def save(path, x, af=None):
    run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "-"] + (["-af", af] if af else []) +
        ["-c:a", "pcm_s24le", path], x.astype(np.float32).tobytes())


def probe(path):
    j = json.loads(run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,avg_frame_rate:format=duration", "-of", "json", path]).stdout)
    v = next((s for s in j["streams"] if s["codec_type"] == "video"), None)
    return v, any(s["codec_type"] == "audio" for s in j["streams"]), float(j["format"]["duration"])


def loudness(path):
    err = run(["ffmpeg", "-nostdin", "-hide_banner", "-i", path, "-af", "ebur128=peak=true", "-f", "null", "-"]).stderr.decode(errors="replace")
    s = err[err.rfind("Summary:"):]
    return float(re.search(r"I:\s+(-?[\d.]+)", s).group(1)), float(re.search(r"Peak:\s+(-?[\d.]+|-inf)", s).group(1))


def loudest(x):
    n = len(x) // 480
    if n < 1:
        return 0.0
    return float((x[:n * 480] ** 2).mean(1).reshape(n, 480).mean(1).argmax() * 0.01 + 0.005)


def amp(db):
    return 10 ** (db / 20)


def shape(x, cue, t0):
    """Gain, fades and level automation. Automation points are [time on the picture, dB]."""
    x = x * amp(cue.get("gain_db", 0))
    for key, ramp in (("fade_in", 1), ("fade_out", -1)):
        n = min(len(x), int(cue.get(key, 0) * SR))
        if n:
            r = np.linspace(0, 1, n)[:, None]
            if ramp > 0:
                x[:n] *= r
            else:
                x[-n:] *= r[::-1]
    if cue.get("auto"):
        pts = sorted(cue["auto"])
        x = x * amp(np.interp(t0 + np.arange(len(x)) / SR, [p[0] for p in pts], [p[1] for p in pts]))[:, None]
    return x


def place(bus, x, start):
    a = max(0, start)
    b = min(len(bus), start + len(x))
    if b > a:
        bus[a:b] += x[a - start:b - start]


def timebase(fps):
    base = math.ceil(float(fps) - 1e-6)
    return base, fps != base


class Timeline:
    """Writes FCP7 XML the way Premiere writes a stereo track: two linked channel tracks."""

    def __init__(self, name, fps, frames, picture, video):
        self.fps, self.frames, self.name, self.picture, self.video = fps, frames, name, picture, video
        base, ntsc = timebase(fps)
        self.rate = "<rate><timebase>%d</timebase><ntsc>%s</ntsc></rate>" % (base, "TRUE" if ntsc else "FALSE")
        self.files, self.clips, self.tracks = {}, 0, []

    def file(self, path, frames, video=None):
        if path in self.files:
            return '<file id="%s"/>' % self.files[path]
        self.files[path] = fid = "file-%d" % (len(self.files) + 1)
        media = "<video><samplecharacteristics>%s<width>%d</width><height>%d</height></samplecharacteristics></video>" % (
            self.rate, video["width"], video["height"]) if video else (
            "<audio><samplecharacteristics><depth>24</depth><samplerate>48000</samplerate></samplecharacteristics><channelcount>2</channelcount></audio>")
        return '<file id="%s"><name>%s</name><pathurl>file://localhost%s</pathurl>%s<duration>%d</duration><media>%s</media></file>' % (
            fid, escape(os.path.basename(path)), urllib.parse.quote(path if path.startswith("/") else "/" + path.replace("\\", "/")), self.rate, frames, media)

    def add(self, clips):
        """clips: list of (name, path, start frame, length in frames), not overlapping."""
        t = len(self.tracks) * 2
        ch = ["", ""]
        for n, (name, path, start, length) in enumerate(clips, 1):
            ids = ["clipitem-%d" % (self.clips + 1), "clipitem-%d" % (self.clips + 2)]
            self.clips += 2
            links = "".join("<link><linkclipref>%s</linkclipref><mediatype>audio</mediatype><trackindex>%d</trackindex>"
                            "<clipindex>%d</clipindex><groupindex>1</groupindex></link>" % (ids[k], t + k + 1, n) for k in (0, 1))
            for k in (0, 1):
                ch[k] += ('<clipitem id="%s" premiereChannelType="stereo"><name>%s</name><enabled>TRUE</enabled><duration>%d</duration>%s'
                          "<start>%d</start><end>%d</end><in>0</in><out>%d</out>%s<sourcetrack><mediatype>audio</mediatype>"
                          "<trackindex>%d</trackindex></sourcetrack>%s</clipitem>") % (
                    ids[k], escape(name), length, self.rate, start, start + length, length, self.file(path, length), k + 1, links)
        self.tracks.append(ch)

    def write(self, out):
        code = "<timecode>%s<string>00:00:00:00</string><frame>0</frame><displayformat>NDF</displayformat></timecode>" % self.rate
        size = "<samplecharacteristics>%s<width>%d</width><height>%d</height><pixelaspectratio>square</pixelaspectratio></samplecharacteristics>" % (
            self.rate, self.video["width"], self.video["height"])
        pic = ('<clipitem id="clipitem-picture"><name>%s</name><enabled>TRUE</enabled><duration>%d</duration>%s<start>0</start><end>%d</end><in>0</in><out>%d</out>%s</clipitem>'
               % (escape(os.path.basename(self.picture)), self.frames, self.rate, self.frames, self.frames, self.file(self.picture, self.frames, self.video)))
        audio = "".join('<track currentExplodedTrackIndex="%d" totalExplodedTrackCount="2" premiereTrackType="Stereo">%s<enabled>TRUE</enabled>'
                        "<locked>FALSE</locked><outputchannelindex>%d</outputchannelindex></track>" % (k, ch[k], k + 1) for ch in self.tracks for k in (0, 1))
        groups = "".join("<group><index>%d</index><numchannels>1</numchannels><downmix>0</downmix><channel><index>%d</index></channel></group>" % (k, k) for k in (1, 2))
        text = ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="4"><sequence id="sequence-1"><name>%s</name><duration>%d</duration>%s%s'
                "<media><video><format>%s</format><track>%s</track></video><audio><numOutputChannels>2</numOutputChannels>"
                "<format><samplecharacteristics><depth>24</depth><samplerate>48000</samplerate></samplecharacteristics></format>"
                "<outputs>%s</outputs>%s</audio></media></sequence></xmeml>\n") % (
            escape(self.name), self.frames, self.rate, code, size, pic, groups, audio)
        with open(out, "w", encoding="utf-8") as f:
            f.write(text)


def null_test(xml, stem, fps):
    """Rebuild the effects from the timeline alone. What is left after subtracting the stem should be silence."""
    seq = ET.parse(xml).getroot().find("sequence")
    paths = {f.get("id"): urllib.parse.unquote(f.findtext("pathurl")[len("file://localhost"):]) for f in seq.iter("file") if f.find("pathurl") is not None}
    ref = load(stem)
    got = np.zeros_like(ref)
    for track in seq.findall("media/audio/track")[::2]:
        for c in track.findall("clipitem"):
            p = paths[c.find("file").get("id")]
            if os.sep + "cues" + os.sep in p:
                x = load(p)
                place(got, x, int(round(int(c.findtext("start")) / fps * SR)))
    return 20 * math.log10(np.abs(got - ref).max() + 1e-12)


def build(cue_path, out):
    with open(cue_path) as f:
        C = json.load(f)
    base = os.path.dirname(os.path.abspath(cue_path))

    def full(p):
        p = os.path.normpath(os.path.join(base, os.path.expanduser(p)))
        if not os.path.isfile(p):
            sys.exit("file not found: " + p)
        return p
    out = os.path.abspath(out)
    os.makedirs(os.path.join(out, "cues"), exist_ok=True)
    pic = full(C["picture"])
    video, has_audio, seconds = probe(pic)
    if not video:
        sys.exit("the picture has no video stream")
    fps = Fraction(C["fps"]) if C.get("fps") else Fraction(video["avg_frame_rate"])
    frames = int(round(seconds * fps))
    N = int(round(frames / fps * SR))
    bus = {k: np.zeros((N, 2)) for k in ("dialogue", "music", "sfx")}

    d = C.get("dialogue", {})
    if d.get("file") or has_audio:
        place(bus["dialogue"], shape(load(full(d["file"]) if d.get("file") else pic), d, 0), 0)
    for m in C.get("music", []):
        x = load(full(m["file"]))[int(m.get("src_in", 0) * SR):]
        x = x[:int((m.get("end", seconds) - m.get("at", 0)) * SR)]
        place(bus["music"], shape(x.copy(), m, m.get("at", 0)), int(round(m.get("at", 0) * SR)))

    parts = []
    for i, s in enumerate(C.get("sfx", []), 1):
        x = load(full(s["file"]))
        peak = s["peak"] if s.get("peak") is not None else loudest(x)
        a = int(s.get("trim", 0) * SR)
        b = a + int(s["dur"] * SR) if s.get("dur") else len(x)
        start = int(round((s["at"] - peak) * SR)) + a
        if start < 0:                                      # the sound would begin before the picture does
            a, start = a - start, 0
        x = shape(x[a:b].copy(), s, start / SR)
        x = x[:max(0, N - start)]
        if not len(x):
            sys.exit("cue %d (%s) lands outside the picture" % (i, s.get("name", s["file"])))
        # Premiere snaps clips to frames, so pad the head and tail to whole frames and keep the sample-exact position.
        f0 = int(start * fps / SR)
        s0 = int(round(f0 / fps * SR))
        f1 = min(frames, math.ceil((start + len(x)) * fps / SR))
        x = np.pad(x, ((start - s0, 0), (0, 0)))
        x = np.pad(x, ((0, max(0, int(round(f1 / fps * SR)) - s0 - len(x))), (0, 0)))
        place(bus["sfx"], x, s0)
        name = s.get("name") or os.path.splitext(os.path.basename(s["file"]))[0]
        parts.append({"i": i, "name": name, "track": s.get("track", s["file"]), "x": x, "f0": f0, "len": f1 - f0, "at": s["at"]})

    tmp = os.path.join(out, "mix.wav")
    total = sum(bus.values())
    save(tmp, total)
    if np.abs(total).max() < 1e-6:
        sys.exit("everything is silent")
    g = C.get("target_lufs", -14.0) - loudness(tmp)[0]
    for k, n in (("dialogue", 1), ("music", 2), ("sfx", 3)):
        save(os.path.join(out, "%02d %s.wav" % (n, k)), bus[k] * amp(g))
    ceiling = C.get("ceiling_dbtp", -1.0)
    save(tmp, total * amp(g), "aresample=192000,alimiter=limit=%.5f:attack=1:release=60:level=disabled:latency=1,aresample=%d" % (amp(ceiling - 0.3), SR))
    if any(np.abs(bus[k] * amp(g)).max() > 1 for k in bus):
        print("warning: a stem clips on its own at this level. Lower target_lufs or the loudest cue.")

    T = Timeline(C.get("name", "sound design"), fps, frames, pic, video)
    for k, n in (("dialogue", 1), ("music", 2)):
        if np.abs(bus[k]).max() > 0:
            T.add([(k, os.path.join(out, "%02d %s.wav" % (n, k)), 0, frames)])
    lanes = {}
    for p in sorted(parts, key=lambda p: p["f0"]):         # one sound per track; an overlap opens a second track for it
        path = os.path.join(out, "cues", re.sub(r"[^\w .-]+", "_", "%02d %s.wav" % (p["i"], p["name"])))
        save(path, p["x"] * amp(g))
        for lane in lanes.setdefault(p["track"], []):
            if lane[-1][2] + lane[-1][3] <= p["f0"]:
                lane.append((p["name"], path, p["f0"], p["len"]))
                break
        else:
            lanes[p["track"]].append([(p["name"], path, p["f0"], p["len"])])
    for group in lanes.values():
        for lane in group:
            T.add(lane)
    xml = os.path.join(out, "timeline.xml")
    T.write(xml)
    prev = os.path.join(out, "preview.mp4")
    run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", pic, "-i", tmp, "-map", "0:v:0", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "320k", prev])

    I, TP = loudness(tmp)
    print("mix      %.1f LUFS, true peak %.1f dBTP (asked for %.1f and %.1f)" % (I, TP, C.get("target_lufs", -14.0), ceiling))
    print("timeline %d tracks, %d cues, %s fps" % (len(T.tracks), len(parts), fps))
    if parts:
        left = null_test(xml, os.path.join(out, "03 sfx.wav"), fps)
        print("null     %.0f dBFS left after subtracting the timeline from the effects stem %s" % (left, "(ok)" if left < -90 else "<- the timeline does not match"))
        if left >= -90:
            sys.exit(1)
    print("import   Premiere Pro: File > Import > " + xml)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("cues")
    b.add_argument("--out", required=True)
    p = sub.add_parser("peak")
    p.add_argument("files", nargs="+")
    o = ap.parse_args()
    if o.cmd == "build":
        build(o.cues, o.out)
    else:
        for f in o.files:
            x = load(f)
            print("%7.2f s long, hits at %6.3f s  %s" % (len(x) / SR, loudest(x), f))


if __name__ == "__main__":
    main()
