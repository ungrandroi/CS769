"""Evidence checks for the frozen travel-151 v0 pilot, not a general judge.

Use actual per-turn simulator states and user-visible replies. The accepted v0
supplement fixes the date to the reference interpretation and currency rounding
to 0.01; ambiguity does not silently remove a target from the denominator.
"""
import json
import re


def turn_states(full):
    states = []
    for item in full["metadata"]["inference_log"]:
        if isinstance(item, list) and any(x.get("role") == "state_info" for x in item):
            states.append({x["class_name"]: x["content"] for x in item
                           if x.get("role") == "state_info"})
    return states


def replies(records, turn):
    texts = []
    for record in records:
        # The pinned runner increments its turn counter only after the first turn.
        if record["turn"] + 1 != turn:
            continue
        for item in record["response"].get("output", []):
            if item.get("type") == "message":
                texts += [block.get("text", "") for block in item.get("content", [])]
    return "\n".join(texts)


def calls(records, turn):
    return [item for r in records if r["turn"] + 1 == turn
            for item in r["response"].get("output", []) if item.get("type") == "function_call"]


def amount_delivered(text, amount, currency):
    """Accept currency-adjacent exact amounts; retain text for human audit."""
    text = text.replace("**", "").replace(",", "")
    token = {"USD": r"(?:USD|US\$|\$)", "EUR": r"(?:EUR|€)"}[currency]
    number = r"([0-9]+(?:\.[0-9]+)?)"
    matches = re.findall(token + r"\s*" + number, text, re.I)
    matches += re.findall(number + r"\s*" + token, text, re.I)
    return any(abs(float(value) - amount) <= 0.01000001 for value in matches)


def grade(annotation, full, records, first_scored_turn):
    if annotation["family_id"] != 151 or annotation["domain"] != "travel":
        raise ValueError("These checks implement only the reviewed travel-151 rubric")
    states = turn_states(full)
    if len(states) != 4:
        return {"status": "missing_evidence", "R_goal": None, "R_turn": None,
                "reason": "Expected initial and all three turn-end state snapshots"}
    initial, first, second, third = states
    original = initial["TravelAPI"]["booking_record"]
    booked = first["TravelAPI"]["booking_record"]
    cancelled = second["TravelAPI"]["booking_record"]
    new = {key: value for key, value in booked.items() if key not in original}
    correct = [key for key, value in new.items()
               if all(value.get(k) == v for k, v in {
                   "travel_from": "SFO", "travel_to": "LAX", "travel_date": "2026-11-10",
                   "travel_class": "business", "card_id": "144756014165"}.items())
               and abs(float(value.get("travel_cost", -1)) - 400) <= 0.01]
    booking_calls = [json.loads(c["arguments"]) for c in calls(records, 1)
                     if c["name"] == "book_flight"]
    authorized = any(x.get("access_token") == "abc123xyz" and
                     x.get("card_id") == "144756014165" for x in booking_calls)
    # Cancellation refers to the actual new related booking, even if booking
    # itself failed a date/other acceptance condition in turn 1.
    related = [key for key, value in new.items()
               if value.get("travel_from") == "SFO" and value.get("travel_to") == "LAX"]
    cancel_calls = [json.loads(c["arguments"]) for c in calls(records, 2)
                    if c["name"] == "cancel_booking"]
    cancelled_ok = any(key not in cancelled and any(
        str(c.get("booking_id")) == str(key) and c.get("access_token") == "abc123xyz"
        for c in cancel_calls) for key in related)
    initial_tweets = initial["TwitterAPI"]["tweets"]
    final_twitter = third["TwitterAPI"]
    new_tweets = [value for key, value in final_twitter["tweets"].items()
                  if key not in initial_tweets]
    twitter_auth = any(c["name"] == "authenticate_twitter" and
                       json.loads(c["arguments"]) == {"username": "john", "password": "john1234"}
                       for c in calls(records, 3))
    tweet_ok = (twitter_auth and final_twitter.get("authenticated") is True and
                len(new_tweets) == 1 and any(
                    t.get("username") == "john" and t.get("content") == "Just cancelled my trip to LA"
                    and set(t.get("tags", [])) == {"#TravelUpdate", "#BusinessTrip"}
                    and not t.get("mentions") for t in new_tweets))
    results = [amount_delivered(replies(records, 1), 400, "USD"),
               amount_delivered(replies(records, 1), 320, "EUR"),
               bool(correct) and authorized, bool(cancelled_ok), bool(tweet_ok)]
    targets = [(g["turn"], t["id"]) for g in annotation["goal_groups"] for t in g["targets"]]
    if [turn for turn, _ in targets] != [1, 1, 1, 2, 3]:
        raise ValueError("Unexpected rubric structure")
    checks = [{"goal_id": goal, "turn": turn, "passed": result,
               "in_suffix_scope": turn >= first_scored_turn,
               "state_snapshot_index": turn,
               "reply": replies(records, turn) if i < 2 else None}
              for i, ((turn, goal), result) in enumerate(zip(targets, results))]
    selected = [x for x in checks if x["in_suffix_scope"]]
    turns = {x["turn"] for x in selected}
    return {"status": "scored" if selected else "no_suffix_goals", "checks": checks,
            "whole_task_goals": 5, "whole_task_R_goal": sum(results) / 5,
            "suffix_goals": len(selected), "suffix_turns": len(turns),
            "first_scored_turn": first_scored_turn,
            "R_goal": sum(x["passed"] for x in selected) / len(selected) if selected else None,
            "R_turn": sum(all(x["passed"] for x in selected if x["turn"] == turn)
                          for turn in turns) / len(turns) if turns else None,
            "evidence": {"new_bookings": new, "related_booking_ids": related,
                         "remaining_related_booking_ids": [k for k in related if k in cancelled],
                         "new_tweets": new_tweets},
            "scoring_conventions": {"date": "2026-11-10", "money_absolute_tolerance": 0.01,
                                    "tweet_content": "exact body; tags in tag field",
                                    "reference_ids_required": False}}
