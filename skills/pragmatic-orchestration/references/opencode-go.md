# OpenCode Go profiles

Porch ships profiles for the current flagship and fast model of each lab in
the [Go catalog](https://opencode.ai/inference/go/v1/models), plus Muse Spark and Muse Ember; the list and the variants were checked against the live catalog on
2026-12-07 (Muse Ember on 2027-01-02). Older and second-tier models were removed in 5.31.0. Catalog entries
and variants change; verify the selected model in OpenCode 2 before use. The
[Go documentation](https://opencode.ai/v2/docs/console/go/) describes
availability and workspace settings.

For each model ID below, the Porch profile is `opencode-go-<model-id>` and
the native OpenCode model is `opencode-go/<model-id>`. Profiles select the
highest reasoning variant in the catalog. `OPENCODE_EFFORT` overrides the
profile for one invocation; any other catalog model runs with
`OPENCODE_MODEL=opencode-go/<model-id>` or a profile in a user-local config.

| Model | Model ID | Default variant |
| --- | --- | --- |
| DeepSeek V4 Pro | `deepseek-v4-pro` | `max` |
| DeepSeek V4.1 Flash | `deepseek-v4.1-flash` | `max` |
| GLM-5.4 | `glm-5.4` | `max` |
| GLM-5.3-Flash | `glm-5.3-flash` | `max` |
| Kimi K3.1 Pro | `kimi-k3.1-pro` | `max` |
| MiniMax M4 | `minimax-m4` | `max` |
| MiniMax M3.1 Flash | `minimax-m3.1-flash` | `max` |
| Muse Ember 1.1 | `muse-ember-1.1` | `max` |
| Muse Spark 1.3 Contributor | `muse-spark-1.3-contributor` | `xhigh` |
| Qwen4 Max | `qwen4-max` | `xhigh` |
| Qwen3.8 Flash | `qwen3.8-flash` | `xhigh` |

## Usage

```bash
"$PORCH" review ask -a opencode-go-deepseek-v4.1-flash "Audit the implementation"
"$PORCH" delegate -a opencode-go-glm-5.3-flash --detach --name implement-task "Implement the task"
```

Every profile is selected with `-a`; none is switched on or off in the config.
Use `opencode-go-glm-5.4` for the previous OpenCode default. The generic
`opencode` profile now uses [Vercel Token Pass](configuration.md#vercel-token-pass).

If you use `config.json` or `PORCH_CONFIG`, copy the desired profile entries
from `config.example.json` into that config. A user-local config takes precedence
over the example. Go workspace privacy and regional settings can restrict a
listed model; OpenCode reports those provider errors directly.

The public API supplies model IDs and their reasoning efforts; the CLI can
expose variants the API omits. The offline snapshot of the shipped models is
`scripts/tests/fixtures/opencode-go-models.json`, and `opencode_go_test.py`
fails when a shipped `opencode-go-*` profile is missing from it.
Regression coverage checks catalog profiles, review/delegate argv, steerable
HTTP payloads and representative end-to-end CLI calls with fake backends.

## Web search

Review and steerable delegate runs settle OpenCode's web-search provider
consent before launch, so a worker never stalls on the prompt: web search is on
by default and the parent of a delegate sees `websearch_consent_allowed`. A
profile opts out with `"web_search": "decline"`. See
[Web search in OpenCode delegate runs](configuration.md#web-search-in-opencode-delegate-runs).
