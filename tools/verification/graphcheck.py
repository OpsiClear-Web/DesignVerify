"""Verify reported editor operations against the underlying directed graph."""
from collections import defaultdict
from itertools import groupby, pairwise

from formal_release import Collapse
from measure import exact, nonblank, number, same_state
from .scopecheck import names, record, require


KINDS = {"collapse", "copy", "ports", "route", "move"}
_PORT_EDITS = {"reorder": ("node", "order"), "delete": ("port resolution", ""),
               "incompatible": ("port type resolution", "")}
_RESULTS = {"collapse": "paths", "copy": "mapping", "route": "routes"}


def _vector(value, label, size=2):
    require(isinstance(value, list) and len(value) == size, f"{label}: expected {size} coordinates")
    for i, coordinate in enumerate(value):
        number(coordinate, label, positive=i >= 2)


def _reach(links, starts):
    seen = set(starts)
    pending = list(seen)
    while pending:
        for node in links.get(pending.pop(), ()):
            if node not in seen:
                seen.add(node)
                pending.append(node)
    return seen


class _Graph:
    """Index one complete snapshot. Edge endpoints are globally unique port IDs."""
    def __init__(self, state):
        record(state, "graph", "", "nodes edges")
        self.nodes, self.edges = state["nodes"], state["edges"]
        require(isinstance(self.nodes, dict) and self.nodes and isinstance(self.edges, dict),
                "graph requires node and edge maps")
        self.ids = self.nodes.keys() | self.edges.keys()
        require(len(self.ids) == len(self.nodes) + len(self.edges) and all(map(nonblank, self.ids)),
                "graph IDs must be unique and nonblank")
        self.children = defaultdict(list)
        self.ports, self.owner = {}, {}
        for nid, node in self.nodes.items():
            record(node, nid, "", "parent box collapsed ports")
            parent = node["parent"]
            require(parent is None or nonblank(parent) and parent in self.nodes, f"{nid}: unknown parent")
            self.children[parent].append(nid)
            _vector(node["box"], f"{nid}.box", 4)
            require(isinstance(node["collapsed"], bool) and isinstance(node["ports"], list),
                    f"{nid}: expected collapsed boolean and ordered ports")
            for port in node["ports"]:
                record(port, f"{nid}.port", "id side type")
                pid = port["id"]
                require(pid not in self.ids and port["side"] in ("in", "out"), f"{nid}: duplicate ID or bad side")
                self.ids.add(pid)
                self.ports[pid], self.owner[pid] = port, nid
        require(len(_reach(self.children, self.children.get(None, ()))) == len(self.nodes), "graph parent cycle")
        for nid, node in self.nodes.items():
            require(not node["collapsed"] or nid in self.children, f"{nid}: only groups can collapse")
        for eid, edge in self.edges.items():
            record(edge, eid, "source target", "invalid")
            src, dst = self.ports.get(edge["source"]), self.ports.get(edge["target"])
            require(src and dst and src["side"] == "out" and dst["side"] == "in", f"{eid}: invalid port references")
            require(edge["invalid"] is (src["type"] != dst["type"]), f"{eid}: incorrect invalid flag")

    def expand(self, selection):
        require(self.nodes.keys() >= selection, "unknown selected node")
        return _reach(self.children, selection)

    def endpoints(self, edge):
        return self.owner[edge["source"]], self.owner[edge["target"]]

    def projection(self):
        """Each node is represented by itself or its outermost collapsed ancestor."""
        visible = {}
        pending = list(self.children[None])
        while pending:
            nid = pending.pop()
            parent = visible.get(self.nodes[nid]["parent"])
            visible[nid] = parent if parent is not None and self.nodes[parent]["collapsed"] else nid
            pending.extend(self.children.get(nid, ()))
        return visible


def remember_ids(state, issued):
    # A state transition can unload or replace a graph before the next editor command.
    if state.keys() == {"nodes", "edges"}:
        issued.update(_Graph(state).ids)


