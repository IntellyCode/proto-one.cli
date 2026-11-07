"""Bradley-Terry scores from pairwise preferences."""

import math
from collections import defaultdict

PRIOR_GAMES = 1.0


def fit(outcomes: list[tuple[str, str]], iterations: int = 200) -> dict[str, float]:
    """Returns the Bradley-Terry log-strength of every item in `outcomes`, centred on zero.

    Each outcome is `(winner, loser)`. Every item also plays `PRIOR_GAMES` virtual wins and losses
    against a reference of strength 1, so an item with only wins or only losses has a finite
    score. The fit runs the minorisation-maximisation updates of Hunter (2004).
    """
    wins: defaultdict[str, float] = defaultdict(float)
    games: defaultdict[str, defaultdict[str, float]] = defaultdict(lambda: defaultdict(float))
    for winner, loser in outcomes:
        wins[winner] += 1.0
        games[winner][loser] += 1.0
        games[loser][winner] += 1.0
    strength = dict.fromkeys(games, 1.0)
    for _ in range(iterations):
        strength = {
            item: (wins[item] + PRIOR_GAMES)
            / (
                2 * PRIOR_GAMES / (strength[item] + 1.0)
                + sum(n / (strength[item] + strength[other]) for other, n in games[item].items())
            )
            for item in strength
        }
    logs = {item: math.log(value) for item, value in strength.items()}
    mean = sum(logs.values()) / len(logs) if logs else 0.0
    return {item: value - mean for item, value in logs.items()}


def probability(scores: dict[str, float], a: str, b: str) -> float:
    """Returns the fitted probability that `a` is preferred to `b`."""
    return 1.0 / (1.0 + math.exp(scores[b] - scores[a]))
