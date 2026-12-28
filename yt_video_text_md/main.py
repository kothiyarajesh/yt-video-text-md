import os
import sys
import logging
import asyncio
import argparse
import tempfile
from urllib.parse import urlparse, parse_qs
import requests
import yt_dlp
from bs4 import BeautifulSoup

from .audio_transcriber import AudioTranscriber
from .transcript_processor import YouTubeTranscriptProcessor

_logger = logging.getLogger(__name__)


def extract_video_id(url: str) -> str | None:
    """Extract a YouTube video ID from common watch, short, shorts, or embed URLs."""
    parsed = urlparse(url.strip())
    host = parsed.netloc.lower()
    path_parts = [p for p in parsed.path.split("/") if p]

    if "youtu.be" in host and path_parts:
        return path_parts[0]

    if "youtube.com" in host or "youtube-nocookie.com" in host:
        query = parse_qs(parsed.query)
        if "v" in query and query["v"]:
            return query["v"][0]
        if len(path_parts) >= 2 and path_parts[0] in ("shorts", "embed", "live", "v"):
            return path_parts[1]

    return None


def extract_playlist_id(url: str) -> str | None:
    """Extract a YouTube playlist ID if the URL points to a playlist page."""
    parsed = urlparse(url.strip())
    host = parsed.netloc.lower()
    if "youtube.com" not in host:
        return None
    if parsed.path.rstrip("/") == "/playlist":
        query = parse_qs(parsed.query)
        if "list" in query and query["list"]:
            return query["list"][0]
    return None


class YTVideoTextMD:
    def __init__(
        self,
        url: str,
        output_dir: str = ".",
        default_md_file_name: str = "yt_video_text_",
        audio_output_dir: str | None = None,
        languages: list[str] | None = None,
        whisper_model: str = "base",
        cookies_file: str | None = None,
        keep_audio: bool = False,
    ) -> None:
        self.url = url
        self.output_dir = output_dir
        self.audio_output_dir = audio_output_dir or tempfile.gettempdir()
        self.current_dir = os.path.abspath(self.output_dir)
        self.default_md_file_name = default_md_file_name
        self.languages = languages
        self.whisper_model = whisper_model
        self.cookies_file = cookies_file
        self.keep_audio = keep_audio
        self.video_list: list[tuple[str, str, int]] = []
        try:
            self.video_list = self.get_video_ids_from_url(url)
        except Exception as e:
            _logger.error(f"An error occurred while resolving URL: {e}")

    def get_youtube_video_title(self, video_id: str) -> str:
        """Fetch video title via YouTube oEmbed API, falling back to og:title meta tag."""
        watch_url = f"https://www.youtube.com/watch?v={video_id}"
        try:
            oembed_resp = requests.get(
                "https://www.youtube.com/oembed",
                params={"url": watch_url, "format": "json"},
                timeout=10,
            )
            if oembed_resp.ok:
                title = oembed_resp.json().get("title")
                if title:
                    return title.strip()
        except Exception as e:
            _logger.debug(f"oEmbed title lookup failed for {video_id}: {e}")

        try:
            response = requests.get(
                watch_url,
                timeout=10,
                headers={"User-Agent": "Mozilla/5.0"},
            )
            response.raise_for_status()
            soup = BeautifulSoup(response.text, "html.parser")
            title_tag = soup.find("meta", property="og:title")
            if title_tag and title_tag.get("content"):
                return title_tag["content"].strip()
        except Exception as e:
            _logger.warning(f"Failed to fetch title for video {video_id}: {e}")

        return ""

    def format_video_title(self, title: str, index: int, video_id: str = "") -> str:
        display_title = title.strip() if title else video_id
        return f"Video-{index + 1}: {display_title}" if display_title else f"Video-{index + 1}"

    def _get_playlist_entries(self, url: str) -> list[tuple[str, str, int]]:
        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "extract_flat": True,
        }
        if self.cookies_file:
            ydl_opts["cookiefile"] = self.cookies_file

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)

        entries = (info or {}).get("entries") or []
        video_list: list[tuple[str, str, int]] = []
        for entry in entries:
            if not entry or not entry.get("id"):
                continue
            video_id = entry["id"]
            raw_title = entry.get("title") or ""
            if raw_title in ("[Deleted video]", "[Private video]"):
                continue
            index = len(video_list)
            title = raw_title or self.get_youtube_video_title(video_id)
            video_list.append((video_id, self.format_video_title(title, index, video_id), index + 1))
        return video_list

    def get_video_ids_from_url(self, url: str) -> list[tuple[str, str, int]]:
        video_list: list[tuple[str, str, int]] = []

        try:
            playlist_id = extract_playlist_id(url)
            if playlist_id:
                video_list = self._get_playlist_entries(url)
            else:
                video_id = extract_video_id(url)
                if video_id:
                    title = self.get_youtube_video_title(video_id)
                    video_list = [(video_id, self.format_video_title(title, 0, video_id), 1)]

            if not video_list:
                raise ValueError(f"No valid video or playlist found in URL: {url}")

        except Exception as e:
            _logger.error(f"Failed to get video IDs from URL: {e}")
            raise

        return video_list

    async def save_video_to_md(self) -> None:
        if not self.video_list:
            _logger.warning("No videos to process.")
            return

        os.makedirs(self.current_dir, exist_ok=True)
        tasks = []
        for video_id, video_title, video_number in self.video_list:
            file_name = f"{self.default_md_file_name}{video_number}.md"
            file_path = os.path.join(self.current_dir, file_name)
            tasks.append(self.process_video(video_id, video_title, file_path))

        await asyncio.gather(*tasks)

    async def process_video(self, video_id: str, video_title: str, file_path: str) -> str | None:
        try:
            transcript = YouTubeTranscriptProcessor(
                video_id,
                languages=self.languages,
            ).fetch_transcript

            if transcript:
                text = " ".join(
                    (entry["text"] if isinstance(entry, dict) else entry.text).strip()
                    for entry in transcript
                ).strip()
            else:
                _logger.info(f"No transcript available for {video_id}; falling back to audio transcription.")
                transcriber = AudioTranscriber(
                    video_id,
                    output_dir=self.audio_output_dir,
                    model_name=self.whisper_model,
                    cookies_file=self.cookies_file,
                    cleanup=not self.keep_audio,
                )
                text = await transcriber.fetch_text()

            content = f"# {video_title}\n\n{text if text else 'No content available.'}\n"
            os.makedirs(os.path.dirname(os.path.abspath(file_path)), exist_ok=True)
            with open(file_path, "w", encoding="utf-8") as file:
                file.write(content)

            _logger.info(f"File created: {file_path}")
            return file_path
        except Exception as e:
            _logger.error(f"Error processing video ID {video_id}: {e}")
            return None

    def run(self):
        """Synchronously execute save_video_to_md(), or schedule it inside an active event loop."""
        try:
            asyncio.get_running_loop()
            return asyncio.ensure_future(self.save_video_to_md())
        except RuntimeError:
            return asyncio.run(self.save_video_to_md())


