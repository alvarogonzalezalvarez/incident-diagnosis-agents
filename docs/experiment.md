# Protocol: one agent or a team to diagnose incidents

Status: draft, waiting for the owner's approval. Written on 2027-01-01, before any code or measurement. Once approved, the body does not change: later changes go in "Changes", with date and reason.

## 1. Question

To diagnose incidents of a high-traffic website, is one agent enough, or does a coordinator with specialists do better?

"Better" means more diagnoses completely right on cases that nobody used to adjust the agents. Cost and time are reported next to it, but they do not decide.

## 2. Variants

All the variants with a model share the model, effort, read tools, answer format, and description of the site. All of them know their limits, are told what they have left after each step, and keep one last request to answer with what they know (section 8).

- **A, one agent.** It has all the tools and an ordinary spending ceiling.
- **B, a team.** A coordinator without data tools and three specialists:
  - logs;
  - metrics, with the state of the pods;
  - deployments, with configuration changes.
- **C, one agent with the budget of the team.** It is A with the spending ceiling of the whole of B, told to check rival explanations before answering. Without C, a win of B could come from spending more.
- **Baseline.** Fixed rules without a model. It shows which cases need no agent. It does not take part in the decision.

B must be the best version of its design, not a weak one:

- Each specialist has only the tools of its area and its own context. It receives the description of the site, the symptom, and a concrete question from the coordinator.
- Specialists asked in the same round work in parallel. They return short findings with the ids of their evidence, and they also say what they looked for and did not find.
- The coordinator can ask again, with new questions, for at most 3 rounds.
- It stops when one explanation covers the whole symptom and no rival explanation is open, or when the rounds end. Then it answers.

Anthropic recommends splitting work by context and not by type of problem [1]. B splits by data source, which is what many teams would do first and is what this experiment tests. Two other designs deserve a later experiment and are not added here: one subagent per hypothesis, and the workflow of B run inside a single context.

## 3. Task and answer

The agent receives the symptom that a person on call would write, never a hint of the cause. It investigates with read-only tools over a simulated site. No tool changes the site.

The answer says whether there is an incident and gives zero, one or two causes. Each cause has a component, a type of fault, and the ids of its evidence.

**Components:** `cdn`, `load_balancer`, `web`, `catalog`, `search`, `checkout`, `cache`, `database`, `queue`, `payment_provider`.

**Types of fault:**

| Type | What it is | Component to name | Example |
| --- | --- | --- | --- |
| `bad_release` | A new version of the software introduced the fault. | The one that received the version. | A new version of `search` returns errors and `web` shows them: `search`. |
| `bad_config` | A configuration change introduced it. | The one whose configuration changed. | `cache` stops keeping entries after a change and `database` slows down: `cache`. |
| `memory_leak` | Memory grows until the process fails. | The one whose memory grows. | `checkout` grows and restarts every hour, and `web` shows errors: `checkout`. |
| `cpu_saturation` | The CPU is exhausted with normal traffic: each request, or a background task, costs more than before. | The one whose CPU is exhausted. | `catalog` uses all its CPU with the usual traffic: `catalog`. |
| `traffic_overload` | More traffic arrives than the site supports. | The first one that goes over its stated capacity. | `search` receives three times its capacity and rejects requests: `search`. |
| `connection_exhaustion` | A pool or connection limit is used up. | The owner of the limit that is used up, not the one that waits at the other side. | The pool of `catalog` towards `database` is full, and `database` has free connections: `catalog`. If `database` reaches its own maximum: `database`. |
| `disk_full` | There is no storage left. | The one whose storage is full. | `database` cannot write and `checkout` fails: `database`. |
| `network_failure` | Healthy components cannot reach each other. | The one that all the broken links share. With a single broken link, the one that receives the calls. | `catalog` and `checkout` both lose `database`: `database`. `web` loses `catalog` and `search`: `web`. Only `checkout` loses `queue`: `queue`. |
| `expired_certificate` | A certificate or credential is no longer valid. | The one that presents it, not the one that rejects it. | `queue` rejects the expired credential of `checkout`: `checkout`. |
| `external_outage` | A third party fails or does not respond. | The third party, which is always `payment_provider`. | `checkout` gets timeouts only when it calls `payment_provider`: `payment_provider`. |

