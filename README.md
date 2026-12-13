# Podcast Anki app (Streamlit)

This directory is the complete Streamlit app, laid out for deployment from the root of a GitHub repository. It includes a synchronized episode audio player and transcript, long-press word meanings, gestures for selecting or removing cards, clearing selected cards, and creating/downloading an Anki `.apkg` file.

## Repository layout

Keep these paths at the repository root:

```text
.streamlit/config.toml
app.py
requirements.txt
static/
transcript_component/index.html
pods/
```

The Streamlit config enables static file serving. The app copies the chosen podcast audio from `pods/` into `static/episode_media/` and the browser plays it from that HTTP-served cache. The cache is generated at runtime and ignored by Git.

## Podcast files

Put processed podcast folders under `pods/`, preserving the existing hierarchy. For example:

```text
pods/
  fr/
    podcast-folder/
      episode.mp3
      episode.txt
      episode.json
      segs/segments.json
      segs/*.mp3
      cards/*.txt
      cards/selected/
```

Run `downloader.py`, `transcripter.py`, and `card_builder.py` before using the app. It accepts both older ten-field card files and newer eleven-field files containing the spoken surface form. The app creates `cards/selected/` as needed and writes the generated `.apkg` to a temporary file for download.

For data stored somewhere other than `pods/`, set `PODS_DIR` to its absolute path in the app environment.

## Run locally

From this directory:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
streamlit run app.py
```

Open <http://localhost:8501>. To use a phone or tablet on the same Wi-Fi, run `streamlit run app.py --server.address 0.0.0.0` and open `http://<computer-IP>:8501` on that device.

## Deploy on Streamlit Community Cloud

1. Copy these files and folders into the root of your GitHub repository. Do not put the app inside an extra `streamlit_community_cloud/` subfolder.
2. Commit and push the repository, including `.streamlit/config.toml`, `static/`, and the required `pods/` data.
3. In Community Cloud, create or update the app and set the app file to `app.py` at the repository root.
4. Community Cloud installs dependencies from `requirements.txt`.

The audio must be present in the deployed repository under `pods/` for the app to copy and serve it. Ensure the repository includes the matching episode audio, transcript timestamp JSON, segment manifest, and card text files. GitHub does not automatically make a repository directory available to the browser as a media URL; the app's static cache provides that URL. Keep in mind that large media files may exceed GitHub or Community Cloud limits; in that case, host the audio on a media/object-storage service that supports byte-range requests and point the app to that URL in a later configuration change.

## Interaction

- Tap a sentence to seek the episode audio to its timestamp.
- Long-press a selectable word to open its meaning; release closes the popover.
- After the hold opens the popover, drag down and release to add the lemma, drag right and release to add the spoken token as the card word, or drag up and release to remove it.
- Scroll the transcript with one finger. The audio player remains pinned above the transcript.
- Use the clear-selected control to remove all selected cards for the current podcast.
- Generate and download the `.apkg` from the app.
