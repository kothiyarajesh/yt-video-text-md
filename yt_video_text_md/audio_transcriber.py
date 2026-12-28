import os
import shutil
import logging
import asyncio
import tempfile
import yt_dlp
import whisper

_logger = logging.getLogger(__name__)

# Cache loaded Whisper models by name to avoid reloading across videos in a playlist.
_MODEL_CACHE: dict[str, object] = {}


def _get_whisper_model(model_name: str):
    model = _MODEL_CACHE.get(model_name)
    if model is None:
        _logger.info(f"Loading Whisper model '{model_name}'...")
        model = whisper.load_model(model_name)
        _MODEL_CACHE[model_name] = model
    return model


class AudioTranscriber:
    def __init__(
        self,
        video_id: str,
        output_dir: str | None = None,
        audio_format: str = "mp3",
        model_name: str = "base",
        cookies_file: str | None = None,
        cleanup: bool = True,
    ) -> None:
        """
        Initializes the AudioTranscriber with video ID, output directory, and audio format.

        :param video_id: YouTube video ID to download audio from.
        :param output_dir: Directory to save the temporary audio file. Defaults to system temp dir.
        :param audio_format: Format for the extracted audio file. Default is 'mp3'.
        :param model_name: Whisper model size (e.g. 'tiny', 'base', 'small'). Default is 'base'.
        :param cookies_file: Optional path to a Netscape-format cookies.txt file for yt-dlp.
        :param cleanup: If True, delete the temporary audio file after transcription.
        """
        self.video_id = video_id
        self.output_dir = output_dir or tempfile.gettempdir()
        self.audio_format = audio_format
        self.model_name = model_name
        self.cookies_file = cookies_file
        self.cleanup = cleanup
        self.audio_file = os.path.join(self.output_dir, f"{video_id}_audio.{self.audio_format}")
        self.model = None

    def _ensure_model(self):
        if self.model is None:
            self.model = _get_whisper_model(self.model_name)
        return self.model

    def _download_sync(self) -> None:
        if shutil.which("ffmpeg") is None:
            raise RuntimeError(
                "ffmpeg is required to extract audio for transcription but was not found on PATH. "
                "Please install ffmpeg and try again."
            )

        os.makedirs(self.output_dir, exist_ok=True)
        ydl_opts = {
            "format": "bestaudio/best",
            "outtmpl": os.path.join(self.output_dir, f"{self.video_id}_audio.%(ext)s"),
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": self.audio_format,
                "preferredquality": "192",
            }],
            "quiet": True,
            "no_warnings": True,
        }
        if self.cookies_file:
            ydl_opts["cookiefile"] = self.cookies_file

        url = f"https://www.youtube.com/watch?v={self.video_id}"
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])

    async def download_audio(self) -> None:
        """
        Downloads the audio from the YouTube video specified by video_id asynchronously.

        Uses yt-dlp to fetch the best audio format available and converts it to the specified format.
        """
        try:
            await asyncio.to_thread(self._download_sync)
            _logger.info(f"Audio downloaded successfully: {self.audio_file}")
        except Exception as e:
            _logger.error(f"Failed to download audio for {self.video_id}: {e}")
            raise

    def _transcribe_sync(self) -> str:
        model = self._ensure_model()
        result = model.transcribe(self.audio_file)
        return (result.get("text") or "").strip()

    async def transcribe_audio(self) -> str | None:
        """
        Transcribes the downloaded audio file to text asynchronously.

        :return: The transcribed text from the audio file, or None on error.
        """
        try:
            if not os.path.exists(self.audio_file):
                raise FileNotFoundError(f"The audio file {self.audio_file} does not exist.")

            text = await asyncio.to_thread(self._transcribe_sync)
            _logger.info(f"Audio transcription completed successfully for {self.video_id}.")
            return text
        except FileNotFoundError as fnf_error:
            _logger.error(fnf_error)
            return None
        except Exception as e:
            _logger.error(f"Failed to transcribe audio for {self.video_id}: {e}")
            return None

    async def fetch_text(self) -> str | None:
        """
        Downloads the audio, transcribes it asynchronously, and optionally removes the temp file.

        :return: The transcribed text from the audio file, or None on error.
        """
        try:
            await self.download_audio()
            return await self.transcribe_audio()
        except Exception as e:
            _logger.error(f"An error occurred while fetching text for {self.video_id}: {e}")
            return None
        finally:
            if self.cleanup and os.path.exists(self.audio_file):
                try:
                    os.remove(self.audio_file)
                    _logger.debug(f"Removed temporary audio file: {self.audio_file}")
                except OSError as cleanup_err:
                    _logger.warning(f"Could not remove temporary audio file {self.audio_file}: {cleanup_err}")
