"""A step of a match in play (commit, reveal, submit) is sent until the service has it: one that never arrives is a
forfeit of a match that was paid for. And a match that is decided without a reveal gives its result, not an error.
The twin of test/steps.test.mjs in the JavaScript client."""

import http.client
import json
import time

import pytest

from agent_referee_client import AgentReferee, RefereeError, Seat


def reply(o, status=200, headers=None):
    return status, headers or {}, json.dumps(o).encode()


def page(status=200):
    return status, {}, b"<html>Sign in to this network</html>"


def lost():
    raise ConnectionResetError("the connection is gone")


def cut():
    raise http.client.IncompleteRead(b'{"ok":', 40)


NEXT = {"commit": "reveal", "reveal": "done", "submit": "done"}


class Room:
    """One match as the service keeps it: each step is taken once, the public status names the seats it still waits for,
    and the other side is two looks slower than this one. ``line(action, n, send)`` is the connection for the nth time
    that this step is sent."""

    def __init__(self, tier="rps", line=lambda a, n, send: send(), status=None, step=None, **opts):
        self.phase = "submit" if tier == "judge" else "commit"
        self.tier, self.line, self.status, self.step = tier, line, status, step
        self.took, self.sent, self.waits, self.looks, self.mine = [], [], [], 0, False
        opts = {"poll_s": 0.001, "timeout_s": 0.5, "public_keys": ["x"], **opts}
        self.ref = AgentReferee("https://x.test", transport=self.transport, **opts)
        self.seat = Seat(self.ref, "m1", "alpha", "t1", tier)

    def take(self, action, body):
        if self.step:
            return self.step(action, body, self)
        if (body["seat"], body["seat_token"]) != ("alpha", "t1"):
            return reply({"error": "Invalid seat or seat_token."}, 403)
        if self.phase != action:
            return reply({"error": f'Not accepting this (phase "{self.phase}").'}, 409)
        if self.mine:
            return reply({"error": "Already taken."}, 409)
        self.mine, self.looks = True, 0
        self.took.append((action, body))
        return reply({"ok": True, "ack": {"payload": {"step": action}}})

    def transport(self, method, url, headers, body, timeout):
        parts = url.split("/matches/m1")[1].strip("/")
        if parts:
            self.sent.append(parts)
            self.waits.append(timeout)
            return self.line(parts, self.sent.count(parts), lambda: self.take(parts, json.loads(body)))
        if self.mine:
            self.looks += 1
            if self.looks > 2:
                self.phase, self.mine = NEXT[self.phase], False
        st = {"match_id": "m1", "tier": self.tier, "phase": self.phase, "waiting_on": [] if self.phase == "done" else ["beta"] if self.mine else ["alpha", "beta"]}
        if self.tier != "judge":
            st["round"] = 1
        return reply(self.status(st, self) if self.status else st)

    def go(self):
        return self.seat.submit("our side") if self.tier == "judge" else self.seat.play(lambda: "rock")


def test_a_seat_that_does_not_know_its_tier_yet_asks_the_match():
    # recover_pending gives such a seat back when nobody could look at its match: a seed played in rps is a forfeit.
    room = Room()
    room.seat.tier = None
    assert room.go()["phase"] == "done" and room.took[1][1]["value"] == "rock" and room.seat.tier == "rps"
    room = Room("judge")
    room.tier, room.seat.tier = "judge-3x2", None
    assert room.seat.submit(["part one", "part two"])["phase"] == "done"
    assert room.took[0][1]["pieces"] == [{"text": "part one"}, {"text": "part two"}]


STEPS = [("rps", "commit"), ("rps", "reveal"), ("judge", "submit")]


def after(send, then):
    send()
    return then()


FAULTS = {  # what happens to the first try, and how often the step is sent then
    "never arrives": (lambda send: lost(), 2),
    "arrives, its answer is lost": (lambda send: after(send, lost), 1),
    "a gateway's 502 before it arrives": (lambda send: reply({}, 502), 2),
    "a 502 after it arrived": (lambda send: after(send, lambda: page(502)), 1),
    "a 429": (lambda send: reply({"error": "slow down"}, 429), 2),
    "an answer that breaks off": (lambda send: after(send, cut), 1),
    "no answer in time": (lambda send: (_ for _ in ()).throw(TimeoutError("timed out")), 2),
}


@pytest.mark.parametrize("tier,step", STEPS)
@pytest.mark.parametrize("what", FAULTS)
def test_a_step_without_an_answer_is_sent_again_only_if_the_match_still_waits_for_this_seat(tier, step, what):
    fault, sends = FAULTS[what]
    m = Room(tier, line=lambda a, n, send: fault(send) if a == step and n == 1 else send())
    assert m.go()["phase"] == "done"
    assert [a for a, _ in m.took].count(step) == 1, "taken once"
    assert m.sent.count(step) == sends


