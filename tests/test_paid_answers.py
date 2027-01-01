"""What was paid for isn't lost when an answer is: a paid join or review whose answer never comes, breaks off halfway or
comes from somewhere else, a proof store that fails, and a match in play over a bad connection. The twin of
test/paid-answers.test.mjs in the JavaScript client."""

import http.client
import json
import time

import pytest

from agent_referee_client import AgentReferee, MemoryProofStore, RefereeError, Seat


def reply(o, status=200, headers=None):
    return status, headers or {}, json.dumps(o).encode()


def short(o, status=200):
    """An answer that ends halfway without the connection saying so."""
    return status, {}, json.dumps(o).encode()[:9]


def page(status=200):
    return status, {}, b"<html>Sign in to this network</html>"


def dropped(*_):
    raise ConnectionResetError("the connection is gone")


def cut(*_):
    """An answer that ends halfway, and the connection says so."""
    raise http.client.IncompleteRead(b'{"seat_to', 40)


def in_turn(*steps):
    """Takes one step of a list for each call; the last one stays. A step is a function, which gets the payment."""
    left = list(steps)
    return lambda *a: (left.pop(0) if len(left) > 1 else left[0])(*a)


MATCH = {"match_id": "m1", "tier": "rps", "phase": "joining", "seats": [{"seat": "alpha", "joined": False}, {"seat": "beta", "joined": True}]}
WAITING = {**MATCH, "seats": [{"seat": "alpha", "joined": True}, {"seat": "beta", "joined": False}]}


def token(t="t1", match=None):
    return lambda *_: reply({"seat": "alpha", "seat_token": t, "match": match or {**MATCH, "phase": "commit"}})


def none(*_):
    return reply({"error": "No seat in this match was paid for with that payment."}, 404)


def no(status, error="no"):
    return lambda *_: reply({"error": error}, status)


class Wallet:
    """Signs a new proof for each 402."""

    wallet = "0x" + "1" * 40

    def __init__(self):
        self.signed = 0

    def payment_header(self, required, headers):
        self.signed += 1
        return f"proof-{self.signed}"


class Service:
    """A stand-in of the service behind its paywall, and a client with a wallet over it."""

    def __init__(self, join=token(), recover=none, status=lambda: reply(MATCH), review=lambda p: reply({}), store=None, **opts):
        self.join, self.recover, self.status, self.review, self.log = join, recover, status, review, []
        self.wallet, self.store = Wallet(), MemoryProofStore() if store is None else store
        opts = {"payer": self.wallet, "poll_s": 0.001, "timeout_s": 0.5, "public_keys": ["x"], **opts}
        self.ref = AgentReferee("https://x.test", proof_store=self.store, transport=self.transport, **opts)

    def transport(self, method, url, headers, body, timeout):
        path, pay = url[len("https://x.test"):], headers.get("X-PAYMENT")
        if path.endswith("/recover"):
            p = json.loads(body)["payment"]
            self.log.append(f"recover {p}")
            return self.recover(p)
        if path == "/matches/m1":
            return self.status()
        if pay is None and not json.loads(body or b"{}").get("seat_token"):
            return reply({"error": "payment required"}, 402)
        self.log.append(f"{path.split('/')[1]} {pay}")
        return self.review(pay) if path == "/review" else self.join(pay)

    @property
    def kept(self):
        return [e["proof"] for e in self.store.list()]


@pytest.mark.parametrize("join", [cut, lambda p: short({"seat_token": "t1"}), lambda p: page(), lambda p: reply({"seat": "alpha"}), lambda p: reply(None), lambda p: (200, {}, b"")],
                         ids=["breaks off", "ends early", "a page", "no token", "null", "empty"])
def test_a_paid_join_whose_200_cannot_be_used_is_recovered_with_one_payment(join):
    held = []
    s = Service(join=join, recover=lambda p: held.append(s.kept) or token("again")())
    assert s.ref.join("m1", "alpha").token == "again"
    assert s.log == ["join proof-1", "recover proof-1"]
    assert held == [["proof-1"]] and s.kept == [], "the proof stays in the store until the seat is back"


def test_a_join_that_was_not_paid_for_and_comes_back_without_a_token_is_an_error():
    ref = AgentReferee("https://x.test", transport=lambda m, u, h, b, t: reply({**MATCH, "demo": True}) if u.endswith("/matches/m1") else reply({"seat": "alpha"}))
    with pytest.raises(RefereeError, match="no seat token") as e:
        ref.join("m1", "alpha")
    assert e.value.status == 200


