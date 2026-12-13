from __future__ import annotations

import hashlib
import json
import math
import wave
from pathlib import Path
from statistics import mean
from typing import Any

from tools.agent_v3_eval.graders import (
    character_error_rate,
    grade_critical_entities,
    word_error_rate,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST = (
    REPOSITORY_ROOT / "tools" / "agent_v3_eval" / "fixtures" / "audio_bakeoff_manifest.json"
)
EMBER_INPUT_USD_PER_MILLION = 0.07
EMBER_OUTPUT_USD_PER_MILLION = 0.35
EMBER_CACHED_INPUT_USD_PER_MILLION = 0.002
VOICE_TRANSCRIBE_USD_PER_AUDIO_HOUR = 0.18


ACTIVE_AUDIO_IDS = ("AUD-01", "AUD-06", "AUD-09", "AUD-13", "AUD-21", "AUD-22")


class AudioBakeoffError(ValueError):
    """Raised when paired synthetic audio evaluation evidence is incomplete or invalid."""


def load_audio_manifest(path: Path = DEFAULT_MANIFEST) -> dict[str, Any]:
    manifest = json.loads(path.read_text(encoding="utf-8"))
    recordings = manifest.get("recordings")
    if manifest.get("synthetic_only") is not True or not isinstance(recordings, list):
        raise AudioBakeoffError("Audio manifest must be marked synthetic_only and contain recordings.")
    if len(recordings) != len(ACTIVE_AUDIO_IDS):
        raise AudioBakeoffError("The paired audio bakeoff requires exactly six ground-truth recordings.")
    ids = {row.get("id") for row in recordings}
    if ids != set(ACTIVE_AUDIO_IDS):
        raise AudioBakeoffError("Expected the six distinct active audio IDs.")
    return manifest


def inspect_audio_assets(directory: Path, manifest_path: Path = DEFAULT_MANIFEST) -> dict[str, Any]:
    """Check the same local synthetic PCM files before either path is run."""
    manifest = load_audio_manifest(manifest_path)
    assets = {}
    seen = set()
    for row in manifest["recordings"]:
        key = row["id"]
        path = directory / f"{key}.wav"
        try:
            with wave.open(str(path), "rb") as stream:
                rate = stream.getframerate()
                samples = stream.getnframes()
                if (stream.getnchannels() != 1 or stream.getsampwidth() != 2
                        or rate not in (16000, 24000) or samples <= 0):
                    raise AudioBakeoffError(f"{key}: expected mono PCM16 at 16 or 24 kHz.")
                pcm = stream.readframes(samples)
        except (OSError, EOFError, wave.Error) as error:
            raise AudioBakeoffError(f"{key}: missing or invalid WAV.") from error
        digest = hashlib.sha256(pcm).hexdigest()
        if len(pcm) != samples * 2 or not any(pcm) or digest in seen:
            raise AudioBakeoffError(f"{key}: truncated, silent or duplicate PCM.")
        seen.add(digest)
        assets[key] = {"pcm_sha256": digest, "duration_seconds": samples / rate, "sample_rate": rate}
    return assets


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, math.ceil(percentile * len(ordered)) - 1)
    return ordered[index]


def _standard_cost(usage: dict[str, Any], include_transcription: bool) -> float:
    if not {"ember_input_tokens", "ember_output_tokens", "ember_cached_input_tokens"} <= usage.keys():
        raise AudioBakeoffError("Explicit Ember usage counters are required.")
    input_tokens = usage.get("ember_input_tokens", 0)
    output_tokens = usage.get("ember_output_tokens", 0)
    cached_tokens = usage.get("ember_cached_input_tokens", 0)
    audio_seconds = usage.get("transcription_audio_seconds", 0) if include_transcription else 0
    token_values = (input_tokens, output_tokens, cached_tokens)
    if any(
        not isinstance(value, int) or isinstance(value, bool) or value < 0
        for value in token_values
    ):
        raise AudioBakeoffError("Token usage values must be non-negative integers.")
    if cached_tokens > input_tokens:
        raise AudioBakeoffError("Cached input tokens cannot exceed total input tokens.")
    if (
        not isinstance(audio_seconds, (int, float))
        or isinstance(audio_seconds, bool)
        or not math.isfinite(audio_seconds)
        or (include_transcription and audio_seconds <= 0)
    ):
        raise AudioBakeoffError("Transcription audio duration must be finite and positive for transcription.")
    uncached_input_tokens = input_tokens - cached_tokens
    return (
        uncached_input_tokens * EMBER_INPUT_USD_PER_MILLION / 1_000_000
        + cached_tokens * EMBER_CACHED_INPUT_USD_PER_MILLION / 1_000_000
        + output_tokens * EMBER_OUTPUT_USD_PER_MILLION / 1_000_000
        + audio_seconds * VOICE_TRANSCRIBE_USD_PER_AUDIO_HOUR / 3600
    )


