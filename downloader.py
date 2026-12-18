import pathlib

import certifi
from datetime import datetime
import json
import os
from pathlib import Path
import time
from urllib.parse import urlparse

import feedparser.util
from audio_desilencer import AudioProcessor
import feedparser as fp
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


def check_new_eps(url_fn: str, pod_dir_fn: pathlib.PosixPath) -> feedparser.util.FeedParserDict:
    parsed_result = fp.parse(url_fn)
    if not parsed_result.entries:
        print(f"No entries in RSS for {url_fn}")
        return ""
    feed_entry = parsed_result.entries[0]
    if not feed_entry.enclosures:
        print(f"No enclosures found in {url_fn}")
        return ""
    latest_feed_date = (
            feed_entry.get("published_parsed")
            or feed_entry.get("updated_parsed")
    )
    latest_feed_date = (
        datetime(*latest_feed_date[:6]).date()
        if latest_feed_date
        else None
    )
    existing_dates = []
    for audio_file in [p for p in pod_dir_fn.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_EXTENSIONS]:
        date_part = audio_file.stem.split("_", 1)[0]
        try:
            existing_dates.append(datetime.strptime(date_part, "%Y%m%d").date())
        except ValueError:
            continue
    latest_existing_date = max(existing_dates, default=None)
    needs_download = (
            latest_feed_date is None
            or latest_existing_date is None
            or latest_feed_date > latest_existing_date
    )
    if not needs_download:
        return ""
    else:
        return parsed_result


def get_audio(rss_result_fn, full_name_fn, abbreviated_name_fn, transcription_dir_fn, lang_code_fn):
    rss_result_fn = rss_result_fn.entries[0]
    latest_feed_date = (
            rss_result_fn.get("published_parsed")
            or rss_result_fn.get("updated_parsed")
    )
    latest_feed_date = time.strftime("%Y%m%d", latest_feed_date)

    rss_result_fn = rss_result_fn.enclosures[0].href

    extension = Path(urlparse(rss_result_fn).path).suffix.lower() or ".mp3"
    output_path = transcription_dir_fn / f"{latest_feed_date}_{abbreviated_name_fn}{extension}"
    if output_path.exists():
        print(f"Latest episode for {full_name_fn} already downloaded and ready for transcription.")
        return
    else:
        print(f"New episode for {full_name} found. Downloading...")
    temp_path = output_path.with_suffix(".part")

    try:
        with rq.get(rss_result_fn, stream=True, timeout=(10, 60)) as response:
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


AUDIO_EXTENSIONS = {".mp3", ".m4a", ".wav", ".flac", ".ogg"}
with open("pods.json", "r", encoding="utf-8") as file:
    pod_info = json.load(file)
transcription_dir = Path("pods/for_transcription")
transcription_dir.mkdir(parents=True, exist_ok=True)

for key in pod_info.keys():
    print(f"Getting {key} pods...")
    lang_code = pod_info[key]["code"]
    pods = pod_info[key]["podcasts"]
    for full_name, info in pods.items():
        url, abbreviated_name, pod_dir = info
        pod_dir = Path(pod_dir)
        pod_dir.mkdir(parents=True, exist_ok=True)
        print(f"Checking if {full_name} is up to date...")
        rss_result = check_new_eps(url, pod_dir)
        if rss_result:
            get_audio(rss_result, full_name, abbreviated_name, transcription_dir, lang_code)
        else:
            print(f"No newer-dated episode for {full_name}. Skipping...")

