from __future__ import annotations

import html
import json
import os
import secrets
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
import requests as rq
from typing import Any
from urllib.parse import urlparse
from urllib.request import Request, urlopen

import feedparser
import genanki
from pydub import AudioSegment
import streamlit as st
import streamlit.components.v1 as components

APP_DIR = Path(__file__).resolve().parent
PODS_ROOT = Path(os.environ.get("PODS_DIR", str(APP_DIR / "pods"))).expanduser().resolve()
LANG_DECKS = {
    "fr": "[FR] French::[FR] French vocabulary",
    "it": "[IT] Italian::[IT] Italian vocabulary",
    "de": "[DE] German::[DE] German vocabulary",
    "zh": "[ZH] Chinese::[ZH] Chinese vocabulary"
}
ANKI_FIELDS = [
    {"name": name}
    for name in ["Word", "Meaning", "Word type", "Gender", "Plural", "Regularity",
                 "Conjugations", "Pronounciation", "Picture", "Sample sentence"]
]
ANKI_CSS = ".card { font-family: arial; font-size: 20px; text-align: center; color: black; background-color: white; }"
ANKI_TEMPLATES = [{
    "name": "Card 1",
    "qfmt": "<b>{{Word}}</b>",
    "afmt": """{{FrontSide}}<hr id=answer>
MEANING: <i>{{Meaning}}</i><br>
WORD TYPE: <i>{{Word type}}</i><br>
{{#Gender}}GENDER: <i>{{Gender}}</i><br>{{/Gender}}
{{#Plural}}PLURAL: <i>{{Plural}}</i><br>{{/Plural}}
{{#Regularity}}REGULARITY: <i>{{Regularity}}</i><br>{{/Regularity}}
{{#Conjugations}}CONJUGATION: <i>{{Conjugations}}</i><br>{{/Conjugations}}
<br><font size="2"><i>{{Sample sentence}}</i></font><br><br>
{{#Pronounciation}}{{Pronounciation}}{{/Pronounciation}}<br><font size="1">{{Tags}}</font>""",
}]

st.set_page_config(page_title="Podler", page_icon="🎧", layout="wide")
transcript_component = components.declare_component(
    "podcast_transcript_player",
    path=str(APP_DIR / "transcript_component"),
)


