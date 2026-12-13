import tempfile
import unittest
import wave
from pathlib import Path

from tools.agent_v3_eval.audio_bakeoff import (
    ACTIVE_AUDIO_IDS,
    AudioBakeoffError,
    _standard_cost,
    inspect_audio_assets,
    load_audio_manifest,
    score_audio_path,
)


class AudioPreflightTests(unittest.TestCase):
    def test_missing_duplicate_and_truncated_audio_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with self.assertRaises(AudioBakeoffError):
                inspect_audio_assets(root)
            # Format fixtures only. Never used as speech quality evidence.
            for i, key in enumerate(ACTIVE_AUDIO_IDS, 1):
                with wave.open(str(root / f"{key}.wav"), "wb") as wav:
                    wav.setparams((1, 2, 16000, 0, "NONE", "PCM"))
                    wav.writeframes(bytes([i, 0]) * 1600)
            report = inspect_audio_assets(root)
            self.assertEqual(len(report), 6)
            self.assertAlmostEqual(report["AUD-01"]["duration_seconds"], 0.1)
            target = root / "AUD-22.wav"
            for data in ((root / "AUD-01.wav").read_bytes(), target.read_bytes()[:-4]):
                target.write_bytes(data)
                with self.assertRaises(AudioBakeoffError):
                    inspect_audio_assets(root)

    def test_incomplete_or_invalid_usage_cannot_be_reported_as_free(self):
        usage = {"ember_input_tokens": 100, "ember_cached_input_tokens": 0, "ember_output_tokens": 10}
        with self.assertRaises(AudioBakeoffError):
            _standard_cost({}, False)
        for seconds in (0, -1, float("nan"), float("inf")):
            with self.assertRaises(AudioBakeoffError):
                _standard_cost(dict(usage, transcription_audio_seconds=seconds), True)

    def test_string_false_cannot_count_as_success(self):
        manifest = load_audio_manifest()
        rows = {r["id"]: {"critical_failure": False, "intent_correct": "false"}
                for r in manifest["recordings"]}
        with self.assertRaisesRegex(AudioBakeoffError, "intent_correct"):
            score_audio_path(manifest, rows, "synthetic", False)
