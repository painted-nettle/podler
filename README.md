# Local Streamlit Podcast Anki App

This version runs locally with Streamlit. The transcript/player is a custom browser component: tapping sentence text seeks the episode, and pressing and holding a word opens its meaning popover. Releasing closes the popover. One-finger movement scrolls the transcript with a longer, more pronounced glide unless a word has been held still long enough to activate its popover; then drag down and release to add the lemma, drag right and release to add the spoken token as the Anki card's first field, or drag up and release to remove the card. The audio player stays pinned at the top of the larger scrollable transcript panel.

## Files and data

Extract this folder into your project. Put your processed data either in `streamlit_local_version/pods/` or set `PODS_DIR` to the location of your existing `pods` directory. The expected podcast layout remains:

```text
pods/
  fr/
    podcast-folder/
      episode.mp3
      segs/segments.json
      segs/*.mp3
      cards/*.txt
      cards/selected/
```

Run `downloader.py`, `transcripter.py`, and `card_builder.py` on your computer as before. The app reads both older ten-field card files and newer eleven-field files containing the spoken surface form.

## Install and run

From this directory:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
streamlit run app.py
```

Then open <http://localhost:8501> on your computer. The requirements pin PyArrow below version 26, avoiding the NumPy 1.x import conflict.

To use it from another device on the same Wi-Fi, start Streamlit with:

```bash
streamlit run app.py --server.address 0.0.0.0
```

Open `http://<computer-IP>:8501` on your phone or tablet. Keep access on a trusted network or private VPN; the app has no login screen.

If your `pods` folder is elsewhere, set its path before starting:

```bash
PODS_DIR="/absolute/path/to/pods" streamlit run app.py
```

The app serves the current episode from the local `static/episode_media` cache so the browser component can seek the audio while keeping it synchronized with transcript sentence timestamps. It replaces that cached copy when you switch episodes.

## Included features

- One full-episode audio player with timestamp-based sentence highlighting and optional follow scrolling.
- Click sentence text to seek to its start; ordinary word clicks seek to the containing sentence.
- Long-press a marked word for its translation; drag down and release to add its lemma, drag right and release to use the spoken token as the Anki card's first field, or drag up and release to remove it. The popover closes on release. Swipe with one finger to scroll the larger transcript panel, which glides after release; the audio player remains pinned at the top. Available words are plain text; selected words appear green.
- Clear all selected cards for the current podcast.
- Create and download an `.apkg` file using the existing Anki fields and sentence audio clips.

The current card pipeline skips Chinese, and deck names are configured for French, German, and Italian.