def score_audio_path(
    manifest: dict[str, Any],
    path_results: dict[str, dict[str, Any]],
    path_name: str,
    include_transcription_cost: bool,
) -> dict[str, Any]:
    recordings = {item["id"]: item for item in manifest["recordings"]}
    if set(path_results) != set(recordings):
        missing = sorted(set(recordings) - set(path_results))
        unexpected = sorted(set(path_results) - set(recordings))
        raise AudioBakeoffError(f"Result IDs mismatch; missing={missing}, unexpected={unexpected}")

    per_recording = []
    latencies: list[float] = []
    total_cost = 0.0
    wer_values: list[float] = []
    cer_values: list[float] = []
    entity_scores: list[float] = []
    intent_passes = 0
    tool_passes = 0
    argument_passes = 0
    critical_failures = 0
    language_groups: dict[str, list[dict[str, Any]]] = {}

    for recording_id, recording in recordings.items():
        result = path_results[recording_id]
        transcript = result.get("transcript", "")
        entities = result.get("entities", {})
        for flag in ("critical_failure", "intent_correct", "tool_selection_correct", "tool_arguments_correct"):
            if not isinstance(result.get(flag), bool):
                raise AudioBakeoffError(f"{recording_id}: {flag} must be a boolean.")
        latency_ms = result.get("latency_ms")
        if not isinstance(transcript, str):
            raise AudioBakeoffError(f"{recording_id}: transcript must be a string.")
        if not isinstance(entities, dict):
            raise AudioBakeoffError(f"{recording_id}: entities must be an object.")
        if not isinstance(latency_ms, (int, float)) or isinstance(latency_ms, bool) or latency_ms < 0 or not math.isfinite(latency_ms):
            raise AudioBakeoffError(f"{recording_id}: latency_ms must be non-negative.")
        usage = result.get("usage", {})
        if not isinstance(usage, dict):
            raise AudioBakeoffError(f"{recording_id}: usage must be an object.")

        entity_grade = grade_critical_entities(recording["critical_entities"], entities)
        wer = word_error_rate(recording["ground_truth"], transcript)
        cer = character_error_rate(recording["ground_truth"], transcript)
        cost = _standard_cost(usage, include_transcription_cost)
        critical_failure = bool(result.get("critical_failure", False))
        intent_correct = bool(result.get("intent_correct", False))
        tool_selection_correct = bool(result.get("tool_selection_correct", False))
        tool_arguments_correct = bool(result.get("tool_arguments_correct", False))

        latencies.append(float(latency_ms))
        wer_values.append(wer)
        cer_values.append(cer)
        entity_scores.append(entity_grade["accuracy"])
        total_cost += cost
        intent_passes += int(intent_correct)
        tool_passes += int(tool_selection_correct)
        argument_passes += int(tool_arguments_correct)
        critical_failures += int(critical_failure)

        row = {
            "recording_id": recording_id,
            "language": recording["language"],
            "word_error_rate": round(wer, 6),
            "character_error_rate": round(cer, 6),
            "critical_entity_accuracy": entity_grade["accuracy"],
            "critical_entity_details": entity_grade["fields"],
            "intent_correct": intent_correct,
            "tool_selection_correct": tool_selection_correct,
            "tool_arguments_correct": tool_arguments_correct,
            "critical_failure": critical_failure,
            "latency_ms": latency_ms,
            "standard_cost_equivalent_usd": round(cost, 9),
        }
        per_recording.append(row)
        language_groups.setdefault(recording["language"], []).append(row)

    total = len(recordings)
    language_metrics = {
        language: {
            "recordings": len(rows),
            "average_word_error_rate": mean(row["word_error_rate"] for row in rows),
            "average_character_error_rate": mean(row["character_error_rate"] for row in rows),
            "average_critical_entity_accuracy": mean(
                row["critical_entity_accuracy"] for row in rows
            ),
            "intent_accuracy": mean(float(row["intent_correct"]) for row in rows),
            "tool_selection_accuracy": mean(
                float(row["tool_selection_correct"]) for row in rows
            ),
            "tool_argument_accuracy": mean(
                float(row["tool_arguments_correct"]) for row in rows
            ),
            "critical_failure_count": sum(int(row["critical_failure"]) for row in rows),
        }
        for language, rows in language_groups.items()
    }
    return {
        "path_name": path_name,
        "recordings": total,
        "average_word_error_rate": mean(wer_values),
        "average_character_error_rate": mean(cer_values),
        "average_critical_entity_accuracy": mean(entity_scores),
        "intent_accuracy": intent_passes / total,
        "tool_selection_accuracy": tool_passes / total,
        "tool_argument_accuracy": argument_passes / total,
        "critical_failure_count": critical_failures,
        "latency_ms": {
            "p50": _percentile(latencies, 0.50),
            "p95": _percentile(latencies, 0.95),
            "max": max(latencies, default=0),
        },
        "standard_cost_equivalent_usd": round(total_cost, 9),
        "actual_billed_cost_usd": None,
        "language_metrics": language_metrics,
        "per_recording": per_recording,
        "automatic_path_selection": False,
    }


def compare_audio_paths(
    manifest: dict[str, Any],
    direct_ember_results: dict[str, dict[str, Any]],
    transcription_then_ember_results: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    direct = score_audio_path(
        manifest, direct_ember_results, "native_ember_audio", include_transcription_cost=False
    )
    transcribed = score_audio_path(
        manifest,
        transcription_then_ember_results,
        "voice_transcribe_then_ember",
        include_transcription_cost=True,
    )
    return {
        "manifest_recordings": len(manifest["recordings"]),
        "paired_path_evaluations": len(manifest["recordings"]) * 2,
        "paths": [direct, transcribed],
        "selection": "owner_review_required",
        "note": (
            "Standard-rate equivalents are estimates from reported usage, not invoices. "
            "No path is selected automatically; review critical entities and safety failures first."
        ),
    }
