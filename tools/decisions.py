"""Select design decisions without dropping unconfirmed obligations."""
from collections import defaultdict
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
SYMPTOM_LIMIT = 70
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
# What to ask when a brief leaves a feature or the style undecided.
QUESTIONS = {
    "alerts": "Does it raise alarms, or show live values that can turn dangerous while nobody is looking?",
    "amounts": "Do people enter or read an amount where a slip of ten times does serious harm, such as a dose, a speed "
               "or a bank transfer?",
    "authentication": "Do people sign in?",
    "automation": "Does it give advice, predictions or replies made by a machine?",
    "bulk": "Can one action change many items?",
    "data": "Does it show charts, tables or measured values?",
    "drag": "Is anything moved by dragging?",
    "editing": "Can people create or change content?",
    "filters": "Can people filter what they see?",
    "forms": "Do people fill in and submit fields?",
    "gestures": "Does anything need a pinch, a swipe, a drawn path or moving the device?",
    "graph": "Does it show items joined by links, as in a diagram?",
    "help": "Does it offer help or a way to contact someone?",
    "languages": "Is it offered in more than one language?",
    "motion": "Does anything animate?",
    "offline": "Must it cope when the connection drops?",
    "overlay": "Does it open menus, dialogs or pop-ups?",
    "permissions": "Does access differ between people, or can a link open a protected item?",
    "reading": "Do people read long passages?",
    "search": "Can people search?",
    "selling": "Does it show prices, take orders or carry adverts?",
    "sensitive": "Does it collect or show private details, such as health or payment data?",
    "sharing": "Can people export or share data?",
    "style": "Is it a dense working tool? If so, set `style: utility`. Otherwise, set `style: editorial`.",
    "timeouts": "Can a task or session run out of time?",
}
_FEATURES = tuple(name for name in QUESTIONS if name != "style")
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
    if look := look_of(when):
        return f"Look: {look}"
    return "Universal" if when is None else _SCOPES[when]


def look_of(when):
    """Name the look a selector asks for, if any."""
    return when[5:] if isinstance(when, str) and when.startswith("look:") else ""


def _fields(label, record, allowed):
    if not isinstance(record, dict):
        raise ValueError(f"{label}: expected a mapping")
    for key in record:
        if key not in allowed:
            raise ValueError(f"{label}: unknown field {key!r}")


def _choice(label, value, choices):
    if not isinstance(value, str) or value not in choices:
        raise ValueError(f"{label}: expected one of {', '.join(choices) or '(none)'}, got {value!r}")


def _records(path, kind):
    try:
        records = load_yaml(path)
    except (OSError, yaml.YAMLError) as exc:
        raise ValueError(f"{path}: {exc}") from exc
    if not isinstance(records, list) or not records:
        raise ValueError(f"expected a nonempty list of {kind}")
    return records


def _looks(path):
    """Index the authored looks, checking only what selection needs."""
    looks = {}
    for index, look in enumerate(_records(path, "looks"), 1):
        _fields(f"look #{index}", look, ("id", "name", "means", "evidence", "claim", "watch", "beware", "set_by"))
        name = look.get("id")
        # The strict build writes these names into Lean, so keep them plain.
        if not isinstance(name, str) or not re.fullmatch(r"[a-z]+", name):
            raise ValueError(f"look #{index}: expected an id in lowercase letters")
        if name in looks:
            raise ValueError(f"duplicate look id: {name}")
        if (switch := look.get("set_by")) is not None:
            field, _, value = switch.partition(":") if isinstance(switch, str) else ("", "", "")
            if value not in _CONTEXT.get(field, ()):
                raise ValueError(f"{name}.set_by: expected a required brief value such as theme:dark, got {switch!r}")
        looks[name] = look
    return looks


def load_looks(path, decisions, evidence):
    """Validate each look's record and add its other rules, which only the decisions list."""
    owned = defaultdict(list)
    for decision in decisions:
        owned[look_of(decision.get("when"))] += decision["rules"]
    looks = _looks(path)
    for name, look in looks.items():
        for key in ("name", "means", "claim", "beware"):
            if not nonblank(look.get(key)):
                raise ValueError(f"{name}.{key}: expected nonempty text")
        _choice(f"{name}.claim", look["claim"], owned[name])
        for key, known in (("evidence", evidence), ("watch", owned[""])):
            refs = look.get(key)
            if not isinstance(refs, list) or not refs:
                raise ValueError(f"{name}.{key}: expected a nonempty list of IDs")
            for ref in refs:
                if not isinstance(ref, str) or ref not in known:
                    raise ValueError(f"{name}.{key}: unknown {'source' if key == 'evidence' else 'general rule'} {ref!r}")
            if len(set(refs)) != len(refs):
                raise ValueError(f"{name}.{key}: duplicate ID")
        look.update(set_by=look.get("set_by"), rules=[rid for rid in owned[name] if rid != look["claim"]])
    return list(looks.values())