def test_the_answer_and_its_recovery_are_both_lost_and_the_next_join_asks_for_that_payment_first():
    s = Service(join=dropped, recover=in_turn(dropped, token("again")))
    with pytest.raises(RefereeError, match="the connection is gone"):
        s.ref.join("m1", "alpha")
    assert s.kept == ["proof-1"]
    # Another way to ask for the same seat is the same seat.
    assert s.ref.join("m1", "alpha", private_record=True).token == "again"
    assert s.log == ["join proof-1", "recover proof-1", "recover proof-1"] and s.wallet.signed == 1
    assert s.ref._unsettled == {} and s.kept == []
    # It has given its seat, so it isn't asked about before the next join: that would take the seat's token away.
    s.log.clear()
    with pytest.raises(RefereeError):
        s.ref.join_retries, s.recover = 0, none
        s.ref.join("m1", "alpha")
    assert s.log[0] == "join proof-2"


class Stopped(BaseException):
    """As Ctrl-C is: no Exception. (A real KeyboardInterrupt that got through would end the whole test run.)"""


def stopped(*_):
    raise Stopped


class NotAnOSError(Exception):
    """How the time-outs of some HTTP libraries come."""


def library_error(*_):
    raise NotAnOSError("read timeout")


@pytest.mark.parametrize("join, error", [(stopped, Stopped), (library_error, NotAnOSError)], ids=["Ctrl-C", "an error of the transport's own"])
def test_a_join_that_is_stopped_after_it_has_paid_is_asked_about_before_the_next_one_pays(join, error):
    s = Service(join=join, recover=token("again"))
    with pytest.raises(error):
        s.ref.join("m1", "alpha")
    assert s.log == ["join proof-1"] and s.kept == ["proof-1"]
    assert s.ref.join("m1", "alpha").token == "again"
    assert s.log == ["join proof-1", "recover proof-1"] and s.wallet.signed == 1 and s.kept == []


def test_a_join_that_is_stopped_before_it_has_paid_leaves_nothing_to_ask_about():
    s = Service()
    s.wallet.payment_header = stopped
    with pytest.raises(Stopped):
        s.ref.join("m1", "alpha")
    assert s.ref._unsettled == {} and s.kept == [] and s.log == []


def test_a_later_join_without_a_payment_of_its_own_still_asks_about_the_earlier_payment():
    begun = []
    s = Service(join=dropped, recover=lambda p: token("again")() if begun else none(), join_retries=0)
    with pytest.raises(RefereeError, match="the connection is gone"):
        s.ref.join("m1", "alpha")
    # The next join's first, unpaid request doesn't come through, and only then does the service have the seat.
    real = s.ref._transport

    def line(method, url, *rest):
        if "/join/" in url:
            begun.append(1)
            dropped()
        return real(method, url, *rest)

    s.ref._transport = line
    assert s.ref.join("m1", "alpha", private_record=True).token == "again" and s.wallet.signed == 1


def test_joins_that_end_without_a_payment_leave_nothing_behind_in_the_client():
    paid = Service(join=no(409)).ref
    free = AgentReferee("https://x.test", transport=lambda m, u, h, b, t: reply(MATCH) if u.endswith("/matches/m1") else reply({"error": "no"}, 403))
    for ref in (paid, free):
        with pytest.raises(RefereeError):
            ref.join("m1", "alpha")
        assert ref._unsettled == {}


@pytest.mark.parametrize("recover,status", [(dropped, 0), (no(503, "busy"), 503), (lambda p: page(), 200)])
def test_while_the_earlier_payments_fate_cannot_be_known_nothing_is_paid_again(recover, status):
    s = Service(join=dropped, recover=recover)
    for _ in range(3):
        with pytest.raises(RefereeError) as e:
            s.ref.join("m1", "alpha")
        assert e.value.status == status
    assert s.wallet.signed == 1 and s.kept == ["proof-1"]


def test_the_service_is_still_at_work_on_the_first_join_when_the_second_one_is_refused():
    arrived = []
    s = Service(join=lambda p: dropped() if p == "proof-1" else arrived.append(1) or reply({"error": "already taken"}, 409),
                recover=lambda p: token("first")() if arrived and p == "proof-1" else none())
    assert s.ref.join("m1", "alpha").token == "first"
    assert s.log == ["join proof-1", "recover proof-1", "join proof-2", "recover proof-2", "recover proof-1"]
    assert s.kept == []


