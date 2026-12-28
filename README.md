# YouTube Video to Text Markdown Converter

`yt-video-text-md` is a Python package designed to retrieve and convert YouTube video transcripts/subtitles into Markdown files. It supports individual videos (watch, `youtu.be`, shorts, embed URLs) and entire playlists. It uses `youtube-transcript-api` for direct subtitle extraction and falls back to `openai-whisper` (with `yt-dlp` and `ffmpeg`) for audio-to-text transcription when transcripts are unavailable.

## Features

- **Playlist and Video Support:** Extracts transcripts from individual videos and entire playlists.
- **Broad URL Support:** Works with `watch?v=...` (including extra query parameters), `youtu.be/...`, `shorts/...`, `embed/...`, and `playlist?list=...`.
- **Smart Transcript Extraction:** Supports `youtube-transcript-api` v1.x (and legacy 0.6.x), preferring requested/English languages and falling back to other available transcripts before downloading audio.
- **Audio Transcription Fallback:** Uses `yt-dlp` + `openai-whisper` when no transcript is available, with lazy model loading, model caching across playlist videos, and automatic temporary audio cleanup.
- **Markdown Formatting:** Outputs clean UTF-8 Markdown files with video titles as headers.

## Prerequisites

- Python 3.11+
- `ffmpeg` installed and available on `PATH` (required only for audio fallback transcription when a video has no transcript)

## Installation

### Via pip

```bash
pip install yt-video-text-md
```

Or directly from GitHub:

```bash
pip install git+https://github.com/kothiyarajesh/yt-video-text-md.git
```

### From Source

```bash
git clone https://github.com/kothiyarajesh/yt-video-text-md.git
cd yt-video-text-md
pip install .
```

For development and running tests:

```bash
pip install -e . pytest
pytest
```

## Usage

### Python Script

```python
from yt_video_text_md import YTVideoTextMD

yt_md = YTVideoTextMD(
    url="https://www.youtube.com/watch?v=pzo13OPXZS4",
    output_dir=".",
    default_md_file_name="yt_video_2_text_md_",
)
yt_md.run()
```

Inside an async function, call `await yt_md.save_video_to_md()` directly.

Optional parameters for `YTVideoTextMD`:
- `audio_output_dir`: Temporary directory for downloaded audio (defaults to system temp dir).
- `languages`: List of preferred transcript language codes (defaults to English variants).
- `whisper_model`: Whisper model size for audio fallback (default: `"base"`).
- `cookies_file`: Path to a Netscape-format `cookies.txt` file for `yt-dlp` (helpful if YouTube requests sign-in/bot verification from your IP).
- `keep_audio`: Set `True` to keep downloaded temporary audio files after transcription.

### Command-Line Interface

```bash
yt-video-text-md -u "https://www.youtube.com/playlist?list=PLMrJAkhIeNNQV7wi9r7Kut8liLFMWQOXn" -d "." -f "playlist_video_"
```

**Options:**
- `-u`, `--url`: URL of the YouTube video or playlist (required).
- `-d`, `--output-dir` (alias: `--directory`): Directory where output Markdown files will be saved (default: `.`).
- `-f`, `--file-name` (alias: `--filename`): Prefix for generated Markdown file names (default: `yt_video_text_`).
- `-ad`, `--audio-dir` (alias: `--audio_directory`): Directory for temporary audio files (default: system temp directory).
- `-l`, `--languages`: Comma-separated preferred transcript language codes (e.g. `en,hi`).
- `--whisper-model`: Whisper model size for audio fallback (default: `base`).
- `--cookies`: Optional path to a Netscape-format `cookies.txt` file for `yt-dlp`.
- `--keep-audio`: Keep temporary downloaded audio files after transcription.

## Notes

- **YouTube Bot Checks:** Some server/cloud/Docker IPs may receive a "Sign in to confirm you're not a bot" error from YouTube during audio download. Passing `--cookies path/to/cookies.txt` (or `cookies_file=` in Python) resolves this with `yt-dlp`.
- **Audio Extraction:** If a video does not have an available transcript, the tool downloads the audio, extracts it with `ffmpeg`, and transcribes it locally with Whisper.

## License

This project is licensed under the MIT License. See the [LICENSE](LICENSE) file for details.
