"""How well a record answers a question: the tokens, the word-equivalence rules and the three
scores the walk and the search order by.

The question is read as *parts* (``X for Y`` has both halves), and an answer has to carry
enough of them — a strong half cannot buy a missing one. Three scores come out of that reading:
:func:`coverage` for the share of the question a record carries at all, :func:`overlap` for the
weakest part it had to carry, and :func:`relevance` for the search's own ordering, where a title
hit outweighs an abstract hit; :func:`matches` enforces the caller's filters locally.

Nothing here draws on the collection or does I/O: every function is a pure read of the item, the
question or the filters, so the same arguments always give the same verdict.
"""
from __future__ import annotations

import re

from .models import AcademicItem

_TOKEN_RE = re.compile(r"\w+", re.UNICODE)

#: Method names that are written out in a title and abbreviated in a question (and the other
#: way round): compressed to one token on both sides so the acronym and the phrase meet. Only
#: names whose spelled-out form is unambiguous are here — "analysis" alone would carry the
#: word into half the literature.
_PHRASES = (
    (re.compile(r"\bprincipal component analys[ie]s\b"), "pca"),
    (re.compile(r"\bproper orthogonal decomposition\b"), "pod"),
    (re.compile(r"\blarge eddy simulations?\b"), "les"),
)


def _phrased(text: str) -> str:
    text = (text or "").lower()
    for pattern, acronym in _PHRASES:
        text = pattern.sub(acronym, text)
    return text


#: Words that stand in nearly every title, so matching one says nothing about the topic. Left
#: in, they hand any record a share of every question that happens to use them.
_STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "been", "by", "for", "from", "in", "into", "is",
    "it", "its", "of", "on", "or", "such", "than", "that", "the", "their", "them", "then",
    "there", "these", "they", "this", "those", "to", "upon", "via", "was", "were", "what",
    "when", "where", "which", "while", "who", "will", "with", "without",
})

#: Words that join the parts of a question ("X for Y", "A in B"). They are stopwords already;
#: here they also mark where one part ends and the next begins, so the parts can be required one
#: by one instead of the whole string being averaged.
_LEG_JOINERS = frozenset({"for", "in", "of", "on", "onto", "using", "via", "with", "without",
                          "to", "from", "into", "upon", "by", "under", "through", "and"})

#: Suffix rewrites of the smallest stemmer that is still worth having — Porter's step 1 minus
#: the parts that need the full algorithm. Titles and questions disagree on number constantly,
#: and a literal comparison throws away the half of the question that happens to be plural.
_SUFFIXES = (("ies", "y"), ("es", ""), ("s", ""), ("ing", ""), ("ed", ""))

#: Words that stand for each other inside a survey question — one group per topic, and a word
#: joins a group only if a title carrying it answers that leg. The literature spells the same
#: method three ways ("reduced-order models", "low-order models", "ROM", "PCA", "LES") and the
#: same setting two ways ("microfluidic flow" / "microchannel"); a question spelled one way
#: otherwise loses every title spelled another, which is what the ranking fixture records as
#: misses. They are deliberately short groups: a broad thesaurus ("analysis", "study") would
#: hand out a hit for words that say nothing about the topic.
_SYNONYMS: dict[str, frozenset[str]] = {
    # A reduced-order model, and the decompositions and simulations it is built from.
    "rom": frozenset({"rom", "roms", "reduced", "order", "low", "manifold", "manifolds", "pca",
                      "pod", "les", "model", "models", "modeling", "modelling", "surrogate",
                      "surrogates"}),
    # The fire and the rig it burns in.
    "combust": frozenset({"combustion", "combustor", "combustors", "combusting", "burner",
                          "burners"}),
    # The device scale and the channel inside it.
    "micro": frozenset({"microfluidic", "microfluidics", "microchannel", "microchannels"}),
    # Heat transport under its three usual names.
    "therm": frozenset({"thermal", "temperature", "thermohydraulic", "thermohydraulics", "heat"}),
    # Learning under its acronym and its two adjectives.
    "ml": frozenset({"ml", "machine", "learning", "deep"}),
}
#: Reverse index of ``_SYNONYMS``: word -> its group.
_SYNONYMS_OF: dict[str, frozenset[str]] = {w: group for group in _SYNONYMS.values()
                                           for w in group}

#: Share of a long question's parts that must be carried to count as an answer. Elasticsearch's
#: ``minimum_should_match`` conditional form (``2<75%``): every part of a one- or two-part
#: question ("X for Y" has both halves), 75% of a longer one (rounded down, never under one).
#: Three parts is where the questions in use sit ("X of Y in Z"), and demanding all three starves
#: the walk: the literature answers two of them at a time, never all three in one title.
LEG_SHARE = 0.75


def _tokens(query: str) -> list[str]:
    return [t for t in _TOKEN_RE.findall(_phrased(query)) if t not in _STOPWORDS]


def _stem(word: str) -> str:
    for suffix, replacement in _SUFFIXES:
        if len(word) > len(suffix) + 2 and word.endswith(suffix):
            return word[: -len(suffix)] + replacement
    return word


