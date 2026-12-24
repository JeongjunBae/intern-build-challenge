"""Bounded TypeSafe scoring for property pairs submitted for review."""

import json
from http.client import HTTPException
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def score_pairs(pairs, *, api_key, model):
    questions = {
        key: {
            "type": "noul",
            "instructions": f"Do the two listings in pair {key} describe the same physical property and unit?",
            "criteria": {
                "true": "The street spelling or formatting differs, but the address and other evidence support the same property and unit.",
                "false": "The street or building appears different, the unit differs, or the records only share generic property attributes.",
            },
        }
        for key in pairs
    }
    request = Request(
        "https://api.typesafe.ai/v1/systemone",
        data=json.dumps({"model": model, "state": {"pairs": pairs}, "questions": questions}).encode(),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with build_opener(NoRedirect()).open(request, timeout=8) as response:
            body = json.load(response)
    except (OSError, HTTPException, ValueError):
        return {}
    if not isinstance(body, dict):
        return {}
    answers, resolved_model = body.get("answers"), body.get("model")
    if not isinstance(answers, dict) or not isinstance(resolved_model, str) or not resolved_model:
        return {}
    scores = {}
    for key in pairs:
        answer = answers.get(key)
        if isinstance(answer, dict) and answer.get("type") == "noul":
            probability = answer.get("noul")
            if type(probability) in (float, int) and 0 <= probability <= 1:
                scores[key] = (float(probability), resolved_model[:120])
    return scores