More rules remove the remaining ambiguity:

- The component is where the fault starts, not where it is noticed.
- If a release or a configuration change caused the fault, that is its type, even when the effect looks like another one.
- Next comes `traffic_overload`: if traffic over the capacity exhausts the CPU or the connections, the type is `traffic_overload`.
- `payment_provider` is the only third party; the site runs all the other components, `cdn` included. Any failure on its side, or in the link to it, is `external_outage`, because the site cannot see the other end. An expired credential that the site presents to it is still `expired_certificate` of the component that presents it.
- High traffic is an incident only if it does harm. The description of the site gives the capacity of each component and the objectives for errors and latency. In an expected peak, traffic rises but stays within capacity and the objectives are met: no incident. If a peak goes over capacity and breaks the objectives, it is `traffic_overload`, even if it was announced.

Every variant reads this whole section, table and examples included, in the description of the site.

## 4. Cases

| Kind | Development | Held out |
| --- | --- | --- |
| One clear cause | 2 | 6 |
| A cause that needs two sources | 3 | 9 |
| A misleading coincidence, such as an innocent deployment just before the failure | 3 | 9 |
| Two independent causes | 2 | 6 |
| No incident, such as an expected peak of traffic | 2 | 6 |
| **Total** | **12** | **36** |

Each case is a short card: symptom, causes, false leads, noise, and a seed. A deterministic generator turns the card into logs, metrics, pod states, deployments and configuration changes. The same card always gives the same data.

Each type of fault has several signatures in the generator: different ways of showing itself in the data, at least two per type. The card chooses one. At least 12 of the 36 held-out cases use a combination of type, component and signature that no development case has. The validator checks it.

Every line that a tool returns has a stable id. The id says nothing about the cause. The generator marks which ids support each cause, and the agents never see that mark.

**Held-out cases**

- They are written after the difficulty gate passes and before B and C exist.
- They are written in another session and another folder. That session receives a kit with the card format, the rules of section 3, the table above, the signatures, the combinations already used in development and the difficulty settings. It sees no instructions of the agents and no development results.
- The owner writes or corrects at least 8.
- They stay in `~/incident-diagnosis-heldout/`. A SHA-256 over the sorted list of files and their hashes is committed here before slice 3 starts.
- A validator checks the format of the cards without showing their content.
- They run once and are published with the report. An interrupted run continues where it stopped and repeats no finished run.

**Difficulty gate.** The final version of A runs the 12 development cases 3 times. The held-out cases do not exist yet, so nothing is rewritten.

- **Too easy before adjusting:** if the first version of A gets 11 or 12 of the 12 cases right, the difficulty goes up before any round is spent.
- **Too easy at the gate:** if A gets more than 85% right (31 or more of 36), the difficulty goes up for both sets.
- **In both cases the adjustment of A starts again** from its first version, with the same rounds as B and C, and then the gate is repeated. The report lists the discarded rounds too.
- **Too hard:** if A gets less than 40% right at the gate (14 or fewer of 36), we first review the cases and the tools for mistakes, and then the owner decides how to go on.
- **Without money outside the reserve** to start again, we stop and the owner decides.

## 5. Procedure

