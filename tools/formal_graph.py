"""Closed examples from validated move snapshots and directed edge polylines."""
from fractions import Fraction
from itertools import pairwise

from formal import example
from formal_cases import _rat


def _point(p):
    return f"({_rat(p[0])}, {_rat(p[1])})"


def _box(box):
    return f"({_point(box)}, ({_rat(box[2])}, {_rat(box[3])}))"


def _move_term(old, new, selected, moved, delta, refits):
    # A smaller parent ordinal witnesses descent without sending one path per node.
    ids = {}
    pending = list(old.children[None])
    while pending:
        node = pending.pop()
        ids[node] = len(ids)
        pending.extend(old.children.get(node, ()))
    parents = [(i, ids[parent]) for n, i in ids.items() if (parent := old.nodes[n]["parent"]) is not None]
    selection = [i for n, i in ids.items() if n in selected]
    closure = [i for n, i in ids.items() if n in moved]
    # Plan from the full pre-move forest, never from which boxes appear unchanged.
    expected = [i for n, i in ids.items() if n not in refits]
    observed = sorted((n for n in new.nodes if n not in refits), key=ids.__getitem__)
    rows = ", ".join(f"({ids[n]}, {_box(old.nodes[n]['box'])}, {_box(new.nodes[n]['box'])})"
                     for n in observed)
    return f"groupMoveOK {parents} {selection} {closure} {_point(delta)} {expected} [{rows}]"


def move_case(old, new, selected, moved, delta, refits):
    return example(_move_term(old, new, selected, moved, delta, refits))


def move_examples():
    """Exercise the release projection even when no editor trace was supplied."""
    from verification import graphcheck

    def snapshot(x):
        def node(parent, box, collapsed=False):
            return dict(parent=parent, box=box, collapsed=collapsed, ports=[])

        return dict(nodes=dict(panel=node(None, [0, 0, x + 4, 4]),
                               group=node("panel", [x, 0, 4, 4]),
                               fold=node("group", [x + 1, 1, 2, 2], True),
                               leaf=node("fold", [x + 1, 1, 1, 1]),
                               peer=node(None, [8, 0, 1, 1])), edges={})

    step = dict(id="drag", kind="move", selection=["group", "fold"], delta=[2, 0])
    row = dict(id="drag", ms=1, before=snapshot(0), after=snapshot(2))
    graphcheck.validate(step)
    certificates = []
    graphcheck.verify(step, row, issued=None, certificates=certificates)
    accepted, = certificates
    yield accepted

    # Replay rejects both before certification. Challenge the kernel independently:
    # neither a changed peer nor its omission can turn it into an allowed refit.
    old = graphcheck._Graph(row["before"])
    selected = set(step["selection"])
    moved = old.expand(selected)

    def rejected():
        new = graphcheck._Graph(row["after"])
        return example(_move_term(old, new, selected, moved, step["delta"], {"panel"}), False)

    row["after"]["nodes"]["peer"]["box"][0] += 1
    yield rejected()
    del row["after"]["nodes"]["peer"]
    yield rejected()


def _direction(a, b):
    return b[0] - a[0], b[1] - a[1]


def _det(u, v):
    return u[0] * v[1] - u[1] * v[0]


def _dot(u, v):
    return u[0] * v[0] + u[1] * v[1]


def turns(line):
    directions = (_direction(a, b) for a, b in pairwise(line))
    return sum(_det(u, v) != 0 or _dot(u, v) <= 0 for u, v in pairwise(directions))


def _straddles(origin, direction, a, b):
    p = _det(direction, _direction(origin, a))
    q = _det(direction, _direction(origin, b))
    return p < 0 < q or q < 0 < p


def crossing_measure(s, t):
    """Squared sine of the smaller angle, only at a strict interior crossing."""
    u, v = _direction(*s), _direction(*t)
    if _straddles(s[0], u, *t) and _straddles(t[0], v, *s):
        det, dot = _det(u, v), _dot(u, v)
        return Fraction(det * det, det * det + dot * dot)


def crossing_pairs(lines):
    """Distinct edge pairs only; exclude disjoint bounds before computing orientations."""
    if len(lines) < 2:
        return
    segments = []
    for edge, line in enumerate(lines):
        for a, b in pairwise(line):
            segments.append((min(a[0], b[0]), max(a[0], b[0]), min(a[1], b[1]), max(a[1], b[1]), edge, (a, b)))
    segments.sort()
    for i, (_, right, top, bottom, edge, s) in enumerate(segments):
        for j in range(i + 1, len(segments)):
            left, _, y, end, other, t = segments[j]
            if left > right:
                break
            if edge != other and y <= bottom and top <= end:
                yield s, t


def _crossing_score(score):
    # Eight 128-bit raw rationals share a product denominator. Each difference
    # adds one bit, each two-term determinant/dot at most three bits in total.
    # Squaring and adding gives the bound on this reduced sin², always in [0, 1].
    if score.denominator.bit_length() > 2 * (8 * 128 + 3) + 1:
        raise ValueError("derived crossing exceeds the rational component bound")
    return f"({score.numerator} / {score.denominator})"


def route_cases(graph, lines, endpoints):
    for eid, line in lines.items():
        src, dst = endpoints[eid]
        start, finish = _box(graph.nodes[src]["box"]), _box(graph.nodes[dst]["box"])
        points = ", ".join(map(_point, line))
        yield example(f"directedRouteOK {start} {finish} [{points}] {turns(line)}")

    pairs, scores = [], []
    for s, t in crossing_pairs(lines.values()):
        pairs.append(f"(({_point(s[0])}, {_point(s[1])}), ({_point(t[0])}, {_point(t[1])}))")
        score = crossing_measure(s, t)
        if score is not None:
            scores.append(_crossing_score(score))
    if pairs:
        yield example(f"decide (routeCrossings [{', '.join(pairs)}] = [{', '.join(scores)}])")
