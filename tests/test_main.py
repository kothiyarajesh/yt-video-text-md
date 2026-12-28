import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from yt_video_text_md import AudioTranscriber, YTVideoTextMD, YouTubeTranscriptProcessor
from yt_video_text_md.audio_transcriber import _MODEL_CACHE
from yt_video_text_md.main import extract_playlist_id, extract_video_id, parse_args


class TestURLParsing:
    @pytest.mark.parametrize(
        "url,expected",
        [
            ("https://www.youtube.com/watch?v=pzo13OPXZS4", "pzo13OPXZS4"),
            ("https://www.youtube.com/watch?v=pzo13OPXZS4&t=120s&ab_channel=Test", "pzo13OPXZS4"),
            ("https://youtu.be/pzo13OPXZS4", "pzo13OPXZS4"),
            ("https://youtu.be/pzo13OPXZS4?si=abcdef", "pzo13OPXZS4"),
            ("https://www.youtube.com/shorts/pzo13OPXZS4", "pzo13OPXZS4"),
            ("https://www.youtube.com/embed/pzo13OPXZS4?autoplay=1", "pzo13OPXZS4"),
            ("https://www.youtube.com/live/pzo13OPXZS4", "pzo13OPXZS4"),
            ("https://example.com/watch?v=pzo13OPXZS4", None),
            ("https://www.youtube.com/playlist?list=PL12345", None),
        ],
    )
    def test_extract_video_id(self, url, expected):
        assert extract_video_id(url) == expected

    def test_extract_playlist_id(self):
        assert (
            extract_playlist_id("https://www.youtube.com/playlist?list=PLMrJAkhIeNNQV7wi9r7Kut8liLFMWQOXn")
            == "PLMrJAkhIeNNQV7wi9r7Kut8liLFMWQOXn"
        )
        assert extract_playlist_id("https://www.youtube.com/watch?v=pzo13OPXZS4&list=PL123") is None


class TestTranscriptProcessor:
    def test_v1_fetch_returns_raw_dicts(self):
        mock_transcript = MagicMock()
        mock_transcript.to_raw_data.return_value = [{"text": "hello world", "start": 0.0, "duration": 1.0}]
        mock_api = MagicMock()
        mock_api.fetch.return_value = mock_transcript

        with patch("yt_video_text_md.transcript_processor.YouTubeTranscriptApi", return_value=mock_api) as MockAPI:
            # Ensure v1 path (no class-level get_transcript attribute)
            del MockAPI.get_transcript
            result = YouTubeTranscriptProcessor("vid123").fetch_transcript

        assert result == [{"text": "hello world", "start": 0.0, "duration": 1.0}]
        mock_api.fetch.assert_called_once()

    def test_v1_fallback_to_other_language(self):
        alt_transcript = MagicMock()
        alt_transcript.is_generated = False
        alt_transcript.language = "Spanish"
        alt_transcript.language_code = "es"
        alt_fetched = MagicMock()
        alt_fetched.to_raw_data.return_value = [{"text": "hola mundo", "start": 0.0, "duration": 1.0}]
        alt_transcript.fetch.return_value = alt_fetched

        mock_api = MagicMock()
        mock_api.fetch.side_effect = Exception("No English transcript")
        mock_api.list.return_value = [alt_transcript]

        with patch("yt_video_text_md.transcript_processor.YouTubeTranscriptApi", return_value=mock_api) as MockAPI:
            del MockAPI.get_transcript
            result = YouTubeTranscriptProcessor("vid123", fallback_any_language=True).fetch_transcript

        assert result == [{"text": "hola mundo", "start": 0.0, "duration": 1.0}]
        alt_transcript.fetch.assert_called_once()

    def test_v1_returns_none_when_disabled(self):
        mock_api = MagicMock()
        mock_api.fetch.side_effect = Exception("Transcripts disabled")
        mock_api.list.side_effect = Exception("Transcripts disabled")

        with patch("yt_video_text_md.transcript_processor.YouTubeTranscriptApi", return_value=mock_api) as MockAPI:
            del MockAPI.get_transcript
            result = YouTubeTranscriptProcessor("vid123").fetch_transcript

        assert result is None

    def test_legacy_get_transcript_compatibility(self):
        mock_api_cls = MagicMock()
        mock_api_cls.get_transcript.return_value = [{"text": "legacy text"}]

        with patch("yt_video_text_md.transcript_processor.YouTubeTranscriptApi", mock_api_cls):
            result = YouTubeTranscriptProcessor("vid123").fetch_transcript

        assert result == [{"text": "legacy text"}]