- **Repetitions:** 2 per variant in the held-out cases. Repetitions are not independent evidence: the case is the unit of analysis.
- **Adjustment:** the first version of each variant runs the 12 development cases once. Then each variant gets at most 2 rounds. A round is one revision of its instructions and one run of the 12 development cases, once each. The version with the best main measure is kept; on a tie, the earlier one. The report lists every round, with what changed and its result.
- **Shared parts:** the tools, the description of the site, the answer format and the cases are frozen before slice 3. If one must change later, all the variants run again.
- **Baseline:** its rules are written with the development cases only and frozen with the agents.
- **Order:** runs go in blocks of one case and one repetition. Each block holds A, B and C in an order drawn with a fixed seed.
- **Freeze:** before the held-out run, a commit holds the instructions, limits, prices and analysis code. The analysis code has already run on development results.

**What counts as what**

- An infrastructure error is a network failure, a rate limit, or a server error of the provider. It is reported apart and the whole run is repeated in its place, at most 3 times. If it still fails, the experiment stops.
- When a run cannot afford another step within its limits of money, requests, rounds or size of the prompt, it uses its last request to answer. That answer is judged like any other, and the run is listed as one that reached a limit.
- If the last request brings no answer, the run is wrong. So is a response cut by the limit of output tokens.
- A refusal of the model, or an answer that does not fit the format, counts as wrong and is listed apart.

## 6. Measures

**Main measure: diagnosis completely right.** The answer matches the truth on incident or not, and its set of component and fault pairs is exactly the true set. One cause of two is wrong, and so is an extra cause. We judge the result, not the path. Plain code judges; no model does.

**Apart, without deciding anything:**

- component right, and type of fault right;
- evidence right: every cited id was returned by a tool in that run, and each true cause has at least one cited id that supports it;
- false alarms: an incident reported in a case without one;
- cost per run and per correct diagnosis;
- time from start to answer;
- tokens by kind, requests and tool calls;
- runs that reached a limit, with and without an answer, refusals, and infrastructure errors;
- all of the above by kind of case, as description only: 6 or 9 cases per kind prove nothing alone.

## 7. Decision rule

The score of a variant in a case is the mean of its repetitions. Its main measure is the mean over the 36 cases. The rival of B is the better of A and C; on a tie, A.

**B wins only if both are true in the held-out cases:**

1. its main measure is at least 10 percentage points above its rival;
2. the 95% interval of that difference does not include zero.

The interval is a percentile bootstrap: 10,000 resamples of whole cases, with a fixed seed and the same rival in all of them.

Otherwise we recommend one agent, because it is simpler to operate. If the interval includes zero, the report says "we could not show a difference", never "they are equal".

Next to its conclusion, whatever it is, the report repeats this limit: every prompt stayed under 100,000 tokens, so the result says nothing about incidents that overflow one context, where a team could have an advantage.

The differences B − A, B − C and C − A are also reported with their intervals, as description.

### What 36 cases can detect

A simulation without a model, run on 2027-01-01, assumed that A and C are right 65% of the time. It tried three levels of how much the variants differ from case to case. It gives the probability that the rule declares B the winner:

| True advantage of B | Probability that B wins |
| --- | --- |
| 0 points | about 1% |
| 10 points | 12% to 17% |
| 15 points | 29% to 46% |
| 20 points | 61% to 79% |
| 25 points | 86% to 96% |

The half-width of the interval is 12 to 15 points. So:

- This experiment can show a large advantage of the team, of 20 to 25 points. It will probably miss a real one of 10.
- More cases would not fix that. When the true advantage equals the threshold, the measured one falls below it about half of the time.
- The rule is strict on purpose: it asks for strong evidence before recommending the more complex design.

The same 72 runs per variant as 24 cases with 3 repetitions detected 20 points 50% to 77% of the time. That is why there are more cases and fewer repetitions.

## 8. Money

**Model:** Claude Haiku 5.5 (`claude-haiku-5-5`), effort `medium`, adaptive thinking on. Prices on 2027-01-01, in US dollars per million tokens, for prompts up to 100,000 tokens: input 0.10, output 0.50, cache write (5 minutes) 0.125, cache read 0.01. Above 100,000 tokens every price is five times higher, so our own limit keeps each prompt below that size.