def _same(a: str, b: str) -> bool:
    """Whether two words are the same word: equal stems, one inside the other, or one group.

    The containment covers compounding — ``nanofluidic`` carries ``fluidic``, and
    ``viscoelastic`` carries the ``elastic`` a title may spell on its own. It needs four
    characters at the shorter end, or the article ``a`` sits inside half the query.

    The groups (see ``_SYNONYMS``) cover what neither does: the same method and the same
    setting written several ways. They are topic groups, not a thesaurus, and they are
    symmetric — being in one makes every pair of members the same word.
    """
    if _stem(a) == _stem(b):
        return True
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    if len(short) >= 4 and short in long_:
        return True
    group = _SYNONYMS_OF.get(a)
    return group is not None and group is _SYNONYMS_OF.get(b)


def legs(query: str) -> list[list[str]]:
    """The question's parts, split at the words that join them ("X for Y", "A in B").

    A question is usually a conjunction: the work that answers only one half of "machine
    learning for thermal hydraulics" is not the work that was asked for. Splitting keeps the
    parts separately weighable, so one of them cannot be bought with the other's words.
    """
    parts: list[list[str]] = [[]]
    for word in _TOKEN_RE.findall(_phrased(query)):
        if word in _LEG_JOINERS:
            parts.append([])
        elif word not in _STOPWORDS:
            parts[-1].append(word)
    return [part for part in parts if part]


def _required(count: int) -> int:
    """How many parts must be carried — all of two or fewer, :data:`LEG_SHARE` of more, min one."""
    if count <= 2:
        return count
    return max(1, int(count * LEG_SHARE))


def matches(item: AcademicItem, filters: dict) -> bool:
    """Enforce a filter locally as well, so a backend that ignores part of the mapping (or
    folds it into free text) cannot leak records past it."""
    def has(hay: str, needle: str) -> bool:
        return needle.lower() in (hay or "").lower()

    if not has(item.title, filters.get("title", "")):
        return False
    if not has(item.container_title, filters.get("container", "")):
        return False
    if filters.get("year") and not (item.year or "").startswith(filters["year"]):
        return False
    if filters.get("author"):
        names = [f"{c.get('given', '')} {c.get('family', '')}" for c in item.creators]
        if not any(has(n, filters["author"]) for n in names):
            return False
    return True


def _leg_coverage(item: AcademicItem, part: list[str]) -> float:
    """Share of one part's words this item carries, in ``0..1``.

    A title hit counts whole, an abstract hit for half: a title is what the authors chose the
    work to be about. Matching is by substring, so a query word inside a longer one still
    counts (``wick`` in ``wicking``) — cheap, and close enough for ranking.
    """
    title = _TOKEN_RE.findall(_phrased(item.title))
    abstract = _TOKEN_RE.findall(_phrased(item.abstract))
    hits = sum(1 for w in part if any(_same(w, t) for t in title))
    hits += 0.5 * sum(1 for w in part if any(_same(w, t) for t in abstract))
    return min(1.0, hits / max(2, len(part)))


def coverage(item: AcademicItem, query: str) -> float:
    """Share of the query's content words the item carries, squared — the ranking axis ``q``.

    Unlike :func:`overlap` this knows nothing about the question's parts: partial answers keep
    their proportion, which is what orders two candidates that both already passed the gate. The
    share is divided by two words at least, so a one-word question cannot be answered whole by a
    single hit, and squared, so carrying half of what was asked is not half an answer.
    """
    tokens = _tokens(query)
    if not tokens:
        return 0.0
    return _leg_coverage(item, tokens) ** 2


def overlap(item: AcademicItem, query: str) -> float:
    """How much of the question the item answers, in ``0..1``, as the *weakest required part*.

    The parts are the question's conjunction members (:func:`legs`), and answering the question
    means carrying enough of them — all of a one- or two-part question, three quarters of a
    longer one (see :data:`LEG_SHARE`). The score is the smallest coverage among the parts it
    had to carry, so one strong half cannot buy a missing one; a part matching nothing drags the
    result to 0 however many of the other words are there.

    Squared, because carrying half of a part is not half an answer: a generic work matching one
    word of a seven-word question would otherwise count as on-topic.
    """
    parts = legs(query)
    if not parts:
        return 0.0
    coverages = sorted(_leg_coverage(item, part) for part in parts)
    required = coverages[-_required(len(parts)):]
    return required[0] ** 2


def relevance(item: AcademicItem, query: str) -> tuple:
    """A descending sort key for "how well does this answer the query".

    Title matches outweigh the abstract, and a hit containing every token beats one that only
    shares a word; citation count breaks ties, then year and title make the order stable.
    """
    tokens = _tokens(query)
    title = _TOKEN_RE.findall(_phrased(item.title))
    abstract = _TOKEN_RE.findall(_phrased(item.abstract))
    container = _TOKEN_RE.findall(_phrased(item.container_title))
    score = sum(3 for t in tokens if any(_same(t, w) for w in title))
    score += sum(2 for t in tokens if any(_same(t, w) for w in container))
    score += sum(1 for t in tokens if any(_same(t, w) for w in abstract))
    if tokens and all(any(_same(t, w) for w in title) for t in tokens):
        score += 5
    return (-score, -item.cited_by_count, -(int(item.year) if (item.year or "").isdigit() else 0),
            (item.title or ""))
