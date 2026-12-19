import shutil
import json
from pathlib import Path

import ablaut
from hanziconv import HanziConv
from mlconjug3 import Conjugator
import pluralizefr
import spacy
import pandas as pd
from tqdm import tqdm


def build_word_segment_pairs(segments_file_fn, nlp_fn, i_fn):
    pairs = []
    token_id = 0

    segments = json.loads(segments_file_fn.read_text(encoding="utf-8"))

    for segment in tqdm(segments, desc=f"Building word-segment pairs for {i_fn}...", leave=False):
        context = segment["text"].strip()
        audio_filename = segment["file"]
        doc = nlp_fn(context)

        for token in doc:
            token_id += 1
            surface = token.text.strip()
            lemma = (token.lemma_ or "").strip() or surface

            if surface.isalpha():
                genders = token.morph.get("Gender")
                gender = genders[0].lower()[0] if genders else ""

                pairs.append([
                    audio_filename,
                    gender,
                    lemma,
                    surface,
                    token.pos_,
                    context,
                    token_id,
                ])

    return pairs


def find_translations(df, word):
    required = {"word", "translation"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(
            f"Expected columns {sorted(required)}; "
            f"found {df.columns.tolist()}"
        )

    matches = df.loc[df["word"].astype(str).eq(str(word)), "translation"].dropna()
    return "; ".join(matches.astype(str))


def translate_cached(dict_df_fn, word):
    translation_fn = find_translations(dict_df_fn, word)
    if translation_fn:
        return translation_fn

    return word


def build_card(code_fn, cards_dir_fn, conjugator_fn, audio_filename_fn, gender_fn, lemma_fn, surface_fn, pos_fn,
               sentence_fn, translation_fn, irreg_verbs_fn, date_fn, token_id_fn):
    plural = pluralizefr.pluralize(lemma_fn) if pos_fn == "noun" and code_fn != "zh" else ""
    regularity = "irreg" if lemma_fn in irreg_verbs_fn and code_fn != "zh" else ""
    if pos_fn == "verb" and code_fn != "zh":
        try:
            if code_fn == "fr":
                conjugations = conjugator_fn.conjugate(lemma_fn)
                result = conjugations["Indicatif"]["Présent"]
                conjugations = ", ".join([i for i in result.values()])
            elif code_fn == "it":
                conjugations = conjugator_fn.conjugate(lemma_fn)
                result = conjugations["Indicativo"]["Indicativo presente"]
                conjugations = ", ".join([i for i in result.values()])
            elif code_fn == "de":
                result = ablaut.conjugate(lemma_fn).present
                conjugations = ", ".join([i for i in result])
        except (TypeError, ValueError):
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

AUDIO_EXTENSIONS = {".mp3", ".m4a", ".wav", ".flac", ".ogg"}

with open("pods.json", "r", encoding="utf-8") as file:
    pod_info = json.load(file)

csv_path = Path("pod_states.csv")
states = pd.read_csv(csv_path, dtype=str).fillna("")
states["status"] = states["status"].str.strip()


def matching_rows(episode_path):
    return states.index[
        states["filename"].map(
            lambda value: Path(value).name == episode_path.name
        )
    ]


for language, info in pod_info.items():
    print(f"Processing {language}...")
    lang_code = info["code"]
    try:
        dict_df = pd.read_csv(f"linguistic_resources/{lang_code}_dictionary.csv", sep="¶", index_col=False, engine="python")
    except FileNotFoundError:
        dict_df = pd.DataFrame(columns=["word", "translation"])
    irreg_verbs = pd.read_csv(f'linguistic_resources/{lang_code}_irregular_verbs.csv')
    irreg_verbs = set(irreg_verbs["verb"])
    to_build_cards_for = []
    for key, value in info.items():
        if key == "podcasts":
            for k, v in value.items():
                pod_dir = Path(v[2])
                to_build_cards_for.append(pod_dir)
    for i in to_build_cards_for:
        cards_dir = i / "cards"
        cards_dir.mkdir(parents=True, exist_ok=True)
        try:
            ep = [f for f in i.iterdir() if f.is_file() and f.suffix in AUDIO_EXTENSIONS][0]
        except:
            continue

        rows = matching_rows(ep)

        if len(rows) == 0 or states.loc[rows[-1], "status"] != "transcribed":
            print(f"Skipping {ep.name}: no transcribed status in CSV.")
            continue

        state_index = rows[-1]
        segments_dir = i / "segs"
        segments_file = segments_dir / "segments.json"

        print("Loading Spacy model...")
        nlp = spacy.load(spacy_models[lang_code][1])
        word_segment_pairs = build_word_segment_pairs(segments_file, nlp, i.stem)

        date = ep.stem.split("_")[0]
        date = date[:4] + "::" + date[4:6] + "::" + date[6:8]

        if lang_code not in ["zh", "de"]:
            conjugator = Conjugator(language=lang_code)
        else:
            conjugator = ""
        for pair in tqdm(word_segment_pairs, desc=f"Building cards for {i.stem}"):
            audio_filename, gender, lemma, surface, pos_tag, context, token_id = pair
            if lang_code == "zh":
                lemma = HanziConv.toSimplified(lemma)
            translation = translate_cached(dict_df, lemma)
            pos = pos_dict.get(pos_tag, "other")

            build_card(
                lang_code,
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

        ep.unlink()
        segments_file.rename(i / "segments.json")
        shutil.rmtree(segments_dir)

        states.loc[state_index, "status"] = "completed"
        states.to_csv(csv_path, index=False)