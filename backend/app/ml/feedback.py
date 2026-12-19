"""Learning signal weights from closed cases.

A weight is the chance that its signal, alone, marks a real problem. A company starts from the
standard weights; once a signal has been on at least 20 closed cases, its weight becomes

    (credit + 20 x standard) / (closed + 20)

so the standard counts like 20 earlier cases and fades as reviews arrive. Credit is what the
signal earned on the cases that were real. A reviewer judges the record, not one reason, so the
credit of a real case is shared: each signal gets the chance that it was a cause, its weight
divided by the combined score. Without that, a weak signal that often appears beside a strong one
would be rated as if it were strong. Weights and credit depend on each other, so the two are worked
out in turn (this is expectation-maximisation for the noisy-OR score).

A signal never falls below the lowest alert level: it can lose priority, but it never goes silent,
so reviewers can still prove it right again.
"""

from collections import defaultdict
from collections.abc import Iterable

from app.ml.params import PRIOR_STRENGTH, STANDARD_WEIGHTS
from app.ml.scoring import LOWEST_ALERT, noisy_or

MIN_REVIEWED = 20
HIGHEST = 97
ROUNDS = 20  # the weights settle to a whole number well before this

Case = tuple[set[str], bool]  # (signal codes, was it a real problem)


def counts_by_code(cases: Iterable[Case]) -> dict[str, tuple[int, int]]:
    """{code: (closed cases with the signal, how many were real)}, in plain numbers."""
    seen: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for codes, real in cases:
        for code in codes:
            seen[code][0] += 1
            seen[code][1] += int(real)
    return {code: (n, hits) for code, (n, hits) in seen.items()}


def learned_weights(cases: list[Case]) -> dict[str, int]:
    """Every code's weight: learned where there are enough closed cases, else the standard."""
    cases = [(sorted(codes & STANDARD_WEIGHTS.keys()), real) for codes, real in cases]
    closed = {code: n for code, (n, _) in counts_by_code(cases).items() if n >= MIN_REVIEWED}
    weights: dict[str, float] = dict(STANDARD_WEIGHTS)
    for _ in range(ROUNDS if closed else 0):
        credit: dict[str, float] = defaultdict(float)
        for codes, real in cases:
            if real and codes:
                combined = noisy_or(weights[code] for code in codes)
                for code in codes:
                    credit[code] += weights[code] / combined
        for code, n in closed.items():
            prior = PRIOR_STRENGTH * STANDARD_WEIGHTS[code]
            weights[code] = (100 * credit[code] + prior) / (n + PRIOR_STRENGTH)
    return {
        code: min(max(round(weight), LOWEST_ALERT), HIGHEST) if code in closed else round(weight)
        for code, weight in weights.items()
    }
