"""Finite local joint-history mining engine. Administrator API, not agent knowledge."""
from __future__ import annotations
from dataclasses import dataclass, asdict, field
from fractions import Fraction as F
from hashlib import sha256
from math import log, log1p, lcm, gcd
import random
import json
from pathlib import Path
from typing import Mapping
from collections.abc import Sequence
from collections import OrderedDict


class ModelError(ValueError):
    pass


@dataclass(frozen=True, order=True)
class Target:
    hour: int
    location: str
    medium: str


@dataclass(frozen=True)
class Condition:
    target: Target
    chars: int = 40

    def read(self, text: str) -> str:
        return text[:self.chars]


@dataclass(frozen=True)
class Source:
    id: str
    kind: str  # research, creation, experience, copy, import
    hour: int
    text: str
    parent: str | None = None


@dataclass(frozen=True)
class Record:
    text: str
    source: str


@dataclass(frozen=True)
class Branch:
    id: str
    weight: F
    records: Mapping[Target, Record]
    sources: Mapping[str, Source]


@dataclass(frozen=True)
class Device:
    id: str
    owner: str
    operators: tuple[str, ...]
    B: float = 0.8  # normalized by K
    horizon: int = 72
    max_chars: int = 40
    fee: int = 8
    hours: int = 2
    yearly_limit: int = 300
    pre_fault: F = F(8, 100)
    reader_fault: F = F(2, 100)
    serious_fault: F = F(1, 100)  # subset of pre_fault


@dataclass(frozen=True)
class Receipt:
    status: str
    cost: int = 0
    original_id: str | None = None
    text: str | None = None


@dataclass(frozen=True)
class Original:
    id: str
    owner: str
    hour: int
    condition: Condition
    text: str
    trace: str
    # Per removed branch; actual source chain, not granted to owner automatically.
    source_chains: tuple[tuple[str, tuple[Source, ...]], ...]


@dataclass(frozen=True)
class Copy:
    id: str
    owner: str
    original_id: str
    text: str
    hour: int


def _json(obj):
    if isinstance(obj, F):
        return str(obj)
    if hasattr(obj, "__dataclass_fields__"):
        return asdict(obj)
    raise TypeError(type(obj).__name__)


