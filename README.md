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

## License

[MIT](LICENSE)
