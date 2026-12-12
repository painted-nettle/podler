from __future__ import annotations

import html
import json
import os
import re
import secrets
import shutil
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import quote

import genanki
import streamlit as st

st.set_page_config(page_title="Podcast Anki Cards", page_icon="🎧", layout="wide")

AUDIO_SUFFIXES = {".mp3", ".m4a", ".wav", ".flac", ".ogg"}
LANG_DECKS = {
    "fr": "[FR] French::[FR] French vocabulary",
    "it": "[IT] Italian::[IT] Italian vocabulary",
    "de": "[DE] German::[DE] German vocabulary",
}
FIELDS = [
    {"name": name}
    for name in ["Word", "Meaning", "Word type", "Gender", "Plural", "Regularity",
                 "Conjugations", "Pronounciation", "Picture", "Sample sentence"]
]
CSS = ".card { font-family: arial; font-size: 20px; text-align: center; color: black; background-color: white; }"
TEMPLATES = [{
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


def load_json(path: Path, fallback: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return fallback


def card_records(podcast_dir: Path) -> list[dict[str, Any]]:
    cards_dir = podcast_dir / "cards"
    records = []
    for path in sorted(cards_dir.glob("*.txt")):
        try:
            parts = path.read_text(encoding="utf-8").strip().split("\t")
            if len(parts) != 10:
                continue
            word, meaning, pos, gender, plural, regularity, conjugations, audio_file, sentence, date = parts
            records.append({
                "path": path, "word": word, "meaning": meaning, "pos": pos, "gender": gender,
                "plural": plural, "regularity": regularity, "conjugations": conjugations,
                "audio_file": audio_file, "sentence": sentence, "date": date,
            })
        except OSError:
            continue
    return records


def find_audio(podcast_dir: Path) -> Path | None:
    return next((p for p in sorted(podcast_dir.iterdir())
                 if p.is_file() and p.suffix.lower() in AUDIO_SUFFIXES), None)


def sentence_word_spans(sentence: str, candidate_words: set[str]) -> list[tuple[str, str | None]]:
    # Keep punctuation and whitespace intact so the visible transcript remains readable.
    pieces = re.findall(r"\w+|[^\w]+", sentence, flags=re.UNICODE)
    spans = []
    for piece in pieces:
        key = piece.casefold()
        spans.append((piece, key if key in candidate_words else None))
    return spans


def signature_for_files(paths: list[Path]) -> tuple[tuple[str, int, int], ...]:
    signature = []
    for path in sorted(paths):
        stat = path.stat()
        signature.append((str(path), stat.st_size, stat.st_mtime_ns))
    return tuple(signature)


def add_selection(record: dict[str, Any], selected_dir: Path) -> None:
    selected_dir.mkdir(parents=True, exist_ok=True)
    target = selected_dir / record["path"].name
    if not target.exists():
        shutil.copy2(record["path"], target)


def make_package(podcast_dir: Path, language_code: str, podcast_title: str) -> bytes:
    selected_dir = podcast_dir / "cards" / "selected"
    selected_files = sorted(p for p in selected_dir.glob("*.txt") if p.is_file())
    if not selected_files:
        raise ValueError("Select at least one word before creating an Anki package.")
    if language_code not in LANG_DECKS:
        raise ValueError(f"Anki deck naming is not configured for language code {language_code!r}.")

    seg_dir = podcast_dir / "segs"
    media_files = [p for p in seg_dir.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_SUFFIXES]
    model = genanki.Model(
        int.from_bytes(b"langcard01", "big"), "Basic language + conjugation",
        fields=FIELDS, templates=TEMPLATES, css=CSS,
    )
    deck = genanki.Deck(secrets.randbelow((1 << 62) - 1) + 1, LANG_DECKS[language_code])
    for path in selected_files:
        parts = path.read_text(encoding="utf-8").strip().split("\t")
        if len(parts) != 10:
            raise ValueError(f"Card file has {len(parts)} fields instead of 10: {path.name}")
        word, meaning, pos, gender, plural, regularity, conjugations, audio_filename, sentence, date = parts
        sound = seg_dir / audio_filename
        if not sound.is_file():
            raise FileNotFoundError(f"Audio clip for {word!r} is missing: {sound.name}")
        styled_word = f'<b><span style="color:green">{html.escape(word)}</span></b>'
        sentence = sentence.replace(word, styled_word, 1)
        note = genanki.Note(
            model=model,
            fields=[word, meaning, pos, gender, plural, regularity, conjugations,
                    f"[sound:{sound.name}]", "", sentence],
            tags=[date, podcast_title.lower().replace(" ", "_")],
        )
        deck.add_note(note)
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
def cached_package(podcast_path: str, language_code: str, podcast_title: str,
                   signature: tuple[tuple[str, int, int], ...]) -> bytes:
    # signature invalidates the cached package when a selected card or audio clip changes.
    return make_package(Path(podcast_path), language_code, podcast_title)


st.title("🎧 Podcast Anki Cards")
st.caption("Listen to the episode, read its transcript, select vocabulary, and download an Anki package.")
with st.sidebar:
    st.header("Podcast library")
    default_root = os.environ.get("PODS_DIR", "pods")
    pods_root = Path(st.text_input("Podcast data folder", value=default_root)).expanduser()
    st.caption("Point this to the `pods` folder created by your preprocessing scripts.")

if not pods_root.is_dir():
    st.info(f"Can't find `{pods_root}`. Put your processed podcast folders there, or change the folder path in the sidebar.")
    st.markdown("Expected structure: `pods/<language>/<podcast>/segs/segments.json` and `cards/*.txt`.")
    st.stop()

podcasts = []
for language_dir in sorted(p for p in pods_root.iterdir() if p.is_dir()):
    for podcast_dir in sorted(p for p in language_dir.iterdir() if p.is_dir()):
        if (podcast_dir / "cards").is_dir() or (podcast_dir / "segs" / "segments.json").is_file():
            podcasts.append((language_dir.name, podcast_dir))
if not podcasts:
    st.warning("No processed podcasts found.")
    st.stop()

labels = [f"{code.upper()} · {pod.name}" for code, pod in podcasts]
pod_query = st.query_params.get("pod", "")
query_choice = next((i for i, (code, pod) in enumerate(podcasts)
                     if f"{code}/{pod.name}" == pod_query), 0)
choice = st.selectbox("Choose a podcast", range(len(podcasts)), index=query_choice,
                      format_func=lambda i: labels[i])
lang_code, podcast_dir = podcasts[choice]
records = card_records(podcast_dir)
selected_dir = podcast_dir / "cards" / "selected"
selected_dir.mkdir(parents=True, exist_ok=True)
selected_names = {p.name for p in selected_dir.glob("*.txt") if p.is_file()}

segments = load_json(podcast_dir / "segs" / "segments.json", [])
if not isinstance(segments, list):
    segments = []
source_audio = find_audio(podcast_dir)

# Map candidate cards onto their transcript sentence. The audio clips are not played separately.
by_audio: dict[str, list[dict[str, Any]]] = {}
for record in records:
    by_audio.setdefault(record["audio_file"], []).append(record)

with st.sidebar:
    st.divider()
    st.metric("Selected cards", len(selected_names))
    st.caption("Selections are saved beside the podcast in `cards/selected/`.")
    if st.button("Clear this podcast's selection", disabled=not selected_names):
        for path in selected_dir.glob("*.txt"):
            if path.is_file():
                path.unlink()
        st.rerun()

if source_audio:
    st.audio(source_audio.read_bytes(), format=f"audio/{source_audio.suffix.lstrip('.').replace('m4a', 'mp4')}")

selected_paths = sorted(p for p in selected_dir.glob("*.txt") if p.is_file())
selected_names = {p.name for p in selected_paths}
st.subheader("Anki cards")
st.write(f"**{len(selected_paths)} selected**")
if selected_paths:
    try:
        seg_dir = podcast_dir / "segs"
        media_files = [p for p in seg_dir.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_SUFFIXES]
        package_signature = signature_for_files(selected_paths + media_files)
        apkg = cached_package(str(podcast_dir), lang_code, podcast_dir.name, package_signature)
        st.download_button(
            "Download Anki package (.apkg)",
            data=apkg,
            file_name=f"{podcast_dir.name.replace(' ', '_')}.apkg",
            mime="application/octet-stream",
            type="primary",
            use_container_width=True,
            key="download_apkg",
        )
        st.caption("Tap the button to save the package on this device, then open it with Anki.")
    except Exception as exc:
        st.error(f"Could not prepare the package: {exc}")
else:
    st.info("Select a word in the transcript to make the Anki download available.")

active_filename = st.query_params.get("card", "")
active_record = next((r for r in records if r["path"].name == active_filename), None)
if active_record:
    st.markdown("### Selected word")
    st.markdown(f"**{active_record['word']}** — {active_record['meaning']}  \n{active_record['pos']}" +
                (f" · {active_record['gender']}" if active_record["gender"] else ""))
    is_selected = active_record["path"].name in selected_names
    if st.button("Remove from selected" if is_selected else "Add to selected",
                 key=f"toggle:{podcast_dir.name}:{active_record['path'].name}",
                 use_container_width=True):
        if is_selected:
            (selected_dir / active_record["path"].name).unlink(missing_ok=True)
        else:
            add_selection(active_record, selected_dir)
        st.rerun()

if not segments:
    st.warning("No segment manifest found. Run `transcripter.py` first to create `segs/segments.json`.")
else:
    st.markdown("### Transcript")
    st.caption("Vocabulary words are clickable. Select a word to see its meaning, then add or remove its card.")
    transcript_parts = []
    linked_names: set[str] = set()
    podcast_query = quote(f"{lang_code}/{podcast_dir.name}", safe="")
    for segment in segments:
        audio_name = segment.get("file", "")
        text = str(segment.get("text", "")).strip()
        if not text:
            continue
        matches = by_audio.get(audio_name, [])
        word_map: dict[str, list[dict[str, Any]]] = {}
        for record in matches:
            word_map.setdefault(record["word"].casefold(), []).append(record)
        markup = []
        for piece, key in sentence_word_spans(text, set(word_map)):
            escaped = html.escape(piece)
            if key and word_map.get(key):
                record = word_map[key][0]
                linked_names.add(record["path"].name)
                filename = quote(record["path"].name, safe="")
                href = f"?pod={podcast_query}&card={filename}"
                color = "#15803d" if record["path"].name in selected_names else "#1d4ed8"
                markup.append(f'<a href="{href}" style="color:{color};text-decoration:underline;text-underline-offset:3px">{escaped}</a>')
            else:
                markup.append(escaped)
        transcript_parts.append("".join(markup))
    st.markdown(
        '<div style="font-size:1.15rem;line-height:2.1;overflow-wrap:anywhere">' +
        ("" if lang_code == "zh" else " ").join(transcript_parts) + "</div>",
        unsafe_allow_html=True,
    )

unlinked_records = [r for r in records if r["path"].name not in linked_names]
if unlinked_records:
    with st.expander(f"Other cards whose lemma is not written exactly in the transcript ({len(unlinked_records)})"):
        for record in unlinked_records:
            filename = quote(record["path"].name, safe="")
            href = f"?pod={podcast_query}&card={filename}"
            st.markdown(f'<a href="{href}">{html.escape(record["word"])}</a> — {html.escape(record["meaning"])}',
                        unsafe_allow_html=True)