def parse_args(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(
        description="Fetch YouTube video transcripts and save them to markdown files."
    )
    parser.add_argument("-u", "--url", required=True, help="URL of the YouTube playlist or video.")
    parser.add_argument(
        "-d", "--output-dir", "--directory",
        dest="output_dir",
        default=".",
        help="Directory to save the markdown files.",
    )
    parser.add_argument(
        "-f", "--file-name", "--filename",
        dest="file_name",
        default="yt_video_text_",
        help="Default prefix for markdown file names.",
    )
    parser.add_argument(
        "-ad", "--audio-dir", "--audio_directory",
        dest="audio_dir",
        default=tempfile.gettempdir(),
        help="Directory to store temporary audio files (used only when no transcript is available).",
    )
    parser.add_argument(
        "-l", "--languages",
        default=None,
        help="Comma-separated preferred transcript language codes (e.g. 'en,hi').",
    )
    parser.add_argument(
        "--whisper-model",
        default="base",
        help="Whisper model size for audio fallback transcription (default: base).",
    )
    parser.add_argument(
        "--cookies",
        default=None,
        help="Optional path to a Netscape-format cookies.txt file for yt-dlp.",
    )
    parser.add_argument(
        "--keep-audio",
        action="store_true",
        help="Keep temporary downloaded audio files after transcription.",
    )
    return parser.parse_args(argv)


async def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    languages = (
        [lang.strip() for lang in args.languages.split(",") if lang.strip()]
        if args.languages
        else None
    )
    yt_md = YTVideoTextMD(
        url=args.url,
        output_dir=args.output_dir,
        default_md_file_name=args.file_name,
        audio_output_dir=args.audio_dir,
        languages=languages,
        whisper_model=args.whisper_model,
        cookies_file=args.cookies,
        keep_audio=args.keep_audio,
    )
    await yt_md.save_video_to_md()


def cli() -> None:
    """Synchronous entry point for the console script."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )
    if "ipykernel" in sys.modules:
        asyncio.ensure_future(main())
    else:
        asyncio.run(main())


if __name__ == "__main__":
    cli()