def test_two_proofs_for_one_seat_are_both_kept_until_it_is_known_which_one_has_it():
    s = Service(join=dropped, recover=in_turn(none, dropped), join_retries=1)
    with pytest.raises(RefereeError, match="the connection is gone"):
        s.ref.join("m1", "alpha")
    assert s.log == ["join proof-1", "recover proof-1", "join proof-2", "recover proof-2", "recover proof-1"]
    assert s.kept == ["proof-1", "proof-2"]


def test_after_each_lost_join_every_open_payment_is_asked_about_the_newest_first():
    s = Service(join=dropped, recover=none, join_retries=2)
    with pytest.raises(RefereeError, match="the connection is gone"):
        s.ref.join("m1", "alpha")
    asked = [x.split("-")[-1] for x in s.log if x.startswith("recover")]
    assert asked == ["1", "2", "1", "3", "2", "1"] and s.kept == ["proof-1", "proof-2", "proof-3"]


def test_a_seat_recovered_while_the_service_still_waits_for_the_other_side_waits_for_the_match_to_begin():
    s = Service(join=dropped, recover=in_turn(token("early", WAITING), token("begun")),
                status=in_turn(lambda: reply(MATCH), lambda: reply(WAITING), lambda: reply(WAITING), lambda: reply({**WAITING, "phase": "commit"})))
    assert s.ref.join("m1", "alpha").token == "begun" and s.wallet.signed == 1


def test_if_that_wait_ends_without_the_other_side_nothing_was_charged_and_it_joins_once_more():
    s = Service(join=lambda p: dropped() if p == "proof-1" else token("second")(), recover=in_turn(token("early", WAITING), none),
                status=in_turn(lambda: reply(MATCH), lambda: reply(WAITING), lambda: reply(MATCH)))
    assert s.ref.join("m1", "alpha").token == "second" and s.wallet.signed == 2


@pytest.mark.parametrize("host,words", [(False, "The other side didn't show up. You were not charged"), (True, "the invite still works")])
def test_a_408_is_the_other_sides_absence_and_it_joins_again_without_asking_for_a_recovery(host, words):
    s = Service(join=no(408, "nobody came"), status=lambda: reply({**MATCH, **({"host_pays": "alpha"} if host else {})}), join_retries=2)
    with pytest.raises(RefereeError, match=words) as e:
        s.ref.join("m1", "alpha", **({"invite_wait_s": 30} if host else {}))
    assert e.value.status == 408 and e.value.body["error"] == "nobody came"
    assert s.log == [f"{'host' if host else 'join'} proof-{k}" for k in (1, 2, 3)]


@pytest.mark.parametrize("retries", [1, 5])
def test_at_a_408_an_older_open_payment_is_asked_about_before_it_says_that_nothing_was_charged(retries):
    # The first join's answer is lost while the service is still at work on it; it takes the seat after the second one.
    s = Service(join=in_turn(dropped, no(408)), recover=in_turn(none, token("late")), join_retries=retries)
    assert s.ref.join("m1", "alpha").token == "late"
    assert s.log == ["join proof-1", "recover proof-1", "join proof-2", "recover proof-1"] and s.kept == []
    # While that can't be known, it says so.
    s = Service(join=in_turn(dropped, no(408)), recover=in_turn(none, no(502, "bad gateway")), join_retries=retries)
    with pytest.raises(RefereeError, match="bad gateway"):
        s.ref.join("m1", "alpha")
    assert s.wallet.signed == 2 and s.kept == ["proof-1"]
    # It has no seat: the next try, or the 408 once the tries are used up.
    s = Service(join=in_turn(dropped, no(408)), recover=none, join_retries=retries)
    with pytest.raises(RefereeError, match="didn't show up. You were not charged"):
        s.ref.join("m1", "alpha")
    assert s.wallet.signed == retries + 1 and s.log.count("recover proof-1") == retries + 1


