# Podcast Anki app (Streamlit)

This directory is the complete Streamlit app, laid out for deployment from the root of a GitHub repository. It includes one native Streamlit episode audio player, a timestamp-synchronized transcript, long-press word meanings, gestures for selecting or removing cards, clearing selected cards, and creating/downloading an Anki `.apkg` file.

## Repository layout

Keep these paths at the repository root:

```text
app.py
requirements.txt
transcript_component/index.html
pods/
```

The app passes the chosen episode file to Streamlit's built-in `st.audio` player. Streamlit serves the media through its own media endpoint, so the app does not copy audio into a `static/` directory or construct a separate audio URL. The transcript component connects to that player to highlight the current sentence and to seek when a sentence is tapped.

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
2. Commit and push the app files and the required `pods/` data.
3. In Community Cloud, create or update the app and set the app file to `app.py` at the repository root.
4. Community Cloud installs dependencies from `requirements.txt`.

The audio must be present in the deployed repository under `pods/`. Ensure the repository includes the matching episode audio, transcript timestamp JSON, segment manifest, and card text files. Streamlit's media endpoint handles the audio requests; the browser does not try to open the server's `pods/` path directly. Large audio files still consume server memory and may exceed GitHub or Community Cloud limits.

## Interaction

- Tap a sentence to seek the episode audio to its timestamp.
- Long-press a selectable word to open its meaning; release closes the popover.
- After the hold opens the popover, drag down and release to add the lemma, drag right and release to add the spoken token as the card word, or drag up and release to remove it.
- Scroll the transcript independently; the audio player is displayed above it in the normal page flow.
- Use the clear-selected control to remove all selected cards for the current podcast.
- Generate and download the `.apkg` from the app.
