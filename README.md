# JSON repair demo

A small repair pipeline for malformed JSON from LLM outputs: fences, preamble text, trailing commas, single quotes, unquoted keys, truncation, plus a schema type check.

![Demo output](screenshot.png)

## Run

```bash
python3 demo.py
python3 -m unittest -v
```

Python standard library only. No installs.

## Real output

```text
=== fenced ===
input:   '```json\n{"name": "Ada", "age": 36}\n```'
repairs: ['strip_markdown_fences']
parsed:  {'name': 'Ada', 'age': 36}

=== preamble and trailing comma ===
input:   'Sure! Here is the data:\n{"tags": ["a", "b",], "ok": true,}\nHope that helps.'
repairs: ['extract_json_span', 'remove_trailing_commas']
parsed:  {'tags': ['a', 'b'], 'ok': True}

=== single quotes and unquoted keys ===
input:   '{name: \'Grace\', note: \'it\'s "fine"\', age: 45}'
repairs: ['quote_unquoted_keys', 'convert_single_quotes']
parsed:  {'name': 'Grace', 'note': 'it\'s "fine"', 'age': 45}

=== truncated mid-array ===
input:   '{"id": 7, "items": ["pen", "paper", "sta'
repairs: ['close_truncated_structures']
parsed:  {'id': 7, 'items': ['pen', 'paper', 'sta']}

=== valid, untouched ===
input:   '{"name": "Alan", "age": 41}'
repairs: []
parsed:  {'name': 'Alan', 'age': 41}

=== unrepairable garbage ===
input:   '%%% {this is not json at all ::: <<<'
FAILED:  ValueError: could not repair JSON (tried: extract_json_span, close_truncated_structures)

=== schema check (wrong type) ===
input:   '{"name": "Alan", "age": "41"}'
repairs: []
parsed:  {'name': 'Alan', 'age': '41'}
problems: ['age: expected int, got str']
```

## Sources

- https://www.rfc-editor.org/rfc/rfc8259 (JSON spec), https://docs.python.org/3/library/json.html (Python json), https://developers.openai.com/api/docs/guides/structured-outputs (OpenAI Structured Outputs)

## Limits

Repair is a fallback, not a fix. A truncated value can parse and still be wrong, for example a cut-off number or string. Prefer structured outputs, schema validation and a bounded retry. Single-quote conversion handles simple cases only.