class TestAudioTranscriber:
    def test_lazy_model_loading_and_caching(self):
        _MODEL_CACHE.clear()
        fake_model = MagicMock()
        fake_model.transcribe.return_value = {"text": "  transcribed audio  "}

        with patch("yt_video_text_md.audio_transcriber.whisper.load_model", return_value=fake_model) as mock_load:
            t1 = AudioTranscriber("v1", model_name="tiny")
            t2 = AudioTranscriber("v2", model_name="tiny")
            assert mock_load.call_count == 0
            assert t1._ensure_model() is fake_model
            assert t2._ensure_model() is fake_model
            assert mock_load.call_count == 1
        _MODEL_CACHE.clear()

    def test_download_raises_clear_error_without_ffmpeg(self, tmp_path):
        transcriber = AudioTranscriber("vid123", output_dir=str(tmp_path))
        with patch("yt_video_text_md.audio_transcriber.shutil.which", return_value=None):
            with pytest.raises(RuntimeError, match="ffmpeg"):
                transcriber._download_sync()

    def test_cookies_option_passed_to_yt_dlp(self, tmp_path):
        cookies = tmp_path / "cookies.txt"
        cookies.write_text("# Netscape HTTP Cookie File\n")
        transcriber = AudioTranscriber("vid123", output_dir=str(tmp_path), cookies_file=str(cookies))

        captured_opts = {}

        class FakeYDL:
            def __init__(self, opts):
                captured_opts.update(opts)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def download(self, urls):
                return 0

        with (
            patch("yt_video_text_md.audio_transcriber.shutil.which", return_value="/usr/bin/ffmpeg"),
            patch("yt_video_text_md.audio_transcriber.yt_dlp.YoutubeDL", FakeYDL),
        ):
            transcriber._download_sync()

        assert captured_opts["cookiefile"] == str(cookies)

    def test_fetch_text_cleans_up_audio_file(self, tmp_path):
        transcriber = AudioTranscriber("vid123", output_dir=str(tmp_path), cleanup=True)
        audio_path = tmp_path / "vid123_audio.mp3"
        audio_path.write_bytes(b"fake audio")

        with (
            patch.object(transcriber, "download_audio", new=AsyncMock()),
            patch.object(transcriber, "transcribe_audio", new=AsyncMock(return_value="hello from whisper")),
        ):
            result = asyncio.run(transcriber.fetch_text())

        assert result == "hello from whisper"
        assert not audio_path.exists()

    def test_fetch_text_keep_audio_when_cleanup_false(self, tmp_path):
        transcriber = AudioTranscriber("vid123", output_dir=str(tmp_path), cleanup=False)
        audio_path = tmp_path / "vid123_audio.mp3"
        audio_path.write_bytes(b"fake audio")

        with (
            patch.object(transcriber, "download_audio", new=AsyncMock()),
            patch.object(transcriber, "transcribe_audio", new=AsyncMock(return_value="kept audio")),
        ):
            result = asyncio.run(transcriber.fetch_text())

        assert result == "kept audio"
        assert audio_path.exists()


