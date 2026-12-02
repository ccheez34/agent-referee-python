"""review-5 and review-3-pro receipts, checked against the signed vectors made by the server's own code (the same files
as the JS client 0.12.0's test/fixtures: review5-vectors.json and review3pro-vectors.json), and the request side."""
import json
import os

import pytest

from agent_referee_client import AgentReferee, RefereeError, verify_review_outcome, verify_signature

HERE = os.path.dirname(__file__)
FILES = {"review-5": "review5-vectors.json", "review-3-pro": "review3pro-vectors.json"}
V = {t: json.load(open(os.path.join(HERE, f), encoding="utf-8")) for t, f in FILES.items()}
CASES = [(t, c) for t, v in V.items() for c in v["cases"]]


def test_both_files_hold_13_cases_with_three_valid_ones():
    for t, v in V.items():
        assert v["tier"] == t
        assert len(v["cases"]) == 13
        assert sum(1 for c in v["cases"] if c["expect"]["ok"]) == 3


@pytest.mark.parametrize("tier,c", CASES, ids=[f"{t}:{c['id']}" for t, c in CASES])
def test_every_vector_gives_the_expected_result(tier, c):
    sig = verify_signature(c["receipt"], [V[tier]["public_key"]])
    out = verify_review_outcome(c["receipt"], task=c["given"]["task"], output=c["given"]["output"])
    if c["expect"]["ok"]:
        assert sig, f"{c['id']}: signature"
        assert out["problems"] == [], f"{c['id']}: {out['problems']}"
        assert c["receipt"]["payload"]["result"]["verdict"] == c["expect"]["verdict"]
    else:
        assert not sig or not out["ok"], f"{c['id']} passed every check ({c['expect']['reason']})"
        if c["id"] != "bad-signature":
            assert sig, f"{c['id']}: its signature is good; the outcome check must catch it"


def test_the_messages_match_the_js_client_word_for_word():
    def problems(tier, cid):
        c = next(x for x in V[tier]["cases"] if x["id"] == cid)
        return verify_review_outcome(c["receipt"], task=c["given"]["task"], output=c["given"]["output"])["problems"]

    assert "The reviewers aren't from five different AI companies." in problems("review-5", "same-company")
    assert "The reviewers aren't from three different AI companies." in problems("review-3-pro", "same-company")
    assert "A review-5 is decided by majority; this receipt names another rule." in problems("review-5", "wrong-rule")
    assert "A review-3-pro is decided by majority; this receipt names another rule." in problems("review-3-pro", "wrong-rule")
    assert "Expected 3 reviewer votes, the receipt has 2." in problems("review-3-pro", "two-votes")


@pytest.mark.parametrize("tier,cid", [("review-5", "valid-pass"), ("review-3-pro", "valid-pass")])
def test_a_unanimous_flag_that_doesnt_match_the_votes_is_refused(tier, cid):
    c = json.loads(json.dumps(next(x for x in V[tier]["cases"] if x["id"] == cid)))
    c["receipt"]["payload"]["result"]["unanimous"] = True  # its votes aren't all the same
    out = verify_review_outcome(c["receipt"], task=c["given"]["task"], output=c["given"]["output"])
    assert not out["ok"] and "The receipt's unanimous flag doesn't match the votes." in out["problems"]


class Recorder:
    def __init__(self, answer):
        self.answer, self.sent = answer, []

    def __call__(self, method, url, headers, body, timeout=None):
        self.sent.append((method, url))
        return 200, {}, json.dumps(self.answer).encode()


@pytest.mark.parametrize("tier", ["review-5", "review-3-pro"])
def test_the_client_sends_the_tier_and_checks_the_answer(tier):
    c = next(x for x in V[tier]["cases"] if x["id"] == "valid-split")
    p = c["receipt"]["payload"]
    t = Recorder({"review_id": p["review_id"], "tier": tier, "result": p["result"], "votes": p["votes"], "receipt": c["receipt"]})

    class Payer:
        wallet = p.get("payer") or "0x00000000000000000000000000000000000000a1"

    ref = AgentReferee(transport=t, payer=Payer(), proof_store=False, public_keys=[V[tier]["public_key"]])
    out = ref.review(c["given"]["task"], c["given"]["output"], tier=tier)
    assert len(t.sent) == 1 and t.sent[0][1].endswith(f"/{tier}"), t.sent
    assert out["check"]["ok"], out["check"]["problems"]


@pytest.mark.parametrize("tier", ["review-5", "review-3-pro"])
def test_free_pieces_and_unknown_tiers_are_refused_before_anything_is_sent(tier):
    t = Recorder({})
    ref = AgentReferee(transport=t, proof_store=False)
    with pytest.raises(RefereeError, match="no free allowance"):
        ref.review("Translate hola into English.", "hello", tier=tier, free=True)
    with pytest.raises(RefereeError, match="pieces are for the multi-part tiers"):
        ref.review("Translate hola into English.", pieces=[{"text": "a"}], tier=tier)
    with pytest.raises(RefereeError, match="tier must be"):
        ref.review("Translate hola into English.", "hello", tier="review-6")
    assert t.sent == []
