# Usage attribution

Every model call is logged in `completion_requests` with its tokens, latency,
estimated cost and `finish_reason`. Callers can say what a call was for, so
its cost can be explained per job, per prompt and per account.

## Headers

Optional, on `/chat/completions`, `/scan/file` and `/summarize/*`. A malformed
value is refused with a 422.

| Header | Stored as | Format |
| --- | --- | --- |
| `X-Modela-Job` | `job` | The caller's job, such as `playbook-generate`: lowercase letters, digits, `.`, `_` and `-`, up to 100 |
| `X-Modela-Prompt-Version` | `prompt_version` | The version of the caller's own prompt, such as `p1.v1`, up to 100 characters |
| `X-Modela-Account-Hash` | `account_hash` | SHA-256 or HMAC-SHA-256 in lowercase hex. Never an account id |

When the caller sends no prompt version, modela records the ModelConfig's
system prompt as `<name>@<version number>`. A ModelConfig without a system
prompt records nothing.

These values never become Prometheus labels, and prompts and responses are not
stored. If content logging is ever built (PRD 0017), it applies only to
ModelConfigs with `log_content` on, which is off by default.

## Finish reason

`finish_reason` is why the provider stopped: `stop`, `length` (the output was
cut short by `max_tokens`), `content_filter`, `tool_call` or `error`. Rows from
before this was recorded are empty.

## Summing cost

`GET /analytics/costs` groups by `model_config_slug`, `job`, `prompt_version`
or `account_hash`, besides `user`, `provider`, `model` and `project_id`, and
filters by `model_config_slug` and `job`:

```text
GET /analytics/costs?group_by=job&model_config_slug=linden-family-ideas
```

Calls that sent no value are the `null` group.
