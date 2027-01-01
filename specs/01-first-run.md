# Slice 1: first complete run

Status: draft, waiting for the owner's approval. Protocol: `docs/experiment.md`.

## Why

To have the whole path working, from a case to a judged and paid diagnosis, before investing in more cases or variants. Its last step gives the first real cost, which decides whether the plan fits in 10 dollars.

## What it does

- **Three development cases**, as cards: one clear cause, one misleading deployment, and one without an incident. A generator turns each card into the data of the site.
- **Five read tools:** search logs, query metrics, see the state of the pods, list deployments, and list configuration changes. Each result is limited in size, says when it was cut, and gives every line a stable id.
- **Variant A:** one agent with the five tools, which ends with a structured answer.
- **The rules of the protocol** about faults, components and high traffic, in the description of the site that A reads. Each type of fault used here has at least two signatures in the generator, although each card uses one.
- **The judge:** plain code that compares the answer with the truth and checks the evidence. It already handles two causes, although no case has them yet.
- **Ledger and limits:** money per run, money in total, number of requests, output tokens, and size of the prompt. A knows what it has left and always keeps one last request to answer.
- **Record of each run:** its trace, its transcript and its result, in local files that git ignores.
- **Two commands for the owner:** a free one that runs the three cases with the scripted model, and `paid-run pilot`, which runs them with the real one.
- **`./check fast` and `./check all`**, and CI that runs the second.
- **`.gitignore`, `README` and `LICENSE` (MIT)**, which do not exist yet. The README says what the experiment asks, that there are no results yet, and how to run the checks.

## What it leaves out

Variants B and C, the baseline, the other 9 cases, the held-out cases and their kit, repetitions, adjustment of instructions, statistics, charts, and the report. Nothing is prepared in advance for them, except the two causes in the judge.

## Acceptance criteria

Each test name is a proposal for the builder to keep. All of them run without a key and without network.

**Cases and tools**

1. The same card gives exactly the same data twice, and in two separate processes. `test_generator_is_deterministic`
2. Every line has an id, unique in its case and equal in each query that returns it. No id, tool output or symptom contains the name of the fault type or the mark of supporting evidence. `test_ids_are_stable_and_reveal_nothing`
3. In each case with an incident, the tools can return at least one line that supports each cause. In the misleading case, the innocent deployment is visible too. `test_each_cause_can_be_found`
4. Two cards that differ only in the signature give different evidence for the same cause, and the judge accepts the same answer for both. `test_signatures_change_the_evidence`
5. A result over the size limit is cut and says so. A wrong argument returns an error that the agent can read, and the run goes on. `test_tool_limits_and_errors`
6. Running any tool leaves the data of the case unchanged. `test_tools_only_read`

**Judge**

7. It accepts the exact answer, in any order of causes. It rejects a wrong component, a wrong fault, a missing cause, an extra cause, an incident where there is none, and the opposite. `test_judge_main_measure`
8. It marks the evidence as wrong if an id was not returned in that run, or if a true cause has no supporting id. This never changes the main measure. `test_judge_evidence`
9. The judge receives only the answer, the case and the ids seen. A scripted agent that always gives the same answer passes only the case where that answer is true. `test_constant_answer_does_not_pass`

**Agent and limits**

10. With a scripted model, A calls several tools in one turn, receives all their results together, and answers. The conversation only grows: no earlier message changes between requests. `test_agent_loop`
11. The first request of A contains, for each type of fault, its definition, the component to name and the example, and also the rules about high traffic. `test_fault_rules_reach_the_agent`
12. After each step, A receives what it has left of each limit. `test_agent_knows_what_is_left`
13. When another step does not fit in a limit of money, requests or size of the prompt, A sends its last request. A right answer there counts as right, and the run keeps the name of the limit. Without an answer it is wrong, and so is a response cut by the limit of output tokens. `test_last_request_at_each_limit`
14. A refusal and an invalid answer end as wrong, each with its own label. A rate limit, a server error and a network failure end as infrastructure error, and the run is repeated at most 3 times. `test_outcome_labels`

**Money**

15. The cost of a response matches a calculation by hand for input, output, cache write and cache read, with the prices of the protocol. `test_cost_from_usage`
16. Before each request, the program adds what was spent, the worst case of that request without cache, and the worst case of the last request. If the sum is over the ceiling, only the last request is sent. No sequence of scripted responses, even with the largest sizes allowed, spends more than the ceiling of the run or the total. `test_no_request_over_the_ceiling`
17. Each run records its final cost and its needed ceiling, which match a calculation by hand. `test_needed_ceiling`
18. The ledger survives an interruption: what was sent before the program died is counted, at its worst case if the response never arrived. `test_ledger_survives_interruption`
19. The money that section 8 of the protocol reserves, for the held-out run and for B and C, cannot be spent by another command. `test_reserve_is_untouchable`
20. `paid-run` stops before any request, and without reading the key, if `CLAUDECODE` is set or there is no interactive terminal. Otherwise it shows the model, number of runs and worst case, and continues only after a typed confirmation. `test_paid_run_guards`

**Record**

21. A scripted run leaves a file with one trace: a run span, an agent span inside it, and a span per tool call. The span that the SDK emits hangs from the agent span, checked with a fake HTTP transport. No file contains the key. `test_trace_tree`

**Project**

22. `git check-ignore` accepts the ledger, the traces, the transcripts, `review.diff` and `.env`. `README` and `LICENSE` exist, and the license is MIT with the owner's name as it appears in Git. `test_repository_files`
23. `./check fast` covers format, lint, types and the fast tests, in under 10 seconds. `./check all` adds the rest and passes in CI without secrets. Evidence: both outputs and the link to the CI run.
24. The rules in `.claude/settings.json` work in this repository: a badly formatted Python file is formatted after an edit, a failing test prevents the end of a turn, and a push asks first. Evidence: the output of the three trials.
25. The free command runs the three cases and prints, for each one, the answer, the verdict, the tokens and the simulated cost. Evidence: its output.

## Pilot

After the merge, the owner runs `paid-run pilot` in their own terminal: 3 runs, with a ceiling of $0.050 each and a worst case of $0.15. The builder does not run it.

- [ ] Three runs ended with an answer or with a limit that has a name.
- [ ] The ledger agrees with the usage page of the provider, with the delay that the page has.
- [ ] The command printed the final cost and the needed ceiling of each run.
- [ ] The table of section 8 of the protocol, calculated again with the measured data and shown to the owner, fits in the total. If it does not, or if a run reached $0.050, we apply that section before slice 2.

How many diagnoses are right does not matter here: three runs say nothing about quality.
