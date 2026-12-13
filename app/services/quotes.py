"""Quote verification: is a signal's quote really in its source text?

Plain string matching, no AI:
1. Normalise quote and body: lowercase, collapse whitespace, straight quotes;
   the quote also loses punctuation at its edges.
2. Exact substring of the body -> "verified", score 1.0.
3. Otherwise slide a window of the quote's length over the body (starting
   at each word) and keep the best difflib ratio. >= 0.90 -> "close_match",
   below -> "not_found".

Normalising keeps a map back to the original characters, so the app can
highlight the matching span in the source.
"""

import re
import string
from dataclasses import dataclass
from difflib import SequenceMatcher

CLOSE_MATCH = 0.90
MAX_BODY_CHARS = 200_000  # 200 KB of text

# Curly quotes and similar marks become straight ones.
STRAIGHTEN = str.maketrans({"‘": "'", "’": "'", "‚": "'", "‛": "'", "´": "'", "`": "'",
                            "“": '"', "”": '"', "„": '"', "‟": '"'})
EDGE_CHARS = string.punctuation + string.whitespace


@dataclass(frozen=True)
class QuoteCheck:
    status: str          # verified | close_match | not_found
    score: float         # 0 to 1
    start: int | None    # span of the best match in the ORIGINAL body, if any
    end: int | None


def normalise_with_map(text: str) -> tuple[str, list[int]]:
    """Normalised text plus, for each of its characters, the index of the
    original character it came from."""
    out: list[str] = []
    index: list[int] = []
    previous_space = False
    for i, ch in enumerate(text):
        if ch.isspace():
            if not previous_space:
                out.append(" ")
                index.append(i)
            previous_space = True
            continue
        previous_space = False
        for low in ch.translate(STRAIGHTEN).lower():
            out.append(low)
            index.append(i)
    return "".join(out), index


def normalise_quote(quote: str) -> str:
    text, _ = normalise_with_map(quote)
    return text.strip(EDGE_CHARS)


ANCHOR_MIN_LEN = 4        # words shorter than this are too common to anchor on
ANCHOR_MAX_HITS = 400     # skip words that appear this often in the body
SNAP = 12                 # also try word starts this close to an anchor


def word_starts(text: str) -> list[int]:
    return [0] + [i + 1 for i, ch in enumerate(text) if ch == " " and i + 1 < len(text)]


def candidate_starts(quote: str, body: str) -> list[int]:
    """Window starts worth checking: wherever one of the quote's words occurs
    in the body, line the quote up on it. A >= 0.90 match shares most of its
    words with the quote, so it always produces such an anchor; this avoids
    scoring every word of a 200 KB transcript."""
    starts: set[int] = set()
    frequent: list[tuple[int, list[int], int]] = []  # (hit count, hits, offset) for very common words
    has_anchor_words = False
    offset = 0
    for word in quote.split(" "):
        if len(word) >= ANCHOR_MIN_LEN:
            has_anchor_words = True
            hits, at = [], body.find(word)
            while at >= 0 and len(hits) <= ANCHOR_MAX_HITS:
                hits.append(at)
                at = body.find(word, at + 1)
            if len(hits) <= ANCHOR_MAX_HITS:
                starts.update(max(0, h - offset) for h in hits)
            else:
                frequent.append((len(hits), hits, offset))
        offset += len(word) + 1
    if not has_anchor_words:  # only short words: check every word start
        return word_starts(body)
    if not starts and frequent:  # every word is very common: use the rarest
        _, hits, word_offset = min(frequent, key=lambda f: f[0])
        starts.update(max(0, h - word_offset) for h in hits)
    if not starts:  # none of the quote's words are in the body
        return []
    # Snap each anchor to nearby word starts so windows begin on a word.
    word_start_set = set(word_starts(body))
    snapped = {s + d for s in starts for d in range(-SNAP, SNAP + 1) if s + d in word_start_set}
    return sorted(snapped | starts)


def best_window(quote: str, body: str) -> tuple[float, int]:
    """Best SequenceMatcher ratio of the quote against body windows of the
    same length, and where that window starts."""
    best, best_start = 0.0, 0
    width = len(quote)
    matcher = SequenceMatcher(None, autojunk=False)
    matcher.set_seq2(quote)  # seq2 is cached, so it is the fixed one
    for start in candidate_starts(quote, body):
        matcher.set_seq1(body[start:start + width])
        # Cheap upper bounds first; skip windows that cannot beat the best.
        if matcher.real_quick_ratio() <= best or matcher.quick_ratio() <= best:
            continue
        ratio = matcher.ratio()
        if ratio > best:
            best, best_start = ratio, start
            if best >= 0.999:
                break
    return best, best_start


def check(quote: str, body: str | None) -> QuoteCheck:
    """Verify a quote against its source body."""
    q = normalise_quote(quote or "")
    if not q or not body:
        return QuoteCheck("not_found", 0.0, None, None)
    norm_body, index = normalise_with_map(body)

    at = norm_body.find(q)
    if at >= 0:
        return QuoteCheck("verified", 1.0, index[at], index[at + len(q) - 1] + 1)

    score, start = best_window(q, norm_body)
    score = round(score, 3)
    if score >= CLOSE_MATCH:
        end = min(start + len(q), len(norm_body)) - 1
        return QuoteCheck("close_match", score, index[start], index[end] + 1)
    return QuoteCheck("not_found", score, None, None)


# ---- In-call timestamps -----------------------------------------------------

# A time at the start of a line: "[00:00:40] Anil: ...", "(12:31) ...",
# "00:01:05.000 --> 00:01:09.000" (VTT cue) or "10:42 Kabir: ...".
LINE_TIME = re.compile(r"^[ \t]*[\[(]?(\d{1,2}:\d{2}(?::\d{2})?)(?:[.,]\d+)?[\])]?", re.MULTILINE)
TIMED_KINDS = ("call", "transcript", "chat")  # emails and other notes have no in-call times


def timestamp_before(body: str | None, start: int | None) -> str | None:
    """The last line-start time at or before character `start` of the body,
    so a quote can be cited as "said at 00:00:40". None if there is none."""
    if not body or start is None:
        return None
    found = None
    for match in LINE_TIME.finditer(body, 0, start + 1):
        found = match.group(1)
    return found


def quote_timestamp(kind: str, body: str | None, result: QuoteCheck) -> str | None:
    """Timestamp for a checked quote, only for sources that are spoken or chat."""
    if kind not in TIMED_KINDS:
        return None
    return timestamp_before(body, result.start)
