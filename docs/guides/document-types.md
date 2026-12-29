# Scanning with a catalog of document types

`POST /scan/file` accepts an optional `catalog`: the document types the caller
knows, for one country. The scan returns one of them, or proposes a new type,
so the caller's catalog can grow without a developer. Without `catalog`, the
scan works as before.

```json
{
  "file_url": "https://…",
  "mime_type": "application/pdf",
  "catalog": {
    "country": "ES",
    "types": [
      {
        "key": "es.vehicle.itv_card",
        "label": "Tarjeta ITV",
        "fields": ["license_plate", "valid_until"]
      }
    ]
  }
}
```

| Limit | Value |
|---|---|
| Types in a catalog | 200, with unique keys |
| Fields per type | 50 |
| Keys | Lower case letters, digits and underscores, in parts separated by dots |

## The answer

modela adds two properties to what the ModelConfig's `output_schema` returns:

| Document | `document_type` | `proposed_type` |
|---|---|---|
| In the catalog | Its key | `null` |
| Not in the catalog | A new key, `{country}.{domain}.{name}` | `{"key": …, "labels": {"en": …, "es": …}}` |
| Not recognised, or proposed without a usable key and both labels | `other` | `null` |

An unusable type never fails the scan: the fields that were read are returned.

Treat a proposed type as a suggestion until someone approves it. The same kind
of document can get different proposed keys in different scans; add the approved
key to the catalog so later scans use it.

## Notes

- The catalog's fields replace the ones the ModelConfig's prompt lists. The
  values come back wherever the ModelConfig's schema puts them (`fields` in the
  default scan).
- A catalog makes the prompt longer, so each scan costs more. Send the types for
  the family's country, not every type.
- `proposed_type` adds 4 optional fields to the count for
  [strict output](strict-output.md).
