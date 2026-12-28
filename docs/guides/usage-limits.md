# Usage limits

Modela refuses a model call before it reaches the provider when a rate limit,
token quota or monthly budget is used up, so a runaway caller cannot run up
spend. A modela admin sets the limits; with none set, calls are unlimited.

## What a limit counts

Each limit row sets any of four limits. A null limit is unlimited.

| Limit | Counts | Resets | Refused with |
| --- | --- | --- | --- |
| `rpm_limit` | Requests in the current minute (Redis) | Next minute | `429` and `Retry-After` |
| `daily_token_limit` | Input and output tokens since midnight UTC | Midnight UTC | `402` |
| `monthly_token_limit` | Input and output tokens since the 1st, UTC | The 1st, UTC | `402` |
| `monthly_budget_usd` | Estimated cost in USD since the 1st, UTC | The 1st, UTC | `402` |

Rows have one of three scopes:

- **global**: the default for every project. A project without its own row is
  held to it, counting that project's usage alone.
- **project**: replaces the global default for one project (the `project_id`
  a caller sends).
- **model_config**: caps one ModelConfig across all projects, on top of the
  project's limits. Use it to stop one prompt from spending the whole budget.

A call must pass both its project's limits and its ModelConfig's. The check
runs once per call, before the first provider request: a call already running
finishes, even if its tool rounds or output retries go over a limit.

Tokens and cost come from the usage log (`completion_requests`, see
[usage attribution](usage-attribution.md)), which a
Celery task writes just after each provider request, so concurrent calls can
overshoot a limit by the calls already in flight. If Redis is unavailable, the
rate limit is skipped and logged; quotas and budgets still apply.

## The refusal

```json
{
  "detail": "Monthly budget exhausted for this model config.",
  "code": "usage_limit_exceeded",
  "limit_type": "monthly_budget_usd",
  "scope": "model_config",
  "limit": "50.00",
  "used": "50.12000000",
  "reset_at": "2027-01-01T00:00:00Z"
}
```

`limit_type` is `rpm`, `daily_tokens`, `monthly_tokens` or
`monthly_budget_usd`; `scope` is what the limit counted, `project` or
`model_config`. Callers should treat a `402` as "try again after `reset_at`"
and degrade, not retry. Refusals are counted in
`modela_usage_limit_rejections_total` (see
[model call metrics](../observability/model-call-metrics.md)).

## Setting limits

The endpoints need the `modela.usage_limit` permission (`read`, `update`,
`delete`). Setting a scope replaces all four limits, so a field left out is
cleared.

| Method | Path | Does |
| --- | --- | --- |
| `GET` | `/usage-limits` | List every row |
| `PUT` | `/usage-limits/global` | Set the global default |
| `DELETE` | `/usage-limits/global` | Remove it: projects without a row become unlimited |
| `PUT` | `/usage-limits/projects/{project_id}` | Set a project's limits |
| `DELETE` | `/usage-limits/projects/{project_id}` | Back to the global default |
| `PUT` | `/usage-limits/model-configs/{id}` | Cap a ModelConfig |
| `DELETE` | `/usage-limits/model-configs/{id}` | Remove the cap |

```bash
curl -X PUT "$MODELA/usage-limits/global" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"rpm_limit": 120, "monthly_budget_usd": "200"}'
```