def test_a_first_look_that_shows_no_match_ends_the_join_before_anything_is_sent_or_paid():
    for look in (lambda: reply({"message": "sign in"}), dropped, lambda: short(MATCH), no(404)):
        s = Service(status=look)
        with pytest.raises(RefereeError):
            s.ref.join("m1", "alpha")
        assert (s.log, s.wallet.signed) == ([], 0)
    with pytest.raises(RefereeError, match="isn't a match") as e:
        Service(status=lambda: reply({"message": "sign in"})).ref.join("m1", "alpha")
    assert e.value.body == {"message": "sign in"}


def test_a_join_that_was_not_paid_for_is_asked_once():
    asked = []
    ref = AgentReferee("https://x.test", transport=lambda m, u, h, b, t: reply({**MATCH, "demo": True}) if u.endswith("/matches/m1") else asked.append(1) or page(503))
    with pytest.raises(RefereeError) as e:
        ref.join("m1", "alpha")
    assert e.value.status == 503 and len(asked) == 1


@pytest.mark.parametrize("status,times", [(409, 1), (403, 1), (400, 1), (402, 1), (302, 1), (503, 4), (429, 1)])
def test_a_payment_that_the_service_refuses_is_not_followed_by_another_one(status, times):
    s = Service(join=no(status, f"no ({status})"))
    with pytest.raises(RefereeError) as e:
        s.ref.join("m1", "alpha")
    assert (e.value.status, e.value.message) == (status, f"no ({status})") and s.wallet.signed == times


def test_a_402_that_the_wallet_will_not_pay_is_not_asked_again_also_when_an_older_payment_is_open():
    from agent_referee_client.pay import PaymentRefused

    s = Service(join=dropped, recover=in_turn(dropped, none))
    with pytest.raises(RefereeError, match="the connection is gone"):
        s.ref.join("m1", "alpha")
    asked = []

    def refuse(required, headers):
        asked.append(1)
        raise PaymentRefused("It costs more than max_micro.")

    s.wallet.payment_header = refuse
    with pytest.raises(RefereeError, match="refused before signing. Nothing was charged"):
        s.ref.join("m1", "alpha")
    assert len(asked) == 1 and s.kept == ["proof-1"]


def test_a_payment_that_did_claim_the_seat_in_a_match_that_is_over():
    over = {"seat": "alpha", "note": "over", "match": {**MATCH, "phase": "done", "receipt": {"a": 1}}}
    s = Service(join=dropped, recover=lambda p: reply(over))
    with pytest.raises(RefereeError, match="already over") as e:
        s.ref.join("m1", "alpha")
    assert e.value.body["match"]["receipt"]["a"] == 1 and "proof-1" not in json.dumps(e.value.body)
    assert s.kept == [] and s.ref._unsettled == {}


def test_a_try_that_fails_before_it_has_paid_asks_about_no_older_payment():
    s, down = Service(), []  # the connection is gone before the service can ask for a payment
    real = s.ref._transport
    s.ref._transport = lambda m, u, *rest: dropped() if down and "/join/" in u else real(m, u, *rest)
    assert s.ref.join("m1", "alpha").token == "t1"
    down.append(1)
    with pytest.raises(RefereeError, match="the connection is gone"):
        s.ref.join("m1", "alpha")
    assert (s.log, s.wallet.signed) == (["join proof-1"], 1)


def test_a_store_that_cannot_save_stops_the_join_at_once():
    class Full(MemoryProofStore):
        def save(self, key, proof, info=None):
            raise OSError("disk full")

    s = Service(store=Full())
    with pytest.raises(OSError, match="disk full"):
        s.ref.join("m1", "alpha")
    assert (s.log, s.wallet.signed, s.ref._unsettled) == ([], 1, {})


class Voided(Service):
    """A match in play for a recovered seat, whose token a recovery request that came late has voided."""

    def __init__(self, recover=token("newest"), line=lambda n, send: send(), pending=False):
        self.phase, self.good, self.steps, self.renew, self.line, self.pending = "commit", "voided by a late recovery", [], recover, line, pending
        store = MemoryProofStore()
        if pending:
            store.save("k", "proof-1", {"match_id": "m1", "seat": "alpha"})
        super().__init__(join=dropped, recover=in_turn(token("t1"), self.again), store=store,
                         status=lambda: reply({**MATCH, "phase": self.phase, "round": 1, "waiting_on": ["alpha"]}))

    def again(self, p):
        answer = self.renew(p)
        self.good = "newest"
        return answer

    def transport(self, method, url, headers, body, timeout):
        step = url.split("/m1/")[-1]
        if step not in ("commit", "reveal"):
            return super().transport(method, url, headers, body, timeout)
        held = json.loads(body)["seat_token"]
        self.steps.append((step, held))

        def send():
            if held != self.good:
                return reply({"error": "Invalid seat or seat_token."}, 403)
            self.phase = "reveal" if step == "commit" else "done"
            return reply({"ok": True})

        return self.line(len(self.steps), send)

    def seat(self):
        return self.ref.recover_pending(min_age_s=0)[0]["seat"] if self.pending else self.ref.join("m1", "alpha")

    @property
    def asked(self):
        return len([x for x in self.log if x.startswith("recover")])


