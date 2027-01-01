# Working here

- `docs/experiment.md` is the protocol and wins over any other text. Never edit its body after the owner approves it: add a dated entry with the reason to its "Changes" section, and ask first.
- One slice at a time, from its file in `specs/`. Specs are not updated after the merge: from then on the code and the tests are the truth.
- Write everything in the repository in English. Talk to the owner in Spanish.
- Do not read or imitate the owner's other repositories.

# Commands

- `./check fast` runs on every stop. `./check all` is what CI runs. Slice 1 creates both.
- One test: `uv run pytest path/to/test_file.py::test_name`
- Finish with evidence: the command and its output, for each criterion of the spec.
- For the reviewer, save the diff first: `git diff main > review.diff` (git-ignored; add new files with `git add -N`).

# Money and the provider

- Commands that spend money are called `paid-run` and only the owner runs them, in a separate terminal. Never ask for the key or look for it. Give the exact command and wait for the output.
- A deny rule blocks any shell command whose text has that name followed by a space, even in a commit message. Reword the text; do not work around the rule.
- Before you write or change a call to the model, read the current documentation of that exact model. For Claude Haiku 5.5, on 2027-01-01:
  - a request with a prompt over 100,000 tokens costs five times more;
  - thinking counts towards `max_tokens`, and a forced `tool_choice` skips thinking;
  - the conversation must be append-only: changing earlier turns, tools or the system prompt invalidates the thinking blocks;
  - asking it to write its reasoning in the answer can cause a refusal.

# Data

- All data is synthetic and generic. The owner works on similar systems: if a name, figure, topology, log format or incident looks internal to a company, say so and do not write it down.
- The held-out cases live outside this repository. Do not look for them or ask what they contain.
- Never invent facts about the owner, in the report or anywhere else.

# Restraint

- No skills, custom commands, extra agents or agent frameworks until something has been repeated twice.
