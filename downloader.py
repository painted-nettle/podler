import certifi
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
from urllib.parse import urlparse

from audio_desilencer import AudioProcessor
import feedparser as fp
import pinyin
import requests as rq

os.environ.setdefault("SSL_CERT_FILE", certifi.where())


def remove_silences(audio_fn):
    processor = AudioProcessor(audio_fn)

    result = processor.process_audio(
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
    print(result_mp3)
    result_mp3.rename(audio_fn)
    Path(audio_fn.parent / f"{audio_fn.stem}_silent.mp3").unlink()


def get_audio(iso_639_code_fn, pod_fn, first_word_fn, url_fn):
    print(f'Getting pod for {pod_fn}...')
    result = fp.parse(url_fn)
    if not result.entries:
        raise ValueError(f"No entries in RSS for {url_fn}")
    entry = result.entries[0]
    if not entry.enclosures:
        raise ValueError(f"No enclosures found in {url_fn}")
    url = entry.enclosures[0].href
    extension = Path(urlparse(url).path).suffix.lower()
    date_parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if date_parsed:
        date = datetime(*date_parsed[:6]).strftime("%Y%m%d")
    else:
        date = "unknown"
    output_dir = Path("pods") / iso_639_code_fn / first_word_fn
    latest_date = datetime.strptime([f.stem for f in output_dir.glob("*.mp3")][0].split("_")[0], "%Y%m%d")
    if datetime.strptime(date, "%Y%m%d") > latest_date:
        shutil.rmtree(output_dir, ignore_errors=True)
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / f"{date}_{pod_fn}{extension}"
        temp_path = output_path.with_suffix(".part")
        try:
            with rq.get(url, stream=True, timeout=(10, 60)) as response:
                response.raise_for_status()

                with temp_path.open("wb") as f:
                    for chunk in response.iter_content(chunk_size=65536):
                        if chunk:
                            f.write(chunk)

            temp_path.replace(output_path)

        finally:
            temp_path.unlink(missing_ok=True)
        if iso_639_code_fn == "de":
            remove_silences(pod)
    else:
        print(f"No new episodes for {pod_fn}. Skipping...")


with open("pods.json", "r", encoding="utf-8") as file:
    langs_and_pods = json.load(file)

for lang in langs_and_pods.keys():
    iso_639_code = langs_and_pods[lang]["code"]
    pods = langs_and_pods[lang]["podcasts"]
    for pod, url in pods.items():
        first_word = pinyin.get(pod, format="strip", delimiter="")
        first_word = re.split(r"[\s，。！？、：；]+", first_word)[0].lower()
        try:
            get_audio(iso_639_code, pod, first_word, url)
        except (rq.RequestException, ValueError, IndexError, AttributeError) as e:
            print(f"Failed to download {pod}: {e}")
