# Changelog

## 0.5.2 (Jan 1, 2027)

- **A lost step doesn't forfeit a paid match.** One commit, reveal or submit that got no answer ended `play()` or
  `submit()` with an error, and a step that never arrived is a forfeit. Now it is sent again if the match still waits for
  this seat. A look at the match that gets no answer (no connection, a 5xx, a 429, an answer that broke off) is taken
  again, for as long as `timeout_s` says. Running a failed comparison again, and a rematch, work the same way. A look, a
  commit and a reveal wait 30 seconds at most for their answer, so a connection that has gone silent doesn't use up the
  step's time.
- **A match that the other side walks away from gives its result.** If the other side never commits, the service decides
  the match by forfeit. `play()` ended with an error then ("Not accepting reveals"); now the winner gets the result and its
  receipt. And `play()` gives back a match only once it's decided, expired or failed.
- **A paid seat isn't lost with its answer.** If the answer to a paid `join` and its recovery were both lost, calling
  `join` again paid once more, and the second payment's proof took the first one's place, in memory and in the store: the
  first seat couldn't be recovered any more. Now each proof has a key of its own, and `join` first asks for the seat that
  the earlier payment claimed, also after a `join` that was stopped halfway (Ctrl-C, say). A seat that is recovered while the service still waits for the other side is given back
  once the match has begun, by `join` and by `recover_pending`. If the network delivers an old recovery request late, the
  newer token stops working: a recovered seat asks for its token once more then.
- **A paid review comes back also when it can't be checked.** With `public_keys=None`, a service key that couldn't be
  fetched cost the answer of a paid review. It comes back now with `check["ok"]` False and the reason in
  `check["unchecked"]`.
- **"Couldn't be checked" is no longer told as "not signed".** A finished match said that its receipt's signature
  "doesn't match the service's key" also when the check had stopped with an error. Now it says that the signature wasn't
  checked, and why (`check["signed"]` is None). What a receipt says of itself (`advisory`, `human_review`) is listed only
  under the service's signature.
- **An answer that can't be read is an error.** A 2xx that broke off or isn't a JSON object read as an empty answer, so a
  look at a match could pass for one that had moved on. It's a `RefereeError` now, with the HTTP status and
  `body == {"unreadable": True}`.
- **One signature, one text.** A receipt whose signature is written another way (a blank in it, no padding, other spare
  bits) reads as not signed, and so does a payload nested deeper than 64 levels (the service signs 6 at most), which used
  to stop the check with a `RecursionError`. The same as in the JavaScript client 0.13.2.
- **A folder that can't be synced doesn't stop a paid request.** Some network and container file systems can't. The proof
  is written and in its place by then; a real I/O error still stops it.
- **The pages say what the `judge` tiers do: they compare.** AI evaluators compare two positions by rules that both sides
  agreed to, and the result is advice. Every name in the code, in the API and in receipts is as it was.

## 0.5.1 (Dec 13, 2026)

- **Weak keys are never trusted.** `verify_signature` now checks each key it is given and skips any that is a
  small-order point, a non-canonical encoding, a point off the curve, or a point outside the prime-order subgroup. In
  0.5.0, a caller who passed a small-order key (the identity point, for one) could be shown a receipt nobody signed,
  because the signature library accepts the signature anyone can make for such a key. The default, the pinned official
  key, was never affected. The check is the new `weak_key_reason(key)`, in pure Python. Tested against an outside
  attack's key lists (`tests/weak-keys-vectors.json`) and against small-order and torsion points derived in the tests.
- **The README says which other libraries agree** with these checks (WebCrypto, OpenSSL, libsodium; not noble-ed25519,
  which is cofactored).

## 0.5.0 (Dec 11, 2026)

- **`review-5x3` and `review-5x3-max`,** as the JS client 0.13.0: `ref.review(task, pieces=[...3 pieces], tier="review-5x3")`;
  review-5's five reviewers each read every piece, majority of five, else `split`; `review-5x3-max` runs each at the
  highest effort the service offers it. Exactly 3 pieces; `output` and `free=True` are refused before anything is sent.
- **Their receipts are checked** (`review-multi-v1`): 3 pieces, five votes from five different companies, the majority
  rule; on `review-5x3-max`, `reviewers.efforts` must name every reviewer with a level (low, medium or high) and a
  positive whole answer room, and no model off the panel; a `review-5x3` receipt must name none. Tested against the
  same 17 signed vectors as the JS client 0.13.0 (`tests/review-5x3-vectors.json`, made by the server's own receipt
  code), with the JS client's own answers for each, word for word (`tests/review-5x3-js-problems.json`, from
  `tests/js/gen_5x3_problems.mjs`).
