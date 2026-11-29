# Live smoke test (25 Nov 2026)

Until today, four features had only ever run against the offline fake model: shadow mode, streaming, the live lookup (`--lookup-from-log`) and `awr bench`. I sent a handful of real requests through each one to see whether the paid path works end to end. This is a smoke test, not a measurement: a few requests prove that something runs, nothing about how good it is.

**Total real spend: $0.0125** (including a first 1-row bench run of $0.0010 and the full 4-row bench run of $0.0060), against an approved cap of $0.50. Every run used a hard cap: the server ran with `--daily-budget 0.30` and a spend file in a scratch folder (not the real spend file), and `awr bench` ran with `--max-spend 0.15` for the first 1-row run and `--max-spend 0.30` for the 4-row run (the 4-row run needs at least $0.2948).

## What I sent, and what it cost

| Feature | Requests | Models that answered | Cost | Where the figure comes from |
|---|---|---|---|---|
| Shadow mode | 3 (`router:shadow`): a rolls word problem, a postcode extraction, a two-sentence product description | `claude-opus-4-8` for all three (that is the frontier model; the router's own answer is never made) | $0.0050 | `x_router` cost fields, and the spend file |
| Streaming | 2 (`router`, `stream: true`, via curl): a pens word problem, an umbrella description | `deepseek-chat` for both | $0.0001 | `x_router` cost fields (answer plus routing) |
| Live lookup | 4 (`router`, then a feedback call each): a tank word problem, a city extraction, a card-lost intent, a lamp description | `gpt-4o-mini` (1), `deepseek-chat` (3) | $0.0003 | difference in the server spend file |
| `awr bench` | 4 prompts (a word problem, an invoice-number extraction, a banking-intent classification, a train-time problem), each with an answer key; before that, 1 of them as a 1-row run | `deepseek-chat` (router arm), `claude-opus-4-8` (frontier arm) | $0.0060 (4 rows) plus $0.0010 (the 1-row run) | the "Real spend" line the command printed each time |

The three server features together ended at $0.0054625 in the spend file. The bench figures are the command's own numbers, rounded by it to four decimals; the total is the spend file plus both bench figures. Prompts were my own short, harmless ones.

## Shadow mode: worked

The server answered all three on the frontier model and added `x_router.shadow` to each reply. What it said the router would have done:

| Prompt | Label it gave | Router would call | Frontier cost | Router estimate | Saving it claims |
|---|---|---|---|---|---|
| word problem | reasoning / medium | haiku-5-5 then deepseek-chat | $0.001985 | $0.000146 | $0.001839 |
| postcode extraction | short_generation / medium | deepseek-chat | $0.000495 | $0.000027 | $0.000468 |
| product description | short_generation / medium | deepseek-chat | $0.002560 | $0.000126 | $0.002434 |

`python scripts/shadow_report.py` on the log then printed: "3 requests, frontier spend $0.0050, router would have spent $0.0003 (estimate), 94.1% cheaper (net)", plus a per-task-type table. That matches the doc. As the doc says, this is a best-case estimate at list prices and says nothing about whether the cheap models would have answered well. Three requests cannot tell me the real saving.

## Streaming: worked, and buffered as documented

Both requests returned HTTP 200 and ended with `data: [DONE]`.

- Request 1 asked for `stream_options.include_usage`. I got one content chunk (the answer was short), a final chunk with `finish_reason: stop` carrying `x_router`, and a usage-only chunk (46 prompt, 22 completion tokens).
- Request 2 had no `include_usage`. The answer came as 4 content chunks (the code cuts at 64 characters), `x_router` on the final chunk, and no usage block.
- Buffering is confirmed: curl's time to first byte equalled its total time (1.79 s and 1.13 s). Nothing arrived before the whole answer was ready.
- Cost per request: about $0.00007 each.

## Live lookup: started and logged, but cannot rebuild with a handful of requests

I started the server with `--log-db` and `--lookup-from-log --lookup-rebuild-every 2`, sent 4 `router` requests and rated each 1.0 through `/v1/feedback` (all four replied `recorded`).

- The server printed "lookup: 0 live rows added to the public tasks (min 50)" at start. It prints nothing afterwards, so a rebuild cannot be seen from outside.
- The log held 4 rows, all `live:router`, all with prompt text and a score of 1.0, so all 4 qualify. In a separate read-only check, `from_log` with its default threshold gave 0 live rows (it needs 50). With the threshold lowered to 1, for the probe only, it accepted all 4. A `RefreshingLookup` with `every=2`, after 3 reads, also stayed at 0.
- So below the threshold it behaves as documented: public-only. I did not send 50 paid requests to reach it, so the rebuilt lookup itself is untested live.

## awr bench: worked

The paid path ran end to end: dry run, preflight, both arms, scoring against my answer keys, a report file. I ran 1 prompt first because the command asked for more than my first $0.15 cap for 4 rows, then ran all 4 once the cap was raised to $0.30.

The 4-row run: cost cut 94.6% (99% range 94.0% to 96.2%), quality kept 100.0% (range 100.0% to 100.0%), all 4 rows checked against the reference, 0 degraded, 0 answers at the token ceiling, verdict "too few rows for a verdict (4 rows; a verdict needs 30)". With 4 rows the ranges mean nothing. The printed list-price worst case was $0.2145 and the minimum cap $0.2948. Real spend was $0.0060, far below the worst case. The 1-row run gave cost cut 94.8% and real spend $0.0010.

## What did not work or surprised me

- **The `awr bench` cap minimum is far above what it spends.** For my 4 answer-keyed rows the command required `--max-spend` of at least $0.2948 (worst case $0.2145 plus a reserve of $0.0797), and real spend was $0.0060. My first cap of $0.15 was too low, so I ran 1 row first (minimum $0.1340, spent $0.0010) and then the 4 rows at $0.30.
- **The OpenAI Python SDK is not installed** in the venv, so I did not test streaming through the SDK. Only curl was used. I did not install anything.
- **The bench still prints "no paid run has been made with it"** after this paid run. The docs say that line stays until a paid run is approved, so it now needs removing; I changed nothing. (Afterwards, in T23, the sentence was reworded to say the live path was exercised once, on 4 rows; see `byo.STUBBED_ONLY_NOTE`.)
- **Task labels were inconsistent.** Shadow mode labelled my postcode extraction as `short_generation / medium`, while in the lookup test the city extraction came out as `extraction / easy`. The docs already say these labels are unverified; two prompts show it, they do not measure it.
- **The server cannot show a lookup rebuild.** It reports live rows only at start, not after a rebuild, so I had to check the log with a separate script.
- Everything else matched the docs.

## What this does not show

No claim about quality, savings on real traffic, the rebuilt lookup, or the SDK path. The prompts were few and short.
