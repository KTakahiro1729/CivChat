"""Ledger diff detection (T2, plan section 1.9).

Goal: when a new module-level constant or fixed enumeration appears in
the code without being recorded, CI should see it as a diff instead of
the assumptions ledger silently falling behind the code.

Method: an inventory of the module-level constants, with their
values, is committed as ``docs/assumptions_constant_inventory.json``.
``scan()`` walks the top-level ``*.py`` modules with ``ast`` (nothing
is imported or executed) and collects module-level ``UPPER_CASE``
assignments whose value is a literal (scalar, or a list/tuple/set/
dict built from literals).  ``uncovered()`` returns the constants
that are absent from the inventory or whose value differs from
every inventoried value under that name: those are the diff to
review.  Matching by name alone missed value changes (F-09).  A
symbol anchor in ``docs/assumptions_ledger.json`` still covers a
constant that has never been inventoried (the ledger entry is its
registration), but once a value is inventoried, changing it is a
diff even for an anchored name.

Extension (audit problem 2, 2026-12-18): premises also live inside
expressions -- a numeric literal in the right-hand side of an
assignment such as ``base_accept = clamp(.35 + .45 * trust + ...)``
inside a function.  ``scan_expression_numbers()`` collects, for every
assignment whose value is not a pure literal, the numeric literals in
the value expression, keyed by the assignment target's name (the
anchor symbol for such a premise).  The inventory carries these
names with their numbers in its ``expressions`` section, and
``uncovered_expressions()`` is the corresponding diff: a changed
number is a diff even when the name is already known (F-09).

Usage:
    python3 tools/ledger_diff.py --write-inventory   # regenerate baseline
    python3 tools/ledger_diff.py                     # report uncovered
"""
import ast
import json
import re
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
LEDGER = BASE / "docs" / "assumptions_ledger.json"
INVENTORY = BASE / "docs" / "assumptions_constant_inventory.json"
CONST_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")


def _is_literal(node):
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return all(_is_literal(e) for e in node.elts)
    if isinstance(node, ast.Dict):
        return all(_is_literal(k) for k in node.keys if k is not None) and \
            all(_is_literal(v) for v in node.values)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        return _is_literal(node.operand)
    return False


def _canonical(value):
    """JSON-able, type-tagged form of a literal value, so that e.g.
    1, 1.0, True and '1' stay distinct in the inventory and a value
    change is visible as a diff (F-09)."""
    if isinstance(value, bool):
        return {"type": "bool", "value": value}
    if isinstance(value, int):
        return {"type": "int", "value": value}
    if isinstance(value, float):
        return {"type": "float", "value": repr(value)}
    if isinstance(value, str):
        return {"type": "str", "value": value}
    if value is None:
        return {"type": "none", "value": None}
    if isinstance(value, (list, tuple)):
        return {"type": type(value).__name__,
                "value": [_canonical(v) for v in value]}
    if isinstance(value, (set, frozenset)):
        items = sorted((_canonical(v) for v in value),
                       key=lambda item: json.dumps(item, sort_keys=True))
        return {"type": type(value).__name__, "value": items}
    if isinstance(value, dict):
        return {"type": "dict",
                "value": [[_canonical(k), _canonical(v)]
                          for k, v in value.items()]}
    return {"type": type(value).__name__, "value": repr(value)}


def scan_source(source):
    """Return {name: {'line': lineno, 'value': canonical}} for literal
    module-level constants in source."""
    found = {}
    for node in ast.parse(source).body:
        targets, value = [], None
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        if value is None or not _is_literal(value):
            continue
        for target in targets:
            if isinstance(target, ast.Name) and CONST_NAME.match(target.id):
                found[target.id] = {
                    "line": node.lineno,
                    "value": _canonical(ast.literal_eval(value)),
                }
    return found


