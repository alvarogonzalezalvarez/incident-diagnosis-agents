# Incident diagnosis agents

To diagnose incidents of a high-traffic website, is one agent enough, or does a coordinator with specialists do better?

This repository holds an experiment that tries to answer that question on a simulated site, with synthetic data, a fixed budget of 10 dollars, and a decision rule written before any measurement. The protocol is in [docs/experiment.md](docs/experiment.md).

**There are no results yet.**

## Run the checks

You need [uv](https://docs.astral.sh/uv/) 0.14.0. No key is needed, and the tests call no provider.

```sh
./check fast   # format, lint, types and the fast tests
./check all    # everything that CI runs
```

## See it work

```sh
uv run show-case dev-01   # the symptom and the data of a case, without its answer
uv run free-run           # the three cases with a scripted model: it shows the answers
```

`paid-run` calls the real model and costs money. It asks before it spends, and it does not start inside Claude Code.

## License

[MIT](LICENSE)
