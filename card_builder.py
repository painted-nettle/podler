from datetime import datetime
import json
from pathlib import Path

from mlconjug3 import Conjugator
import pluralizefr
import spacy
from ollama import chat
import pandas as pd
import sqlite3
from tqdm import tqdm


def build_word_segment_pairs(manifest_fn, stops_fn, nlp_fn):
    pairs = []
    token_id = 0

    segments = json.loads(manifest_fn.read_text(encoding="utf-8"))

    for segment in tqdm(segments, position=1, desc="Processing segments...", leave=False):
        context = segment["text"].strip()
        audio_filename = segment["file"]
        doc = nlp_fn(context)

        for token in doc:
            token_id += 1

            if token.text.isalpha() and token.text.casefold() not in stops_fn:
                genders = token.morph.get("Gender")
                gender = genders[0].lower()[0] if genders else ""

                pairs.append([
                    audio_filename,
                    gender,
                    token.lemma_,
                    token.text,
                    token.pos_,
                    context,
                    token_id,
                ])

    return pairs


def translate_cached(word, context, word_class, source_lang, target_lang):
    row = cache.execute(
        """
        SELECT translation FROM translations
        WHERE word = ? AND context = ? AND word_class = ? AND source_lang = ? AND target_lang = ?
        """,
        (word, context, word_class, source_lang, target_lang),
    ).fetchone()

    if row:
        return row[0]

    translation_fn = translate(word, context, word_class, source_lang, target_lang)

    cache.execute(
        """
        INSERT OR REPLACE INTO translations
        (word, context, word_class, source_lang, target_lang, translation)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (word, context, word_class, source_lang, target_lang, translation_fn),
    )
    cache.commit()
    return translation_fn


def translate(lemma_fn, sentence_fn, pos_fn, source_fn, target_fn) -> str:
    response = chat(
        model="gemma3:4b",
        messages=[
            {
                "role": "system",
                "content": (
                    f"You are an expert {source_fn}-to-{target_fn} translator. "
                    "Translate only the specified word, using the "
                    "sentence to determine its contextual meaning. "
                    "Return only the single word. Nothing else. No explanations."
                )
            },
            {
                "role": "user",
                "content": (
                    f"Word: {lemma_fn}\n"
                    f"Class: {pos_fn}\n"
                    f"Sentence: {sentence_fn}"
                )
            }
        ],
        options={
            "temperature": 0,
            "num_predict": 32,
            "num_ctx": 2048,
        },
        think=False,
    )

    if pos_fn != "proper noun":
        return response.message.content.strip().lower()
    else:
        return response.message.content.strip()


def build_card(code_fn, cards_dir_fn, conjugator_fn, audio_filename_fn, gender_fn, lemma_fn, surface_fn, pos_fn,
               sentence_fn, translation_fn, irreg_verbs_fn, date_fn, token_id_fn):
    plural = pluralizefr.pluralize(lemma_fn) if pos_fn == "noun" and code_fn != "zh" else ""
    regularity = "irreg" if lemma_fn in irreg_verbs_fn else ""
    if pos_fn == "verb":
        try:
            conjugations = conjugator_fn.conjugate(lemma_fn)
            result = conjugations["Indicatif"]["Présent"]
            conjugations = ", ".join([i for i in result.values()])
        except TypeError:
            conjugations = ""
    else:
        conjugations = ""
    card = (
        lemma_fn,
        translation_fn,
        pos_fn,
        gender_fn,
        plural,
        regularity,
        conjugations,
        audio_filename_fn,
        sentence_fn,
        date_fn,
        surface_fn
    )

    audio_id = Path(audio_filename_fn).stem.split("_", 1)[0]

    with open(cards_dir_fn / f"{token_id_fn}_{audio_id}_{lemma_fn}.txt", 'w', encoding="utf-8") as f:
        line = "\t".join(card)
        f.write(line)


audio_extensions = {
    ".mp3",
    ".m4a",
    ".wav",
    ".flac",
    ".ogg"
}

spacy_models = {
    "zh": ["Chinese", "zh_core_web_trf"],
    "fr": ["French", "fr_dep_news_trf"],
    "it": ["Italian", "it_core_news_lg"],
    "de": ["German", "de_dep_news_trf"]
}

pos_dict = {
    "ADJ": "adjective",
    "ADP": "adposition",
    "ADV": "adverb",
    "AUX": "auxiliary",
    "CONJ": "conjunction",
    "CCONJ": "coordinating conjunction",
    "DET": "determiner",
    "INTJ": "interjection",
    "NOUN": "noun",
    "NUM": "numeral",
    "PART": "particle",
    "PRON": "pronoun",
    "PROPN": "proper noun",
    "PUNCT": "punctuation",
    "SCONJ": "subordinating conjunction",
    "SYM": "symbol",
    "VERB": "verb",
    "X": "other",
    "SPACE": "space"
}

cache = sqlite3.connect("translations.sqlite")
cache.execute("""
    CREATE TABLE IF NOT EXISTS translations (
        word TEXT NOT NULL,
        context TEXT NOT NULL,
        word_class TEXT NOT NULL,
        source_lang TEXT NOT NULL,
        target_lang TEXT NOT NULL,
        translation TEXT NOT NULL,
        PRIMARY KEY (word, context, word_class, source_lang, target_lang)
    )
""")
cache.commit()


date = datetime.today().strftime("%Y::%m::%d")
lang_codes = [l for l in Path("pods").glob("*") if l.is_dir() and "for_transcription" not in l.stem]
to_process = list(lang_codes)
conjugator = Conjugator()
for code in lang_codes:
    if not code.stem == "zh":
        print(f"Processing {code}...")
        irreg_verbs = pd.read_csv(f'linguistic_resources/{code.stem}_irregular_verbs.csv')
        irreg_verbs = set(irreg_verbs["verb"])
        stops = pd.read_csv(f'linguistic_resources/{code.stem}_stops.csv', sep=";")
        stops = set(stops["token"])
        lang = spacy_models[code.stem][0]
        nlp = spacy.load(spacy_models[code.stem][1])
        pods = [p for p in code.glob("*") if p.is_dir()]
        for p in pods:
            cards_dir = p / "cards"
            cards_dir.mkdir(parents=True, exist_ok=True)
            try:
                ep = next((f for f in p.glob("*") if f.is_file() and f.suffix.lower() in audio_extensions))
            except StopIteration:
                continue
            manifest_fn = p / "segs" / "segments.json"
            word_segment_pairs = build_word_segment_pairs(manifest_fn, stops, nlp)

            for pair in tqdm(word_segment_pairs, position=0, desc=f"Building word-segment pairs for {p.stem}"):
                audio_filename, gender, lemma, surface, pos_tag, context, token_id = pair
                translation = translate_cached(lemma, context, pos_tag, lang, "English")
                pos = pos_dict.get(pos_tag, "other")

                build_card(
                    code.stem,
                    cards_dir,
                    conjugator,
                    audio_filename,
                    gender,
                    lemma,
                    surface,
                    pos,
                    context,
                    translation,
                    irreg_verbs,
                    date,
                    token_id,
                )


            selected_dir = cards_dir / "selected"
            selected_dir.mkdir(parents=True, exist_ok=True)