def validate(step):
    """Check operation-specific approvals before accepting any observations."""
    kind = step["kind"]
    anchor = " before" if "before" in step else ""
    if anchor:
        _Graph(step["before"])
    if kind == "collapse":
        record(step, kind, "id kind group", "queries" + anchor)
        queries = step["queries"]
        require(isinstance(queries, list) and queries, "collapse needs at least one query")
        for pair in queries:
            require(len(names(pair, "collapse query")) == 2, "query needs two distinct nodes")
        require(len(set(map(tuple, queries))) == len(queries), "duplicate collapse query")
    elif kind in ("copy", "move"):
        record(step, kind, "id kind external" if kind == "copy" else "id kind", "selection delta" + anchor)
        names(step["selection"], "selection")
        _vector(step["delta"], "delta")
        if kind == "copy":
            require(step["external"] in ("keep", "drop"), "copy external must be keep or drop")
        else:
            require(any(step["delta"]), "move needs nonzero displacement")
    elif kind == "ports":
        edit = step.get("edit")
        require(nonblank(edit) and edit in _PORT_EDITS, "unknown port edit")
        text, other = _PORT_EDITS[edit]
        record(step, kind, "id kind edit " + text, other + anchor)
        if edit == "reorder":
            names(step["order"], "port order")
        else:
            require(step["resolution"] == "disconnect" or edit == "incompatible" and step["resolution"] == "flag",
                    "invalid port resolution")
    else:  # route
        record(step, kind, "id kind node", "box" + anchor)
        _vector(step["box"], "route box", 4)


def validate_sequence(flow):
    def copy_key(step):
        if step["kind"] == "copy":
            return frozenset(step["selection"]), step["external"]

    for key, steps in groupby(flow, copy_key):
        if key:
            require(sum(1 for _ in steps) >= 2, "copy the same selection twice consecutively with the same policy")


def _exact(coords):
    # Preserve decimal translations and tangencies; do not round cross products.
    return tuple(map(exact, coords))


def _bounds(node):
    x, y, w, h = _exact(node["box"])
    return x, y, x + w, y + h


def _translated(node, current, delta):
    x, y, w, h = _exact(node["box"])
    dx, dy = _exact(delta)
    return (current is not None and _exact(current["box"]) == (x + dx, y + dy, w, h)
            and same_state(current, dict(node, box=current["box"])))


def _change(old, new, affected, *, refits=(), delta=None, **patch):
    for nid, node in old.nodes.items():
        current = new.nodes[nid]
        if nid in refits:
            valid = same_state(current, dict(node, box=current["box"]))
        elif nid in affected and delta is not None:
            valid = _translated(node, current, delta)
        else:
            valid = same_state(current, node | patch if nid in affected else node)
        require(valid, f"{nid}: unexpected node change or displacement")


def _reposition(old, new, affected, **changes):
    ancestors = set()
    for nid in affected:
        parent = old.nodes[nid]["parent"]
        while parent is not None and parent not in affected and parent not in ancestors:
            if old.nodes[parent]["collapsed"]:
                break  # Hidden geometry does not size the collapsed summary.
            ancestors.add(parent)
            parent = old.nodes[parent]["parent"]
    _change(old, new, affected, refits=ancestors, **changes)
    for parent in ancestors | affected:
        if parent not in new.children or new.nodes[parent]["collapsed"]:
            continue
        l, t, r, b = _bounds(new.nodes[parent])
        for child in new.children[parent]:
            x, y, right, bottom = _bounds(new.nodes[child])
            require(l <= x and t <= y and right <= r and bottom <= b,
                    f"{parent}: bounds must contain child {child}")


def _collapse(step, paths, old, new, certificates):
    group = step["group"]
    require(group in old.children and not old.nodes[group]["collapsed"], "collapse requires an expanded group")
    _change(old, new, {group}, collapsed=True)
    members = _reach(old.children, old.children[group])
    links = defaultdict(set)
    for edge in old.edges.values():
        if not edge["invalid"]:
            src, dst = old.endpoints(edge)
            links[src].add(dst)
    require(isinstance(paths, list) and len(paths) == len(step["queries"]), "missing or extra collapse paths")
    proof = Collapse(old.nodes, links) if certificates is not None else None
    outcomes = ["unreachable"] * len(paths)
    negative = defaultdict(list)
    for i, ((src, dst), path) in enumerate(zip(step["queries"], paths)):
        require(all(n in old.nodes and n != group and n not in members for n in (src, dst)),
                "query endpoints must be outside the group")
        if path is None:
            negative[src].append((i, dst))
        else:
            visited = names(path, "reported path")
            require(path[0] == src and path[-1] == dst and all(b in links.get(a, ()) for a, b in pairwise(path)),
                    "fictitious path through collapsed graph")
            outcomes[i] = "reachable" if members.isdisjoint(visited) else "through"
            if proof is not None:
                proof.path(src, dst, path)
    # A path into one member plus a path out of another need not compose.
    exits = _reach(links, members) if negative else set()
    for src, targets in negative.items():
        reached = _reach(links, [src])
        enters = not members.isdisjoint(reached)
        for i, dst in targets:
            require(dst not in reached, "missing real directed path")
            if enters and dst in exits:
                outcomes[i] = "disconnected"
        if proof is not None:
            proof.cuts(src, (dst for _, dst in targets), reached)
    if proof is not None:
        certificates.extend(proof.examples)
    return outcomes


