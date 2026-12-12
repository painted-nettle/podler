from __future__ import annotations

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

st.set_page_config(page_title="Podcast Anki Cards", page_icon="🎧", layout="wide")
transcript_component = components.declare_component(
    "podcast_transcript",
    path=str(Path(__file__).parent / "transcript_component"),
)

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
    def card_order(path: Path) -> tuple[int, str]:
        try:
            return int(path.name.split("_", 1)[0]), path.name
        except ValueError:
            return 2**31, path.name

    for path in sorted(cards_dir.glob("*.txt"), key=card_order):
        try:
            parts = path.read_text(encoding="utf-8").strip().split("\t")
            if len(parts) not in (10, 11):
                continue
            word, meaning, pos, gender, plural, regularity, conjugations, audio_file, sentence, date = parts[:10]
            surface = parts[10] if len(parts) == 11 else word
            records.append({
                "path": path, "word": word, "meaning": meaning, "pos": pos, "gender": gender,
                "plural": plural, "regularity": regularity, "conjugations": conjugations,
                "audio_file": audio_file, "sentence": sentence, "date": date, "surface": surface,
            })
        except OSError:
            continue
    return records


def find_audio(podcast_dir: Path) -> Path | None:
    return next((p for p in sorted(podcast_dir.iterdir())
                 if p.is_file() and p.suffix.lower() in AUDIO_SUFFIXES), None)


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
        1624306246154, "Basic language + conjugation",
        fields=FIELDS, templates=TEMPLATES, css=CSS,
    )
    deck = genanki.Deck(secrets.randbelow((1 << 62) - 1) + 1, LANG_DECKS[language_code])
    for path in selected_files:
        parts = path.read_text(encoding="utf-8").strip().split("\t")
        if len(parts) not in (10, 11):
            raise ValueError(f"Card file has {len(parts)} fields instead of 10 or 11: {path.name}")
        word, meaning, pos, gender, plural, regularity, conjugations, audio_filename, sentence, date = parts[:10]
        surface = parts[10] if len(parts) == 11 else word
        sound = seg_dir / audio_filename
        if not sound.is_file():
            raise FileNotFoundError(f"Audio clip for {word!r} is missing: {sound.name}")
        styled_word = f'<b><span style="color:green">{html.escape(surface)}</span></b>'
        sentence = sentence.replace(surface, styled_word, 1)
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
# Keep the selected copies current when card_builder.py has regenerated their source files.
for selected_file in selected_dir.glob("*.txt"):
    source_file = podcast_dir / "cards" / selected_file.name
    if source_file.is_file() and source_file.read_bytes() != selected_file.read_bytes():
        shutil.copy2(source_file, selected_file)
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

if not segments:
    st.warning("No segment manifest found. Run `transcripter.py` first to create `segs/segments.json`.")
else:
    st.markdown("### Transcript")
    st.caption("Tap a marked word to inspect it. Word taps do not reload the page; save staged card changes when you are ready.")
    card_payload = []
    records_by_audio: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        card_payload.append({
            "filename": record["path"].name,
            "word": record["word"],
            "surface": record["surface"],
            "meaning": record["meaning"],
            "pos": record["pos"],
            "gender": record["gender"],
        })
        records_by_audio.setdefault(record["audio_file"], []).append(record)

    transcript_payload = []
    for segment in segments:
        audio_name = segment.get("file", "")
        text = str(segment.get("text", "")).strip()
        if not text:
            continue
        transcript_payload.append({
            "text": text,
            "cards": [
                {"filename": record["path"].name, "word": record["word"],
                 "surface": record["surface"], "meaning": record["meaning"],
                 "pos": record["pos"], "gender": record["gender"]}
                for record in records_by_audio.get(audio_name, [])
            ],
        })

    component_event = transcript_component(
        segments=transcript_payload,
        cards=card_payload,
        selected=sorted(selected_names),
        language=lang_code,
        key=f"transcript:{lang_code}:{podcast_dir.name}",
        default=None,
    )
    if isinstance(component_event, dict) and component_event.get("action") == "save":
        nonce = component_event.get("nonce")
        if nonce and nonce != st.session_state.get("last_selection_nonce"):
            valid_names = {record["path"].name for record in records}
            requested = set(component_event.get("selected", [])) & valid_names
            currently_selected = {p.name for p in selected_dir.glob("*.txt") if p.is_file()}
            for filename in currently_selected - requested:
                (selected_dir / filename).unlink(missing_ok=True)
            record_by_name = {record["path"].name: record for record in records}
            for filename in requested - currently_selected:
                add_selection(record_by_name[filename], selected_dir)
            st.session_state["last_selection_nonce"] = nonce
            st.rerun()