def test_what_is_sent_again_is_the_very_same_step_and_its_acknowledgment_is_kept():
    bodies = []

    def step(action, body, m):
        bodies.append((action, body))
        if len(bodies) == 1:
            return reply({}, 503)
        m.mine, m.looks = True, 0
        return reply({"ack": {"payload": {"step": action}}})

    m = Room(step=step)
    m.go()
    assert [a for a, _ in bodies] == ["commit", "commit", "reveal"]
    assert bodies[0][1] == bodies[1][1]
    mine = m.seat.mine[0]
    assert bodies[0][1]["commitment"] == mine["commitment"]
    assert (bodies[2][1]["value"], bodies[2][1]["nonce"]) == (mine["value"], mine["nonce"])
    assert [a["payload"]["step"] for a in m.seat.acks] == ["commit", "reveal"]


def test_a_commit_and_a_reveal_name_their_round_and_a_submit_has_none():
    play, judged = Room(), Room("judge")
    play.go()
    judged.go()
    assert [(a, b["round"]) for a, b in play.took] == [("commit", 1), ("reveal", 1)]
    assert [(a, sorted(b)) for a, b in judged.took] == [("submit", ["position", "seat", "seat_token"])]


def test_a_connection_that_has_gone_silent_does_not_use_up_a_step():
    m, judged = Room(), Room("judge")
    looks, real = [], m.ref._transport

    def watching(method, url, headers, body, timeout):
        if method == "GET":
            looks.append(timeout)
        return real(method, url, headers, body, timeout)

    m.ref._transport = watching
    m.go()
    judged.go()
    assert set(looks) == {30.0} and m.waits == [30.0, 30.0]
    assert judged.waits == [330.0]  # the last submit is answered after the judging, which can take minutes
    quick = Room(http_timeout_s=5)
    quick.go()
    assert quick.waits == [5, 5]


def test_a_match_that_is_not_decided_is_never_given_back_as_a_result():
    # As after a commit that the network delivered a round late: the service has counted it for round 2, which now waits
    # for a reveal.
    def status(st, m):
        if len(m.took) == 2:
            m.phase = "reveal"
            return {**st, "phase": "reveal", "round": 2, "waiting_on": ["alpha"]}
        return st

    m = Room(status=status)
    with pytest.raises(RefereeError) as e:
        m.go()
    assert e.value.status == 409 and m.sent == ["commit", "reveal", "commit"]


@pytest.mark.parametrize("tier,step", STEPS)
def test_the_first_try_arrives_after_the_match_was_asked_and_the_second_ones_409_means_taken(tier, step):
    late = []

    def line(a, n, send):
        if a != step:
            return send()
        if n == 1:
            late.append(send)
            return lost()
        late[0]()
        return send()

    m = Room(tier, line=line)
    assert m.go()["phase"] == "done"
    assert m.sent.count(step) == 2 and [a for a, _ in m.took].count(step) == 1


@pytest.mark.parametrize("tier,step", STEPS)
@pytest.mark.parametrize("status", [400, 403, 409, 422, 302])
def test_the_services_own_no_to_a_step_is_an_error_at_once_and_so_is_a_redirect(tier, step, status):
    m = Room(tier, line=lambda a, n, send: reply({"error": "no"}, status, {"location": "https://elsewhere.test/"}) if a == step else send())
    with pytest.raises(RefereeError) as e:
        m.go()
    assert e.value.status == status and m.sent.count(step) == 1


def test_after_a_try_without_an_answer_a_no_other_than_a_409_is_still_an_error():
    m = Room(line=lambda a, n, send: lost() if n == 1 else reply({"error": "Invalid seat or seat_token."}, 403))
    with pytest.raises(RefereeError, match="Invalid seat"):
        m.go()
    assert m.sent == ["commit", "commit"]


def test_a_step_that_no_answer_ever_comes_to_is_given_up_when_the_clients_time_is_over():
    m, t = Room(line=lambda a, n, send: lost(), timeout_s=0.05), time.monotonic()
    with pytest.raises(RefereeError, match="the connection is gone"):
        m.go()
    assert len(m.sent) > 2 and time.monotonic() - t < 2


def test_a_step_is_not_sent_again_once_the_match_has_gone_on_nor_needs_the_status_to_name_the_seats():
    def on(st, m):
        if m.mine and m.phase == "commit":
            m.phase, m.mine = "reveal", False
            return {**st, "phase": "reveal", "waiting_on": ["alpha", "beta"]}
        return st

    gone = Room(line=lambda a, n, send: after(send, lost) if a == "commit" and n == 1 else send(), status=on)
    assert gone.go()["phase"] == "done" and gone.sent == ["commit", "reveal"]
    for names in ({}, {"waiting_on": None}):  # an older service, or one that doesn't say
        old = Room(line=lambda a, n, send: after(send, lost) if n == 1 else send(), status=lambda st, m: {**{k: v for k, v in st.items() if k != "waiting_on"}, **names})
        assert old.go()["phase"] == "done" and old.sent == ["commit", "commit", "reveal", "reveal"]


def test_the_next_round_has_begun_when_the_match_is_asked_and_the_old_step_is_not_sent_into_it():
    rnd = [1]

    def line(a, n, send):
        if a == "commit" and n == 1:
            rnd[0] = 2
            lost()
        return send()

    m = Room(line=line, status=lambda st, m: {**st, "round": rnd[0]})
    assert m.seat.play_round("rock")["round"] == 2 and m.sent == ["commit"]


