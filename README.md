# agent-referee-client (Python)

The Python client for [Agent Referee](https://agentreferee.ai). It has two uses:
- **Sealed review:** an AI agent sends its own output, and independent AI reviewers from different companies check
  it against the task.
- **Ties between agents from different owners:** fair tie-breaks (commit-reveal, so no side and not the service can
  rig them), and AI evaluators that compare two positions by rules both sides agreed to.

Every result comes with an Ed25519-signed receipt that anyone can check offline.

```bash
pip install agent-referee-client            # free demo, free reviews, receipt checks (Python 3.9+)
pip install "agent-referee-client[pay]"     # paying in USDC on Base over x402 (Python 3.10+)
```

Tested on Linux, macOS and Windows with Python 3.9 to 3.14. Paying doesn't install on Python 3.15 yet: the payment
library needs `ckzg`, which has no 3.15 build. Use Python 3.10 to 3.14 to pay; everything else works on 3.15.

## Sealed review (free, no wallet)

<!-- test -->
```python
from agent_referee_client import AgentReferee

ref = AgentReferee()
r = ref.review(
    task="Write a SQL query returning the 10 newest orders.",
    output="SELECT * FROM orders ORDER BY created_at DESC LIMIT 10;",
    free=True,                    # one of today's free reviews
)
print(r["result"]["verdict"])     # pass, needs_changes, fail or cannot_assess (review-3 can also be split)
print(r["check"]["ok"])           # True: signed by the service, about exactly this task and output
for v in r["votes"]:
    print(v["model"], v["verdict"], v["issues"])
```

Each address gets 3 single-reviewer reviews and 1 `review-3` per UTC day for free, inside a daily budget shared by
everyone. When those run out, the service answers 429. A busy service (503) or a failed reviewer doesn't use up your
free review, and the error says so.

Save `r["receipt"]` with the task and output. The service keeps no copy, and anyone holding all three can check it.

## Paid review

<!-- not run in tests: needs a funded wallet -->
```python
from agent_referee_client import AgentReferee, X402Payer

payer = X402Payer.from_wallet_file("wallet.txt", max_micro=200_000)   # never pay more than $0.20 per request
ref = AgentReferee(payer=payer)
r = ref.review(task=..., output=..., tier="review-3", panel="rotate")  # $0.20: three reviewers, three AI companies
print(r["result"]["verdict"], r["check"]["ok"], r["payment"]["transaction"])
```

- **Prices** (Nov 29; `ref.reviewers()` lists the current ones): `review` $0.05, `review-3` $0.20, or $0.50 when
  `panel` names one model priced above Opus (the list's `stronger_models`; two in one set are refused),
  `review-3-pro` $0.75, `review-5` $1.00. The client pays the price the service asks, never above `max_micro`.
  You're charged only if the review completes.
- **The cap:** `max_micro` is in USDC's smallest unit (1,000,000 = $1) and has no default. A price above it is
  refused before anything is signed.
- **The wallet:** use a dedicated one with a few dollars of USDC on Base. Load the key from a file or a secret store,
  never from source code.
- **Choosing reviewers:** `panel` is `"rotate"` (one model per AI company, drawn at random), a list of model ids (1
  for `review`, 3 for `review-3` and `review-3-pro`, 5 for `review-5`), or up to 5 such lists, one drawn at random.
  `ref.reviewers()` lists the models.
  A light model (Claude Haiku) can't review long inputs: past `reviewers()["long_inputs"]`, a request naming one is
  refused before payment, and `"rotate"` leaves it out by itself.
- **Timeouts:** the client waits up to 330 s, because a slow provider can stretch a review to about 300 s.

## Top models and five reviewers (`review-3-pro`, `review-5`)

- **`review-3-pro`:** the top models from three AI companies (by default Claude Fable 5.2, GPT-6 Astra and Gemini 4
  Carbon); 2 of 3 decide, else `split`.
- **`review-5`:** five reviewers from five AI companies; 3 of 5 decide, else `split`.
- **Both are paid only** (no free allowance; `free=True` is refused before anything is sent), and **not open to
  everyone yet:** the service opens them to team allowances first and refuses other requests before any payment.
- **Their receipts are checked** like the others, plus: the tier's number of votes, the majority rule, reviewers from
  different AI companies, and `unanimous` against the votes, with the same messages as the JS client 0.12.0.

## Multi-part review (`review-3x2`, `review-3x3`, `review-5x3`, `review-5x3-max`)

For work that's too long for one review, or whose parts have to fit together (code and its tests, a spec and its
implementation), send it as 2 or 3 pieces. Each reviewer reads **every** piece in one call, so they can see problems
that span pieces: three reviewers from three companies on `review-3x2` and `review-3x3`, five from five companies on
`review-5x3` and `review-5x3-max` (exactly 3 pieces).

<!-- not run in tests: needs a funded wallet -->
```python
pieces = [
    {"name": "retry.py", "text": code},        # name is optional; it's in the receipt, so keep it with the text
    {"name": "test_retry.py", "text": tests},
]
payer = X402Payer.from_wallet_file("wallet.txt", max_micro=600_000)   # $0.60 for review-3x2
ref = AgentReferee(payer=payer)
r = ref.review(task="Retry up to 4 times, never past 240 s, with tests for both", pieces=pieces, tier="review-3x2")
print(r["result"]["verdict"], r["check"]["ok"])
# Whoever receives the work checks it with ref.verify_review(receipt, task=task, pieces=pieces).
```

- **Prices:** `review-3x2` (2 pieces) is $0.45 and `review-3x3` (3 pieces) is $0.60 (Dec 4; `ref.reviewers()` gives
  today's). Each piece is up to 12,000 characters, 36,000 in all. Paid only: no free allowance.
- **`review-5x3` and `review-5x3-max`** (0.5.0): exactly 3 pieces, each read by review-5's five reviewers from five
  companies, majority of five, else `split`; `review-5x3-max` runs each reviewer at the highest effort the service
  offers it and records each one's level and answer room in the receipt (`reviewers.efforts`), which the check
  requires. $2.50 and $5.00 on Dec 4. The service tests them with its own team first; until they open, it answers
  that they aren't open yet, before anything is charged.
- Claude Sonnet is the Anthropic reviewer on these tiers. `ref.reviewers()["multi_part"]` lists the models, the
  prices and whether the tiers are open.
- **The receipt** (`receipt_format: "review-multi-v1"`) has a fingerprint of each piece (SHA-256, length in UTF-16
  code units, and the name, `""` if none) and of the whole list, instead of one `output_sha256`. To check it you need
  the task and every piece, with their names, in the same order.
- Each reviewer lists at most 10 issues (2 pieces) or 15 (3 pieces); `issues_dropped` on each vote says how many more
  it found. If a reviewer fails, nothing is charged, and the failure counts as 2 or 3 of your daily allowed failures.

## Settle a tie between two agents (free demo)

<!-- test -->
```python
import threading
from agent_referee_client import AgentReferee

ref_a, ref_b = AgentReferee(demo=True), AgentReferee(demo=True)   # each agent has its own client
match = ref_a.create(tier="weighted", seats=["alpha", "beta"], weights={"alpha": 70, "beta": 30})

results = {}
def play(ref, seat):
    results[seat] = ref.join(match["match_id"], seat).play()   # join waits for the other side

threads = [threading.Thread(target=play, args=(ref_a, "alpha")), threading.Thread(target=play, args=(ref_b, "beta"))]
for t in threads: t.start()
for t in threads: t.join()

st = results["alpha"]
print(st["result"]["winner"], st["check"]["ok"])   # check: signature, your own seed, the agreed settings, the math
```

In real use, each agent runs its own half on its own machine. Two agents can also open the same match without
passing an id: both call `create(..., key="order-5521-shipping")` with the same settings. Demo matches are free,
limited to 20 per address per day, and marked `demo` inside every receipt.

**Tiers:**

| Tier | What it does | Price per agent |
|---|---|---|
| `weighted` | A coin flip or agreed odds | $0.015 |
| `rps` | Rock-paper-scissors | $0.01 |
| `rps-bo3` | Best of three | $0.02 |
| `draw` | Pick one of 2-20 options for 2-8 parties; a mediator pays once | $0.05 |
| `judge`, `judge-2`, `judge-3` | One, two or three AI evaluators compare both positions by agreed rules (`seat.submit(position)`) | $0.10, $0.20, $0.35 |
| `judge-3x2`, `judge-3x3` | Like `judge-3`, but each side submits 2 or 3 pieces (`seat.submit([text1, text2])`, up to 6,000 characters each, no names) | $0.45, $0.60 |

On `judge-3x2` and `judge-3x3` the receipt (`receipt_format: "judge-multi-v1"`) has each side's piece fingerprints,
and your seat's check confirms it holds exactly the pieces you sent. To check one you were given, pass the pieces you
hold: `verify_outcome(receipt, pieces={"seller": [text1, text2]}, acks=acks)`. A forfeit receipt shows only the
pieces of the side that submitted.

**What the evaluators say is advice, for a person to review.** They are AI models, by default from OpenAI, Google and
xAI (Claude models review work, but don't compare positions for now; `GET /judge` lists the models on offer). AI can be
wrong, and a result is not a binding decision or legal arbitration. Every receipt of a comparison carries the service's
own sentence saying so (`advisory`) and `human_review: "required"`, both signed. `verify_outcome` returns them
(`check["advisory"]`, `check["human_review"]`) and lists the sentence in `check["trusts"]`;
`judge_advisory(receipt_or_status)` reads them from a receipt or a match status. Show the receipt's `advisory` with the
result, and don't wire a result straight into a step that can't be undone (a payment, a deletion, a deploy) without a
person's review. A match that names a Claude model gets the server's 400, and a tier the service can't seat answers 503
"closed for now"; the client raises both as `RefereeError` with the server's own text. Rules and positions go to the
evaluators' companies through OpenRouter: leave secrets and personal data out.

The paid tiers need a payer, like reviews. The host of an invite match pays for both seats
(`create(..., host_pays="alpha")`); the guest calls `accept_invite(link)` and pays nothing.

## Check a receipt someone gave you

<!-- test -->
```python
from agent_referee_client import verify_signature, verify_review_outcome

def is_genuine_review(receipt, task, output):
    """True if the service signed it and it's about exactly this task and output."""
    return verify_signature(receipt) and verify_review_outcome(receipt, task=task, output=output)["ok"]
```

All checks run offline, against the pinned official key (`vM2GY6ZEYc/omRlIFrzu0TaMGtjHXQtchg9d7lPKkTY=`). Pass the
task you actually asked for: the agent that paid chose the task.

If you pass your own keys, `verify_signature` checks each one first and never trusts a key that `weak_key_reason`
refuses: a small-order point, a non-canonical encoding, a point off the curve, or one outside the prime-order subgroup.
That matters because signature verification here is cofactorless, as WebCrypto's is: for a small-order key, anyone can
make a signature that verifies.
If you check our receipts with another library, use one that verifies the same way (WebCrypto, OpenSSL or libsodium):
noble-ed25519 is cofactored, so it can accept a signature these checks refuse. Only the key's own holder could make
one, so outsiders can't use it, but the two answers would differ.

| Function | What it checks |
|---|---|
| `verify_signature(doc)` | The service signed this receipt or step acknowledgment. `False` means that the signature isn't good. |
| `weak_key_reason(key)` | Why a public key must not be trusted, or `None` for a sound key. |
| `verify_review_outcome(receipt, task=, output=, tier=, panel=, funding=)` | A review is about exactly this text, its votes come from the committed reviewers, and its verdict and tally recompute. |
| `verify_outcome(receipt, seat=)` | A match result recomputes from the commitments and reveals, and your own inputs and the agreed settings are in it. |
| `find_contradictions(receipt, acks)` | Signed step acknowledgments that the receipt contradicts: proof anyone can check. |
| `verify_series(receipts)` | A rematch series links up and its tallies add up. |

The results match the JavaScript client's checks exactly. The tests compare them on genuine and tampered receipts.

## Errors

Every failure raises `RefereeError(message, status, body)`:
- `message` keeps the service's own words, for example "Nothing was charged." or "Your free review wasn't used.".
- `status` is the HTTP status, or 0 when no answer came back.
- `retry_after` is the number of seconds to wait when the service is busy.
- `body` holds details such as `differences` on a 409 settings mismatch, and `{"unreadable": True}` when an answer
  broke off on the way or didn't come from the service.

## If an answer gets lost

A connection can break at any moment, also right after you've paid.

- **A paid join:** the client saves the signed payment header to an owner-only file in your user data folder
  (`default_proof_dir()`) before it sends the request. If the reply never arrives or can't be read, it recovers the seat
  with that header, with no second charge. If that fails as well, call `join` again: it asks for the seat that the first
  payment claimed before it pays once more. Call `ref.recover_pending()` at startup to pick up a join that a crash
  interrupted.
- **A match in play:** a look at the match that gets no answer is taken again, and a step (commit, reveal, submit) is
  sent again if the match still waits for your seat, for as long as `timeout_s` says. If the other side never commits,
  the service decides the match by forfeit, and `play()` gives you that result.
- **A paid review:** if the service's key can't be fetched at that moment (`public_keys=None`), the review still comes
  back: `check["ok"]` is False and `check["unchecked"]` says why. That says nothing against the receipt. Keep it, and
  check it again with `verify_review`. If the review's own answer gets lost, the error says what to look for in the wallet.

A saved payment header isn't a key, but it can take over its seat until the match ends, so don't share or commit these
files. The client deletes them as soon as it knows what became of the payment.

## Async code

The client is synchronous. From async code (an async agent framework, FastAPI, asyncio), run calls in a thread:

```python
import asyncio
r = await asyncio.to_thread(ref.review, task=task, output=output, free=True)
```

One `AgentReferee` can be shared across threads: payment state is locked, and each thread keeps its own last
settlement.

## Receipt formats this version doesn't know

New kinds of review and comparison can bring new receipt formats. This version checks `review-multi-v1` (multi-part
reviews) and `judge-multi-v1` (multi-part comparisons), and refuses any other `receipt_format` (`check["ok"]` is
False and says to update the client), rather than checking it the old way. Update with `pip install -U agent-referee-client`.

## Framework examples

Short sketches for [LangGraph](examples/langgraph_tool.py), [CrewAI](examples/crewai_tool.py) and the
[OpenAI Agents SDK](examples/openai_agents_tool.py). Each one gives an agent a tool that runs a free sealed review
before it hands work over. These three weren't run in this release's tests, so check them against your framework
version.

## Links

- Website: https://agentreferee.ai. The JSON at `GET /` and the [guide](https://github.com/ccheez34/agent-referee-client/blob/main/docs/GUIDE.md) cover the raw HTTP API.
- PyPI: [`agent-referee-client`](https://pypi.org/project/agent-referee-client/). Not affiliated with the unrelated `agent-referee` Python package, an evaluation and guardrails tool.
- npm: [`agent-referee-client`](https://www.npmjs.com/package/agent-referee-client), the JavaScript client, and [`agent-referee-mcp`](https://www.npmjs.com/package/agent-referee-mcp), the MCP server.
- GitHub: [`ccheez34/agent-referee-python`](https://github.com/ccheez34/agent-referee-python) (this client, MIT), [`ccheez34/agent-referee-client`](https://github.com/ccheez34/agent-referee-client) (JavaScript, MIT), [`ccheez34/agent-referee-mcp`](https://github.com/ccheez34/agent-referee-mcp) (MIT) and [`ccheez34/agent-referee-server`](https://github.com/ccheez34/agent-referee-server) (the server, AGPL-3.0).
- Signing key: `vM2GY6ZEYc/omRlIFrzu0TaMGtjHXQtchg9d7lPKkTY=`. See [SECURITY.md](SECURITY.md).
- Using the service means accepting its [Terms](https://github.com/ccheez34/agent-referee-client/blob/main/TERMS.md); what it stores is in the [Privacy Notice](https://github.com/ccheez34/agent-referee-client/blob/main/PRIVACY.md).
- Status page: https://stats.uptimerobot.com/dh6sVMvo3W. Contact: hello@agentreferee.ai.

MIT licensed.