class TestYTVideoTextMD:
    def test_title_oembed_success(self):
        mock_resp = MagicMock(ok=True)
        mock_resp.json.return_value = {"title": "Intro to Data Science"}

        with (
            patch("yt_video_text_md.main.requests.get", return_value=mock_resp),
            patch.object(YTVideoTextMD, "get_video_ids_from_url", return_value=[]),
        ):
            yt_md = YTVideoTextMD("https://www.youtube.com/watch?v=pzo13OPXZS4")
            assert yt_md.get_youtube_video_title("pzo13OPXZS4") == "Intro to Data Science"

    def test_title_falls_back_to_og_title(self):
        oembed_fail = MagicMock(ok=False)
        html_resp = MagicMock(ok=True)
        html_resp.text = '<html><head><meta property="og:title" content="Fallback Title"></head></html>'
        html_resp.raise_for_status = MagicMock()

        with (
            patch("yt_video_text_md.main.requests.get", side_effect=[oembed_fail, html_resp]),
            patch.object(YTVideoTextMD, "get_video_ids_from_url", return_value=[]),
        ):
            yt_md = YTVideoTextMD("https://www.youtube.com/watch?v=pzo13OPXZS4")
            assert yt_md.get_youtube_video_title("pzo13OPXZS4") == "Fallback Title"

    def test_playlist_extraction_skips_deleted_videos(self):
        fake_info = {
            "entries": [
                {"id": "vid1", "title": "First Video"},
                {"id": "vid2", "title": "[Deleted video]"},
                {"id": None, "title": "Missing ID"},
                {"id": "vid3", "title": "Third Video"},
            ]
        }

        class FakeYDL:
            def __init__(self, opts):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def extract_info(self, url, download=False):
                return fake_info

        with patch("yt_video_text_md.main.yt_dlp.YoutubeDL", FakeYDL):
            yt_md = YTVideoTextMD("https://www.youtube.com/playlist?list=PLTEST123")

        assert yt_md.video_list == [
            ("vid1", "Video-1: First Video", 1),
            ("vid3", "Video-2: Third Video", 2),
        ]

    def test_process_video_with_transcript(self, tmp_path):
        mock_processor = MagicMock()
        mock_processor.fetch_transcript = [
            {"text": "Hello"},
            {"text": "world!"},
        ]

        with (
            patch.object(YTVideoTextMD, "get_video_ids_from_url", return_value=[("pzo13OPXZS4", "Video-1: Test", 1)]),
            patch("yt_video_text_md.main.YouTubeTranscriptProcessor", return_value=mock_processor),
            patch("yt_video_text_md.main.AudioTranscriber") as MockTranscriber,
        ):
            yt_md = YTVideoTextMD("https://www.youtube.com/watch?v=pzo13OPXZS4", output_dir=str(tmp_path), default_md_file_name="out_")
            yt_md.run()

        out_file = tmp_path / "out_1.md"
        assert out_file.exists()
        assert out_file.read_text(encoding="utf-8") == "# Video-1: Test\n\nHello world!\n"
        MockTranscriber.assert_not_called()

    def test_process_video_without_transcript_uses_audio_fallback(self, tmp_path):
        mock_processor = MagicMock()
        mock_processor.fetch_transcript = None

        mock_transcriber = MagicMock()
        mock_transcriber.fetch_text = AsyncMock(return_value="Transcribed from audio.")

        with (
            patch.object(YTVideoTextMD, "get_video_ids_from_url", return_value=[("no_sub_vid", "Video-1: No Subs", 1)]),
            patch("yt_video_text_md.main.YouTubeTranscriptProcessor", return_value=mock_processor),
            patch("yt_video_text_md.main.AudioTranscriber", return_value=mock_transcriber),
        ):
            yt_md = YTVideoTextMD("https://www.youtube.com/watch?v=no_sub_vid", output_dir=str(tmp_path), default_md_file_name="out_")
            yt_md.run()

        out_file = tmp_path / "out_1.md"
        assert out_file.exists()
        assert out_file.read_text(encoding="utf-8") == "# Video-1: No Subs\n\nTranscribed from audio.\n"
        mock_transcriber.fetch_text.assert_awaited_once()

    def test_process_video_both_unavailable(self, tmp_path):
        mock_processor = MagicMock()
        mock_processor.fetch_transcript = None

        mock_transcriber = MagicMock()
        mock_transcriber.fetch_text = AsyncMock(return_value=None)

        with (
            patch.object(YTVideoTextMD, "get_video_ids_from_url", return_value=[("empty_vid", "Video-1: Empty", 1)]),
            patch("yt_video_text_md.main.YouTubeTranscriptProcessor", return_value=mock_processor),
            patch("yt_video_text_md.main.AudioTranscriber", return_value=mock_transcriber),
        ):
            yt_md = YTVideoTextMD("https://www.youtube.com/watch?v=empty_vid", output_dir=str(tmp_path), default_md_file_name="out_")
            yt_md.run()

        out_file = tmp_path / "out_1.md"
        assert out_file.read_text(encoding="utf-8") == "# Video-1: Empty\n\nNo content available.\n"

    def test_process_video_handles_snippet_objects(self, tmp_path):
        mock_processor = MagicMock()
        mock_processor.fetch_transcript = [SimpleNamespace(text="Snippet"), SimpleNamespace(text="text")]

        with (
            patch.object(YTVideoTextMD, "get_video_ids_from_url", return_value=[("snip", "Video-1: Snip", 1)]),
            patch("yt_video_text_md.main.YouTubeTranscriptProcessor", return_value=mock_processor),
        ):
            yt_md = YTVideoTextMD("https://www.youtube.com/watch?v=snip", output_dir=str(tmp_path), default_md_file_name="s_")
            yt_md.run()

        assert (tmp_path / "s_1.md").read_text(encoding="utf-8") == "# Video-1: Snip\n\nSnippet text\n"


class TestCLIArgs:
    def test_readme_style_flags(self):
        args = parse_args([
            "-u", "https://www.youtube.com/watch?v=abc",
            "--output-dir", "/out",
            "--file-name", "note_",
            "--audio-dir", "/tmp/audio",
            "--languages", "en,hi",
            "--whisper-model", "tiny",
            "--cookies", "/tmp/cookies.txt",
            "--keep-audio",
        ])
        assert args.output_dir == "/out"
        assert args.file_name == "note_"
        assert args.audio_dir == "/tmp/audio"
        assert args.languages == "en,hi"
        assert args.whisper_model == "tiny"
        assert args.cookies == "/tmp/cookies.txt"
        assert args.keep_audio is True

    def test_legacy_style_flags(self):
        args = parse_args([
            "-u", "https://www.youtube.com/watch?v=abc",
            "--directory", "/out2",
            "--filename", "legacy_",
            "--audio_directory", "/tmp/a2",
        ])
        assert args.output_dir == "/out2"
        assert args.file_name == "legacy_"
        assert args.audio_dir == "/tmp/a2"
