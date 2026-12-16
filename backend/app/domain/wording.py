"""Word choice measured in a transcript (articulation trainer). Pure functions, no I/O.

These are counts in the words, not judgments. They are never sent to a model and never
change a score: they give the speaker something concrete to aim at between rounds.

* Weak words: hedges that soften a commitment ("kind of", "I guess") and empty words
  that add nothing ("basically", "literally"). Context matters ("I think" is fine when
  asked for an opinion), so they are shown as counts to look at, never as errors.
* Sentence openers: the same first word used again and again ("So ... So ... So ...").
* Sentence length: very long sentences are hard to follow when spoken.

Punctuation in a speech transcript comes from the speech recogniser, so sentence counts
are approximate. Fillers ("um", "uh") are measured with the audio in ``audio/metrics``,
not here.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

WORDING_VERSION = "wording-0.1.0"

HEDGES: tuple[str, ...] = (
    "kind of",
    "sort of",
    "i guess",
    "i suppose",
    "maybe",
    "perhaps",
    "probably",
    "possibly",
    "hopefully",
    "somewhat",
    "a little bit",
    "more or less",
    "i feel like",
    "i think",
    "i believe",
)
EMPTY_WORDS: tuple[str, ...] = (
    "basically",
    "actually",
    "honestly",
    "to be honest",
    "literally",
    "really",
    "very",
    "just",
    "pretty much",
    "i mean",
    "or something",
    "and stuff",
    "stuff like that",
)
# A sentence this long (in words) is flagged as hard to follow out loud.
LONG_SENTENCE_WORDS = 35
# An opener counts as repeated when it starts at least this many sentences.
REPEATED_OPENER_MIN = 3

_WORD = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
_SENTENCE_END = re.compile(r"[.!?]+(?:\s+|$)")


def tokens(text: str) -> list[str]:
    return _WORD.findall(text.lower().replace("’", "'"))


def _phrases(words: tuple[str, ...]) -> list[tuple[str, tuple[str, ...]]]:
    # Longest first, so "to be honest" wins over "honest" style overlaps.
    return sorted(((p, tuple(p.split())) for p in words), key=lambda x: -len(x[1]))


_HEDGE_PHRASES = _phrases(HEDGES)
_EMPTY_PHRASES = _phrases(EMPTY_WORDS)


def _count(words: list[str], phrases: list[tuple[str, tuple[str, ...]]], used: set[int]) -> Counter[str]:
    found: Counter[str] = Counter()
    for i in range(len(words)):
        for phrase, parts in phrases:
            n = len(parts)
            span = range(i, i + n)
            if tuple(words[i : i + n]) == parts and not any(j in used for j in span):
                found[phrase] += 1
                used.update(span)
                break
    return found


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_END.split(text) if s and s.strip()]


@dataclass(frozen=True)
class Wording:
    word_count: int
    sentence_count: int
    hedges: dict[str, int] = field(default_factory=dict)
    empty_words: dict[str, int] = field(default_factory=dict)
    repeated_openers: dict[str, int] = field(default_factory=dict)
    longest_sentence_words: int | None = None
    long_sentences: int = 0

    @property
    def weak_word_count(self) -> int:
        return sum(self.hedges.values()) + sum(self.empty_words.values())

    @property
    def weak_words_per_100(self) -> float | None:
        if self.word_count == 0:
            return None
        return round(self.weak_word_count / self.word_count * 100, 1)

    @property
    def top_opener_count(self) -> int:
        return max(self.repeated_openers.values(), default=0)

    def as_json(self) -> dict[str, Any]:
        return {
            "version": WORDING_VERSION,
            "word_count": self.word_count,
            "sentence_count": self.sentence_count,
            "weak_word_count": self.weak_word_count,
            "weak_words_per_100": self.weak_words_per_100,
            "hedges": dict(self.hedges),
            "empty_words": dict(self.empty_words),
            "repeated_openers": dict(self.repeated_openers),
            "longest_sentence_words": self.longest_sentence_words,
            "long_sentences": self.long_sentences,
        }


def analyze(text: str) -> Wording:
    words = tokens(text)
    used: set[int] = set()
    # Hedges first: "i think" is a hedge even though "i" starts other phrases.
    hedges = _count(words, _HEDGE_PHRASES, used)
    empty = _count(words, _EMPTY_PHRASES, used)
    parts = sentences(text)
    lengths = [len(tokens(s)) for s in parts]
    lengths = [n for n in lengths if n > 0]
    openers = Counter(tokens(s)[0] for s in parts if tokens(s))
    return Wording(
        word_count=len(words),
        sentence_count=len(lengths),
        hedges=dict(sorted(hedges.items(), key=lambda kv: (-kv[1], kv[0]))),
        empty_words=dict(sorted(empty.items(), key=lambda kv: (-kv[1], kv[0]))),
        repeated_openers={w: n for w, n in openers.most_common() if n >= REPEATED_OPENER_MIN},
        longest_sentence_words=max(lengths) if lengths else None,
        long_sentences=sum(1 for n in lengths if n >= LONG_SENTENCE_WORDS),
    )
