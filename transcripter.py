# TO DO:
# - Figure out why Chinese sound files don't get split properly

import json
import os
from pathlib import Path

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


def transcribe_ep(ep_fn):
    result_fn = model.transcribe(
        str(ep_fn),
        verbose=False,
        fp16=False,
        word_timestamps=True,
        initial_prompt=language_instructions[ep_fn.parent.parent.stem],
    )
    with open(ep_fn.with_suffix(".txt"), "w", encoding="utf-8") as f:
        f.write(result_fn["text"])
    return result_fn


def save_timestamps(ep_fn, result):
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

    with open(ep_fn.parent / f"{ep_fn.stem}.json", "w", encoding="utf-8") as f:
        json.dump(timestamps, f, ensure_ascii=False, indent=2)

    print(f"Saved {len(timestamps)} timestamped segments.")


def split_audio(result, audio):
    segmented_audio = AudioSegment.from_file(audio)
    segmented_audio_dir = audio.parent / 'segs'
    os.makedirs(segmented_audio_dir, exist_ok=True)

    segments = result["segments"]
    combined = []
    sentence_start = None
    sentence_text = []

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

language_instructions = {"de": None,
                         "fr": None,
                         "it": None,
                         "zh": "以下是中文播客的逐字稿。请使用规范的中文标点符号，包括逗号、句号、问号和感叹号。每句话都应有适当的标点。"}

pods_root = Path("pods")

to_transcribe = [
    p for p in pods_root.rglob("*")
    if p.is_file()
    and p.suffix.lower() in audio_extensions
    and not p.with_suffix(".json").exists()
    and "segs" not in p.relative_to(pods_root).parts[:-1]
]

for ep in to_transcribe:
    print(f"Transcribing: {ep}", flush=True)
    print("Model device:", model.device, flush=True)

    if not ep.stem.startswith("."):
        result = transcribe_ep(ep)
        save_timestamps(ep, result)
        split_audio(result, ep)


