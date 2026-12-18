"""Check tool arguments against the same schemas that GET /tools publishes.

Only the small subset of JSON Schema those specs use is supported: string
properties with minLength/maxLength/enum, `required`, and no extra keys.
Formats (date, date-time) are checked by the tools, which know what error fits.
"""

from .errors import INVALID_REQUEST, NEEDS_CLARIFICATION, ToolError


def validate_args(spec: dict, args) -> dict:
    """Return cleaned args (strings stripped, nulls dropped) or raise ToolError."""
    schema = spec["input_schema"]
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise ToolError(INVALID_REQUEST, "'args' must be a JSON object.")

    unknown = sorted(set(args) - set(schema["properties"]))
    if unknown:
        allowed = ", ".join(schema["properties"]) or "none"
        raise ToolError(INVALID_REQUEST, f"Unknown argument(s): {', '.join(unknown)}. Allowed: {allowed}.")

    cleaned = {}
    for name, rules in schema["properties"].items():
        value = args.get(name)
        if value is None:
            continue
        if not isinstance(value, str):
            raise ToolError(INVALID_REQUEST, f"'{name}' must be a string.")
        value = value.strip()
        if not value:
            continue  # an empty string carries no information: treat it as missing
        if len(value) > rules.get("maxLength", 10_000):
            raise ToolError(INVALID_REQUEST, f"'{name}' is too long (max {rules['maxLength']} characters).")
        if "enum" in rules and value not in rules["enum"]:
            raise ToolError(INVALID_REQUEST, f"'{name}' must be one of: {', '.join(rules['enum'])}.")
        cleaned[name] = value

    missing = [name for name in schema["required"] if name not in cleaned]
    if missing:
        raise ToolError(
            NEEDS_CLARIFICATION,
            f"Missing required argument(s): {', '.join(missing)}. Ask the user (or call list_students / "
            "list_sessions to look up ids) instead of guessing.",
        )
    return cleaned