def canon(obj):
    return json.dumps(obj, default=_json, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def work(d: F) -> float:
    """W/K, including exact rejection of complete extinction."""
    if not 0 <= d < 1:
        raise ModelError("cannot eliminate complete domain")
    # log of remaining numerator/denominator avoids rounding d to 1.
    remain = 1 - d
    return -log1p(-float(d)) if d < F(1, 2) else log(remain.denominator)-log(remain.numerator)


def work_limits(dist, capacity):
    """Physical work and installed capacity are independent of monetary fees."""
    costs = {v: work(w) if w < 1 else None for v,w in dist.items()}
    physical = all(x is not None for x in costs.values())
    required = max(costs.values()) if physical and costs else None
    return costs, physical, required, physical and required is not None and required <= capacity


def tkey(t):
    return (t.hour, t.location, t.medium)


def bdata(b):
    return {"id": b.id, "weight": str(b.weight),
            "records": [{"target": asdict(t), **asdict(r)}
                        for t, r in sorted(b.records.items())],
            "sources": [asdict(s) for s in sorted(b.sources.values(), key=lambda s: s.id)]}


def frozen_branch(b):
    return Branch(b.id, F(b.weight),
                  b.records.materialize() if isinstance(b.records,_HistoryMap) else dict(b.records),
                  b.sources.materialize() if isinstance(b.sources,_HistoryMap) else dict(b.sources))


def parent_order(branch_ids):
    """Short, order-preserving suffixes for one transition's surviving parents.

    The caller's experiment prefix must be unique per transition. The actual
    lineage is stored in Engine._parent, not recursively embedded in the ID.
    Fixed-width ranks preserve the old lexicographic parent order used by RNG
    category enumeration, even when there is more than one surviving parent.
    """
    return {bid: f"p{rank:016x}" for rank, bid in enumerate(sorted(branch_ids))}


class _HistoryMap(Mapping):
    """Immutable-by-convention parent/delta mapping for inactive histories.

    Iterative lookup/materialization also works for thousands of generations.
    Active branches retain ordinary dictionaries for simulation hot paths.
    """
    def __init__(self, parent, changes, dropped=()):
        self.parent = parent
        self.changes = changes
        self.dropped = frozenset(dropped)

    def __getitem__(self, key):
        node = self
        while isinstance(node, _HistoryMap):
            if key in node.changes:
                return node.changes[key]
            if key in node.dropped:
                raise KeyError(key)
            node = node.parent
        return node[key]

    def __deepcopy__(self, memo):
        # All keys/values are frozen physical records or sources. Sharing
        # the immutable overlay also avoids recursion in shock forks.
        return self

    def materialize(self):
        stack = []
        node = self
        while isinstance(node, _HistoryMap):
            stack.append(node)
            node = node.parent
        out = dict(node)
        for delta in reversed(stack):
            for key in delta.dropped:
                out.pop(key, None)
            out.update(delta.changes)
        return out

    def __iter__(self):
        return iter(self.materialize())

    def __len__(self):
        return len(self.materialize())

    def items(self):
        return self.materialize().items()

    def values(self):
        return self.materialize().values()


def _branch_delta(b, parent, history):
    records = {k:v for k,v in b.records.items() if parent.records.get(k)!=v}
    sources = {k:v for k,v in b.sources.items() if parent.sources.get(k)!=v}
    dropped = set(parent.sources)-set(b.sources)
    row = {"id":b.id,"weight":str(b.weight),
           "records":[{"target":asdict(t),**asdict(r)} for t,r in sorted(records.items())],
           "sources":[asdict(v) for k,v in sorted(sources.items())],
           "drop_sources":sorted(dropped)}
    return Branch(b.id,b.weight,_HistoryMap(history.records,records),
                  _HistoryMap(history.sources,sources,dropped)),row


class _EventJournal(Sequence):
    """Keep immutable branch snapshots as references until a reader needs them.

    The public sequence still returns full audit rows. Compact export consumes
    the stored rows directly, never expanding the inherited records/sources.
    """
    def __init__(self, branches):
        self._branches = branches
        self._rows = []

    def append(self, row):
        self._rows.append(row)

    def __len__(self):
        return len(self._rows)

    def __getitem__(self, index):
        if isinstance(index, slice):
            return [self._expand(row) for row in self._rows[index]]
        return self._expand(self._rows[index])

    def _expand(self, row):
        if "branch_refs" not in row:
            return row
        key = "branches" if row["kind"] == "init" else "children"
        return {**{k: v for k, v in row.items() if k != "branch_refs"},
                key: [bdata(self._branches[bid]) for bid in row["branch_refs"]]}

    def __eq__(self, other):
        if not isinstance(other, Sequence):
            return NotImplemented
        return len(self) == len(other) and all(a == b for a, b in zip(self, other))

    def compact_rows(self):
        for row in self._rows:
            key = "children" if row["kind"] in ("refinement", "intervention") else "branches" if row["kind"] == "init" else None
            if key and key in row:
                row = dict(row)
                row["branch_refs"] = [b["id"] for b in row.pop(key)]
            yield row


class Engine:
    VERSION = "0.1.0"
    def __init__(self, branches: list[Branch], devices: list[Device],
                 cash: dict[str, int], seed: int, now: int = 0, ticks_per_hour: int = 1):
        if not branches or now < 0 or not isinstance(now, int):
            raise ModelError("invalid start time/branches")
        if type(ticks_per_hour) is not int or ticks_per_hour not in (1,3600):raise ModelError("unsupported timebase")
        self.ticks_per_hour=ticks_per_hour
        self.now = now
        self.seed = seed
        self.rng = {k: random.Random(int.from_bytes(
            sha256(f"mine-v1:{seed}:{k}".encode()).digest(), "big"))
                    for k in ("observation", "fault", "time")}
        self._branches = {b.id: frozen_branch(b) for b in branches}
        self._compact_branch_rows = {}
        self._history_branches = dict(self._branches)
        self.events = _EventJournal(self._branches)
        if len(self._branches) != len(branches):
            raise ModelError("duplicate branch")
        self._active = set(self._branches)
        self._removed = set()
        self._retired = set()
        self._natural_excluded = set()
        self._parent = {b.id: None for b in branches}
        self._erased: list[tuple[Condition, str]] = []
        self._actual: dict[Target, Record] = {}
        self.devices = {d.id: d for d in devices}
        if len(self.devices) != len(devices):
            raise ModelError("duplicate device")
        self.cash = dict(cash)
        if any(type(v) != int or v < 0 for v in cash.values()):
            raise ModelError("cash must be nonnegative integer soles")
        self.attempts = {}
        self.down_until = {}
        self.needs_repair = set()
        self.originals: dict[str, Original] = {}
        self.copies: dict[str, Copy] = {}
        for d in devices:
            if (not 0 < d.B < float("inf") or type(d.horizon) is not int or d.horizon <= 0 or type(d.max_chars) is not int or d.max_chars <= 0
                or d.hours <= 0 or d.fee < 0 or d.yearly_limit <= 0
                or not 0 <= d.serious_fault <= d.pre_fault <= 1
                or not 0 <= d.reader_fault or d.pre_fault+d.reader_fault > 1):
                raise ModelError("invalid device configuration")
        self._validate_joint(list(self._branches.values()), initial=True)
        self._targets = set(branches[0].records)
        self._event("init", seed=seed, version=self.VERSION,
                    branch_refs=sorted(self._branches),
                    devices=[asdict(d) for d in devices], cash=self.cash.copy(),
                    approximation="single local finite joint distribution; external links not modeled")

    def _event(self, kind, **detail):
        row = {"seq": len(self.events)+1, "hour": self.now, "kind": kind, **detail}
        # Deep-copy mutable values, and serialize exact fractions as strings.
        self.events.append(json.loads(canon(row)))

    def _chain(self, b: Branch, sid: str, seen=()) -> tuple[Source, ...]:
        if sid in seen or sid not in b.sources:
            raise ModelError("cyclic or missing source")
        s = b.sources[sid]
        if s.id != sid:
            raise ModelError("source id mismatch")
        if s.kind in {"research", "creation", "experience"}:
            if s.parent is not None:
                raise ModelError("origin cannot depend on copy")
            return (s,)
        if s.kind == "import":
            o = self.originals.get(s.parent)
            if (not o or s.text != o.text or s.hour < o.hour or s.hour > self.now):
                raise ModelError("unacquired/incorrect imported record")
            return (s,)  # actual acquired original links to its already verified chains
        if s.kind != "copy" or s.parent is None:
            raise ModelError("unknown or sourceless content")
        chain = self._chain(b, s.parent, (*seen, sid))
        if chain[0].hour > s.hour or chain[0].text != s.text:
            raise ModelError("copy changes content or precedes source")
        return (s, *chain)

    def _validate_joint(self, bs, initial=False):
        if not bs:
            raise ModelError("empty joint domain")
        targets = set(bs[0].records)
        if not targets:
            raise ModelError("no physical records")
        for b in bs:
            if not b.id or b.weight <= 0 or set(b.records) != targets:
                raise ModelError("positive weights and identical target domains required")
            for sid in b.sources:
                self._chain(b, sid)
            for t, r in b.records.items():
                if not isinstance(t.hour, int) or not t.location or not t.medium or not isinstance(r.text,str):
                    raise ModelError("invalid physical target")
                if initial and t.hour <= self.now:
                    raise ModelError("initial modeled targets must be future")
                chain = self._chain(b, r.source)
                if chain[0].hour > t.hour or chain[0].text != r.text:
                    raise ModelError("record precedes or mismatches source")
            for t, r in self._actual.items():
                if b.records.get(t) != r:
                    raise ModelError("rewrite of realized past")
            for c, value in self._erased:
                if c.target not in b.records or c.read(b.records[c.target].text) == value:
                    raise ModelError("resurrection of erased physical class")

    @property
    def active(self):
        return frozenset(self._active)

    @property
    def removed(self):
        return frozenset(self._removed)

    @property
    def weights(self):
        total = sum((self._branches[i].weight for i in self._active), F(0))
        return {i: self._branches[i].weight/total for i in sorted(self._active)}

    def _class(self, c):
        if c.target not in self._targets or type(c.chars) is not int or c.chars < 1:
            raise ModelError("unmodeled/invalid condition")
        groups = {}
        for i, w in self.weights.items():
            value = c.read(self._branches[i].records[c.target].text)
            groups.setdefault(value, {})[i] = w
        return groups

    def distribution(self, c):
        """Admin-only exact distribution; never expose in character view."""
        return {v: sum(ws.values(), F(0)) for v, ws in self._class(c).items()}

    def joint_probability(self, predicates):
        """Admin-only P(all physical conditions equal required values)."""
        for c, _ in predicates:
            self._class(c)
        return sum((w for i, w in self.weights.items()
                    if all(c.read(self._branches[i].records[c.target].text) == value
                           for c, value in predicates)), F(0))

    def _choose(self, weights, stream, purpose):
        # Exact rational categorical draw using rejection sampled bits.
        vals = list(weights)
        if not vals or any(weights[v] <= 0 for v in vals):
            raise ModelError("invalid categorical distribution")
        den = lcm(*(weights[v].denominator for v in vals))
        ints = [int(weights[v]*den) for v in vals]
        g = gcd(*ints)
        ints = [n//g for n in ints]
        total = sum(ints)
        bits = (total-1).bit_length()
        raw = []
        while True:
            n = self.rng[stream].getrandbits(bits)
            raw.append(n)
            if n < total:
                break
        bound = 0
        for v, w in zip(vals, ints):
            bound += w
            if n < bound:
                self._event("draw", stream=stream, purpose=purpose,
                            categories=[str(x) for x in vals], integer_weights=ints,
                            raw_bits=raw, bit_width=bits, chosen=str(v))
                return v
        raise AssertionError("unreachable")

    def _spend(self, payer, amount, reason):
        self.cash[payer] -= amount
        self.cash["BACKGROUND:equipment_and_power"] = (
            self.cash.get("BACKGROUND:equipment_and_power", 0)+amount)
        self._event("payment", payer=payer, payee="BACKGROUND:equipment_and_power",
                    amount=amount, reason=reason)

    def observe(self, device_id, actor, payer, c: Condition) -> Receipt:
        """Only return receipt to actor. Never return branch weights or failed class.
        Request must have been declared from actor's knowledge by orchestration.
        """
        d = self.devices.get(device_id)
        if not d or actor not in d.operators or payer != d.owner:
            return Receipt("unavailable")
        # No hidden probability or branch sampling before structural checks.
        year = self.now//(365*24*self.ticks_per_hour)
        key = (d.id, year)
        end = self.now+d.hours
        if (not isinstance(c, Condition) or c.target not in self._targets
            or not d.hours < c.target.hour-self.now <= d.horizon
            or type(c.chars) is not int or not 1 <= c.chars <= d.max_chars
            or self.cash.get(payer, 0) < d.fee
            or self.attempts.get(key, 0) >= d.yearly_limit
            or d.id in self.needs_repair
            or self.down_until.get(d.id, 0) > self.now
            or any(self.now < t.hour <= end for t in self._targets)):
            return Receipt("unavailable")
        self.attempts[key] = self.attempts.get(key, 0)+1
        self._event("request", device=d.id, actor=actor, payer=payer, condition=asdict(c),
                    active=sorted(self._active))
        self._spend(payer, d.fee, "observation attempt")
        self.now = end
        groups = self._class(c)
        dist = {v: sum(ws.values(), F(0)) for v, ws in groups.items()}
        costs, physical, required, feasible = work_limits(dist, d.B)
        # All classes must fit, before result sampling. No selection by affordability.

        self._event("preflight", device=d.id, normalized_weights=dist,
                    work_over_K=costs, reserved_B_over_K=d.B,
                    permitted=feasible, physical_possible=physical, required_capacity_over_K=required, monetary_fee=d.fee)
        faults = {"serious": d.serious_fault,
                  "pre_fault": d.pre_fault-d.serious_fault,
                  "reader_fault": d.reader_fault,
                  "ok": 1-d.pre_fault-d.reader_fault}
        fault = self._choose({k:v for k,v in faults.items() if v}, "fault", d.id)
        if fault == "serious":
            self.down_until[d.id] = self.now+7*24*self.ticks_per_hour
            self.needs_repair.add(d.id)
        if fault != "ok" or not feasible:
            self._event("attempt_no_observation", device=d.id, reason=fault if fault!="ok" else ("capacity" if physical else "physical_limit"),
                        downtime_until=self.down_until.get(d.id))
            # Same generic signal: no observed-result information and no free retry.
            return Receipt("no_record", d.fee)
        value = self._choose(dist, "observation", d.id)
        eliminated = set(groups[value])
        original_id = f"O{len(self.originals)+1:06d}"
        chains = tuple((i, self._chain(self._branches[i],
                                       self._branches[i].records[c.target].source))
                       for i in sorted(eliminated))
        trace = sha256(canon({"id": original_id, "condition": asdict(c),
                              "hour": self.now, "text": value}).encode()).hexdigest()
        self.originals[original_id] = Original(original_id, payer, self.now, c, value, trace, chains)
        self._active.difference_update(eliminated)
        self._removed.update(eliminated)
        for bid in eliminated:self._branches[bid]=self._history_branches[bid]
        self._erased.append((c, value))
        self._event("observation", device=d.id, actor=actor, original_id=original_id,
                    trace=trace, condition=asdict(c), value=value,
                    removed=sorted(eliminated), active=sorted(self._active),
                    d=dist[value], work_over_K=costs[value], weights_after=self.weights,
                    sources=[{"branch": i, "chain":[asdict(s) for s in chain]} for i,chain in chains])
        return Receipt("observed", d.fee, original_id, value)

    def search(self, device_id, actor, payer, c, desired, max_attempts):
        """Bounded paid search; stops on target, no_record, or start refusal."""
        if max_attempts < 1:
            raise ModelError("positive search attempt limit required")
        receipts = []
        for _ in range(max_attempts):
            r = self.observe(device_id, actor, payer, c)
            receipts.append(r)
            if r.status != "observed" or r.text == desired:
                break
        return receipts

    def repair(self, device_id, actor, payer, available_person_hours: int):
        """External scheduler must reserve the actual person hours; no automatic recovery."""
        d = self.devices.get(device_id)
        if (not d or actor not in d.operators or payer != d.owner
            or device_id not in self.needs_repair or available_person_hours < 12
            or self.cash.get(payer, 0) < 80):
            return False
        self._spend(payer, 80, "repair")
        self.down_until[d.id] = max(self.down_until[d.id], self.now+7*24*self.ticks_per_hour)
        self.needs_repair.remove(d.id)
        self._event("repair", device=d.id, actor=actor, payer=payer,
                    reserved_person_hours=12, downtime_until=self.down_until[d.id])
        return True

    def read(self, record_id, actor):
        item = self.originals.get(record_id) or self.copies.get(record_id)
        if not item or item.owner != actor:
            raise ModelError("read requires access")
        self._event("read", record_id=record_id, actor=actor)
        return item.text

    def copy(self, original_id, actor, recipient):
        item = self.originals.get(original_id) or self.copies.get(original_id)
        if not item or item.owner != actor:
            raise ModelError("copy requires access")
        oid = item.id if isinstance(item, Original) else item.original_id
        c = Copy(f"C{len(self.copies)+1:06d}", recipient, oid, item.text, self.now)
        self.copies[c.id] = c
        self._event("copy", copy=asdict(c), actor=actor, from_id=original_id)
        return c

    def advance(self, to: int):
        """Ordinary realization, sampling joint physical records as they fall due.
        Conditioning isn't mining; does not create original or charge.
        """
        if not isinstance(to, int) or to < self.now:
            raise ModelError("time cannot run backwards")
        due = sorted({t.hour for t in self._targets if self.now < t.hour <= to})
        for hour in due:
            ts = sorted(t for t in self._targets if t.hour == hour)
            groups = {}
            for i,w in self.weights.items():
                signature = tuple(self._branches[i].records[t] for t in ts)
                groups.setdefault(signature, {})[i] = w
            self.now = hour
            result = self._choose({s:sum(ws.values(),F(0)) for s,ws in groups.items()},
                                  "time", str(hour))
            gone = self._active-set(groups[result])
            self._active.difference_update(gone)
            self._natural_excluded.update(gone)
            for bid in gone:self._branches[bid]=self._history_branches[bid]
            self._actual.update(zip(ts, result))
            self._event("time_realization", actual=[{"target":asdict(t), **asdict(r)}
                                                    for t,r in zip(ts,result)],
                        naturally_excluded=sorted(gone), active=sorted(self._active))
        self.now = to
        self._event("advance", to=to)

    def transition(self, children: dict[str, list[Branch]], *, reason: str, intervention=False):
        """Expand a local joint model only via existing surviving histories.
        Child weights are conditional probabilities per parent. No new independent domain.
        Explicit intervention may change future physical records, never erased classes/past.
        """
        if set(children) != self._active or not reason:
            raise ModelError("transition must cover every surviving parent only")
        new = []
        parents = {}
        for parent, bs in children.items():
            p = self._branches[parent]
            if not bs or sum((F(b.weight) for b in bs), F(0)) != 1:
                raise ModelError("child conditional weights must sum to one")
            for b in bs:
                if b.id in self._branches or b.id in parents:
                    raise ModelError("branch ids never reused")
                if set(p.records)-set(b.records):
                    raise ModelError("old physical record keys retained")
                for t, old in p.records.items():
                    if (not intervention or t.hour <= self.now) and b.records[t] != old:
                        raise ModelError("change requires explicit future intervention")
                if any(t.hour <= self.now for t in set(b.records)-set(p.records)):
                    raise ModelError("cannot introduce new past target")
                # Old records may differ only in intervention. Past provenance must remain.
                for sid,s in p.sources.items():
                    if (not intervention or s.hour <= self.now) and b.sources.get(sid) != s:
                        raise ModelError("cannot rewrite established provenance")
                for sid,s in b.sources.items():
                    if sid not in p.sources and s.hour <= self.now and s.kind != "import":
                        raise ModelError("cannot invent a new prior origin")
                new.append(Branch(b.id, p.weight*F(b.weight), dict(b.records),dict(b.sources)))
                parents[b.id] = parent
        self._validate_joint(new)
        for b in new:
            parent=parents[b.id]
            historic,row=_branch_delta(b,self._branches[parent],self._history_branches[parent])
            self._history_branches[b.id]=historic
            self._compact_branch_rows[b.id]=row
        self._retired.update(self._active)
        for bid in self._active:self._branches[bid]=self._history_branches[bid]
        self._branches.update({b.id:b for b in new})
        self._parent.update(parents)
        self._active = set(parents)
        self._targets = set(new[0].records)
        self._event("intervention" if intervention else "refinement", reason=reason,
                    parent_of=parents, branch_refs=[b.id for b in new])

    def audit(self):
        self._validate_joint([self._branches[i] for i in self._active])
        assert not (self._active & (self._removed|self._retired|self._natural_excluded))
        assert sum(self.weights.values(), F(0)) == 1
        for i in self._active:
            p = self._parent[i]
            while p is not None:
                assert p not in self._removed and p not in self._natural_excluded
                p = self._parent[p]
        assert len(self.originals) == len(self._erased)
        assert all(v >= 0 for v in self.cash.values())
        return {"active":len(self._active), "mined_removed":len(self._removed),
                "naturally_excluded":len(self._natural_excluded),
                "retired_by_transition":len(self._retired),
                "originals":len(self.originals), "copies":len(self.copies),
                "weights_sum":str(sum(self.weights.values(),F(0)))}

    def export(self, directory, compact=False):
        """Audit checkpoint, loadable in the same version. Includes RNG state."""
        path=Path(directory)
        path.mkdir(parents=True, exist_ok=True)
        data={"version":self.VERSION, "seed":self.seed, "hour":self.now,"ticks_per_hour":self.ticks_per_hour,
              "active":sorted(self._active), "removed":sorted(self._removed),
              "retired":sorted(self._retired), "natural_excluded":sorted(self._natural_excluded),
              "branch_parent":self._parent, "branches":([bdata(b) for b in self._branches.values()] if not compact else []),
              "erased":[{"condition":asdict(c),"text":s} for c,s in self._erased],
              "actual":[{"target":asdict(t),**asdict(r)} for t,r in sorted(self._actual.items())],
              "devices":[asdict(d) for d in self.devices.values()], "cash":self.cash,
              "attempts":[{"device":k[0],"year":k[1],"count":v} for k,v in self.attempts.items()],
              "down_until":self.down_until, "needs_repair":sorted(self.needs_repair),
              "originals":[asdict(o) for o in self.originals.values()],
              "copies":[asdict(c) for c in self.copies.values()],
              "rng_state":{k:r.getstate() for k,r in self.rng.items()},
              "audit":self.audit()}
        if compact:
            from fast_storage import dumps
            data["storage_format"]=1
            cache=self._compact_branch_rows
            for b in self._branches.values():
                row=cache.get(b.id)
                if row is None:
                    parent=self._branches.get(self._parent[b.id])
                    records=parent.records if parent else {}
                    sources=parent.sources if parent else {}
                    # Only sort changed entries, never the inherited map.
                    row={"id":b.id,"weight":str(b.weight),
                        "records":[{"target":asdict(t),**asdict(r)} for t,r in sorted((t,r) for t,r in b.records.items() if records.get(t)!=r)],
                        "sources":[asdict(v) for k,v in sorted((k,v) for k,v in b.sources.items() if sources.get(k)!=v)],
                        "drop_sources":sorted(set(sources)-set(b.sources))}
                    cache[b.id]=row
                data["branches"].append(row)
            (path/"physics_state.json").write_bytes(dumps(data,default=_json))
            with (path/"physics.jsonl").open("wb") as out:
                for row in self.events.compact_rows():
                    out.write(dumps(row,default=_json)+b"\n")
        else:
            (path/"physics_state.json").write_text(canon(data)+"\n",encoding="utf-8")
            with (path/"physics.jsonl").open("w", encoding="utf-8") as out:
                for row in self.events:
                    out.write(canon(row)+"\n")
        # Record a checksum for each physics file, so a checkpoint's
        # physics/ directory is protected the way the world.json chunk
        # manifest protects the world (E-04). Written last, over the
        # finished files; load() verifies it when present.
        sums={name: sha256((path/name).read_bytes()).hexdigest()
              for name in ("physics_state.json", "physics.jsonl")}
        (path/"physics_checksums.json").write_text(
            json.dumps(sums, sort_keys=True)+"\n", encoding="utf-8")

    @classmethod
    def load(cls, directory):
        """Resume trusted local checkpoint produced by export; no draws are consumed."""
        p = Path(directory)
        sums_path = p/"physics_checksums.json"
        if sums_path.is_file():
            # Checkpoints written before checksums existed carry no file
            # and load as before; a present file must match exactly.
            try:
                sums = json.loads(sums_path.read_text(encoding="utf-8"))
            except Exception:
                raise ModelError("physics checksum file unreadable") from None
            if not isinstance(sums, dict) or not sums:
                raise ModelError("physics checksum file invalid")
            for name, expected in sums.items():
                target = p/name
                if not target.is_file() or sha256(target.read_bytes()).hexdigest() != expected:
                    raise ModelError(f"physics checksum mismatch: {name}")
        data = json.loads((p/"physics_state.json").read_text(encoding="utf-8"))
        if data["version"] != cls.VERSION:
            raise ModelError("checkpoint version mismatch")
        def target(x):return Target(**x)
        def condition(x):return Condition(target(x["target"]), x["chars"])
        def record(x):return Record(x["text"],x["source"])
        def branch(x):
            return Branch(x["id"], F(x["weight"]),
                          {target(r["target"]):record(r) for r in x["records"]},
                          {s["id"]:Source(**s) for s in x["sources"]})
        e=cls.__new__(cls)
        e.now=data["hour"]
        e.ticks_per_hour=data.get("ticks_per_hour",1)
        if e.ticks_per_hour not in (1,3600):raise ModelError("unsupported timebase")
        e.seed=data["seed"]
        e._branches={}
        e._history_branches={}
        e._compact_branch_rows={}
        active=set(data["active"])
        # A bounded cache avoids repeatedly traversing long parent chains
        # during loading, without retaining one full map per historical branch.
        recent=OrderedDict()
        for x in data["branches"]:
            b=branch(x)
            parent_id=data["branch_parent"][b.id]
            history=e._history_branches.get(parent_id)
            if history is not None:
                parent=recent.get(parent_id)
                if parent is None:
                    parent=frozen_branch(history)
                else:
                    recent.move_to_end(parent_id)
                if data.get("storage_format")==1:
                    records=dict(parent.records); records.update(b.records)
                    sources=dict(parent.sources)
                    for k in x["drop_sources"]:sources.pop(k)
                    sources.update(b.sources)
                    # Compact rows contain only the changes. Preserve the
                    # original loader's normalization, including source drops.
                    rdelta={k:v for k,v in b.records.items() if parent.records.get(k)!=v}
                    sdelta={k:v for k,v in b.sources.items() if parent.sources.get(k)!=v}
                    e._compact_branch_rows[b.id]={"id":b.id,"weight":str(b.weight),
                        "records":[{"target":asdict(t),**asdict(r)} for t,r in sorted(rdelta.items())],
                        "sources":[asdict(v) for k,v in sorted(sdelta.items())],
                        "drop_sources":sorted(x["drop_sources"])}
                    # A redundant source update after a drop must still be
                    # restored in the logical mapping (legacy compact rows).
                    restored={k:v for k,v in b.sources.items() if k in x["drop_sources"]}
                    historic=Branch(b.id,b.weight,_HistoryMap(history.records,rdelta),
                        _HistoryMap(history.sources,{**sdelta,**restored},x["drop_sources"]))
                    b=Branch(b.id,b.weight,records,sources)
                else:
                    # Legacy full-format checkpoints may contain arbitrary
                    # branch order; retain roots if their parent is not loaded.
                    # Record removals are not representable in compact v1.
                    historic,row=_branch_delta(b,parent,history)
                    if not set(parent.records)<=set(b.records):historic=b
                    else:e._compact_branch_rows[b.id]=row
            else:
                historic=b
                if data.get("storage_format")==1:
                    e._compact_branch_rows[b.id]={**bdata(b),"drop_sources":sorted(x["drop_sources"])}
            e._history_branches[b.id]=historic
            e._branches[b.id]=b if b.id in active else historic
            recent[b.id]=b
            if len(recent)>16:recent.popitem(last=False)
        ids = {bid: bid for bid in e._branches}
        e._active={ids[i] for i in data["active"]}
        e._removed={ids[i] for i in data["removed"]}
        e._retired={ids[i] for i in data["retired"]}
        e._natural_excluded={ids[i] for i in data["natural_excluded"]}
        e._parent={ids[i]: ids[parent] if parent is not None else None
                   for i, parent in data["branch_parent"].items()}
        e._erased=[(condition(x["condition"]),x["text"]) for x in data["erased"]]
        e._actual={target(x["target"]):record(x) for x in data["actual"]}
        e._targets=set(e._branches[next(iter(e._active))].records)
        e.devices={}
        for x in data["devices"]:
            x=dict(x)
            for name in ("pre_fault","reader_fault","serious_fault"):
                x[name]=F(x[name])
            x["operators"]=tuple(x["operators"])
            e.devices[x["id"]]=Device(**x)
        e.cash=data["cash"]
        e.attempts={(x["device"],x["year"]):x["count"] for x in data["attempts"]}
        e.down_until=data["down_until"]
        e.needs_repair=set(data["needs_repair"])
        e.originals={}
        for x in data["originals"]:
            x=dict(x)
            x["condition"]=condition(x["condition"])
            x["source_chains"]=tuple((ids[i],tuple(Source(**s) for s in chain))
                                     for i,chain in x["source_chains"])
            e.originals[x["id"]]=Original(**x)
        e.copies={x["id"]:Copy(**x) for x in data["copies"]}
        def tuples(x):
            return tuple(tuples(y) for y in x) if isinstance(x,list) else x
        e.rng={}
        for k,state in data["rng_state"].items():
            e.rng[k]=random.Random(0)
            e.rng[k].setstate(tuples(state))
        e.events = _EventJournal(e._branches)
        # Reuse canonical ID strings, especially for legacy saves whose IDs
        # can be tens of kilobytes. Do not rename legacy history.
        expected_audit = data["audit"]
        del data
        def share_ids(value):
            if isinstance(value, str):
                return ids.get(value, value)
            if isinstance(value, list):
                return [share_ids(v) for v in value]
            if isinstance(value, dict):
                return {ids.get(k, k): share_ids(v) for k, v in value.items()}
            return value

        with (p/"physics.jsonl").open(encoding="utf-8") as journal:
            for seq, line in enumerate(journal, 1):
                row = share_ids(json.loads(line))
                if row["seq"] != seq:
                    raise ModelError("incomplete journal sequence")
                if "branch_refs" in row and (
                    row["kind"] not in ("init", "refinement", "intervention") or
                    any(bid not in e._branches for bid in row["branch_refs"])
                ):
                    raise ModelError("invalid journal branch reference")
                e.events.append(row)
        if e.audit() != expected_audit:
            raise ModelError("checkpoint audit mismatch")
        return e