def _copy(step, mapping, old, new, issued):
    selected = old.expand(set(step["selection"]))
    copied = selected | {pid for pid, nid in old.owner.items() if nid in selected}
    internal = external = False
    for eid, edge in old.edges.items():
        src, dst = old.endpoints(edge)
        if src in selected and dst in selected:
            internal |= src != dst and not edge["invalid"]
            copied.add(eid)
        elif src in selected or dst in selected:
            external |= not edge["invalid"]
            if step["external"] == "keep":
                copied.add(eid)
    require(internal and external, "copy needs connected nodes and a boundary link")
    require(isinstance(mapping, dict) and mapping.keys() == copied and all(map(nonblank, mapping.values())),
            "copy mapping must cover exactly the selected nodes, ports and declared links")
    fresh = set(mapping.values())
    require(len(fresh) == len(mapping) and fresh.isdisjoint(issued) and new.ids == old.ids | fresh,
            "copy IDs must be fresh, injective and complete")
    for nid, node in old.nodes.items():
        require(same_state(new.nodes.get(nid), node), f"{nid}: copy changed original node")
        if nid in selected:
            expected = dict(node, parent=mapping.get(node["parent"], node["parent"]),
                            ports=[dict(p, id=mapping[p["id"]]) for p in node["ports"]])
            require(_translated(expected, new.nodes.get(mapping[nid]), step["delta"]),
                    f"{nid}: incorrect node copy or parent")
    for eid, edge in old.edges.items():
        require(new.edges.get(eid) == edge, f"{eid}: copy changed original edge")
        if eid in copied:
            expected = dict(edge, source=mapping.get(edge["source"], edge["source"]),
                            target=mapping.get(edge["target"], edge["target"]))
            require(new.edges.get(mapping[eid]) == expected, f"{eid}: incorrect copied endpoints")


def _ports(step, old, new):
    edit = step["edit"]
    if edit == "reorder":
        nid, order = step["node"], step["order"]
        require(nid in old.nodes, "unknown port owner")
        previous = old.nodes[nid]["ports"]
        require({p["id"] for p in previous} == set(order), "reorder must preserve port IDs")
        affected = {p["id"] for p, pid in zip(previous, order) if p["id"] != pid}
        ports = [old.ports[pid] for pid in order]
    else:
        pid = step["port"]
        require(pid in old.owner, "unknown edited port")
        nid, affected = old.owner[pid], {pid}
        ports = old.nodes[nid]["ports"]
        if edit == "delete":
            ports = [p for p in ports if p["id"] != pid]
        else:
            require(step["type"] != old.ports[pid]["type"], "port type must change")
            ports = [dict(p, type=step["type"]) if p["id"] == pid else p for p in ports]
    _change(old, new, {nid}, ports=ports)
    require(new.edges.keys() <= old.edges.keys(), "unexpected replacement edge")
    exercised = False
    for eid, edge in old.edges.items():
        src, dst = edge["source"], edge["target"]
        incident = src in affected or dst in affected
        exercised |= incident and not edge["invalid"]
        current = new.edges.get(eid)
        if incident and step.get("resolution") == "disconnect" and (
                edit == "delete" or step["type"] != old.ports[dst if src in affected else src]["type"]):
            require(current is None, f"{eid}: must disconnect")
        else:
            # The graph schema derives the invalid flag from the two current port types.
            require(current and current["source"] == src and current["target"] == dst,
                    f"{eid}: silent removal or retargeting")
    require(exercised, f"{edit} must affect a connected port")