- **Docs:** the multi-part prices of Dec 4 ($0.45 and $0.60) and the two new tiers.
- **Four of five:** a five-reviewer receipt where one reviewer gave no answer (its entry `cannot_assess` with
  `answered: false`) checks out on `review-5`, `review-5x3` and `review-5x3-max`; tested with four receipts made by the
  service's own code (`tests/four-of-five-vectors.json`).
- **More tests:** unusual `efforts` shapes and a model that isn't text, each checked against the JS client's own answer
  (`tests/review-5x3-shape-js-problems.json`).

## 0.4.0 (unreleased)

### `review-3-pro` and `review-5`
- **`ref.review(task, output, tier="review-3-pro")`** asks for the top models from three AI companies (by default
  Claude Fable 5.2, GPT-6 Astra and Gemini 4 Carbon), 2 of 3 decide, else `split`; **`tier="review-5"`** for five
  reviewers from five companies, 3 of 5 decide. Both are paid only: `free=True` and `pieces` are refused before
  anything is sent. The service opens them to team allowances first and refuses other requests before payment.
- **Their receipts are checked:** the tier's number of votes, the majority rule, reviewers from different AI
  companies, and `unanimous` against the votes. Tested against the server's signed vectors (13 for each tier, the same
  files as the JS client 0.12.0: `tests/review5-vectors.json`, `tests/review3pro-vectors.json`), with the JS client's
  messages word for word.
- **Docs:** the Nov 29 prices (review $0.05, review-3 $0.20 or $0.50 with one model priced above Opus, review-3-pro
  $0.75, review-5 $1.00); the client pays the price the service asks, never above the payer's `max_micro`.

### Judge tiers without Claude (the client side of the judge spec, §9)
- **The advisory note:** judge receipts now carry the service's own sentence (`advisory`) and `human_review: "required"` in the signed part. The client already verified them (canonical JSON covers new fields); now `verify_outcome` also returns `advisory` and `human_review`, lists the receipt's own sentence and a review line in `trusts`, and the new `judge_advisory(doc)` reads both from a receipt, a payload or a match status.
- **`tests/multi-judge-vectors.json`** is the server's regenerated file (agent-referee-server `735a531`): a non-Claude panel, both fields on every case, a new signing key. All 20 cases still pass.
- **The server's new answers** ("Claude models aren't offered as judges for now", 400; "closed for now", 503) reach the caller unchanged as `RefereeError`; a test pins it.
- **README:** the judges on offer (OpenAI, Google, Mistral), Claude not offered as a judge for now, a verdict is advice for a person to review.

### Receipt checks, from main (rps non-moves, judge decisions)

- **An rps round with a reveal that isn't rock, paper or scissors** ("lizard", "Rock") now names that seat and
  isn't scored; it used to go to the second party, so a receipt where that party won with a non-move checked clean.
  The service refuses non-moves at reveal, so only a fault in the service could sign one. Both clients give the
  same answers, from the same cases.
- **Judge decisions are re-derived by the published rule in two more corners,** found in the team's checks (Nov 4
  to 9), the same as in the JS client; a receipt that breaks one is reported like any other mismatch:
  - Under `unanimous`, a common pick that names no party is no winner.
  - Under `majority`, mistrial votes never count for a party, even one named `mistrial`.
- Tests pin, with the JS client's receipts and messages, what this client already did: a party named `__proto__`
  keeps its criteria total, a score counts only from the scores' own keys (none, or an empty one, counts 0), and a
  vote for a name that isn't a party makes the tally a mismatch.

## 0.3.1 (2026-11-28)

- **A saved payment proof is kept after a redirect,** as after a 5xx: only a 2xx or a 4xx says what happened to the
  payment. Before, any status below 500 removed it. (The client has never followed redirects.)
- **`join()` stops after one recovery attempt when a paid join is redirected,** instead of paying again up to
  `join_retries` times.
- A redirect's `RefereeError` has `body == {"redirect": True, "location": ...}`, and its message no longer reads as
  "not charged": the proof did reach the client's url.

## 0.3.0 (2026-10-29)

- **Multi-part judge matches (`judge-3x2`, `judge-3x3`).** `seat.submit([text1, text2])` sends a side's case as 2 or
  3 pieces (strings, or `{"text": ...}`). A wrong number of pieces, an empty piece, or a single position on these
  tiers (or pieces on `judge`, `judge-2`, `judge-3`) is refused before anything is sent. The seat keeps its pieces
  (`seat.pieces`) so its check confirms the receipt holds exactly them.
- **`judge-multi-v1` receipts are checked**, not refused: `verify_outcome(receipt, pieces={seat: texts}, acks=...)`
  confirms the judges' instruction version, that there's no `submission_sha256`, each side's piece records and
  `pieces_sha256`, both sides' pieces in a judged match (only the submitting side's in a forfeit), three judges from
  three AI companies, the majority winner and tally, and, given pieces, their count, order, SHA-256 and length. A
  signed submit acknowledgment whose pieces differ from the receipt, or a side listed as forfeiting after its
  submission was accepted, is reported as provable evidence. Tested against the server's 20 signed test vectors
  (`tests/test_multi_judge.py`), with the same messages as the JS client 0.10.0.
