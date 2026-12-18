import certifi
import csv
from datetime import datetime
import json
import os
from pathlib import Path, PosixPath
import time
from urllib.parse import urlparse

import feedparser.util
from audio_desilencer import AudioProcessor
import feedparser as fp
import pandas as pd
from pydub import AudioSegment
import requests as rq
from tqdm import tqdm

os.environ.setdefault("SSL_CERT_FILE", certifi.where())


def remove_silences(audio_fn):
    processor = AudioProcessor(audio_fn)

    processor.process_audio(
        threshold="auto",
        min_silence_len=600,
        target_silence_len=150,
        output_format="mp3",
        output_folder=audio_fn.parent
    )

    audio_processor_shavings = [p for p in Path(audio_fn.parent).iterdir() if p.suffix == ".txt" and "silent" in p.stem]
    for p in audio_processor_shavings:
        p.unlink()

    result_mp3 = audio_fn.parent / f"{audio_fn.stem}_non_silent.mp3"
    result_mp3.rename(audio_fn)
    Path(audio_fn.parent / f"{audio_fn.stem}_silent.mp3").unlink()


def check_new_eps(url_fn: str):
    parsed = fp.parse(url_fn)

    if not parsed.entries:
        print(f"No entries in RSS for {url_fn}")
        return None

    entry = parsed.entries[0]  # Assumes the feed puts its latest episode first.
    if not entry.enclosures:
        print(f"No enclosures found in {url_fn}")
        return None

    return entry


def get_audio(entry, full_name_fn, abbreviated_name_fn, transcription_dir_fn, lang_code_fn):
    published = entry.get("published_parsed") or entry.get("updated_parsed")
    episode_date = time.strftime("%Y%m%d", published) if published else ""

    enclosure_url = entry.enclosures[0].href
    episode_key = entry.get("id") or enclosure_url

    extension = Path(urlparse(enclosure_url).path).suffix.lower() or ".mp3"
    output_path = transcription_dir_fn / (
        f"{episode_date}_{abbreviated_name_fn}{extension}"
    )

    if output_path.exists():
        print(f"Latest episode for {full_name_fn} is already downloaded.")
        return episode_key, episode_date, output_path

    print(f"New episode for {full_name_fn} found. Downloading...")
    temp_path = output_path.with_suffix(".part")

    try:
        with rq.get(enclosure_url, stream=True, timeout=(10, 60)) as response:
            response.raise_for_status()
            total = int(response.headers.get("content-length", 0)) or None

            with temp_path.open("wb") as f, tqdm(
                    total=total,
                    unit="B",
                    unit_scale=True,
                    unit_divisor=1024,
                    desc=output_path.name,
            ) as progress:
                for chunk in response.iter_content(chunk_size=65536):
                    if chunk:
                        f.write(chunk)
                        progress.update(len(chunk))

        temp_path.replace(output_path)

    finally:
        temp_path.unlink(missing_ok=True)
    if lang_code_fn == "de":
        print(f"Silent gaps in {full_name_fn} are too long. Shortening...")
        remove_silences(output_path)
    if lang_code_fn == "zh" and abbreviated_name_fn == "nhk":
        print(f"Removing first minute of {full_name_fn}...")
        sound = AudioSegment.from_mp3(output_path)
        sound = sound[60000:]
        sound.export(output_path, format="mp3")
    if lang_code_fn == "zh" and abbreviated_name_fn == "zaoan":
        print(f"Converting {full_name_fn} from stereo to mono...")
        sound = AudioSegment.from_mp3(output_path)
        sound = sound.set_channels(1)
        sound.export(output_path, format="mp3")

    return episode_key, episode_date, output_path


AUDIO_EXTENSIONS = {".mp3", ".m4a", ".wav", ".flac", ".ogg"}
with open("pods.json", "r", encoding="utf-8") as file:
    pod_info = json.load(file)
transcription_dir = Path("pods/for_transcription")
transcription_dir.mkdir(parents=True, exist_ok=True)
csv_path = Path("pod_states.csv")
if csv_path.exists():
    df = pd.read_csv(csv_path)
else:
    df = pd.DataFrame(columns=["podcast", "filename", "date", "episode_key", "status"])


for key in pod_info.keys():
    print(f"Getting {key} pods...")
    lang_code = pod_info[key]["code"]
    pods = pod_info[key]["podcasts"]
    for full_name, info in pods.items():
        url, abbreviated_name, pod_dir = info
        pod_dir = Path(pod_dir)
        pod_dir.mkdir(parents=True, exist_ok=True)
        print(f"Checking if {full_name} is up to date...")
        entry = check_new_eps(url)
        if entry is None:
            continue
        enclosure_url = entry.enclosures[0].href
        episode_key = entry.get("id") or enclosure_url
        matching_rows = df[
            (df["podcast"] == full_name)
            & (df["episode_key"].astype(str) == str(episode_key))
            ]
        if not matching_rows.empty:
            status = str(matching_rows.iloc[-1]["status"])
        else:
            status = ""
        if status == "completed":
            print(f"Latest episode for {full_name} is already completed.")
            continue
        if status in {"downloaded", "transcribed"}:
            print(f"Latest episode for {full_name} is already {status}.")
            continue
        episode_key, date, filename = get_audio(
            entry,
            full_name,
            abbreviated_name,
            transcription_dir,
            lang_code,
        )
        df.loc[len(df)] = {
            "podcast": full_name,
            "filename": filename,
            "date": date,
            "episode_key": episode_key,
            "status": "downloaded",
        }
        df.to_csv(csv_path, index=False)