@pytest.mark.parametrize("pending", [False, True])
def test_a_recovered_seat_whose_token_was_voided_asks_for_it_once_more_and_the_match_is_played(pending):
    v = Voided(pending=pending)
    seat = v.seat()
    assert seat.play(lambda: "rock")["phase"] == "done"
    assert v.steps == [("commit", "t1"), ("commit", "newest"), ("reveal", "newest")]
    assert v.log[-2:] == ["recover proof-1", "recover proof-1"]
    assert "proof-1" not in repr({k: x for k, x in vars(seat).items() if k != "client"}), "the seat doesn't show its payment"


def test_the_token_is_asked_for_again_if_that_answer_is_lost_but_not_for_ever():
    lost = Voided(recover=in_turn(dropped, token("newest")))
    assert lost.seat().play(lambda: "rock")["phase"] == "done" and lost.asked == 3
    other = Voided(recover=token("still not the one"))  # somebody else holds the seat now
    with pytest.raises(RefereeError, match="Invalid seat"):
        other.seat().play()
    assert other.steps == [("commit", "t1"), ("commit", "still not the one")]
    # Once it has the new token, a lost step is sent again with it: asking anew would only void one more.
    twice = Voided(line=lambda n, send: dropped() if n == 2 else send())
    assert twice.seat().play(lambda: "rock")["phase"] == "done"
    assert twice.steps[:3] == [("commit", "t1"), ("commit", "newest"), ("commit", "newest")] and twice.asked == 2


def test_the_match_ends_while_the_token_is_asked_for():
    def ended(p):
        v.phase = "done"
        return reply({"seat": "alpha", "note": "over", "match": {**MATCH, "phase": "done"}})

    v = Voided(recover=ended)
    assert v.seat().play()["phase"] == "done" and v.steps == [("commit", "t1")]


@pytest.mark.parametrize("status", [400, 404, 409, 422])
def test_no_other_refusal_has_to_do_with_the_token(status):
    v = Voided(line=lambda n, send: reply({"error": "no"}, status))
    with pytest.raises(RefereeError) as e:
        v.seat().play()
    assert e.value.status == status and (len(v.steps), v.asked) == (1, 1)


def test_a_seat_that_was_not_recovered_has_no_other_token_to_ask_for():
    gone = Voided(recover=none)
    with pytest.raises(RefereeError, match="No seat in this match"):
        gone.seat().play()
    plain = Voided()
    with pytest.raises(RefereeError, match="Invalid seat"):
        Seat(plain.ref, "m1", "alpha", "wrong", "rps").play()
    assert (plain.steps, plain.log) == ([("commit", "wrong")], [])


def test_a_store_that_cannot_remove_a_proof_never_costs_the_answer_paid_for():
    class Stuck(MemoryProofStore):
        def remove(self, key):
            raise OSError("in use")

    s = Service(store=Stuck())
    assert s.ref.join("m1", "alpha").token == "t1" and s.log == ["join proof-1"]
    back = Service(store=Stuck(), join=dropped, recover=token("again"))
    assert back.ref.join("m1", "alpha").token == "again"


def test_a_payer_that_cannot_read_the_settlement_never_costs_the_answer_paid_for():
    s = Service(review=lambda p: reply({"review_id": "r1"}))

    def settled(headers):
        raise ValueError("not a settlement")

    s.wallet.settled = settled
    assert s.ref.join("m1", "alpha").token == "t1" and s.ref.last_settlement is None
    assert s.ref._call("POST", "/review", {"task": "x"}, pay=True) == {"review_id": "r1"}