- Still refused: unknown receipt formats, `judge-multi-v1` on `judge-3` (or any other tier), a multi-part judge tier
  without `receipt_format`, and a review format on a match receipt.

## 0.2.0 (2026-10-28)

- **Multi-part reviews (`review-3x2`, `review-3x3`).** `ref.review(task, pieces=[{"name"?, "text"}, ...],
  tier="review-3x2")` sends the work as 2 or 3 pieces, and three reviewers from three companies each read every
  piece. Mistakes (an `output`, the wrong number of pieces, or `free=True`, since these tiers are paid only) are
  refused before anything is sent or paid for. `output` is now optional in `review()` (required for the single-piece
  tiers, as before).
- **`review-multi-v1` receipts are checked**, not refused: `verify_review_outcome` and `verify_review` take `pieces`
  and confirm each piece's SHA-256, length (UTF-16 code units) and name in order, the `pieces_sha256` of the list,
  that there's no `output_sha256`, three votes from three AI companies each with `issues_dropped`, and the majority
  verdict and tally. Tested against the server's 17 signed test vectors (`tests/test_multi.py`), with the same
  messages as the JS client 0.9.0.
- Still refused: `judge-multi-v1` and any other format this version doesn't know, a `review-multi-v1` receipt on a
  single-piece tier or a match receipt, and a multi-part tier without `receipt_format`.
- `KNOWN_RECEIPT_FORMATS` is now a dict by kind of receipt (`{"review": (...), "match": (...)}`).

## 0.1.1 (2026-10-28)

- **Receipts in a format this version doesn't know are refused, never passed.** The coming multi-part review and
  judge tiers add a `receipt_format` field. `verify_outcome` and `verify_review_outcome` (and so every `check`) now
  refuse any receipt that has one, with a clear "update the client" message, instead of checking it the old way. A
  review receipt with a tier this version doesn't know gets a clear message too, and `verify_series` refuses a
  series that includes such a receipt.
- **Type hints work in type checkers:** the package now ships a `py.typed` marker.
- README: tested on Linux, macOS and Windows with Python 3.9 to 3.14; paying doesn't install on Python 3.15 yet
  (`ckzg` has no 3.15 build); how to call the client from async code.
- Packaging: the license is declared the current way (an SPDX `license = "MIT"`), so builds keep working after
  setuptools drops the old form in 2027.

## 0.1.0 (2026-10-28)

The full Python client, matching the JavaScript client 0.8.0.

- `AgentReferee`:
  - matches: `create`, `status`, `join` (15-second server waits, 3 retries, automatic seat recovery), `accept_invite`,
    `open_invite`, `recover` and `recover_pending`, plus demo mode and the mediated draw;
  - reviews: `review`, paid or `free=True`, and `verify_review`;
  - lookups and checks: `verify_receipt`, `agent`, `info`, `reviewers` and `pubkey`.
- `Seat`: `play`, `play_round`, `submit` (judging failures are retried free), `retry_judge` and `rematch`. Signed step
  acknowledgments are kept in `seat.acks` and passed to `on_ack`.
- Free sealed reviews (`POST /free/review` and `/free/review-3`):
  - A free review's receipt must say `"funding": "free"`.
  - The service's own messages ("Your free review wasn't used") are kept in `RefereeError`, along with `retry_after`.
- Offline checks: `verify_outcome`, `verify_series`, `find_contradictions` and `panel_problem`.
  `verify_review_outcome` now checks the panel (rotate, custom, random sets, picks) and, optionally, `funding`.
  `check["ok"]` follows the JavaScript client condition by condition, including failing on any badly signed
  acknowledgment.
- `canonical_json` is now byte-identical to the service's for any JSON:
  - keys are sorted by UTF-16 code units;
  - numbers are written the way JavaScript writes them;
  - lone surrogates are handled.

  0.0.1 differed for some keys and for floats.
- `verify_signature` reads base64 the way JavaScript's `atob` does, and rejects anything else.
- Paying (optional extra `pay`, Python 3.10+):
  - `X402Payer` uses the official `x402` package's version-1 "exact" scheme.
  - The per-request cap (`max_micro`) is required and is checked before signing.
  - The client saves the exact `X-PAYMENT` header to an owner-only proof file before a paid join is sent.
- A long input naming a light reviewer is refused before sending, using `GET /reviewers` → `long_inputs`.
- The default address is https://agentreferee.ai. Invites from either official address are accepted.

## 0.0.1

Receipt checks only: `canonical_json`, `sha256_hex`, `verify_signature` and `verify_review_outcome`.
