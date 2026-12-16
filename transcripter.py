# TO DO:
# - Figure out why Chinese sound files don't get split properly

import json
import os
from pathlib import Path
import shutil

from tqdm import tqdm

os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["NUMBA_NUM_THREADS"] = "1"
os.environ["PATH"] += os.pathsep + "/opt/homebrew/bin"

import torch
torch.set_num_threads(1)
torch.set_num_interop_threads(1)

import whisper
from pydub import AudioSegment

model = whisper.load_model("turbo", device="cpu")


def transcribe_ep(pod_dir_fn, ep_fn):
    result_fn = model.transcribe(
        str(ep_fn),
        verbose=False,
        fp16=False
    )

    file_destination = pod_dir_fn / ep_fn.stem[3:]

    with open(file_destination.with_suffix(".txt"), "w", encoding="utf-8") as f:
        f.write(result_fn["text"])
    return result_fn


def save_timestamps(pod_dir_fn, ep_fn, result):
    timestamps = []

    for seg in result["segments"]:
        text = seg["text"].strip()
        if not text:
            continue

        timestamps.append({
            "text": text,
            "start": float(seg["start"]),
            "end": float(seg["end"])
        })

    file_destination = pod_dir_fn / ep_fn.stem[3:]

    with open(file_destination.with_suffix(".json"), "w", encoding="utf-8") as f:
        json.dump(timestamps, f, ensure_ascii=False, indent=2)

    print(f"Saved {len(timestamps)} timestamped segments.")


def split_audio(pod_dir_fn, result, audio):
    segmented_audio = AudioSegment.from_file(audio)
    segmented_audio_dir = pod_dir_fn / 'segs'
    os.makedirs(segmented_audio_dir, exist_ok=True)

    segments = result["segments"]
    combined = []
    sentence_start = None
    sentence_text = []
    previous_end = None

    if ep.stem[:1] == "zh":
        pause_threshold = 0.8

        for seg in tqdm(segments):
            text = seg["text"].strip()
            if not text:
                continue

            if sentence_start is not None and previous_end is not None:
                pause = seg["start"] - previous_end
                if pause >= pause_threshold:
                    combined.append({
                        "start": sentence_start,
                        "end": previous_end,
                        "text": " ".join(sentence_text).strip(),
                    })
                    sentence_start = None
                    sentence_text = []

            if sentence_start is None:
                sentence_start = seg["start"]

            sentence_text.append(text)
            previous_end = seg["end"]

            grouped_text = " ".join(sentence_text).strip()
            if grouped_text.endswith((".", "!", "?", "。", "！", "？")):
                combined.append({
                    "start": sentence_start,
                    "end": seg["end"],
                    "text": grouped_text,
                })
                sentence_start = None
                sentence_text = []
                previous_end = None

        if sentence_text:
            combined.append({
                "start": sentence_start,
                "end": previous_end,
                "text": " ".join(sentence_text).strip(),
            })
    else:
        for seg in tqdm(segments):
            if sentence_start is None:
                sentence_start = seg["start"]

            sentence_text.append(seg["text"].strip())
            text = " ".join(sentence_text).strip()

            if text.endswith((".", "!", "?", "。", "！", "？")):
                combined.append({
                    "start": sentence_start,
                    "end": seg["end"],
                    "text": text,
                })
                sentence_start = None
                sentence_text = []

        if sentence_text:
            combined.append({
                "start": sentence_start,
                "end": segments[-1]["end"],
                "text": " ".join(sentence_text).strip(),
            })

    manifest = []

    for i, seg in enumerate(tqdm(combined), start=1):
        start_time = max(0, int(seg["start"] * 1000) - 150)
        end_time = min(len(segmented_audio), int(seg["end"] * 1000) + 500)
        to_cut = segmented_audio[start_time:end_time]

        sample = seg["text"][:151].strip()
        sample = "".join(
            c for c in sample
            if c not in r'\/:*?"<>|'
        ).rstrip(". ")

        filename = f"{i}_{sample[:50]}.mp3"
        output_path = segmented_audio_dir / filename
        to_cut.export(output_path, format="mp3")

        manifest.append({
            "id": str(i),
            "text": seg["text"],
            "file": filename,
            "start": float(seg["start"]),
            "end": float(seg["end"]),
        })

    manifest_path = segmented_audio_dir / "segments.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


audio_extensions = {".mp3", ".m4a", ".wav", ".flac", ".ogg"}

pods_root = Path("pods")

# to_transcribe = [
#     p for p in pods_root.rglob("*")
#     if p.is_file()
#     and p.suffix.lower() in audio_extensions
#     and not p.with_suffix(".json").exists()
#     and "segs" not in p.relative_to(pods_root).parts[:-1]
# ]

transcription_dir = Path("pods/for_transcription")

to_transcribe = [
    p for p in transcription_dir.rglob("*")
]

if len(list(to_transcribe)) > 0:
    for ep in to_transcribe:
        lang = ep.stem.split("_")[0].lower()
        first_word = ep.stem.split("_")[2].lower()
        pod_dir = pods_root / lang / first_word
        print(f"Clearing old episodes from {pod_dir}...")
        for child in pod_dir.iterdir():
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child)
            else:
                child.unlink()

        print(f"Transcribing: {ep}", flush=True)
        print("Model device:", model.device, flush=True)

        if not ep.stem.startswith("."):
            result = transcribe_ep(pod_dir, ep)
            save_timestamps(pod_dir, ep, result)
            split_audio(pod_dir, result, ep)
            ep.rename(pod_dir / ep.name)
