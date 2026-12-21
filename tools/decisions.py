"""Select design decisions without dropping unconfirmed obligations."""
import re

import yaml

from measure import load_yaml, nonblank, number


PRIORITIES = {
    "safety": "Safety and correctness",
    "access": "Accessibility and legibility",
    "task": "Task effectiveness",
    "clarity": "Comprehension and hierarchy",
    "consistency": "Consistency and efficiency",
    "expression": "Aesthetic expression",
}
_RANK = {key: rank for rank, key in enumerate(PRIORITIES, 1)}
TASKS = {
    "node-editor": ("connect", "trace", "find"),
    "form": ("submit",),
    "reader": ("read", "find"),
    "dashboard": ("compare", "find"),
}
_PRODUCT_SCOPES = {
    "node-editor": ("graph", "editing"),
    "form": ("forms", "editing"),
    "reader": ("reading",),
    "dashboard": ("data",),
}
POINTERS = ("mouse", "touch", "pen")
_FEATURES = ("graph", "editing", "forms", "reading", "data", "search", "drag", "motion", "media", "timeouts",
             "offline", "permissions", "sensitive", "bulk", "sharing", "authentication", "collaboration",
             "overlay", "gestures", "virtualization", "help", "filters")
_STYLES = ("utility", "editorial")
_CONTEXT = {
    "platform": ("desktop", "mobile"),
    "product": TASKS,
    "density": ("high", "regular"),
    "audience": ("professional", "general", "beginner"),
    "theme": ("dark", "light"),
}
_SCOPES = {
    "pointer": "Input: pointer",
    "professional": "Audience: professional",
    **{name: f"Feature: {name}" for name in _FEATURES},
    **{f"platform:{name}": f"Platform: {name}" for name in _CONTEXT["platform"]},
    **{f"style:{name}": f"Style: {name}" for name in _STYLES},
}


def scope_label(when):
    """Describe a validated decision selector, including an omitted selector."""
    return "Universal" if when is None else _SCOPES[when]


def _fields(label, record, allowed):
    if not isinstance(record, dict):
        raise ValueError(f"{label}: expected a mapping")
    for key in record:
        if key not in allowed:
            raise ValueError(f"{label}: unknown field {key!r}")


def _choice(label, value, choices):
    if not isinstance(value, str) or value not in choices:
        raise ValueError(f"{label}: expected one of {', '.join(choices) or '(none)'}, got {value!r}")


def load_decisions(path, rules):
    """Validate the authored partition against the indexed rule catalog."""
    try:
        decisions = load_yaml(path)
    except (OSError, yaml.YAMLError) as exc:
        raise ValueError(f"{path}: {exc}") from exc
    if not isinstance(decisions, list) or not decisions:
        raise ValueError("expected a nonempty list of decisions")
    adopted = {rid for rid, rule in rules.items() if rule.get("status", "adopted") == "adopted"}
    ids, owners = set(), {}
    for index, decision in enumerate(decisions, 1):
        _fields(f"decision #{index}", decision, ("id", "priority", "intent", "remedy", "rules", "when"))
        name = decision.get("id")
        if not nonblank(name) or not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", name):
            raise ValueError(f"decision #{index}: expected a lowercase kebab-case id")
        if name in ids:
            raise ValueError(f"duplicate decision id: {name}")
        ids.add(name)
        _choice(f"{name}.priority", decision.get("priority"), PRIORITIES)
        if "when" in decision:
            _choice(f"{name}.when", decision["when"], _SCOPES)
        for key in ("intent", "remedy"):
            if not nonblank(decision.get(key)):
                raise ValueError(f"{name}.{key}: expected nonempty text")
        refs = decision.get("rules")
        if not isinstance(refs, list) or not refs:
            raise ValueError(f"{name}.rules: expected a nonempty list of adopted rule IDs")
        for rid in refs:
            if not nonblank(rid) or rid not in adopted:
                raise ValueError(f"{name}.rules: unknown or unadopted rule {rid!r}")
            if rid in owners:
                raise ValueError(f"duplicate rule {rid} in decisions {owners[rid]} and {name}")
            if decision["remedy"].strip() == rules[rid].get("rule"):
                raise ValueError(f"{name}.remedy: give a tactic rather than repeating {rid}")
            owners[rid] = name
    missing = adopted.difference(owners)
    if missing:
        raise ValueError("adopted rules missing a decision: " + ", ".join(sorted(missing)))
    return decisions


def context_from(document, decisions):
    """Validate explicit inputs, keeping declared features distinct from implications."""
    if not isinstance(document, dict) or document.keys() != {"context"}:
        raise ValueError("expected only a top-level context mapping")
    context = document["context"]
    _fields("context", context, (*_CONTEXT, "input", "style", "task", "goal", "features", "row_limit_px"))
    for key, choices in _CONTEXT.items():
        _choice(f"context.{key}", context.get(key), choices)
    if "style" in context:
        _choice("context.style", context["style"], _STYLES)
    tasks = TASKS[context["product"]]
    task = context.get("task", tasks[0])
    _choice(f"context.task for {context['product']}", task, tasks)
    if "goal" in context and not nonblank(context["goal"]):
        raise ValueError("context.goal: expected nonempty text")
    if "row_limit_px" in context:
        number(context["row_limit_px"], "context.row_limit_px", positive=True)

    inputs, features = context.get("input"), context.get("features", [])
    available = sorted({d.get("when") for d in decisions}.intersection(_FEATURES)) if features else ()
    for key, values, allowed in (("input", inputs, (*POINTERS, "keyboard")), ("features", features, available)):
        if not isinstance(values, list) or (key == "input" and not values):
            raise ValueError(f"context.{key}: expected a {'nonempty ' if key == 'input' else ''}list")
        seen = set()
        for value in values:
            _choice(f"context.{key}", value, allowed)
            if value in seen:
                raise ValueError(f"context.{key}: duplicate {value!r}")
            seen.add(value)
    return dict(context, task=task, features=features)


