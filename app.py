from __future__ import annotations

import hashlib
import html
import json
import os
import secrets
import shutil
import tempfile
from pathlib import Path
from typing import Any

import genanki
import streamlit as st
import streamlit.components.v1 as components

APP_DIR = Path(__file__).resolve().parent
PODS_ROOT = Path(os.environ.get("PODS_DIR", "pods")).expanduser().resolve()
STATIC_DIR = APP_DIR / "static"
MEDIA_DIR = STATIC_DIR / "episode_media"
AUDIO_SUFFIXES = {".mp3", ".m4a", ".wav", ".flac", ".ogg"}
LANG_DECKS = {
    "fr": "[FR] French::[FR] French vocabulary",
    "it": "[IT] Italian::[IT] Italian vocabulary",
    "de": "[DE] German::[DE] German vocabulary",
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

st.set_page_config(page_title="Podcast Anki Cards", page_icon="🎧", layout="wide")
transcript_component = components.declare_component(
    "podcast_transcript_player",
    path=str(APP_DIR / "transcript_component"),
)


def load_json(path: Path, fallback: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return fallback


def find_audio(podcast_dir: Path) -> Path | None:
    return next((p for p in sorted(podcast_dir.iterdir())
                 if p.is_file() and p.suffix.lower() in AUDIO_SUFFIXES), None)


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


def prepare_audio_asset(audio_path: Path) -> str:
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    stat = audio_path.stat()
    identity = hashlib.sha256(
        f"{audio_path.resolve()}:{stat.st_size}:{stat.st_mtime_ns}".encode("utf-8")
    ).hexdigest()[:16]
    filename = f"episode_{identity}{audio_path.suffix.lower()}"
    target = MEDIA_DIR / filename
    if not target.is_file():
        shutil.copy2(audio_path, target)
    # This app is intended for one local listener; keeping only the current asset
    # avoids duplicating every episode into the static directory over time.
    for stale in MEDIA_DIR.glob("episode_*.*"):
        if stale != target and stale.is_file():
            stale.unlink(missing_ok=True)
    return f"/app/static/episode_media/{filename}"


def package_bytes(podcast_dir: Path, language: str) -> bytes:
    if language not in LANG_DECKS:
        raise ValueError(f"Anki export is not configured for language code {language!r}.")
    selected_dir = podcast_dir / "cards" / "selected"
    selected_files = sorted(p for p in selected_dir.glob("*.txt") if p.is_file())
    if not selected_files:
        raise ValueError("Select at least one card first.")

    segments_dir = podcast_dir / "segs"
    media_files = [
        p for p in segments_dir.iterdir()
        if p.is_file() and p.suffix.lower() in AUDIO_SUFFIXES
    ] if segments_dir.is_dir() else []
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
        sound = segments_dir / audio_name
        if not sound.is_file():
            raise FileNotFoundError(f"Pronunciation clip missing for {word!r}: {sound.name}")
        styled_surface = f'<b><span style="color:green">{html.escape(surface)}</span></b>'
        sentence = sentence.replace(surface, styled_surface, 1)
        deck.add_note(genanki.Note(
            model=model,
            fields=[word, meaning, pos, gender, plural, regularity, conjugations,
                    f"[sound:{sound.name}]", "", sentence],
            tags=[date, podcast_dir.name.lower().replace(" ", "_")],
        ))

    package = genanki.Package(deck, media_files=media_files)
    package.models = [model]
    with tempfile.NamedTemporaryFile(suffix=".apkg", delete=False) as tmp:
        temp_path = Path(tmp.name)
    try:
        package.write_to_file(str(temp_path))
        return temp_path.read_bytes()
    finally:
        temp_path.unlink(missing_ok=True)


@st.cache_data(show_spinner=False)
def cached_package(path: str, language: str, podcast: str,
                   signature: tuple[tuple[str, int, int], ...]) -> bytes:
    return package_bytes(Path(path), language)


def package_signature(podcast_dir: Path, selected_names: set[str]) -> tuple[tuple[str, int, int], ...]:
    selected_dir = podcast_dir / "cards" / "selected"
    paths = [selected_dir / name for name in selected_names]
    segments_dir = podcast_dir / "segs"
    if segments_dir.is_dir():
        paths.extend(p for p in segments_dir.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_SUFFIXES)
    signature = []
    for path in sorted(paths):
        if path.is_file():
            stat = path.stat()
            signature.append((str(path), stat.st_size, stat.st_mtime_ns))
    return tuple(signature)


st.title("🎧 Podcast Anki Cards")
st.caption("Listen to the full episode, read its transcript, collect vocabulary, and download an Anki package.")

if not PODS_ROOT.is_dir():
    st.error(f"Podcast data folder not found: `{PODS_ROOT}`. Set `PODS_DIR` or put `pods` beside this app.")
    st.stop()

podcasts = []
for language_dir in sorted(p for p in PODS_ROOT.iterdir() if p.is_dir()):
    for podcast_dir in sorted(p for p in language_dir.iterdir() if p.is_dir()):
        if (podcast_dir / "cards").is_dir() or (podcast_dir / "segs" / "segments.json").is_file():
            podcasts.append((language_dir.name, podcast_dir))
if not podcasts:
    st.warning("No processed podcasts found.")
    st.stop()

labels = [f"{language.upper()} · {podcast.name}" for language, podcast in podcasts]
choice = st.selectbox("Podcast", range(len(podcasts)), format_func=lambda i: labels[i])
language, podcast_dir = podcasts[choice]
records = read_cards(podcast_dir)
selected_names, selected_token_front = sync_selected(podcast_dir, records)
manifest = load_json(podcast_dir / "segs" / "segments.json", [])
if not isinstance(manifest, list):
    manifest = []
source_audio = find_audio(podcast_dir)
if source_audio is None:
    st.error("No episode audio file found directly inside this podcast folder.")
    st.stop()
audio_url = prepare_audio_asset(source_audio)
served_audio = MEDIA_DIR / Path(audio_url).split("/")[-1]
st.write("Audio cache file exists:", served_audio.is_file())
st.write("Audio cache path:", served_audio)
st.markdown(f"[Open the audio URL directly]({audio_url})")

cards_by_audio: dict[str, list[dict[str, str]]] = {}
for record in records:
    cards_by_audio.setdefault(record["audio_file"], []).append(record)
segments_payload = []
for item in manifest:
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
    episode_title=podcast_dir.name,
    language=language,
    audio_url=audio_url,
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
            package = cached_package(str(podcast_dir), language, podcast_dir.name, signature)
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