def _move(step, old, new, certificates):
    selected = set(step["selection"])
    moved = old.expand(selected)
    require(any(old.nodes[n]["parent"] in moved for n in selected), "select both ancestor and descendant")
    require(any(old.nodes[n]["collapsed"] for n in moved) and
            any(n in old.children and old.nodes[n]["parent"] in moved for n in moved),
            "exercise nested and collapsed groups")
    _reposition(old, new, moved, delta=step["delta"])
    if certificates is not None:
        from formal_graph import move_case
        certificates.append(move_case(old, new, selected, moved, step["delta"]))


def _attached(point, bounds):
    x, y = point
    l, t, r, b = bounds
    return (x in (l, r) and t <= y <= b) or (y in (t, b) and l <= x <= r)


def _interior(a, b, bounds):
    # Separating axes: x, y, then the segment normal. Equality is boundary contact only.
    l, t, r, bottom = bounds
    x, y = a
    u, v = b
    if max(x, u) <= l or min(x, u) >= r or max(y, v) <= t or min(y, v) >= bottom:
        return False
    dx, dy = u - x, v - y
    sides = [(cx - x) * dy - (cy - y) * dx for cx in (l, r) for cy in (t, bottom)]
    return min(sides) < 0 < max(sides)


def _route(step, routes, old, new, certificates):
    nid = step["node"]
    visible = old.projection()
    require(visible.get(nid) == nid and old.nodes[nid]["box"] != step["box"],
            "route needs a moved or resized visible node")
    _reposition(old, new, {nid}, box=step["box"])
    endpoints = {}
    for eid, edge in new.edges.items():
        if edge["invalid"]:
            continue
        a, b = new.endpoints(edge)
        src, dst = visible[a], visible[b]
        # Keep real visible self-loops but not links internal to a folded subtree.
        if src != dst or a == src and b == dst:
            endpoints[eid] = src, dst
    require(isinstance(routes, dict) and routes.keys() == endpoints.keys(),
            "supply routes for exactly the valid edges visible after collapse")
    boxes = {key: _bounds(new.nodes[key]) for key, representative in visible.items() if key == representative}
    lines = {} if certificates is not None else None
    exercised = False
    for eid, line in routes.items():
        src, dst = endpoints[eid]
        related = set()
        for key in (src, dst):
            while key is not None and key not in related:
                related.add(key)
                key = new.nodes[key]["parent"]
        exercised |= src != dst and len(related) < len(boxes)
        require(isinstance(line, list) and len(line) >= 2, f"{eid}: expected a polyline")
        if lines is not None:
            lines[eid] = []
        previous = None
        for point in line:
            _vector(point, eid)
            current = _exact(point)
            if lines is not None:
                lines[eid].append(current)
            if previous is None:
                require(_attached(current, boxes[src]), f"{eid}: detached source")
            else:
                require(previous != current, f"{eid}: zero-length segment")
                for key, box in boxes.items():
                    if key not in related and _interior(previous, current, box):
                        raise ValueError(f"{eid}: route crosses unrelated node {key}")
            previous = current
        require(_attached(previous, boxes[dst]), f"{eid}: detached target")
    require(exercised, "route needs two endpoints and an unrelated node")
    if lines is not None:
        from formal_graph import route_cases
        certificates.extend(route_cases(new, lines, endpoints))


def verify(step, row, *, issued, certificates=None):
    """Verify a single observed command after workflow binding and continuity checks."""
    kind = step["kind"]
    record(row, f"observed {kind}", "id", "ms before after " + _RESULTS.get(kind, ""))
    old, new = _Graph(row["before"]), _Graph(row["after"])
    # Continuity makes every non-final snapshot the next step's before.
    if issued is not None:
        issued.update(old.ids)
    if kind == "copy":
        return _copy(step, row["mapping"], old, new, issued)
    require(old.nodes.keys() == new.nodes.keys(), f"{kind}: changed node identities")
    if kind == "ports":
        return _ports(step, old, new)
    require(old.edges == new.edges, f"{kind}: changed edge identities or endpoints")
    if kind == "collapse":
        return _collapse(step, row["paths"], old, new, certificates)
    elif kind == "route":
        _route(step, row["routes"], old, new, certificates)
    else:
        _move(step, old, new, certificates)