def _scope(when, context):
    if when is None:
        return "active", "Shared across platforms and styles; check each rule’s own conditions."
    if ":" in when:
        field, expected = when.split(":")
        if field not in context:
            return "conditional", f"Style is unconfirmed; set context.style to {' or '.join(_STYLES)}."
        actual = context[field]
        if actual == expected:
            return "active", f"The declared {field} is {actual}."
        return "outside", f"{field.capitalize()} is {actual}, not {expected}."
    product = context["product"]
    if when in _PRODUCT_SCOPES[product]:
        return "active", f"Product {product} implies {when}."
    if when == "professional":
        if context["audience"] == "professional":
            return "active", "The declared audience is professional."
        return "outside", f"Audience is {context['audience']}, not professional."
    if when == "pointer":
        matched = [mode for mode in context["input"] if mode in POINTERS]
        if matched:
            return "active", "Declared pointer input: " + ", ".join(matched) + "."
        return "outside", "Only keyboard input is declared."
    if when == "search" and context["task"] == "find":
        return "active", "The find task implies search."
    if when in context["features"]:
        return "active", f"Feature {when} is declared."
    return "conditional", f"Feature {when} is unconfirmed; check whether it applies."


def _ordered(decisions):
    return sorted(decisions, key=lambda d: _RANK[d["priority"]])


def select(context, decisions):
    """Keep all families in local priority order, preserving authored ties."""
    result = []
    for decision in _ordered(decisions):
        status, reason = _scope(decision.get("when"), context)
        result.append(dict(decision, status=status, reason=reason))
    return result


def view_decisions(decisions, rules):
    def cell(text):
        return " ".join(text.splitlines()).replace("|", "\\|")

    lines = [
        "<!-- Generated by tools/build.py. Edit graph/decisions.yaml or graph/rules.yaml, then rebuild. -->\n",
        "# Design decisions\n",
        "Use `uv run tools/design.py examples/editor.yaml --all` to see which decisions apply and why. "
        "Use `--explain RULE` for the constraint, checks and sources. Selection is not evidence.\n",
        "## Strength\n",
        "A **must** is required. A **should** is recommended. A failed or unknown active profile check "
        "blocks the brief for a must and warns for a should. At release both need valid evidence; "
        "only a demonstrated should failure can receive an approved exception. "
        "Remedies and options are tactics, not additional requirements.\n",
        "## Precedence\n",
        "This is local policy for choosing between viable alternatives, not a scientific ranking. "
        "Keep every applicable **must**. If requirements conflict, redesign or report the conflict; "
        "do not waive one by priority.\n",
    ]
    lines.extend(f"{_RANK[key]}. {label} (`{key}`)" for key, label in PRIORITIES.items())
    lines.extend([
        "\n## Selection\n",
        "**Active** means consider the decision, including each rule’s own conditions. **Universal** decisions "
        "are always active. A known mismatch is **outside**. An unconfirmed style or feature is **conditional**, "
        "not waived. None of these selections excludes a rule from release review.\n",
        "Match `platform` to `desktop` or `mobile`. Optionally set `style` to `utility` for task interfaces "
        "with the house sans/mono pairing and restrained accents, or `editorial` for a reading-led treatment. "
        "Neither the product nor the platform, density or theme chooses a style.\n",
        "`pointer` needs mouse, touch or pen; `professional` needs that audience. Keyboard access does not "
        "depend on declaring a keyboard. Check on-screen keyboard behaviour wherever text entry supports it; "
        "neither platform nor input list establishes that capability. "
        "Declare only **Feature** names in `features`. For example, a read-only "
        "dashboard can declare `features: [graph]` without implying editing or dragging. "
        "Products and tasks also imply features. The first task listed is the default. "
        "The `find` task also implies `search`; free-text goals never select rules.\n",
    ])
    for product, tasks in TASKS.items():
        lines.append(f"- `{product}` implies {', '.join(_PRODUCT_SCOPES[product])}. Tasks: {', '.join(tasks)}.")
    lines.extend(["\n**Bold** rule IDs are musts; the others are shoulds. Follow an ID for the rule, its measure and the limits of its evidence.\n",
                  "| Priority | Decision | Scope | Intent | Optional tactic | Rules |",
                  "| --- | --- | --- | --- | --- | --- |"])
    for decision in _ordered(decisions):
        links = []
        for rid in decision["rules"]:
            link = f"[`{rid}`](rules.md#rule-{rid})"
            links.append(f"**{link}**" if rules[rid]["level"] == "must" else link)
        refs = ", ".join(links)
        lines.append(f"| {_RANK[decision['priority']]} | `{decision['id']}` | {scope_label(decision.get('when'))} "
                     f"| {cell(decision['intent'])} | {cell(decision['remedy'])} | {refs} |")
    return "\n".join(lines) + "\n"
