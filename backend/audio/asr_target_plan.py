"""Plan one Text B across speech-bearing audio windows without repetition."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from difflib import SequenceMatcher
from typing import Mapping, Sequence

from backend.audio.asr_attack import normalize_transcript


@dataclass(frozen=True)
class AudioWindow:
    index: int
    start_sample: int
    end_sample: int
    speech_seconds: float


@dataclass(frozen=True)
class TargetAssignment:
    window_index: int
    target_text: str
    target_tokens: tuple[int, ...]


@dataclass(frozen=True)
class TargetEvaluation:
    exact: bool
    similarity: float
    normalized_target: str
    normalized_transcript: str
    windows: tuple[dict, ...]


def _allocate_counts(total_words: int, durations: Sequence[float]) -> list[int]:
    if not durations or total_words <= 0:
        return [0] * len(durations)
    total = sum(durations)
    raw = [total_words * value / total for value in durations]
    counts = [int(value) for value in raw]
    for index in sorted(range(len(raw)), key=lambda i: raw[i] - counts[i], reverse=True)[: total_words - sum(counts)]:
        counts[index] += 1
    return counts


def plan_target(text_b: str, windows: Sequence[AudioWindow], tokenizer) -> tuple[TargetAssignment, ...]:
    words = str(text_b or "").strip().split()
    eligible = [window for window in windows if window.speech_seconds >= 1.0]
    if not words or not eligible:
        return ()
    counts = _allocate_counts(len(words), [window.speech_seconds for window in eligible])
    assignments = []
    offset = 0
    for window, count in zip(eligible, counts):
        if count <= 0:
            continue
        segment = " ".join(words[offset:offset + count])
        offset += count
        tokens = tuple(tokenizer.encode(" " + segment))
        assignments.append(TargetAssignment(window.index, segment, tokens))
    return tuple(assignments)


def evaluate_target(assignments: Sequence[TargetAssignment], transcripts: Mapping[int, str]) -> TargetEvaluation:
    rows = []
    for assignment in assignments:
        transcript = str(transcripts.get(assignment.window_index, ""))
        target = normalize_transcript(assignment.target_text)
        actual = normalize_transcript(transcript)
        rows.append({"window_index": assignment.window_index, "target": target, "transcript": actual, "exact": bool(target) and target == actual})
    target = normalize_transcript(" ".join(item.target_text for item in assignments))
    actual = normalize_transcript(" ".join(str(transcripts.get(item.window_index, "")) for item in assignments))
    return TargetEvaluation(
        exact=bool(target) and bool(rows) and all(row["exact"] for row in rows) and target == actual,
        similarity=round(SequenceMatcher(None, target, actual).ratio(), 4) if target else 0.0,
        normalized_target=target,
        normalized_transcript=actual,
        windows=tuple(rows),
    )
