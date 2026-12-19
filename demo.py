"""Best-effort repair of almost-JSON text, such as LLM output.

Repair is a FALLBACK, not a first choice. Prefer structured outputs (schema
constrained generation or tool calls), and on a parse failure prefer retrying
the request. A repaired result can be syntactically valid yet wrong: truncated
input loses data. Always inspect the returned repair list and validate the
object before trusting it.
"""

import json
import re

FENCE = "strip_markdown_fences"
EXTRACT = "extract_json_span"
TRAILING = "remove_trailing_commas"
KEYS = "quote_unquoted_keys"
QUOTES = "convert_single_quotes"
CLOSE = "close_truncated_structures"

_PAIRS = {"{": "}", "[": "]"}
_PUNCT = "{}[],:"


def _tokenize(text):
    """Split text into tokens so that no repair edits the inside of a string.

    A single quote opens a string only where a key or value can start, and
    closes it only when followed by , : } ] or the end of the text. That keeps
    apostrophes such as 'it's' intact.
    """
    tokens = []
    i, n = 0, len(text)
    previous = ""  # last non-whitespace token
    while i < n:
        char = text[i]
        j = i + 1
        if char == '"' or (char == "'" and previous in ("", "{", "[", ",", ":")):
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == char and (
                    char == '"' or re.compile(r"\s*([,:}\]]|$)").match(text, j + 1)
                ):
                    j += 1
                    break
                j += 1
            else:
                j = n + 1  # ran off the end: unterminated
            token = text[i:j]
        elif char in _PUNCT:
            token = char
        elif char.isspace():
            while j < n and text[j].isspace():
                j += 1
            token = text[i:j]
        else:
            while j < n and not text[j].isspace() and text[j] not in _PUNCT + '"':
                j += 1
            token = text[i:j]
        tokens.append(token)
        if not token.isspace():
            previous = token
        i = j
    return tokens


def _is_terminated(token):
    quote = token[0]
    if len(token) < 2 or token[-1] != quote:
        return False
    body = token[1:-1]
    # An odd run of backslashes means the final quote is escaped.
    return (len(body) - len(body.rstrip("\\"))) % 2 == 0


def _neighbor(tokens, index, step):
    """Return the nearest non-whitespace token before or after index."""
    index += step
    while 0 <= index < len(tokens):
        if not tokens[index].isspace():
            return tokens[index]
        index += step
    return ""


def _strip_fences(text):
    # A closing fence must end a line. A missing one (truncation) is allowed.
    match = re.search(
        r"^[ \t]*```[\w+-]*[ \t]*(.*?)(?:```[ \t]*$|\Z)", text, re.M | re.S
    )
    return match.group(1).strip() if match else text


def _extract_span(text):
    match = re.search(r"[{\[]", text)
    if not match:
        return text
    candidate = text[match.start():]
    stack = []
    length = 0
    for token in _tokenize(candidate):
        length += len(token)
        if token in _PAIRS:
            stack.append(_PAIRS[token])
        elif token in ("}", "]"):
            if token != stack.pop():
                break  # mismatched: keep the rest so parsing fails
            if not stack:
                return candidate[:length]
    return candidate  # truncated: only the preamble is dropped


def _remove_trailing_commas(text):
    tokens = _tokenize(text)
    return "".join(
        token
        for i, token in enumerate(tokens)
        if not (
            token == ","
            and _neighbor(tokens, i, 1) in ("}", "]")
            and _neighbor(tokens, i, -1) not in ("", "{", "[", ",")
        )
    )


def _quote_keys(text):
    tokens = _tokenize(text)
    for i, token in enumerate(tokens):
        if (
            re.fullmatch(r"[A-Za-z_$][\w$-]*", token)
            and _neighbor(tokens, i, -1) in ("{", ",")
            and _neighbor(tokens, i, 1) == ":"
        ):
            tokens[i] = f'"{token}"'
    return "".join(tokens)


def _to_double_quoted(token):
    """Convert a terminated single-quoted string token."""
    def fix(match):
        piece = match.group(0)
        if piece == "\\'":
            return "'"
        if piece == '"':
            return '\\"'
        return piece

    return '"' + re.sub(r'\\.|"', fix, token[1:-1], flags=re.S) + '"'


def _convert_single_quotes(text):
    return "".join(
        _to_double_quoted(t) if t[0] == "'" and _is_terminated(t) else t
        for t in _tokenize(text)
    )


def _is_partial_scalar(token):
    """True for a cut-off literal or number such as 'tru', '1.' or '2e'."""
    if token in ("true", "false", "null"):
        return False
    if any(word.startswith(token) for word in ("true", "false", "null")):
        return True
    return bool(re.fullmatch(r"-|-?\d+(\.\d+)?([eE][+-]?)?\.?", token)) and not (
        re.fullmatch(r"-?\d+(\.\d+)?", token)
    )


