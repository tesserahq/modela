# Model call metrics

modela exposes Prometheus metrics for every model call on `/metrics` (with
`OTEL_ENABLED=true`, as in production, where Alloy scrapes `modela-api`).
They exist so Grafana and Alertmanager can watch spend, failures and latency
per ModelConfig. Cost and usage per project or user stay in Postgres
(`completion_requests`, `GET /analytics/costs`): the metrics carry only
low-cardinality labels.

Every metric is labeled by `slug` (the ModelConfig), `provider` and `model`.

| Metric | Type | Extra label | Counts |
| --- | --- | --- | --- |
| `modela_completions_total` | counter | `outcome` | Completions run for callers, once each: `success`, `schema_failure`, `provider_timeout`, `provider_error`, `error` |
| `modela_provider_requests_total` | counter | | Requests sent to the provider. A completion can make several (output retries, tool calls), and each is billed |
| `modela_provider_errors_total` | counter | `error_type` | Failed provider requests: `timeout`, `rate_limited`, `server_error`, `client_error`, `connection` |
| `modela_tokens_total` | counter | `direction` | Tokens billed, `input` or `output` |
| `modela_cost_usd_total` | counter | | Estimated cost in USD from published prices (`genai-prices`, the same estimate as `completion_requests`) |
| `modela_provider_request_duration_seconds` | histogram | | Duration of one provider request, including a whole streamed response |
| `modela_usage_limit_rejections_total` | counter | `limit_type`, `scope` | Calls refused before the provider because a [usage limit](../guides/usage-limits.md) is used up |

A stream the caller abandons is not counted as a completion; the provider
request it made still is.

## Example queries

```promql
# Spend per ModelConfig over the last day
sum by (slug) (increase(modela_cost_usd_total[1d]))

# Share of structured completions that missed their schema
sum by (slug) (rate(modela_completions_total{outcome="schema_failure"}[1h]))
  / sum by (slug) (rate(modela_completions_total[1h]))

# Calls refused by a budget or quota in the last hour
sum by (slug, limit_type, scope) (increase(modela_usage_limit_rejections_total[1h]))

# p95 provider latency
histogram_quantile(0.95, sum by (slug, le) (rate(modela_provider_request_duration_seconds_bucket[5m])))
```

Alerts and dashboards on these metrics live in the infra repository
(mylinden-tech/infra#557).
