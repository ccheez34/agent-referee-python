"""review-5x3 and review-5x3-max receipts (review-multi-v1), checked against the vectors made by the server's own
receipt code (the same file as the JS client 0.13.0's test/fixtures/review-5x3-vectors.json), with the JS client's own
answers for each (tests/review-5x3-js-problems.json, from tests/js/gen_5x3_problems.mjs), and the request side."""
import copy
import json
import os
import re

import pytest

from agent_referee_client import AgentReferee, RefereeError, verify_review_outcome, verify_signature

HERE = os.path.dirname(__file__)
VX = json.load(open(os.path.join(HERE, "review-5x3-vectors.json"), encoding="utf-8"))
JS = json.load(open(os.path.join(HERE, "review-5x3-js-problems.json"), encoding="utf-8"))["cases"]
CASES = VX["cases"]


def check(c, **kw):
    opts = {"task": c["given"]["task"], "pieces": c["given"]["pieces"], **kw}
    return verify_signature(c["receipt"], [VX["public_key"]]), verify_review_outcome(c["receipt"], **opts)


def test_the_file_holds_17_cases():
    assert len(CASES) == 17
    assert set(JS) == {c["id"] for c in CASES}


@pytest.mark.parametrize("c", CASES, ids=[c["id"] for c in CASES])
def test_every_vector_gives_the_expected_result_and_the_js_clients_words(c):
    signed, out = check(c)
    assert signed, f"{c['id']}: every vector is signed with the run's key"
    assert (signed and out["ok"]) == c["expect"]["ok"], f"{c['id']}: {out['problems']}"
    if c["expect"]["ok"]:
        assert out["problems"] == []
        assert c["receipt"]["payload"]["result"]["verdict"] == c["expect"]["verdict"]
    assert out["problems"] == JS[c["id"]]["problems"]
    for tier in ("review-5x3", "review-5x3-max"):
        assert check(c, tier=tier)[1]["problems"] == JS[c["id"]][f"problems_as_{tier}"], tier


WANT = {
    "four-votes": r"Expected 5 reviewer votes",
    "same-company": r"five different AI companies",
    "efforts-on-5x3": r"A review-5x3 receipt records no reviewer efforts",
    "max-without-efforts": r"records each reviewer's effort",
    "max-effort-missing": r"effort recorded for .* is missing or malformed",
    "max-effort-bad-level": r"effort recorded for .* is missing or malformed",
    "wrong-verdict": r"the verdict should be",
    "two-pieces": r"lists 3 pieces; this one lists 2",
    "not-majority": r"decided by majority; this receipt names another rule",
    "wrong-tally": r"The vote tally doesn't match the votes",
    "wrong-unanimous": r"unanimous flag doesn't match the votes",
    "max-effort-bad-max-tokens": r"effort recorded for .* is missing or malformed",
    "max-effort-off-panel": r"reviewers\.efforts names a model that isn't on the panel",
}


def test_each_failing_vector_fails_for_its_own_reason():
    assert sorted(c["id"] for c in CASES if not c["expect"]["ok"]) == sorted(WANT)
    for cid, pat in WANT.items():
        c = next(x for x in CASES if x["id"] == cid)
        problems = check(c)[1]["problems"]
        assert any(re.search(pat, m) for m in problems), f"{cid}: {problems}"


def test_the_tier_asked_for_must_match():
    c = next(x for x in CASES if x["id"] == "valid-5x3")
    assert "This review is review-5x3, not review-5x3-max." in check(c, tier="review-5x3-max")[1]["problems"]
    assert check(c, tier="review-5x3")[1]["problems"] == []


def test_more_bad_answer_rooms_and_an_effort_off_the_panel_are_named():
    c = next(x for x in CASES if x["id"] == "valid-5x3-max")
    opts = {"task": c["given"]["task"], "pieces": c["given"]["pieces"]}
    m0 = c["receipt"]["payload"]["reviewers"]["models"][0]
    for bad in (0, -5, 1.5, "24000", None, True):
        p = copy.deepcopy(c["receipt"]["payload"])
        p["reviewers"]["efforts"][m0]["max_tokens"] = bad
        problems = verify_review_outcome(p, **opts)["problems"]
        assert any(re.search(r"effort recorded for .* is missing or malformed", m) for m in problems), f"{bad!r}: {problems}"
    p = copy.deepcopy(c["receipt"]["payload"])
    p["reviewers"]["efforts"]["someone/else"] = {"level": "high", "max_tokens": 24000}
    assert "reviewers.efforts names a model that isn't on the panel." in verify_review_outcome(p, **opts)["problems"]
    p = copy.deepcopy(c["receipt"]["payload"])
    p["reviewers"]["efforts"][m0]["max_tokens"] = 24000.0  # a whole number as JavaScript sees it
    assert verify_review_outcome(p, **opts)["problems"] == []
    assert verify_review_outcome(copy.deepcopy(c["receipt"]["payload"]), **opts)["problems"] == []


def test_review_takes_the_new_tiers_with_exactly_3_pieces_and_refuses_output_before_sending():
    sent = []

    class NoNet:
        def __call__(self, *a, **k):
            sent.append(a)
            raise AssertionError("not reached")

    ref = AgentReferee(url="https://example.invalid", public_keys=[VX["public_key"]], transport=NoNet())
    for tier in ("review-5x3", "review-5x3-max"):
        with pytest.raises(RefereeError, match="takes the work as pieces"):
            ref.review("t" * 20, "x", tier=tier)
        with pytest.raises(RefereeError, match="exactly 3 pieces"):
            ref.review("t" * 20, pieces=[{"text": "a"}, {"text": "b"}], tier=tier)
        with pytest.raises(RefereeError, match="no free allowance"):
            ref.review("t" * 20, pieces=[{"text": "a"}, {"text": "b"}, {"text": "c"}], tier=tier, free=True)
    with pytest.raises(RefereeError, match=r"multi-part tiers \(review-3x2, review-3x3, review-5x3, review-5x3-max\)"):
        ref.review("t" * 20, "x", pieces=[{"text": "a"}], tier="review")
    assert sent == []


SHAPES = json.load(open(os.path.join(HERE, "review-5x3-shape-js-problems.json"), encoding="utf-8"))["cases"]


@pytest.mark.parametrize("c", SHAPES, ids=[c["id"] for c in SHAPES])
def test_effort_shapes_and_a_model_that_isnt_text_get_the_js_clients_words(c):
    # efforts empty or null on review-5x3; a list or text on review-5x3-max; a model that isn't text (6.0's T1, T2)
    got = verify_review_outcome(copy.deepcopy(c["payload"]), task=c["given"]["task"], pieces=c["given"]["pieces"])
    assert got["ok"] is False
    assert got["problems"] == c["problems"]


def test_the_no_network_stand_in_is_the_path_a_request_takes():
    # 6.0's T3: the refusal test's stand-in must be what a request would reach, or "sent == []" proves nothing
    sent = []

    def no_net(method, url, headers, body, timeout):
        sent.append(url)
        raise AssertionError("stop here")

    ref = AgentReferee(url="https://example.invalid", public_keys=[VX["public_key"]], transport=no_net)
    with pytest.raises(Exception):
        ref.review("t" * 20, "x", free=True)
    assert len(sent) == 1 and sent[0].startswith("https://example.invalid/")
