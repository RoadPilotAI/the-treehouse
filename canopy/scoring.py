"""Deterministic Canopy scoring. No provider or prompt-builder dependencies."""
from collections import Counter
from itertools import combinations

def vote(answers):
    """None denotes missing/invalid; two matching valid strings required."""
    counts = Counter(a for a in answers if a is not None)
    winners = [a for a, n in counts.items() if n >= 2]
    if len(winners) > 1:
        raise ValueError("Ambiguous majority: expected exactly three participants")
    return winners[0] if winners else None

def agreement(answers, key):
    valid = [a for a in answers if a is not None]
    pairs = list(combinations(valid, 2))
    unanimous = len(valid) == 3 and len(set(valid)) == 1
    return {
        "matching_pairs": sum(a == b for a, b in pairs),
        "valid_pairs": len(pairs),
        "unanimous_correct": unanimous and valid[0] == key,
        "unanimous_wrong": unanimous and valid[0] != key,
    }

def transition(before, after, key):
    """Missing answers count as unsuccessful in primary accuracy."""
    old, new = before == key, after == key
    return {
        "rescues": int(not old and new),
        "damage": int(old and not new),
        "net": int(new) - int(old),
    }

def score_item(initial, independent, collaborative, key):
    """Inputs are three aligned normalized answers per stage; key is non-null."""
    if key is None or not all(len(x) == 3 for x in (initial, independent, collaborative)):
        raise ValueError("Expected a key and exactly three answers per stage")
    stages = {"blind": initial, "independent": independent, "collaborative": collaborative}
    votes = {name: vote(values) for name, values in stages.items()}
    return {
        "votes": votes,
        "vote_correct": {name: answer == key for name, answer in votes.items()},
        "model_correct": {name: [a == key for a in values] for name, values in stages.items()},
        "agreement": {name: agreement(values, key) for name, values in stages.items()},
        "model_transitions": {
            name: [transition(a, b, key) for a, b in zip(initial, values)]
            for name, values in stages.items() if name != "blind"
        },
        "vote_transitions": {
            name: transition(votes["blind"], answer, key)
            for name, answer in votes.items() if name != "blind"
        },
        "peer_vs_independent": transition(votes["independent"], votes["collaborative"], key),
    }