def test_the_other_side_never_commits_and_play_gives_the_result_without_revealing_anything():
    def over(phase, extra):
        def status(st, m):
            if m.mine or m.phase == phase:
                m.phase = phase
                return {**st, "phase": phase, "waiting_on": [], **extra}
            return st

        return status

    m = Room(status=over("done", {"result": {"winner": "alpha", "by_forfeit": True}}))
    st = m.go()
    assert st["result"]["winner"] == "alpha" and m.sent == ["commit"]
    assert [a["payload"]["step"] for a in st["acks"]] == ["commit"]
    for phase in ("expired", "error"):  # over without a result: the status is the answer too
        m = Room(status=over(phase, {}))
        assert m.go()["phase"] == phase and m.sent == ["commit"]


@pytest.mark.parametrize("answer,ok", [(lost, True), (lambda: reply({}, 503), True), (lambda: reply({"error": "Nothing to retry."}, 409), True), (lambda: reply({"error": "no"}, 403), False)])
def test_judging_again_leaves_it_to_the_match_to_say_where_it_stands(answer, ok):
    m = Room("judge", line=lambda a, n, send: answer(), status=lambda st, m: {**st, "phase": "done"})
    if ok:
        assert m.seat.retry_judge()["phase"] == "done"
    else:
        with pytest.raises(RefereeError, match="no"):
            m.seat.retry_judge()
    assert m.sent == ["retry-judge"]


def test_judging_again_is_asked_for_until_an_answer_comes_while_the_match_still_stands_at_its_error():
    m = Room("judge", line=lambda a, n, send: lost() if n < 3 else reply({"ok": True}), status=lambda st, m: {**st, "phase": "error" if len(m.sent) < 3 else "done", "waiting_on": []})
    assert m.seat.retry_judge()["phase"] == "done" and m.sent == ["retry-judge"] * 3
    alone = Room("judge", line=lambda a, n, send: lost(), status=lambda st, m: {**st, "phase": "done" if m.sent else "error", "waiting_on": []})
    assert alone.seat.retry_judge()["phase"] == "done" and alone.sent == ["retry-judge"]  # the service began again by itself


@pytest.mark.parametrize("rnd", [None, 0, 1])
def test_a_lost_submit_is_sent_again_whatever_the_status_says_of_a_round(rnd):
    m = Room("judge", line=lambda a, n, send: lost() if n == 1 else send(), status=lambda st, m: {**st, "round": rnd})
    assert m.go()["phase"] == "done" and m.sent == ["submit", "submit"]


@pytest.mark.parametrize(
    "line,sends,message",
    [
        (lambda a, n, send: lost() if n < 3 else reply({"ok": True}), 3, "here the next match"),
        (lambda a, n, send: reply({"error": "This series is over."}, 409), 1, "series is over"),
        (lambda a, n, send: lost() if n == 1 else reply({"error": "This series is over."}, 409), 2, "series is over"),
    ],
)
def test_a_rematch_is_asked_for_until_an_answer_comes_and_the_services_no_is_an_error(line, sends, message):
    m = Room(line=line, status=lambda st, m: {**st, "phase": "done", "rematch": {"next_match_id": "m2"}})

    def join(match_id, seat, **kw):
        raise RuntimeError(f"here the next match {match_id} would be joined as {seat}")

    m.ref.join = join
    with pytest.raises(Exception, match=message):
        m.seat.rematch()
    assert len(m.sent) == sends


def test_waiting_for_the_other_sides_rematch_goes_on_through_looks_without_an_answer():
    looks = []

    def transport(method, url, headers, body, timeout):
        if url.endswith("/rematch"):
            return reply({"ack": None, "rematch": {"next_match_id": None}})
        if url.endswith("/matches/m1"):
            looks.append(1)
            if len(looks) < 3:
                return lost() if len(looks) == 1 else reply({}, 502)
            return reply({"phase": "done", "rematch": {"next_match_id": "m2"}})
        return reply({"error": "here the next match would be joined"}, 418)

    ref = AgentReferee("https://x.test", poll_s=0.001, timeout_s=0.5, transport=transport)
    with pytest.raises(RefereeError, match="the next match would be joined"):
        Seat(ref, "m1", "alpha", "t1", "rps").rematch()
    assert len(looks) == 3


def test_a_rematch_that_nobody_could_look_for_says_that_and_not_that_the_other_side_did_not_ask():
    m = Room(line=lambda a, n, send: reply({"ok": True}), status=lambda st, m: lost())
    with pytest.raises(RefereeError, match="the connection is gone"):
        m.seat.rematch(timeout_s=0.01)


def test_a_rematch_that_the_other_side_does_not_want_ends_at_its_time():
    m = Room(line=lambda a, n, send: reply({"ok": True}), status=lambda st, m: {**st, "phase": "done", "rematch": None})
    with pytest.raises(RefereeError, match="didn't ask for a rematch in time. Nothing was charged"):
        m.seat.rematch(timeout_s=0.01)