def test_recover_pending_with_two_proofs_for_one_seat_and_one_that_is_empty():
    store = MemoryProofStore()
    for k, p in (("k1", "proof-1"), ("k2", "proof-2"), ("k3", "")):
        store.save(k, p, {"match_id": "m1", "seat": "alpha"})
    s = Service(recover=lambda p: token("back")() if p == "proof-1" else none(), store=store)
    got = s.ref.recover_pending(min_age_s=0)
    assert [x["seat"].token for x in got] == ["back"] and s.kept == []


def test_recover_pending_gives_a_seat_back_also_when_nobody_can_look_at_its_match():
    s = Service(recover=lambda p: reply({"seat": "alpha", "seat_token": "t1"}), status=no(502))
    s.store.save("k1", "p1", {"match_id": "m1", "seat": "alpha"})
    [back] = s.ref.recover_pending(min_age_s=0)
    assert back["seat"].token == "t1" and back["seat"].tier is None and s.kept == []  # it asks for its tier when it plays


def test_recover_pending_right_after_a_crash_while_the_service_still_holds_the_seat_open():
    def held(recover, last):
        store = MemoryProofStore()
        store.save("k", "p1", {"match_id": "m1", "seat": "alpha"})
        return Service(recover=recover, status=in_turn(lambda: reply(WAITING), lambda: reply(last)), store=store)

    begun = {**MATCH, "phase": "commit"}
    s = held(in_turn(token("early", WAITING), token("later")), begun)  # the other side comes
    assert [x["seat"].token for x in s.ref.recover_pending(min_age_s=0)] == ["later"]
    assert s.log == ["recover p1", "recover p1"] and s.kept == []
    s = held(in_turn(token("early", WAITING), none), MATCH)  # it doesn't: the seat was released, and nothing was charged
    assert s.ref.recover_pending(min_age_s=0) == [] and s.kept == []
    s = held(in_turn(token("early", WAITING), dropped), begun)  # that can't be known now: the proof stays
    assert s.ref.recover_pending(min_age_s=0) == [] and s.kept == ["p1"]


@pytest.mark.parametrize("answer,goes", [
    (token(), True), (no(404), True), (no(409), True), (lambda p: page(403), True), (cut, False), (lambda p: short({"seat_token": "t"}), False), (lambda p: page(), False),
    (lambda p: reply({"seat": "alpha"}), False), (no(500), False), (lambda p: page(502), False), (lambda p: (302, {"location": "https://elsewhere.test/"}, b""), False)],
    ids=["a seat", "404", "409", "a 403 without words", "cut", "ends early", "a page", "no token", "500", "502", "302"])
def test_which_answers_let_a_saved_proof_go(answer, goes):
    s = Service(join=answer)
    try:
        s.ref._call("POST", "/join/rps", {"match_id": "m1", "seat": "alpha"}, pay=True, recoverable=True)
    except RefereeError:
        pass
    assert s.kept == ([] if goes else ["proof-1"])


@pytest.mark.parametrize("answer,why", [(lambda: short({"phase": "done"}), r"it isn't JSON \(.+\)\. If this request was paid for"), (lambda: page(), r"it isn't JSON \(.+\)\. If"), (lambda: (200, {}, b"\xff\xfe"), r"it isn't JSON"),
                                        (lambda: (200, {}, b""), r"it's empty\. If"), (lambda: reply(None), r"it isn't a JSON object\. If"), (lambda: reply("ok"), r"it isn't a JSON object\. If"),
                                        (lambda: reply([{"phase": "done"}]), r"it isn't a JSON object\. If"), (lambda: (200, {}, b"[" * 200_000), r"can't be used")])
def test_an_answer_that_cannot_be_read_is_an_error_and_after_a_step_only_its_acknowledgment_is_lost(answer, why):
    ref = AgentReferee("https://x.test", transport=lambda *a: answer())
    for ask in (ref.info, lambda: ref.status("m1"), lambda: ref.create(tier="rps", seats=["a", "b"]), lambda: ref.recover("m1", "p")):
        with pytest.raises(RefereeError, match=why) as e:
            ask()
        assert e.value.status == 200 and e.value.body == {"unreadable": True}
    assert ref._call("POST", "/matches/m1/commit", {}, ack_only=True) == {}


@pytest.mark.parametrize("answer,message", [(lambda: reply({"error": "no"}, 403), "no"), (lambda: page(403), "HTTP 403"), (lambda: short({"error": "no"}, 403), "HTTP 403"), (lambda: reply(None, 403), "HTTP 403")])
def test_a_refusal_keeps_its_own_words_where_it_has_any_and_its_status_where_it_has_not(answer, message):
    with pytest.raises(RefereeError) as e:
        AgentReferee("https://x.test", transport=lambda *a: answer()).info()
    assert (e.value.status, e.value.message) == (403, message)


