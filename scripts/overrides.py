"""Post-scheduling due-date overrides.

FSRS decides how *long* a card should wait; an override decides which calendar
slot that lands in. Each one runs after the scheduler, may move only `due`, and
never touches `card_json` — so the memory state stays exactly what FSRS computed
and the optimizer keeps learning from an unbiased history. scripts/evidence.py
applies the chain to every review and partial credit.

To add a rule: write a function taking (Placement, its resolved settings) and
returning a new due datetime (or None to leave it alone), then register it in
OVERRIDES and give it a DEFAULTS entry. DEFAULTS below is the only copy of each default value —
config.json overrides it key by key.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from fsrs import Rating

# Every override's settings and their defaults — the one copy of these numbers.
# config.json's "overrides" block updates an entry key by key.
DEFAULTS = {
    "hard_min_interval": {"enabled": True, "days": 1},
    "day_granularity": {"enabled": True},
}


def settings_for(name: str, settings: dict | None = None) -> dict:
    """This override's settings: its DEFAULTS entry updated from config's block."""
    return {**DEFAULTS[name], **(settings or {})}


@dataclass
class Placement:
    """Everything an override needs to judge where a card should land."""
    due: datetime        # the date proposed so far
    now: datetime
    rating: Rating


def hard_min_interval(p: Placement, opts: dict) -> datetime | None:
    """Only an *Again* should bring a card back the same day.

    FSRS's learning steps keep a *Hard* on a sub-day step too (it interpolates
    within the step rather than graduating), which we don't want for free-text
    practice — so floor a same-day Hard to one day out.
    """
    if p.rating is not Rating.Hard:
        return None
    floor = p.now + timedelta(days=opts["days"])
    return floor if p.due < floor else None


def day_granularity(p: Placement, opts: dict) -> datetime | None:
    """Collapse a due date onto the day it falls on.

    Scheduling here is discrete: a card is due on a *day*, not at a moment.
    topic.py then draws uniformly from everything due, so a time of day would
    only impose an ordering the deck doesn't want — and would hide a card for
    part of the very day it came due.

    Sub-day placements collapse too. A 10-minute learning step becomes "today",
    which is what it already meant in practice: what actually keeps such a card
    from coming straight back is the draw's per-card cooldown
    (`fsrs_state.COOLDOWN`), not its due time.

    Registered last, so the day-counting overrides above settle on a day first
    and this only strips the clock off their answer.
    """
    floored = p.due.replace(hour=0, minute=0, second=0, microsecond=0)
    return floored if floored != p.due else None


# Applied in order; each sees the date the previous one settled on.
OVERRIDES = (
    ("hard_min_interval", hard_min_interval),
    ("day_granularity", day_granularity),
)


def apply_overrides(due: datetime, now: datetime, rating: Rating,
                    config: dict) -> tuple[datetime, list[str]]:
    """Run the override chain over a freshly scheduled due date.

    Returns the final date and the names of the overrides that moved it, which
    scripts/evidence.py logs so a shifted date is explicable rather than odd.
    """
    settings = config.get("overrides", {})
    applied = []
    for name, override in OVERRIDES:
        opts = settings_for(name, settings.get(name))
        if not opts["enabled"]:
            continue
        moved = override(Placement(due, now, rating), opts)
        if moved is not None and moved != due:
            due = moved
            applied.append(name)
    return due, applied
