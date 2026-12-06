"""A car's name, each part said once (KAN-1028; KAN-919's rule).

auto-i's texts often repeat what the line already says: a model description
that starts with the brand, a variant name that starts with the model group
(«Volkswagen Golf» + «Golf GTI»), a trim the variant name already ends with.
The SPA's `modules/vehicle/vehicleLabels.ts::vehicleLabel` says each once;
this is the same rule for the labels the server builds and hosts store, so
the two never disagree. Words are compared whole and case-insensitively;
nothing is dropped from the middle of a text.
"""

from collections.abc import Iterable


def _words(text: str) -> list[str]:
    return text.split()


def _same_words(a: list[str], b: list[str]) -> bool:
    return len(a) == len(b) and all(x.lower() == y.lower() for x, y in zip(a, b, strict=True))


def without_leading_words(prefix: str | None, text: str) -> str:
    """`text` without `prefix` at its start, whole words only; `text` itself when it does not start with it."""

    if not prefix:
        return text
    head = _words(prefix)
    every = _words(text)
    if not head or len(head) > len(every) or not _same_words(every[: len(head)], head):
        return text
    return " ".join(every[len(head) :])


def ends_with_words(text: str, tail: str | None) -> bool:
    """Whether `text` ends with `tail`, whole words only."""

    if not tail:
        return False
    end = _words(tail)
    every = _words(text)
    return 0 < len(end) <= len(every) and _same_words(every[len(every) - len(end) :], end)


def vehicle_label_parts(parts: Iterable[str | None]) -> list[str]:
    """The parts of a car's name, each said once: a part's start that repeats
    the line so far — the whole line, its trailing parts or the brand — is
    dropped, and a part the line already ends with is left out. Empty parts
    are skipped."""

    said: list[str] = []
    for raw in parts:
        if raw is None or not raw.strip():
            continue
        part = raw.strip()
        prefixes = [" ".join(said[i:]) for i in range(len(said))] + ([said[0]] if said else [])
        for prefix in prefixes:
            rest = without_leading_words(prefix, part)
            if rest != part:
                part = rest
                break
        if not part or ends_with_words(" ".join(said), part):
            continue
        said.append(part)
    return said


def vehicle_label(parts: Iterable[str | None]) -> str:
    """`vehicle_label_parts` as one line."""

    return " ".join(vehicle_label_parts(parts))
