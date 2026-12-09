"""Diagnostic connection only: no trade intents, fills, or account changes."""
import json
from paper_quote_provenance import assess
from paper_replay_coordinator import WORKERS

def inspect(worker, observation):
    if worker not in WORKERS or not isinstance(observation, dict):
        raise ValueError("invalid observation")
    kind = observation.get("event","snapshot")
    result = {"worker":worker,"event":kind,"execution_enabled":False,
              "status":"observation_only"}
    if kind == "ENTRY_EXIT_BOOK":
        row = {"attributes":[{"key":k,"value":json.dumps(v)} for k,v in observation.items()]}
        try:
            book = assess(row)
            result.update(status=book["timing_status"],ticker=book["book"]["ticker"],
                          quote_timestamp_verified=False)
        except (ValueError,KeyError,TypeError,ArithmeticError):
            result.update(status="invalid_book")
    return result
