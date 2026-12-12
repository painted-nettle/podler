import os
from pathlib import Path

import genanki
from tqdm import tqdm


def build_deck(pod_fn, pod_name_fn, deck_name_fn, audio_segs_fn):
    segs = [f for f in audio_segs_fn.glob("*") if f.is_file()]
    deck_id = int.from_bytes(os.urandom(8), byteorder='big') & ((1 << 63) - 1)
    deck = genanki.Deck(deck_id, deck_name_fn)
    model_id = 1624306246154
    model = genanki.Model(
        model_id,
        'Basic language + conjugation',
        fields=[
            {'name': 'Word'},
            {'name': 'Meaning'},
            {'name': 'Word type'},
            {'name': 'Gender'},
            {'name': 'Plural'},
            {'name': 'Regularity'},
            {'name': 'Conjugations'},
            {'name': 'Pronounciation'},
            {'name': 'Picture'},
            {'name': 'Sample sentence'},
        ],
        templates=TEMPLATE,
        css=DEFAULT_CSS,)

    cards_dir = pod_fn / "cards/selected"
    for f in tqdm(cards_dir.glob("*"), total=len(list(cards_dir.glob("*"))), desc=f"Processing {pod_fn.stem}"):
        with open(f, 'r', encoding='utf-8') as f:
            line = f.read().strip()
            fields = line.split('\t')
            word, meaning, pos, gender, plural, regularity, conjugations, audio_filename, sentence, date = fields
            styled_word = f'<b><span style="color:green">{word}</span></b>'
            sentence = sentence.replace(word, styled_word)
            sound = audio_segs_fn / audio_filename
            if not sound.is_file():
                raise FileNotFoundError(sound)
            sound_path = f"[sound:{sound.name}]"
            note = genanki.Note(model=model, fields=[
                word,
                meaning,
                pos,
                gender,
                plural,
                regularity,
                conjugations,
                sound_path,
                "",
                sentence,
            ],
                                tags=[date, pod_name_fn.split("_")[1].lower().replace(" ", "_")])
            deck.add_note(note)

    package = genanki.Package(deck, media_files=segs)
    package.models = [model]
    output_path = p / "anki_coll.apkg"
    package.write_to_file(output_path)



DEFAULT_CSS = """
.card {
 font-family: arial;
 font-size: 20px;
 text-align: center;
 color: black;
 background-color: white;
}
"""

TEMPLATE = [{
            'name': 'Card 1',
            'qfmt': '<b>{{Word}}</b>',
            'afmt': '''{{FrontSide}}

<hr id=answer>

MEANING: <i>{{Meaning}}</i><br>
WORD TYPE: <i>{{Word type}}</i><br>
{{#Gender}}
	GENDER: <i>{{Gender}}</i><br>
{{/Gender}}
{{#Plural}}
	PLURAL: <i>{{Plural}}</i><br>
{{/Plural}}
{{#Regularity}}
	REGULARITY: <i>{{Regularity}}</i><br>
{{/Regularity}}
{{#Conjugations}}
	CONJUGATION: <i>{{Conjugations}}</i><br>
{{/Conjugations}}
<br>
<font size="2"><i>{{Sample sentence}}<i>
<br>
<br>
{{#Pronounciation}}
	{{Pronounciation}}
{{/Pronounciation}}
<br>
<font size="1">{{Tags}}<font size="1">
<br>

''', }, ]

DICT_NAMES = {"fr": "[FR] French::[FR] French vocabulary",
              "it": "[IT] Italian::[IT] Italian vocabulary",
              "de": "[DE] German::[DE] German vocabulary"}

lang_codes = (l for l in Path("pods").glob("*") if l.is_dir())
for code in lang_codes:
    pods_dir = Path("pods") / code.stem
    pods = (p for p in pods_dir.glob("*") if p.is_dir())
    for p in pods:
        pod_name = [f for f in p.glob("*.mp3")][0].stem
        deck_name = DICT_NAMES[code.stem]
        audio_segs = p / "segs"
        build_deck(p, pod_name, deck_name, audio_segs)