class Playing:
    """A whole rps match for one seat, each request's answer first passed through ``line(path, answer, looks)``."""

    def __init__(self, line):
        self.phase, self.looks, self.calls, self.line = "commit", 0, [], line
        ref = AgentReferee("https://x.test", transport=self.transport, poll_s=0.001, timeout_s=0.5, public_keys=["x"])
        self.seat = Seat(ref, "m1", "alpha", "t", "rps")

    def transport(self, method, url, headers, body, timeout):
        path = url.split("/matches/m1")[1] or "look"
        if path == "look":
            self.looks += 1
            if self.phase == "waiting" and self.looks % 3 == 0:
                self.phase = "reveal"
            a = {**MATCH, "phase": "commit" if self.phase == "waiting" else self.phase, "round": 1}
        else:
            self.calls.append(path)
            if path == "/reveal":
                assert self.phase == "reveal", "nothing is revealed before the other side has committed"
            self.phase, a = {"/commit": "waiting", "/reveal": "done"}[path], {"ok": True}
        return self.line(path, a, self.looks)


@pytest.mark.parametrize("bad", [dropped, lambda: page(502), lambda: reply({"error": "slow down"}, 429), cut, lambda: short({"phase": "done"}), lambda: page(), lambda: reply({"message": "sign in"})],
                         ids=["dropped", "502", "429", "cut", "ends early", "a page", "a gateway's own JSON"])
def test_a_match_in_play_survives_every_look_that_gets_no_answer(bad):
    p = Playing(lambda path, a, looks: bad() if path == "look" and looks % 2 else reply(a))
    assert p.seat.play(lambda: "rock")["phase"] == "done" and p.calls == ["/commit", "/reveal"]


def test_a_step_whose_acknowledgment_cannot_be_read_was_taken():
    p = Playing(lambda path, a, looks: reply(a) if path == "look" else short(a))
    st = p.seat.play(lambda: "rock")
    assert (st["phase"], p.calls, st["acks"]) == ("done", ["/commit", "/reveal"], [])


def test_wait_for_ends_at_once_at_the_services_own_no_and_at_a_redirect_and_at_its_time_with_the_last_reason():
    def at(answer, timeout_s=5):
        with pytest.raises(RefereeError) as e:
            AgentReferee("https://x.test", transport=lambda *a: answer(), poll_s=0.001, timeout_s=timeout_s).wait_for("m1", lambda st: False)
        return e.value

    t = time.monotonic()
    assert at(no(404, "No such match.")).status == 404
    assert at(lambda: (302, {"location": "https://elsewhere.test/"}, b"")).body["redirect"] is True
    assert time.monotonic() - t < 2
    assert "the connection is gone" in at(dropped, 0.02).message
    late = at(lambda: reply(MATCH), 0.02)
    assert late.status == 0 and "Timed out" in late.message and late.body["match_id"] == "m1"
    assert "isn't a match" in at(lambda: reply({"message": "sign in"}), 0.02).message
    assert time.monotonic() - t < 4


@pytest.mark.parametrize("phase", ["done", "expired", "error"])
def test_wait_for_ends_when_the_match_is_over_whatever_was_waited_for(phase):
    ref = AgentReferee("https://x.test", transport=lambda *a: reply({**MATCH, "phase": phase}), poll_s=0.001, timeout_s=5)
    assert ref.wait_for("m1", lambda st: False)["phase"] == phase


def test_an_invites_guest_waits_on_through_looks_that_get_no_answer():
    looks = in_turn(lambda: reply(MATCH), dropped, lambda: page(502), lambda: short(MATCH), lambda: reply({**MATCH, "phase": "commit"}))
    asked = []

    def transport(method, url, headers, body, timeout):
        if url.endswith("/invite/join"):
            return reply({"seat": "beta", "seat_token": "g", "match": MATCH})
        asked.append(1)
        return looks()

    ref = AgentReferee("https://agentreferee.ai", transport=transport, poll_s=0.001)
    assert ref.accept_invite({"match_id": "a" * 24, "invite_token": "i"}).token == "g" and len(asked) == 5
