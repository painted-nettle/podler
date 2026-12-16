import certifi
from datetime import datetime
import json
import os
from pathlib import Path
import re
from urllib.parse import urlparse

from audio_desilencer import AudioProcessor
import feedparser as fp
import pinyin
import requests as rq

os.environ.setdefault("SSL_CERT_FILE", certifi.where())

audio_extensions = {".mp3", ".m4a", ".wav", ".flac", ".ogg"}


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


def get_audio(iso_639_code_fn, pod_fn, first_word_fn, url_fn, transcription_dir_fn):
    print(f'Getting pod for {pod_fn}...')
    parsed_result = fp.parse(url_fn)
    if not parsed_result.entries:
        raise ValueError(f"No entries in RSS for {url_fn}")
    feed_entry = parsed_result.entries[0]
    if not feed_entry.enclosures:
        raise ValueError(f"No enclosures found in {url_fn}")
    feed_url = feed_entry.enclosures[0].href
    latest_feed_date = (
            feed_entry.get("published_parsed")
            or feed_entry.get("updated_parsed")
    )
    latest_feed_date = (
        datetime(*latest_feed_date[:6]).date()
        if latest_feed_date
        else None
    )

    final_dir = Path("pods") / iso_639_code_fn / first_word_fn
    final_dir.mkdir(parents=True, exist_ok=True)

    existing_dates = []
    for audio_file in final_dir.iterdir():
        if not audio_file.is_file() or audio_file.suffix.lower() not in audio_extensions:
            continue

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
        print(f"No newer-dated episode for {pod_fn}. Skipping...")
        return

    extension = Path(urlparse(feed_url).path).suffix.lower() or ".mp3"
    date_text = latest_feed_date.strftime("%Y%m%d") if latest_feed_date else "unknown"
    output_path = transcription_dir_fn / f"{iso_639_code_fn}_{date_text}_{pod_fn}{extension}"
    temp_path = output_path.with_suffix(".part")

    try:
        with rq.get(feed_url, stream=True, timeout=(10, 60)) as response:
            response.raise_for_status()

            with temp_path.open("wb") as f:
                for chunk in response.iter_content(chunk_size=65536):
                    if chunk:
                        f.write(chunk)

        temp_path.replace(output_path)

    finally:
        temp_path.unlink(missing_ok=True)
    if iso_639_code_fn == "de":
        remove_silences(output_path)


with open("pods.json", "r", encoding="utf-8") as file:
    langs_and_pods = json.load(file)

transcription_dir = Path("pods/for_transcription")
transcription_dir.mkdir(exist_ok=True)

for lang in langs_and_pods.keys():
    iso_639_code = langs_and_pods[lang]["code"]
    pods = langs_and_pods[lang]["podcasts"]
    for pod, url in pods.items():
        first_word = pinyin.get(pod, format="strip", delimiter="")
        first_word = re.split(r"[\s，。！？、：；]+", first_word)[0].lower()
        try:
            get_audio(iso_639_code, pod, first_word, url, transcription_dir)
        except (rq.RequestException, ValueError, IndexError, AttributeError) as e:
            print(f"Failed to download {pod}: {e}")
