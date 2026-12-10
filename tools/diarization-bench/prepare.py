#!/usr/bin/env python3
"""Prepare checksum-pinned public English AMI fixtures. No models or inference."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import urllib.request
import wave
import xml.etree.ElementTree as ET
import zipfile


def sha256(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def json_bytes(value):
    # MeetEval components may contain Decimal durations.
    return (json.dumps(value, indent=2, sort_keys=True, allow_nan=False, default=float) + "\n").encode()


def write_once(path, data):
    path = Path(path)
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError(f"refusing to overwrite different bytes: {path}")
        return
    with path.open("xb") as f:
        f.write(data)
    path.chmod(0o444)


def normalize_text(text):
    return " ".join(re.findall(r"[a-z0-9]+(?:'[a-z0-9]+)*", text.lower().replace("’", "'")))


def clip_rows(rows, start, end):
    return [{**row, "start": max(start, row["start"]) - start,
             "end": min(end, row["end"]) - start}
            for row in rows if row["start"] < end and row["end"] > start]


def read_rttm(path):
    rows = []
    for fields in map(str.split, Path(path).read_text().splitlines()):
        if not fields or fields[0] != "SPEAKER":
            continue
        start, duration = float(fields[3]), float(fields[4])
        rows.append({"start": start, "end": start + duration, "speaker": fields[7]})
    return rows


def read_words(path, recording):
    words = []
    with zipfile.ZipFile(path) as archive:
        meetings = ET.fromstring(archive.read("corpusResources/meetings.xml"))
        meeting = next(m for m in meetings if m.get("observation") == recording)
        speakers = {s.get("nxt_agent"): s.get("global_name") for s in meeting}
        for agent, speaker in speakers.items():
            root = ET.fromstring(archive.read(f"words/{recording}.{agent}.words.xml"))
            for word in root:
                if word.tag != "w" or word.get("punc") == "true":
                    continue
                start, end = float(word.get("starttime")), float(word.get("endtime"))
                text = normalize_text("".join(word.itertext()))
                if text and end > start:
                    words.append({"start": start, "end": end, "speaker": speaker, "text": text})
    return sorted(words, key=lambda w: (w["start"], w["speaker"], w["end"]))


def prepare(manifest_path, data_dir):
    manifest_path, data_dir = Path(manifest_path), Path(data_dir)
    manifest = json.loads(manifest_path.read_text())
    source_dir = data_dir / "sources"
    source_dir.mkdir(parents=True, exist_ok=True)
    for source in manifest["sources"]:
        path = source_dir / source["name"]
        if not path.exists():
            temporary = path.with_suffix(path.suffix + ".download")
            with temporary.open("xb") as f, urllib.request.urlopen(source["url"], timeout=120) as r:
                shutil.copyfileobj(r, f)
            if sha256(temporary) != source["sha256"]:
                raise ValueError(f"checksum mismatch: {temporary}")
            os.link(temporary, path)
            temporary.unlink()
        if sha256(path) != source["sha256"]:
            raise ValueError(f"checksum mismatch: {path}")
        path.chmod(0o444)
    recording = manifest["recording"]
    segments = read_rttm(source_dir / f"{recording}.rttm")
    words = read_words(source_dir / "ami_public_manual_1.6.2.zip", recording)
    with wave.open(str(source_dir / f"{recording}.Mix-Headset.wav"), "rb") as audio:
        params = audio.getparams()
        if (params.nchannels, params.sampwidth, params.framerate) != (1, 2, 16000):
            raise ValueError(f"unexpected source WAV geometry: {params}")
        duration = params.nframes / params.framerate
        uem_end = float((source_dir / f"{recording}.uem").read_text().split()[3])
        if abs(duration - uem_end) > 1 / params.framerate:
            raise ValueError("source WAV and UEM lengths disagree")
        for fixture in manifest["fixtures"]:
            start = float(fixture["start"])
            end = duration if fixture["end"] is None else float(fixture["end"])
            first, last = round(start * params.framerate), round(end * params.framerate)
            folder = data_dir / fixture["id"]
            folder.mkdir(exist_ok=True)
            audio_path = folder / "audio.wav"
            if not audio_path.exists():
                with audio_path.open("xb") as f, wave.open(f, "wb") as target:
                    target.setparams(params)
                    audio.setpos(first)
                    target.writeframes(audio.readframes(last - first))
                audio_path.chmod(0o444)
            with wave.open(str(audio_path), "rb") as target:
                if target.getnframes() != last - first or target.getframerate() != 16000:
                    raise ValueError("existing fixture WAV geometry differs")
            # Include boundary-spanning words by midpoint, then clip/rebase their
            # true intervals. Do not duplicate one word in neighboring crops.
            chosen_words = [w for w in words if start <= (w["start"] + w["end"]) / 2 < end]
            reference = {
                "schema_version": 1, "fixture_id": fixture["id"],
                "audio_duration": (last - first) / params.framerate,
                "source_start": start, "source_end": end, "sample_rate": 16000,
                "audio_sha256": sha256(audio_path), "manifest_sha256": sha256(manifest_path),
                "reference_protocol": manifest["reference_protocol"],
                "word_boundary_policy": "midpoint inclusion; interval clipped and rebased",
                "text_normalization": "lowercase; ASCII alphanumeric and internal apostrophes",
                "segments": clip_rows(segments, start, end),
                "words": clip_rows(chosen_words, start, end),
            }
            write_once(folder / "reference.json", json_bytes(reference))
            print(fixture["id"], reference["audio_duration"], reference["audio_sha256"])
    write_once(data_dir / "preparation.json", json_bytes({
        "manifest_sha256": sha256(manifest_path), "sources": manifest["sources"],
        "source_duration_seconds": duration, "sample_rate": 16000,
        "channels": 1, "sample_width_bytes": 2,
    }))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path(__file__).with_name("fixtures.json"))
    parser.add_argument("--data-dir", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.manifest, args.data_dir)