def load_decisions(path, rules):
    """Validate the authored partition against the indexed rule catalog, and tie each look to what sets it."""
    decisions = _records(path, "decisions")
    looks_path = path.with_name("looks.yaml")
    looks = _looks(looks_path) if looks_path.exists() else {}
    scopes = (*_SCOPES, *(f"look:{name}" for name in looks))
    adopted = {rid for rid, rule in rules.items() if rule.get("status", "adopted") == "adopted"}
    ids, symptoms, assigned = set(), {}, {}
    for index, decision in enumerate(decisions, 1):
        _fields(f"decision #{index}", decision, ("id", "priority", "intent", "symptom", "remedy", "rules", "when"))
        name = decision.get("id")
        if not nonblank(name) or not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", name):
            raise ValueError(f"decision #{index}: expected a lowercase kebab-case id")
        if name in ids:
            raise ValueError(f"duplicate decision id: {name}")
        ids.add(name)
        _choice(f"{name}.priority", decision.get("priority"), PRIORITIES)
        if "when" in decision:
            _choice(f"{name}.when", decision["when"], scopes)
        for key in ("intent", "symptom", "remedy"):
            if not nonblank(decision.get(key)):
                raise ValueError(f"{name}.{key}: expected nonempty text")
        symptom = decision["symptom"]
        if len(symptom) > SYMPTOM_LIMIT or not symptom.endswith("."):
            raise ValueError(f"{name}.symptom: expected a sentence of at most {SYMPTOM_LIMIT} characters "
                             "ending in a full stop")
        if symptom in symptoms:
            raise ValueError(f"duplicate symptom in decisions {symptoms[symptom]} and {name}")
        symptoms[symptom] = name
        refs = decision.get("rules")
        if not isinstance(refs, list) or not refs:
            raise ValueError(f"{name}.rules: expected a nonempty list of adopted rule IDs")
        for rid in refs:
            if not nonblank(rid) or rid not in adopted:
                raise ValueError(f"{name}.rules: unknown or unadopted rule {rid!r}")
            if rid in assigned:
                raise ValueError(f"duplicate rule {rid} in decisions {assigned[rid]} and {name}")
            if decision["remedy"].strip() == rules[rid].get("rule"):
                raise ValueError(f"{name}.remedy: give a tactic rather than repeating {rid}")
            assigned[rid] = name
    missing = adopted.difference(assigned)
    if missing:
        raise ValueError("adopted rules missing a decision: " + ", ".join(sorted(missing)))
    for decision in decisions:
        if switch := looks.get(look_of(decision.get("when")), {}).get("set_by"):
            decision["set_by"] = switch
    return decisions


def context_from(document, decisions):
    """Validate explicit inputs, keeping declared features distinct from implications."""
    if not isinstance(document, dict) or "context" not in document:
        raise ValueError("expected a top-level context mapping, with every field indented below it")
    if extra := [key for key in document if key != "context"]:
        raise ValueError(f"only context belongs at the top level. Indent {' and '.join(map(repr, extra))} "
                         "below it, beside platform")
    context = document["context"]
    _fields("context", context, (*_CONTEXT, "input", "style", "task", "goal", "features", "look", "row_limit_px"))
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

    inputs, features, looks = context.get("input"), context.get("features", []), context.get("look", [])
    available = sorted({d.get("when") for d in decisions}.intersection(_FEATURES)) if features else ()
    switches = {look: d.get("set_by") for d in decisions if (look := look_of(d.get("when")))}
    for name, switch in switches.items():
        if switch and isinstance(looks, list) and name in looks:
            raise ValueError(f"context.look: {name} follows from {switch.replace(':', ': ')}; don’t list it")
    claimable = [name for name, switch in switches.items() if not switch]
    for key, values, allowed in (("input", inputs, (*POINTERS, "keyboard")), ("features", features, available),
                                 ("look", looks, claimable)):
        if not isinstance(values, list) or (key == "input" and not values):
            raise ValueError(f"context.{key}: expected a {'nonempty ' if key == 'input' else ''}list")
        seen = set()
        for value in values:
            _choice(f"context.{key}", value, allowed)
            if value in seen:
                raise ValueError(f"context.{key}: duplicate {value!r}")
            seen.add(value)
    given = [name for name, switch in switches.items() if switch and context[switch.split(":")[0]] == switch.split(":")[1]]
    return dict(context, task=task, features=features, look=[*looks, *given])


def _scope(when, context):
    if when is None:
        return "active", "Shared across platforms and styles; check each rule’s own conditions."
    if look := look_of(when):
        # A look is a claim. Without the claim there is nothing to test, so it's never an open question.
        if look in context["look"]:
            return "active", f"The design claims the {look} look."
        return "outside", f"The design doesn’t claim the {look} look."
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


def owners(decisions):
    """Index validated decisions by adopted rule, retaining any selection reasons."""
    return {rid: decision for decision in decisions for rid in decision["rules"]}


def select(context, decisions):
    """Keep all families in local priority order, preserving authored ties."""
    result = []
    for decision in sorted(decisions, key=lambda d: _RANK[d["priority"]]):
        status, reason = _scope(decision.get("set_by") or decision.get("when"), context)
        result.append(dict(decision, status=status, reason=reason))
    return result