def load_json(path: Path, fallback: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return fallback


def get_feed_info(podcast_dir: Path) -> tuple[str, str] | None:
    """Find this podcast's RSS URL and abbreviation in the repository config."""
    pods_config = load_json(APP_DIR / "pods.json", {})
    if not isinstance(pods_config, dict):
        return None
    target_dir = podcast_dir.resolve()
    for language_info in pods_config.values():
        podcasts_config = language_info.get("podcasts", {}) if isinstance(language_info, dict) else {}
        if not isinstance(podcasts_config, dict):
            continue
        for podcast_info in podcasts_config.values():
            if not isinstance(podcast_info, (list, tuple)) or len(podcast_info) < 3:
                continue
            feed_url, abbreviation, configured_dir = podcast_info[:3]
            configured_path = Path(str(configured_dir)).expanduser()
            if not configured_path.is_absolute():
                configured_path = APP_DIR / configured_path
            # Match by resolved folder when possible, and by podcast abbreviation
            # for pods.json paths that point to the original local machine.
            if (configured_path.resolve() == target_dir
                    or str(abbreviation).casefold() == podcast_dir.name.casefold()):
                return str(feed_url), str(abbreviation)
    return None


@st.cache_data(ttl=900, show_spinner=False)
def latest_episode_from_feed(feed_url: str, expected_date: str) -> tuple[str, str] | None:
    """Return the enclosure URL for the feed item matching this episode's date."""
    parsed = feedparser.parse(feed_url)
    for entry in parsed.entries:
        published = entry.get("published_parsed") or entry.get("updated_parsed")
        entry_date = datetime(*published[:6]).strftime("%Y%m%d") if published else ""
        if expected_date and entry_date and entry_date != expected_date:
            continue
        enclosures = entry.get("enclosures", [])
        enclosure_url = next((item.get("href") for item in enclosures if item.get("href")), None)
        if enclosure_url:
            suffix = Path(urlparse(enclosure_url).path).suffix.lower() or ".mp3"
            return enclosure_url, suffix
    return None


def episode_source(podcast_dir: Path) -> tuple[str | None, str | None]:
    """Resolve the RSS enclosure URL for the episode represented by local text data."""
    records = read_cards(podcast_dir)
    expected_date = records[0]["date"].replace("::", "") if records else ""

    feed_info = get_feed_info(podcast_dir)
    if not feed_info:
        return None, None
    feed_url, abbreviation = feed_info
    try:
        feed_audio = latest_episode_from_feed(feed_url, expected_date)
    except Exception:
        print(f"No feed audio for {podcast_dir}")
        return None, None
    if feed_audio:
        audio_url, suffix = feed_audio
        filename = f"{expected_date}_{abbreviation}{suffix}" if expected_date else Path(urlparse(audio_url).path).name
        return audio_url, filename
    return None, None


def read_cards(podcast_dir: Path) -> list[dict[str, str]]:
    cards_dir = podcast_dir / "cards"
    records: list[dict[str, str]] = []

    def order(path: Path) -> tuple[int, str]:
        try:
            return int(path.name.split("_", 1)[0]), path.name
        except ValueError:
            return 2**31, path.name

    for path in sorted(cards_dir.glob("*.txt"), key=order):
        try:
            parts = path.read_text(encoding="utf-8").strip().split("\t")
        except OSError:
            continue
        if len(parts) not in (10, 11):
            continue
        word, meaning, pos, gender, plural, regularity, conjugations, audio_name, sentence, date = parts[:10]
        surface = parts[10] if len(parts) == 11 else word
        records.append({
            "filename": path.name,
            "word": word,
            "surface": surface,
            "meaning": meaning,
            "pos": pos,
            "gender": gender,
            "plural": plural,
            "regularity": regularity,
            "conjugations": conjugations,
            "audio_file": audio_name,
            "sentence": sentence,
            "date": date,
        })
    return records


def sync_selected(podcast_dir: Path, records: list[dict[str, str]]) -> tuple[set[str], set[str]]:
    selected_dir = podcast_dir / "cards" / "selected"
    selected_dir.mkdir(parents=True, exist_ok=True)
    record_by_name = {record["filename"]: record for record in records}
    selected: set[str] = set()
    token_front: set[str] = set()
    for path in selected_dir.glob("*.txt"):
        record = record_by_name.get(path.name)
        if not path.is_file() or record is None:
            continue
        source = podcast_dir / "cards" / path.name
        if not source.is_file():
            continue
        try:
            selected_parts = path.read_text(encoding="utf-8").strip().split("\t")
            use_token = (
                len(selected_parts) in (10, 11)
                and record["surface"] != record["word"]
                and selected_parts[0] == record["surface"]
            )
            source_parts = source.read_text(encoding="utf-8").strip().split("\t")
        except OSError:
            continue
        if len(source_parts) not in (10, 11):
            continue
        source_parts[0] = record["surface"] if use_token else record["word"]
        normalized = "\t".join(source_parts)
        if selected_parts != source_parts:
            path.write_text(normalized, encoding="utf-8")
        selected.add(path.name)
        if use_token:
            token_front.add(path.name)
    return selected, token_front


def write_selected(
    podcast_dir: Path,
    records: list[dict[str, str]],
    names: list[str],
    token_front_names: list[str] | None = None,
) -> set[str]:
    record_by_name = {record["filename"]: record for record in records}
    requested = set(names) & set(record_by_name)
    use_token = set(token_front_names or []) & requested
    selected_dir = podcast_dir / "cards" / "selected"
    selected_dir.mkdir(parents=True, exist_ok=True)
    existing = {p.name for p in selected_dir.glob("*.txt") if p.is_file()}
    for filename in existing - requested:
        (selected_dir / filename).unlink(missing_ok=True)
    for filename in requested:
        source = podcast_dir / "cards" / filename
        target = selected_dir / filename
        if not source.is_file():
            continue
        if filename not in use_token:
            shutil.copy2(source, target)
            continue
        fields = source.read_text(encoding="utf-8").strip().split("\t")
        if len(fields) not in (10, 11):
            continue
        fields[0] = record_by_name[filename]["surface"]
        target.write_text("\t".join(fields), encoding="utf-8")
    return requested


def package_bytes(podcast_dir: Path, language: str, source_audio: str) -> bytes:
    if language not in LANG_DECKS:
        raise ValueError(f"Anki export is not configured for language code {language!r}.")
    selected_dir = podcast_dir / "cards" / "selected"
    selected_files = sorted(p for p in selected_dir.glob("*.txt") if p.is_file())
    if not selected_files:
        raise ValueError("Select at least one card first.")

    segments_file = podcast_dir / "segments.json"
    manifest = load_json(segments_file, [])
    if not isinstance(manifest, list):
        manifest = []
    segment_by_name = {
        str(item.get("file", "")): item
        for item in manifest
        if isinstance(item, dict) and item.get("file")
    }

    # Generate every selected card's audio directly from its manifest timestamps.
    # No source audio or segment clip is read from the local podcast directory.
    selected_audio: dict[str, Path] = {}
    clips_to_make: list[tuple[str, float, float]] = []
    queued_names: set[str] = set()
    for card_path in selected_files:
        fields = card_path.read_text(encoding="utf-8").strip().split("\t")
        if len(fields) not in (10, 11):
            raise ValueError(f"Invalid card file format: {card_path.name}")
        audio_name = fields[7]
        if Path(audio_name).name != audio_name:
            raise ValueError(f"Invalid audio filename in {card_path.name}: {audio_name!r}")
        segment = segment_by_name.get(audio_name)
        if segment is None:
            raise FileNotFoundError(
                f"No clip named {audio_name!r} and no matching 'file' entry in segments.json."
            )
        if audio_name in queued_names:
            continue
        try:
            start = float(segment["start"])
            end = float(segment["end"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"Invalid timestamps for segment {audio_name!r}.") from exc
        if start < 0 or end <= start:
            raise ValueError(f"Invalid time range for segment {audio_name!r}: {start}–{end}.")
        clips_to_make.append((audio_name, start, end))
        queued_names.add(audio_name)

    with tempfile.TemporaryDirectory(prefix="podler_audio_") as work_dir:
        work_path = Path(work_dir)
        if clips_to_make:
            try:
                from pydub import AudioSegment
            except ImportError as exc:
                raise RuntimeError(
                    "Generating missing clips requires pydub and FFmpeg. "
                    "Ensure pydub and imageio-ffmpeg are in requirements.txt."
                ) from exc
            try:
                import imageio_ffmpeg
                AudioSegment.converter = imageio_ffmpeg.get_ffmpeg_exe()
            except ImportError:
                pass  # Fall back to a system FFmpeg installation.

            suffix = Path(urlparse(source_audio).path).suffix or ".mp3"
            episode_path = work_path / f"episode{suffix}"
            request = Request(source_audio, headers={"User-Agent": "Podler/1.0"})
            try:
                with urlopen(request, timeout=60) as response, episode_path.open("wb") as out:
                    shutil.copyfileobj(response, out)
            except Exception as exc:
                raise RuntimeError(f"Could not download episode audio: {exc}") from exc

            # The downloader applies silence removal to German episodes
            # before Whisper creates timestamps. Repeat it on this temporary
            # download so the manifest timestamps still line up.
            if language == "de":
                try:
                    from audio_desilencer import AudioProcessor
                except ImportError as exc:
                    raise RuntimeError(
                        "German clips require audio_desilencer to reproduce the preprocessing "
                        "used before transcription. Add it to requirements.txt."
                    ) from exc
                AudioProcessor(episode_path).process_audio(
                    threshold="auto",
                    min_silence_len=600,
                    target_silence_len=150,
                    output_format="mp3",
                    output_folder=work_path,
                )
                cleaned_path = work_path / f"{episode_path.stem}_non_silent.mp3"
                if not cleaned_path.is_file():
                    raise RuntimeError("German silence removal did not produce the expected audio file.")
                episode_path = cleaned_path

            try:
                episode = AudioSegment.from_file(str(episode_path))
            except Exception as exc:
                raise RuntimeError(
                    "Could not decode the episode audio. Check the URL and ensure FFmpeg is available."
                ) from exc
            for audio_name, start, end in clips_to_make:
                # Match the small padding used by transcripter.split_audio().
                # NHK timestamps are relative to an episode trimmed by 60 s in
                # downloader.py, so restore that offset against the RSS source.
                source_offset = (
                    60.0
                    if language == "zh"
                    and podcast_dir.name.casefold() == "nhk"
                    else 0.0
                )
                start_ms = max(0, int((start + source_offset) * 1000) - 150)
                end_ms = min(len(episode), int((end + source_offset) * 1000) + 500)
                clip = episode[start_ms:end_ms]
                if not len(clip):
                    raise ValueError(f"Timestamp range is outside the episode for {audio_name!r}.")
                generated_path = work_path / audio_name
                output_format = generated_path.suffix.lower().lstrip(".") or "mp3"
                try:
                    clip.export(str(generated_path), format=output_format)
                except Exception as exc:
                    raise RuntimeError(f"Could not encode clip {audio_name!r}: {exc}") from exc
                selected_audio[audio_name] = generated_path

        model = genanki.Model(
            1624306246154,
            "Basic language + conjugation",
            fields=ANKI_FIELDS,
            templates=ANKI_TEMPLATES,
            css=ANKI_CSS,
        )
        deck = genanki.Deck(secrets.randbelow((1 << 63) - 2) + 1, LANG_DECKS[language])

        for card_path in selected_files:
            fields = card_path.read_text(encoding="utf-8").strip().split("\t")
            if len(fields) not in (10, 11):
                raise ValueError(f"Invalid card file format: {card_path.name}")
            word, meaning, pos, gender, plural, regularity, conjugations, audio_name, sentence, date = fields[:10]
            surface = fields[10] if len(fields) == 11 else word
            sound = selected_audio.get(audio_name)
            if sound is None or not sound.is_file():
                raise FileNotFoundError(f"Pronunciation clip missing for {word!r}: {audio_name}")
            styled_surface = f'<b><span style="color:green">{html.escape(surface)}</span></b>'
            sentence = sentence.replace(surface, styled_surface, 1)
            deck.add_note(genanki.Note(
                model=model,
                fields=[word, meaning, pos, gender, plural, regularity, conjugations,
                        f"[sound:{sound.name}]", "", sentence],
                tags=[date, podcast_dir.name.lower().replace(" ", "_")],
            ))

        package = genanki.Package(deck, media_files=list(selected_audio.values()))
        package.models = [model]
        temp_path = work_path / "deck.apkg"
        package.write_to_file(str(temp_path))
        return temp_path.read_bytes()


@st.cache_data(show_spinner=False)
def cached_package(path: str, language: str, podcast: str, audio_source: str,
                   signature: tuple[tuple[str, int, int], ...]) -> bytes:
    return package_bytes(Path(path), language, audio_source)


def package_signature(podcast_dir: Path, selected_names: set[str]) -> tuple[tuple[str, int, int], ...]:
    selected_dir = podcast_dir / "cards" / "selected"
    paths = [selected_dir / name for name in selected_names]
    segments_file = podcast_dir / "segments.json"
    if segments_file.is_file():
        paths.append(segments_file)
    signature = []
    for path in sorted(paths):
        if path.is_file():
            stat = path.stat()
            signature.append((str(path), stat.st_size, stat.st_mtime_ns))
    return tuple(signature)


st.title("🎧 Podler")
st.caption("Play the pod, read the transcript, collect vocabulary, and download an Anki package.")

if not PODS_ROOT.is_dir():
    st.error(f"Podcast data folder not found: `{PODS_ROOT}`. Set `PODS_DIR` or put `pods` beside this app.")
    st.stop()

podcasts: list[tuple[str, Path, str, str]] = []
for language_dir in sorted(p for p in PODS_ROOT.iterdir() if p.is_dir()):
    for podcast_dir in sorted(p for p in language_dir.iterdir() if p.is_dir()):
        audio, audio_filename = episode_source(podcast_dir)
        segments_path = podcast_dir / "segments.json"
        if audio is not None and audio_filename and segments_path.is_file():
            podcasts.append((language_dir.name, podcast_dir, audio, audio_filename))
if not podcasts:
    st.warning("No processed podcasts with a matching RSS episode were found.")
    st.stop()

def podcast_label(index: int) -> str:
    language, podcast_dir, _, audio_filename = podcasts[index]
    date = Path(audio_filename).stem.split("_", 1)[0]
    return f"{language} · {podcast_dir.name} · {date}"

choice = st.selectbox("Podcast", range(len(podcasts)), format_func=podcast_label)
language, podcast_dir, source_audio, audio_filename = podcasts[choice]
records = read_cards(podcast_dir)
selected_names, selected_token_front = sync_selected(podcast_dir, records)
segments_file = load_json(podcast_dir / "segments.json", [])
if not isinstance(segments_file, list):
    segments_file = []
audio_formats = {
    ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".wav": "audio/wav",
    ".flac": "audio/flac", ".ogg": "audio/ogg",
}
audio_suffix = Path(audio_filename).suffix.lower()
if language == "zh" and podcast_dir.stem == "nhk":
    print(f"Removing first minute of {full_name_fn}...")
    source_audio_dl = rq.get(source_audio)
    with open('temp.mp3', 'wb') as f:
        f.write(source_audio_dl.content)
    source_audio_dl = AudioSegment.from_mp3("temp.mp3")
    sound_audio = source_audio_dl.content[60000:]
    sound_audio.export("temp.mp3", format="mp3")
    st.audio("temp.mp3", format=audio_formats.get(audio_suffix, "audio/mpeg"))
elif language == "zh" and podcast_dir.stem == "zaoan":
    source_audio_dl = rq.get(source_audio)
    with open('temp.mp3', 'wb') as f:
        f.write(source_audio_dl.content)
    source_audio_dl = AudioSegment.from_mp3("temp.mp3")
    source_audio = source_audio_dl.set_channels(1)
    sound_audio.export("temp.mp3", format="mp3")
    st.audio("temp.mp3", format=audio_formats.get(audio_suffix, "audio/mpeg"))
else:
	st.audio(str(source_audio), format=audio_formats.get(audio_suffix, "audio/mpeg"))

cards_by_audio: dict[str, list[dict[str, str]]] = {}
for record in records:
    cards_by_audio.setdefault(record["audio_file"], []).append(record)
segments_payload = []
for item in segments_file:
    audio_name = str(item.get("file", ""))
    text = str(item.get("text", "")).strip()
    if not text:
        continue
    segments_payload.append({
        "text": text,
        "start": float(item.get("start", 0) or 0),
        "end": float(item.get("end", 0) or 0),
        "cards": [
            {"filename": record["filename"], "word": record["word"],
             "surface": record["surface"], "meaning": record["meaning"],
             "pos": record["pos"], "gender": record["gender"]}
            for record in cards_by_audio.get(audio_name, [])
        ],
    })

actions_placeholder = st.empty()
component_value = transcript_component(
    episode_key=f"{language}:{podcast_dir.name}",
    language=language,
    segments=segments_payload,
    cards=[
        {"filename": record["filename"], "word": record["word"],
         "surface": record["surface"], "meaning": record["meaning"],
         "pos": record["pos"], "gender": record["gender"]}
        for record in records
    ],
    selected=sorted(selected_names),
    selected_token_front=sorted(selected_token_front),
    key=f"transcript:{language}:{podcast_dir.name}",
    default=None,
)

if isinstance(component_value, dict) and component_value.get("action") == "selection":
    nonce = component_value.get("nonce")
    if nonce and nonce != st.session_state.get("last_selection_nonce"):
        write_selected(
            podcast_dir,
            records,
            component_value.get("selected", []),
            component_value.get("selected_token_front", []),
        )
        st.session_state["last_selection_nonce"] = nonce
        st.rerun()

selected_names, selected_token_front = sync_selected(podcast_dir, records)
with actions_placeholder.container(border=True):
    col_count, col_clear, col_download = st.columns([1.2, 1.3, 2.2], vertical_alignment="center")
    col_count.metric("Selected cards", len(selected_names))
    if col_clear.button("Clear all selected", disabled=not selected_names, use_container_width=True):
        write_selected(podcast_dir, records, [])
        st.rerun()
    if selected_names and language in LANG_DECKS:
        signature = package_signature(podcast_dir, selected_names)
        try:
            package = cached_package(
                str(podcast_dir), language, podcast_dir.name, str(source_audio), signature
            )
            col_download.download_button(
                "Download Anki package",
                data=package,
                file_name=f"{podcast_dir.name.replace(' ', '_')}.apkg",
                mime="application/octet-stream",
                type="primary",
                use_container_width=True,
                key="download_package",
            )
        except Exception as exc:
            st.error(f"Could not prepare Anki package: {exc}")
    elif selected_names:
        col_download.info(f"Deck export is not configured for {language}.")
    else:
        col_download.caption("Long-press a word, then drag down or right to add it.")