def _close_truncated(text):
    tokens = _tokenize(text.strip())
    stack = []
    for token in tokens:
        if token in _PAIRS:
            stack.append(_PAIRS[token])
        elif token in ("}", "]"):
            if not stack or stack.pop() != token:
                return text  # mismatched, not a truncation

    last = tokens[-1] if tokens else ""
    cut_string = last[:1] in ('"', "'") and not _is_terminated(last)
    if not stack and not cut_string:
        return text

    if cut_string:
        # Drop a half-written escape, then terminate the string.
        body = re.sub(
            r"(?<!\\)((?:\\\\)*)\\(u[0-9a-fA-F]{0,3})?$", r"\1", last[1:]
        )
        closed = last[0] + body + last[0]
        tokens[-1] = _to_double_quoted(closed) if last[0] == "'" else closed

    def pop():
        tokens.pop()
        while tokens and tokens[-1].isspace():
            tokens.pop()

    # Remove whatever cannot be followed by a closer.
    while tokens:
        last = tokens[-1]
        before = _neighbor(tokens, len(tokens) - 1, -1)
        if last == "," or _is_partial_scalar(last):
            pop()
        elif last == ":":
            pop()
            if tokens and tokens[-1].startswith('"'):
                pop()  # the key that never got a value
        elif (
            stack and stack[-1] == "}"
            and last.startswith('"')
            and before in ("{", ",")
        ):
            pop()  # key with no colon
        else:
            break

    return "".join(tokens) + "".join(reversed(stack))


_PIPELINE = (
    (FENCE, _strip_fences),
    (EXTRACT, _extract_span),
    (TRAILING, _remove_trailing_commas),
    (KEYS, _quote_keys),
    (QUOTES, _convert_single_quotes),
    (CLOSE, _close_truncated),
)


def _try_load(text):
    try:
        return True, json.loads(text)
    except (json.JSONDecodeError, RecursionError):
        return False, None


def repair_json(text):
    """Return (obj, repairs_applied), or raise ValueError.

    Fallback only: prefer structured outputs and retry. Valid input is returned
    untouched with an empty repair list.
    """
    ok, obj = _try_load(text)
    if ok:
        return obj, []
    repairs = []
    for name, step in _PIPELINE:
        changed = step(text)
        if changed == text:
            continue
        text = changed
        repairs.append(name)
        ok, obj = _try_load(text)
        if ok:
            return obj, repairs
    raise ValueError(
        f"could not repair JSON (tried: {', '.join(repairs) or 'nothing applied'})"
    )


def validate(obj, schema):
    """Check obj against {key: type}. Return a list of problems (empty if ok).

    Every schema key is required and extra keys are allowed. bool does not
    count as int or float, while int does count as float.
    """
    if not isinstance(obj, dict):
        return [f"expected an object, got {type(obj).__name__}"]
    problems = []
    for key, expected in schema.items():
        if key not in obj:
            problems.append(f"missing key: {key}")
            continue
        value = obj[key]
        allowed = (int, float) if expected is float else expected
        if not isinstance(value, allowed) or (
            isinstance(value, bool) and expected in (int, float)
        ):
            problems.append(
                f"{key}: expected {expected.__name__}, got {type(value).__name__}"
            )
    return problems


CASES = (
    ("fenced", '```json\n{"name": "Ada", "age": 36}\n```'),
    ("preamble and trailing comma",
     'Sure! Here is the data:\n{"tags": ["a", "b",], "ok": true,}\nHope that helps.'),
    ("single quotes and unquoted keys",
     "{name: 'Grace', note: 'it's \"fine\"', age: 45}"),
    ("truncated mid-array", '{"id": 7, "items": ["pen", "paper", "sta'),
    ("valid, untouched", '{"name": "Alan", "age": 41}'),
    ("unrepairable garbage", "%%% {this is not json at all ::: <<<"),
)


def main():
    for title, text in CASES:
        print(f"=== {title} ===")
        print(f"input:   {text!r}")
        try:
            obj, repairs = repair_json(text)
        except ValueError as error:
            print(f"FAILED:  ValueError: {error}\n")
            continue
        print(f"repairs: {repairs}")
        print(f"parsed:  {obj!r}\n")

    print("=== schema check (wrong type) ===")
    text = '{"name": "Alan", "age": "41"}'
    obj, repairs = repair_json(text)
    print(f"input:   {text!r}")
    print(f"repairs: {repairs}")
    print(f"parsed:  {obj!r}")
    print(f"problems: {validate(obj, {'name': str, 'age': int})}")


if __name__ == "__main__":
    main()