**Ceiling:** 10 dollars for the whole experiment, in a local ledger. It is a maximum, not a target. All the variants use prompt caching.

| Step | Runs | Worst case |
| --- | --- | --- |
| Pilot: 3 cases with A, up to $0.050 each | 3 | $0.15 |
| First version and 2 rounds of A | 36 | $0.54 |
| Difficulty gate with A | 36 | $0.54 |
| First version and 2 rounds of B and C (reserved) | 72 | $2.52 |
| Held-out cases (reserved) | 216 | $6.12 |
| **Total** | **363** | **$9.87** |

These figures use provisional ceilings per run: $0.015 for A and $0.035 for B and for C. They come from a calculation with assumed sizes: about 8 requests per agent, 2,000 tokens per tool result, 800 tokens written per request and 4,000 allowed. With those sizes the real spending would be about $4.84, because a ceiling must also cover worst cases that almost never happen. Repeated runs and a second adjustment of A are not in the table: with these ceilings, a complete one and its gate would add up to $1.08.

**How a run uses its ceiling**

- The worst case of a request is its whole prompt at the price of a cache write, as if nothing were cached, plus all the output tokens it may write.
- Before each request, the program adds what the run has spent, the worst case of that request, and the worst case of the last request that would follow it. If the sum is over the ceiling, the run sends its last request instead, and the agent must answer with what it knows.
- In B the last request of the coordinator is set aside first. Each specialist receives a share of the rest and keeps a last request of its own to return its findings.
- The **needed ceiling** of a run is the highest value of that sum during the run. It is higher than the final cost. Every run records both.

**How the pilot decides**

- The ceiling of A becomes the highest needed ceiling of the three pilot runs, not their final cost. Until slice 3 measures B, the ceiling of B and C is estimated in the proportion of the table, 35 to 15.
- The plan fits if the table, calculated again with those ceilings, is within the total. For that, A may need at most $0.0152.
- After the pilot, the table is calculated again with the measured data, with the expected spending next to the worst case, and shown to the owner.
- If a pilot run reaches its $0.050, its needed ceiling is unknown and the plan does not fit.
- If it does not fit, the first remedy is to make the tools return less data, and the pilot is repeated. If that is not enough, we stop and the owner decides.
- The first run of B on the development cases is the second check, with its own needed ceilings and the same consequence.

**What protects the money**

- Slice 3 does not start until the owner confirms the expected spending and that the account has enough balance.
- The ceilings are fixed for good before the held-out run. C always has the same ceiling as B. If more than 5% of the development runs of a variant have to use their last request because of the ceiling, the limit is distorting the result: the ceilings are reviewed for all of them.
- Two steps are set aside from the start: the held-out run, and the first version and 2 rounds of B and C. With the table above, that is $8.64. No other command can use this reserve. It is calculated again each time the ceilings change.
- Each paid command shows its worst case, asks for confirmation, and stops before the ceiling. Parallel specialists share one count.
- If the cases get harder, the new adjustment of A and its gate are paid only with money outside the reserve. If their worst case does not fit there, we stop and the owner decides.
- Failed and repeated runs count too.

A more capable model is an optional second phase. The owner approves it apart, with its own ceiling.

The report gives the exact model, effort, prices and dates, and what each variant really spent.

## 9. Limits of what this can prove

- **One small model.** In [2], teams beat the best single agent only on older or weaker models. A win of B with Haiku 5.5 would not show that teams help a more capable model, and a loss would not show that they never help.
- **Small contexts.** The budget keeps prompts under 100,000 tokens. An advantage of teams when one context overflows would not appear here.
- **Synthetic data.** The cases are cleaner than real incidents, and all the signatures come from one generator, although the held-out cases include combinations that development never showed. The result speaks about this simulated site.
- **Diagnosis, not recovery.** A right diagnosis and a real recovery do not always coincide [3].
- **One design of team.** The result is about a split by data source, with these instructions.
- **The owner is not blind.** The owner writes some held-out cases and later approves the instructions of B and C. The hash proves that the cases did not change, not that nobody remembered them.
- **Spending is capped, not equal.** C may spend less than B. The report shows the real figures.
- **Large effects only**, as section 7 explains.