def scan_tree(base=BASE):
    """Return {filename: {name: info}} for top-level modules under base."""
    result = {}
    for path in sorted(base.glob("*.py")):
        try:
            found = scan_source(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        if found:
            result[path.name] = found
    return result


def _numbers_in(node):
    """Numeric literals in an expression, in source order."""
    found = []
    for child in ast.walk(node):
        if isinstance(child, ast.Constant) \
                and isinstance(child.value, (int, float)) \
                and not isinstance(child.value, bool):
            found.append((child.lineno, child.col_offset, child.value))
    found.sort()
    return [value for _line, _col, value in found]


def scan_expression_numbers(source):
    """Return {name: {'line': lineno, 'numbers': [...]}} for assignments
    whose value is not a pure literal but contains numeric literals.

    Any assignment target name qualifies (module level or inside a
    function); the name is the anchor symbol under which a premise
    stated as an expression can be recorded in the ledger.
    """
    found = {}
    for node in ast.walk(ast.parse(source)):
        targets, value = [], None
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        if value is None or _is_literal(value):
            continue
        numbers = _numbers_in(value)
        if not numbers:
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                found[target.id] = {'line': node.lineno,
                                    'numbers': numbers}
    return found


def scan_expression_tree(base=BASE):
    """Return {filename: {name: {...}}} for top-level modules under base."""
    result = {}
    for path in sorted(base.glob("*.py")):
        try:
            found = scan_expression_numbers(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        if found:
            result[path.name] = found
    return result


def ledger_symbols(ledger_path=LEDGER):
    ledger = json.loads(Path(ledger_path).read_text(encoding="utf-8"))
    symbols = set()
    for entry in ledger["entries"]:
        for anchor in entry.get("anchors", []):
            symbols.add(anchor.get("symbol", ""))
    return symbols


def _inventory_section(data, key):
    """{filename: {name: baselined value}} from an inventory section.

    Version 1 sections map each name to its value (constants) or its
    numbers (expressions). A version 0 section is a plain name list;
    its values are unknown (None) and only presence can be checked
    until the inventory is regenerated.
    """
    section = {}
    for filename, entries in data.get(key, {}).items():
        if isinstance(entries, dict):
            section[filename] = dict(entries)
        else:
            section[filename] = {name: None for name in entries}
    return section


def load_inventory(inventory_path=INVENTORY):
    data = json.loads(Path(inventory_path).read_text(encoding="utf-8"))
    return {name for names in data["constants"].values() for name in names}


def load_inventory_values(inventory_path=INVENTORY):
    data = json.loads(Path(inventory_path).read_text(encoding="utf-8"))
    return _inventory_section(data, "constants")


def load_inventory_expressions(inventory_path=INVENTORY):
    data = json.loads(Path(inventory_path).read_text(encoding="utf-8"))
    return {name for names in data.get("expressions", {}).values()
            for name in names}


def load_inventory_expression_numbers(inventory_path=INVENTORY):
    data = json.loads(Path(inventory_path).read_text(encoding="utf-8"))
    return _inventory_section(data, "expressions")


def _baselined_values(section):
    """{name: [baselined values]} flattened over files. Matching has
    always been by name across the tree (the ledger anchor is a bare
    symbol); F-09 adds the value to that match."""
    values = {}
    for entries in section.values():
        for name, value in entries.items():
            values.setdefault(name, []).append(value)
    return values


def _anchored(ledger_path):
    try:
        return ledger_symbols(ledger_path)
    except (OSError, ValueError, KeyError):
        return set()


def uncovered(base=BASE, ledger_path=LEDGER, inventory_path=INVENTORY):
    """Constants absent from the inventory, or whose value differs
    from every inventoried value under that name (F-09)."""
    baselined = _baselined_values(load_inventory_values(inventory_path))
    anchored = _anchored(ledger_path)
    diff = {}
    for filename, constants in scan_tree(base).items():
        new = {}
        for name, info in constants.items():
            if name not in baselined:
                if name not in anchored:
                    new[name] = {**info, "reason": "new"}
            elif info["value"] not in baselined[name] \
                    and None not in baselined[name]:
                new[name] = {**info, "reason": "value changed",
                             "inventory_values": baselined[name]}
        if new:
            diff[filename] = new
    return diff


def uncovered_expressions(base=BASE, ledger_path=LEDGER,
                          inventory_path=INVENTORY):
    """Expression assignments absent from the inventory's expressions
    section, or whose numbers differ from every inventoried number
    list under that name (F-09)."""
    baselined = _baselined_values(
        load_inventory_expression_numbers(inventory_path))
    anchored = _anchored(ledger_path)
    diff = {}
    for filename, expressions in scan_expression_tree(base).items():
        new = {}
        for name, info in expressions.items():
            if name not in baselined:
                if name not in anchored:
                    new[name] = {**info, "reason": "new"}
            elif info["numbers"] not in baselined[name] \
                    and None not in baselined[name]:
                new[name] = {**info, "reason": "value changed",
                             "inventory_numbers": baselined[name]}
        if new:
            diff[filename] = new
    return diff


def write_inventory(base=BASE, inventory_path=INVENTORY):
    scanned = scan_tree(base)
    expressions = scan_expression_tree(base)
    data = {
        "version": 1,
        "source": "tools/ledger_diff.py scan of module-level literal "
                  "constants with their values, and of numeric literals "
                  "in assignment expressions with their numbers "
                  "(version 1, F-09: name-only matching missed value "
                  "changes). Regenerating this file is the registration "
                  "step for a new or changed premise that is not "
                  "anchored in docs/assumptions_ledger.json.",
        "constants": {
            filename: {name: info["value"]
                       for name, info in sorted(constants.items())}
            for filename, constants in scanned.items()
        },
        "expressions": {
            filename: {name: info["numbers"]
                       for name, info in sorted(exprs.items())}
            for filename, exprs in expressions.items()
        },
    }
    Path(inventory_path).write_text(
        json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
        encoding="utf-8")
    return data


if __name__ == "__main__":
    if "--write-inventory" in sys.argv:
        data = write_inventory()
        total = sum(len(v) for v in data["constants"].values())
        total_expr = sum(len(v) for v in data["expressions"].values())
        print(f"inventory written: {total} constants in {len(data['constants'])} files; "
              f"{total_expr} expression assignments in {len(data['expressions'])} files")
    else:
        diff = uncovered()
        diff_expr = uncovered_expressions()
        if diff or diff_expr:
            for filename, constants in diff.items():
                for name, info in sorted(constants.items()):
                    print(f"{filename}:{info['line']}: {name} "
                          f"({info['reason']}) is not baselined in the "
                          "inventory; register it with --write-inventory "
                          "after reviewing the premise")
            for filename, expressions in diff_expr.items():
                for name, info in sorted(expressions.items()):
                    print(f"{filename}:{info['line']}: {name} (expression "
                          f"numbers {info['numbers']}, {info['reason']}) "
                          "is not baselined in the inventory; register "
                          "it with --write-inventory after reviewing "
                          "the premise")
            sys.exit(1)
        print("no uncovered constants or expression numbers")
