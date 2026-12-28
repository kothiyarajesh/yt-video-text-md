import logging
from youtube_transcript_api import YouTubeTranscriptApi

_logger = logging.getLogger(__name__)

DEFAULT_ENGLISH_LANGUAGES = [
    "en", "en-US", "en-GB", "en-CA", "en-AU", "en-NZ", "en-IE", "en-IN",
    "en-PH", "en-ZA", "en-SG", "en-MY", "en-TT", "en-BZ",
]


def _to_raw_transcript(transcript) -> list[dict]:
    """Normalize youtube-transcript-api v1.x and v0.6.x responses to list[dict]."""
    if hasattr(transcript, "to_raw_data"):
        return transcript.to_raw_data()
    if isinstance(transcript, list):
        normalized = []
        for entry in transcript:
            if isinstance(entry, dict):
                normalized.append(entry)
            else:
                normalized.append({
                    "text": getattr(entry, "text", ""),
                    "start": getattr(entry, "start", 0.0),
                    "duration": getattr(entry, "duration", 0.0),
                })
        return normalized
    return list(transcript)


class YouTubeTranscriptProcessor:
    def __init__(
        self,
        video_id: str,
        languages: list[str] | None = None,
        fallback_any_language: bool = True,
    ):
        """
        Initialize the processor with a YouTube video ID and preferred languages.

        Args:
            video_id (str): The YouTube video ID.
            languages (list[str], optional): List of language codes to fetch the transcript in.
                Defaults to English variants if not provided.
            fallback_any_language (bool): If True, fall back to any available transcript
                when none of the preferred languages exist.
        """
        self.video_id = video_id
        self.languages = languages or list(DEFAULT_ENGLISH_LANGUAGES)
        self.fallback_any_language = fallback_any_language

    def _fetch_v1(self) -> list[dict] | None:
        api = YouTubeTranscriptApi()
        try:
            transcript = api.fetch(self.video_id, languages=self.languages)
            return _to_raw_transcript(transcript)
        except Exception as preferred_error:
            if not self.fallback_any_language:
                raise preferred_error

            # Only fall back if other transcripts actually exist; disabled transcripts fail here too.
            transcript_list = api.list(self.video_id)
            available = list(transcript_list)
            if not available:
                return None
            # Prefer manually created transcripts, then generated ones.
            chosen = next((t for t in available if not getattr(t, "is_generated", False)), available[0])
            _logger.info(
                "No transcript in preferred languages for video %s; using '%s' (%s).",
                self.video_id,
                getattr(chosen, "language", "unknown"),
                getattr(chosen, "language_code", "unknown"),
            )
            return _to_raw_transcript(chosen.fetch())

    def _fetch_legacy(self) -> list[dict] | None:
        transcript = YouTubeTranscriptApi.get_transcript(self.video_id, languages=self.languages)
        return _to_raw_transcript(transcript)

    @property
    def fetch_transcript(self) -> list[dict] | None:
        """
        Fetch the transcript for the initialized video ID in the preferred languages.

        Supports both youtube-transcript-api >= 1.0 (`fetch` / `list`) and legacy 0.6.x
        (`get_transcript`).

        Returns:
            list[dict] | None: Transcript segments as dicts with 'text', or None if unavailable.
        """
        try:
            if hasattr(YouTubeTranscriptApi, "get_transcript"):
                return self._fetch_legacy()
            return self._fetch_v1()
        except Exception as e:
            _logger.warning(f"Could not fetch transcript for video {self.video_id}: {e}")
            return None