## 10. Technical decisions

- **Python 3.14, uv 0.14.0, ruff 0.17.8, ty 1.5.0, pytest 9.2.0**, pinned. They are the stable versions on 2027-01-01, except Python: 3.15 exists, but 3.14 is already installed and supported until 2030.
- **`anthropic` 2.25.0 with our own loop.** The loop is part of what we study: we want to see what each part costs. No agent framework and no MCP, because everything runs in one process.
- **Our own retries, with those of the SDK off.** The SDK emits one span per call that hides its retries, and we must count infrastructure errors.
- **OpenTelemetry SDK 1.46.2**, with our spans around each run, agent and tool call. The SDK adds one span per request, with tokens and stop reason but no content by default. A few lines of ours write them to a local file, because the official file exporter is still a beta (0.67b2).
- **The transcript of each run is saved apart**, because the spans hold no content and the judge needs the ids that were seen.
- **Effort `medium`.** It is the default and the starting point that Anthropic recommends for this model. It is the same for everyone and is not adjusted.
- **Strict tools with closed lists.** A component or fault outside the lists cannot be written. Our code still checks the answer.
- **Tests use a scripted model.** CI needs no key and calls no provider.
- **Paid commands refuse to start inside Claude Code**, which marks its shell with `CLAUDECODE=1`, and without an interactive terminal. They read the key from `INCIDENT_LAB_API_KEY`, a name that no other tool picks up by accident.

## 11. Slices

Each one works from end to end, has an approved spec, and ends in a pull request that the owner approves.

1. **First run:** 3 cases, the judge, A, the ledger, and the pilot.
2. **Difficulty:** the 12 development cases, the baseline, the adjustment of A, and the gate. At its end, the held-out cases are written and their hash is committed.
3. **Team:** B and C, with their adjustment. It starts only after the owner confirms the spending (section 8).
4. **Result:** the analysis, the freeze, the held-out run, and the report.

## 12. Related work

Checked on 2027-01-01.

1. D. Sarkis, "Building agents: when to fold subagents into your main agent loop", Anthropic, 2026-10-22. <https://claude.com/resources/articles/building-agents-when-to-fold-subagents-into-your-main-agent-loop>. It advises dividing by context, and warns that agents split by problem type lose fidelity at each handoff.
2. M. Ruiz Luyten and others, "What Do Additional Agents Buy?", arXiv:2612.28759. With the newest models tested (Claude Sonnet 5 and Gemini 3.8 Flash) and equal compute, no team beat the same workflow in one context. Teams won only on Claude Sonnet 4.6 and Qwen3-235B. It did not test Haiku 5.5.
3. D. Chen, G. Yu and P. Chen, "SWEOps-Bench", arXiv:2611.06099. In the two configurations studied in detail, 14.5% and 21.8% of the tasks recovered despite a wrong diagnosis, and 20.0% and 7.3% had a right diagnosis without recovery.

**Withdrawn, not used as evidence:** P. Drammeh, arXiv:2511.15755. [Version 2](https://arxiv.org/abs/2511.15755v2) reported a large advantage of several agents in incident response, with one scenario, a 1.1B model, and three calls against one. The author withdrew the paper on 2026-08-31. The "Comments" field of [version 3](https://arxiv.org/abs/2511.15755v3) explains why:

> Withdrawn by the author. A code audit found the multi-agent arm's action list is a source constant, not model output, and the scorer reads only that field. All Decision Quality results, and the zero-variance and actionability claims derived from them, are withdrawn.

The same note says that the latency data are unaffected and that a redesigned study is in preparation. If the article mentions this paper, it must say that it was withdrawn. It is also a reason to test our judge with wrong answers.

## Changes

None.
