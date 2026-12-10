"""Five-reviewer receipts where one reviewer gave no answer: the service still signs five entries, the missing one as
cannot_assess with answered false, and 3 of the 5 entries must agree. Made by the service's own receipt code
(fourOfFive) and signed with a throwaway key; the JS client 0.13.0 accepts each of them too."""
import json
import os

import pytest

from agent_referee_client import verify_review_outcome, verify_signature

HERE = os.path.dirname(__file__)
VX = json.load(open(os.path.join(HERE, "four-of-five-vectors.json"), encoding="utf-8"))


@pytest.mark.parametrize("c", VX["cases"], ids=[c["id"] for c in VX["cases"]])
def test_a_receipt_with_one_reviewer_missing_checks_out(c):
    g = c["given"]
    assert verify_signature(c["receipt"], [VX["public_key"]])
    for tier in (None, c["tier"]):
        r = verify_review_outcome(c["receipt"], task=g["task"], output=g.get("output"), pieces=g.get("pieces"), tier=tier)
        assert r["problems"] == [] and r["ok"] is True
    votes = c["receipt"]["payload"]["votes"]
    missing = [v for v in votes if v.get("answered") is False]
    assert len(votes) == 5 and len(missing) == 1 and missing[0]["verdict"] == "cannot_assess"
    assert c["receipt"]["payload"]["result"]["verdict"] == c["expect"]
