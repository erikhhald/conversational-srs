"""Optimize FSRS parameters from review history. Output JSON to stdout.

Reads every FSRS review in review_logs (`fit_logs`) — rows whose log_json is a
ReviewLog, which only a question asked and answered writes
(scripts/evidence.py). A partial credit (`{"credit": …}`) and an observation
log something else, and those are skipped — runs the FSRS optimizer to fit the 21 weights, and writes
the result plus a user-chosen desired_retention into the "fsrs" block of
config.json. Existing cards are left untouched — new parameters apply at each
card's next review.

Note: the optimizer needs ~512 qualifying reviews (Review-state, non-same-day)
to actually re-fit; below that it returns the FSRS defaults unchanged. The
desired_retention knob is independent and takes effect immediately.

Usage: python3 optimize.py [retention]   # e.g. python3 optimize.py 0.85
"""

import argparse
import json
import sys
from datetime import datetime, timezone

from db import STAMP, get_connection, load_config, save_config


def fit_logs(conn) -> list[dict]:
    """The ReviewLogs (as dicts) the optimizer fits on, each card's in order.

    Only retrieval events are fit on, and a ReviewLog is the one row shape
    that names its card. Whatever else is logged isn't one.
    """
    logs = (json.loads(r[0]) for r in conn.execute(
        "SELECT log_json FROM review_logs ORDER BY card_id, reviewed_at, id"))
    return [log for log in logs if "card_id" in log]


def optimize(retention: float) -> dict:
    if not 0.70 <= retention <= 0.99:
        return {"error": f"retention must be between 0.70 and 0.99, got {retention}"}

    try:
        from fsrs import Optimizer, ReviewLog
        from fsrs.scheduler import DEFAULT_PARAMETERS
    except ImportError:
        return {"error": 'FSRS optimizer not installed. Run: pip install "fsrs[optimizer]"'}

    conn = get_connection()
    try:
        logs = [ReviewLog.from_dict(log) for log in fit_logs(conn)]
    finally:
        conn.close()
    total = len(logs)

    params = Optimizer(logs).compute_optimal_parameters()
    weights_are_default = [round(p, 6) for p in params] == [round(p, 6) for p in DEFAULT_PARAMETERS]

    config = load_config()
    prev = config.get("fsrs", {})
    # Preserve user-set scheduling keys (learning_steps/relearning_steps and any
    # future additions) by merging over the previous block; only the optimizer's
    # own outputs below are overwritten. Optimizing must never silently reset the
    # deck's same-day-repeat policy.
    config["fsrs"] = {
        **prev,
        "parameters": [float(p) for p in params],
        "desired_retention": retention,
        "optimized_at": datetime.now(timezone.utc).strftime(STAMP),
        "review_count_at_optimization": total,
        "weights_are_default": weights_are_default,
    }
    save_config(config)

    return {
        "status": "ok",
        "total_reviews": total,
        "weights_are_default": weights_are_default,
        "min_reviews_for_weights": 512,
        "previous_retention": prev.get("desired_retention", 0.9),
        "desired_retention": retention,
        "parameters": config["fsrs"]["parameters"],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("retention", type=float, nargs="?", default=0.9)
    args = parser.parse_args()
    result = optimize(args.retention)
    print(json.dumps(result))
    if "error" in result:
        sys.exit(1)
