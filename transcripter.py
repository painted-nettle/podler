import json
import os
from pathlib import Path
import shutil

import pandas as pd
from tqdm import tqdm

os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["NUMBA_NUM_THREADS"] = "1"
os.environ["PATH"] += os.pathsep + "/opt/homebrew/bin"

from faster_whisper import WhisperModel
from pydub import AudioSegment


AUDIO_EXTENSIONS = {".mp3", ".m4a", ".wav", ".flac", ".ogg"}
SENTENCE_ENDINGS = (".", "!", "?", "。", "！", "？")

ZH_PAUSE_THRESHOLD = 0.2
ZH_MAX_GROUP_DURATION = 8.0
ZH_MAX_GROUP_CHARS = 15

print("Loading Whisper model...")
model = WhisperModel(
    "turbo",
    device="cpu",
    compute_type="int8",
)


def transcribe_ep(ep_fn, language_fn):
    segment_generator, info_fn = model.transcribe(
        str(ep_fn),
        beam_size=5,
        language=language_fn,
        vad_filter=True,
    )

    whisper_segments = list(segment_generator)

    segments = [
        {
            "text": segment.text,
            "start": float(segment.start),
            "end": float(segment.end),
        }
        for segment in whisper_segments
        if segment.text.strip()
    ]

    result_fn = {
        "text": "".join(segment.text for segment in whisper_segments).strip(),
        "segments": segments,
        "language": info_fn.language,
    }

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
            "end": float(seg["end"]),
        })

    file_destination = pod_dir_fn / ep_fn.stem
    file_destination.with_suffix(".json").write_text(
        json.dumps(timestamps, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"Saved {len(timestamps)} timestamped segments.")


def group_segments(segments, language):
    combined = []
    sentence_start = None
    sentence_text = []
    previous_end = None

    def flush(group_end):
        nonlocal sentence_start, sentence_text

        if sentence_text:
            combined.append({
                "start": sentence_start,
                "end": float(group_end),
                "text": " ".join(sentence_text).strip(),
            })

        sentence_start = None
        sentence_text = []

    for seg in tqdm(segments, desc="Grouping segments...", leave=False):
        text = seg["text"].strip()
        if not text:
            continue

        seg_start = float(seg["start"])
        seg_end = float(seg["end"])

        # For Chinese, a long pause ends the current group.
        if (
            language == "zh"
            and sentence_text
            and previous_end is not None
            and seg_start - previous_end >= ZH_PAUSE_THRESHOLD
        ):
            flush(previous_end)

        if sentence_start is None:
            sentence_start = seg_start

        sentence_text.append(text)
        grouped_text = " ".join(sentence_text).strip()
        ends_sentence = grouped_text.endswith(SENTENCE_ENDINGS)

        if language == "zh":
            duration = seg_end - sentence_start
            reached_limit = (
                duration >= ZH_MAX_GROUP_DURATION
                or len(grouped_text) >= ZH_MAX_GROUP_CHARS
            )

            if ends_sentence or reached_limit:
                flush(seg_end)
        elif ends_sentence:
            flush(seg_end)

        previous_end = seg_end

    if sentence_text:
        flush(previous_end)

    return combined


def split_audio(pod_dir_fn, result, audio):
    segmented_audio = AudioSegment.from_file(audio)
    segmented_audio_dir = pod_dir_fn / "segs"
    segmented_audio_dir.mkdir(parents=True, exist_ok=True)

    combined = group_segments(result["segments"], result["language"])
    manifest = []

    for i, seg in enumerate(
        tqdm(combined, desc="Exporting audio clips..."),
        start=1,
    ):
        start_time = max(0, int(seg["start"] * 1000) - 150)
        end_time = min(len(segmented_audio), int(seg["end"] * 1000) + 500)

        if end_time <= start_time:
            continue

        sample = seg["text"][:151].strip()
        sample = "".join(
            character
            for character in sample
            if character not in r'\/:*?"<>|'
        ).rstrip(". ")

        if not sample:
            sample = f"segment_{i}"

        filename = f"{i}_{sample[:50]}.mp3"
        output_path = segmented_audio_dir / filename

        segmented_audio[start_time:end_time].export(output_path, format="mp3")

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

    print(f"Saved {len(manifest)} grouped audio segments.")


def find_podcast_dir(abbreviated_name, pod_info):
    for entry in pod_info.values():
        language_fn = entry["code"]
        for info in entry.get("podcasts", {}).values():
            if (
                len(info) >= 3
                and str(info[1]).lower() == abbreviated_name.lower()
            ):
                return Path(info[2]), language_fn

    raise KeyError(
        f"No podcast in pods.json matches abbreviation {abbreviated_name!r}"
    )


with open("pods.json", "r", encoding="utf-8") as file:
    pod_info = json.load(file)

transcription_dir = Path("pods/for_transcription")
transcription_dir.mkdir(parents=True, exist_ok=True)

csv_path = Path("pod_states.csv")
states = pd.read_csv(csv_path, dtype=str).fillna("")
states["status"] = states["status"].str.strip()


def matching_rows(episode_path):
    return states.index[
        states["filename"].map(
            lambda value: Path(value).name == episode_path.name
        )
    ]


to_process = sorted(
    path
    for path in transcription_dir.iterdir()
    if path.is_file()
    and path.suffix.lower() in AUDIO_EXTENSIONS
    and not path.name.startswith(".")
)

for ep in to_process:
    name_parts = ep.stem.split("_")
    if len(name_parts) < 2:
        raise ValueError(
            f"Expected a filename like '20261216_zaoan.mp3'; got {ep.name!r}"
        )

    # Filenames are now date_abbreviation, with no language code prefix.
    abbreviated_name = name_parts[1].lower()
    pod_dir, language = find_podcast_dir(abbreviated_name, pod_info)
    if pod_dir.exists():
        print(f"Clearing old episodes from {pod_dir}...")
        for child in pod_dir.iterdir():
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child)
            else:
                child.unlink()

    pod_dir.mkdir(parents=True, exist_ok=True)
    rows = matching_rows(ep)
    if len(rows) == 0 or states.loc[rows[-1], "status"] != "downloaded":
        print(f"Skipping {ep.name}: no downloaded status in CSV.")
        continue
    print(f"Transcribing: {ep}", flush=True)
    # Write the transcript and timestamps after clearing the old files.
    result = transcribe_ep(ep, language)
    # save_timestamps(pod_dir, ep, result)
    split_audio(pod_dir, result, ep)

    state_index = rows[-1]

    # Existing transcription and segment creation code...

    ep.rename(pod_dir / ep.name)

    states.loc[state_index, "status"] = "transcribed"
    states.to_csv(csv_path, index=False)
