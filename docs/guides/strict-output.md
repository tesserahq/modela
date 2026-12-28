# Strict structured output

A ModelConfig with an `output_schema` returns JSON that modela validates. An
answer that doesn't fit is sent back to the model with the error, which costs a
second, larger request. When retries run out, the request fails.

`strict_output` sends the schema in the provider's strict mode, so the answer
follows it in the first place. It is off by default.

| Provider | `strict_output` off | `strict_output` on |
|---|---|---|
| Anthropic | Never strict | Strict |
| OpenAI | Strict only when every field is required | Strict; optional fields are sent as required but nullable |

## Before turning it on

Anthropic refuses a request whose schema has more than 24 optional fields or
more than 16 fields with a union type. modela sends each optional field as a
union with `null`, so **the working limit is 16 optional fields**, counted at
every level of the schema. There are further limits on overall complexity, so
send a test request after turning it on. OpenAI has limits of its own.

Strict mode controls the shape of the answer, not whether its values are right.
An answer cut off by `max_tokens` can still be invalid.

## Finding rejected answers

Each rejected answer logs a warning with the ModelConfig slug, the validation
error types and the field paths, never the values:

    Structured answer rejected for ModelConfig linden-family-ideas, asking again: list_type at ideas

In the usage log, a structured request without tools that has more than one row
with the same `request_id` was retried.

See [Anthropic's limits](https://platform.claude.com/docs/en/build-with-claude/structured-outputs/earlier-models#complexity-limits).
