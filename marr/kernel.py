"""Self-contained kernel embedded in Python certificates."""

import ast
import json
import operator


class Invalid(ValueError):
    """Unsupported data, predicate or operation."""

    def __init__(self, message, code="invalid_input", path=()):
        super().__init__(message)
        self.code = code
        self.path = list(path)


def require(condition, message):
    if not condition:
        raise Invalid(message)


def shape(condition, message, path=("answer",)):
    if not condition:
        raise Invalid(message, "invalid_shape", path)


def encode(obj):
    return json.dumps(obj, ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(",", ":"))


def compact(obj):
    """UTF-8 wire JSON for sizing. Keep encode() stable for content identities."""
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))


def check_size(obj, name, limit):
    count = len(compact(obj).encode("utf-8"))
    require(count <= limit, f"{name} too large ({count} UTF-8 bytes, maximum {limit})")


def bounded(obj, depth=0):
    require(depth < 32, "JSON nesting too deep")
    if type(obj) is int:
        require(obj.bit_length() <= 4096, "Integer out of range")
    elif type(obj) is str:
        require(len(obj) <= 16384, "String too long")
    elif type(obj) is list:
        for item in obj:
            bounded(item, depth + 1)
    elif type(obj) is dict:
        for key, value in obj.items():
            require(type(key) is str, "Non-string key")
            bounded(key, depth + 1)
            bounded(value, depth + 1)
    elif obj is not None and type(obj) is not bool:
        raise Invalid("Expected exact JSON values. Use [numerator, denominator] for fractions")
    return obj


def integer(v):
    require(type(v) is int, "Expected an integer")
    return bounded(v)


def boolean(v):
    require(type(v) is bool, "Expected a boolean")
    return v


ARITH = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
         ast.Mod: operator.mod, ast.FloorDiv: operator.floordiv}
CMP = {ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
       ast.Eq: operator.eq, ast.NotEq: operator.ne}
FUNCS = {"all", "any", "sum", "min", "max", "len", "range", "abs", "isint", "islist",
         "isbool", "isnull", "distinct"}
ALLOWED = (ast.Expression, ast.Constant, ast.Name, ast.Load, ast.Store, ast.UnaryOp,
           ast.USub, ast.Not, ast.BoolOp, ast.And, ast.Or, ast.BinOp, ast.IfExp,
           ast.Compare, ast.Subscript, ast.Call, ast.GeneratorExp, ast.comprehension,
           ast.In, ast.NotIn, *ARITH, *CMP)


def bindings(target):
    items = target.elts if isinstance(target, ast.Tuple) else [target]
    require(items and all(isinstance(n, ast.Name) and n.id not in {"data", "answer", *FUNCS}
                          for n in items), "Invalid loop variable")
    names = [n.id for n in items]
    require(len(names) == len(set(names)), "Repeated loop variable")
    return names


def parse(predicate):
    require(type(predicate) is str and 0 < len(predicate) <= 8192, "Missing or oversized predicate")
    tree = ast.parse("(\n" + predicate + "\n)", mode="eval")
    nodes = list(ast.walk(tree))
    require(any(isinstance(n, ast.Name) and n.id == "answer" for n in nodes),
            "Predicate must reference answer")
    for n in nodes:
        require(isinstance(n, ALLOWED) or isinstance(n, ast.Tuple) and isinstance(n.ctx, ast.Store),
                f"Unsupported syntax: {type(n).__name__}")
        if isinstance(n, ast.Constant):
            bounded(n.value)
        if isinstance(n, ast.Call):
            require(isinstance(n.func, ast.Name) and n.func.id in FUNCS and not n.keywords
                    and (1 <= len(n.args) <= 3 if n.func.id == "range" else len(n.args) == 1),
                    "Unsupported function or arity")

    def names(n, scope):
        if isinstance(n, ast.Name):
            require(n.id in scope, f"Free variable: {n.id}")
        elif isinstance(n, ast.GeneratorExp):
            for gen in n.generators:
                require(not gen.is_async, "Invalid loop variable")
                names(gen.iter, scope)
                scope = scope | set(bindings(gen.target))
                for cond in gen.ifs:
                    names(cond, scope)
            names(n.elt, scope)
        elif isinstance(n, ast.Call):
            for arg in n.args:
                names(arg, scope)
        else:
            for child in ast.iter_child_nodes(n):
                names(child, scope)

    names(tree, {"answer", "data"})
    return tree.body


def check_level(level):
    require(type(level) is int and 0 <= level <= 12, "Invalid formalization level")


def calibration(spec, level, validate):
    require(set(spec) == {"kind", "format", "cases"} and spec["kind"] == "calibration",
            "Expected a calibration contract")
    cases = spec["cases"]
    require(type(cases) is list, "Expected a list of cases")
    seen, extended = {}, False
    for case in cases:
        require(type(case) is dict and set(case) == {"data", "answer", "expected"}
                and type(case["expected"]) is bool, "Malformed case")
        bounded(case["data"])
        if level == 1:
            bounded(case["answer"])
        else:
            extended |= validate(case["answer"], level - 2) is True
        key = encode([case["data"], case["answer"]])
        require(seen.setdefault(key, case["expected"]) == case["expected"], "Contradictory cases")
    require(set(seen.values()) == {True, False}, "Missing positive or negative case")
    return extended


def contract(spec, level):
    check_level(level)
    require(type(spec) is dict and type(spec.get("format")) is str and spec["format"].strip(),
            "Missing contract format")
    check_size(spec, "Contract", 160000)
    if level == 0:
        require(set(spec) == {"kind", "format", "predicate"} and spec["kind"] == "python",
                "Expected a Python contract")
        parse(spec["predicate"])
    else:
        calibration(spec, level, contract)
    return spec


class Machine:
    """Step-limited interpreter for the supported predicate language."""

    budget = 300000

    def __init__(self):
        self.steps = self.budget
        self.failure = ""
        self.path = []
        self.trees = {}

    def tick(self, cost=1):
        if self.steps < cost:
            self.steps = 0
            raise Invalid("Evaluation budget exhausted", "budget")
        self.steps -= cost

    def items(self, n, e):
        if isinstance(n, ast.GeneratorExp):
            yield from self.generate(n, e, 0)
        else:
            seq = self.visit(n, e)
            require(type(seq) in (list, range), "Expected a list or range")
            for v in seq:
                self.tick()
                yield v

    def generate(self, n, e, i):
        if i == len(n.generators):
            yield self.visit(n.elt, e)
            return
        gen = n.generators[i]
        names = bindings(gen.target)
        for v in self.items(gen.iter, e):
            local = e.copy()
            if isinstance(gen.target, ast.Tuple):
                require(type(v) is list and len(v) == len(names), "Expected a matching row")
                self.tick(len(names))
                local.update(zip(names, v))
            else:
                local[names[0]] = v
            if all(boolean(self.visit(cond, local)) for cond in gen.ifs):
                yield from self.generate(n, local, i + 1)

    def equal(self, left, right):
        # Python's collection equality would equate [True] and [1].
        self.tick()
        if type(left) is not type(right):
            return False
        if type(left) is list:
            return len(left) == len(right) and all(self.equal(x, y) for x, y in zip(left, right))
        if type(left) is dict:
            return len(left) == len(right) and all(k in right and self.equal(v, right[k])
                                                  for k, v in left.items())
        return left == right

    def compare(self, op, left, right):
        if isinstance(op, (ast.In, ast.NotIn)):
            if type(right) is list:
                found = any(self.equal(left, x) for x in right)
            elif type(right) is range:
                found = integer(left) in right
            else:
                require(type(left) is str and type(right) in (dict, str), "Expected a string or a collection")
                if type(right) is str:
                    self.tick(len(right))
                found = left in right
            return found != isinstance(op, ast.NotIn)
        require(type(left) is type(right), "Cannot compare different types")
        if type(left) in (list, dict):
            if isinstance(op, (ast.Eq, ast.NotEq)):
                return self.equal(left, right) != isinstance(op, ast.NotEq)
            require(type(left) is list, "Cannot order objects")
            for x, y in zip(left, right):
                if not self.equal(x, y):
                    return self.compare(op, x, y)
            return CMP[type(op)](len(left), len(right))
        return CMP[type(op)](left, right)

    def visit(self, n, e):
        self.tick()
        if isinstance(n, ast.Constant):
            return n.value
        if isinstance(n, ast.Name):
            return e[n.id]
        if isinstance(n, ast.Subscript):
            obj, key = self.visit(n.value, e), self.visit(n.slice, e)
            if type(obj) is dict:
                require(type(key) is str, "Expected a string key")
            else:
                require(type(obj) in (str, list, range), "Invalid indexed access")
                integer(key)
            return obj[key]
        if isinstance(n, ast.UnaryOp):
            v = self.visit(n.operand, e)
            return not boolean(v) if isinstance(n.op, ast.Not) else -integer(v)
        if isinstance(n, ast.BoolOp):
            fn = all if isinstance(n.op, ast.And) else any
            return fn(boolean(self.visit(a, e)) for a in n.values)
        if isinstance(n, ast.IfExp):
            return self.visit(n.body if boolean(self.visit(n.test, e)) else n.orelse, e)
        if isinstance(n, ast.BinOp):
            return integer(ARITH[type(n.op)](integer(self.visit(n.left, e)), integer(self.visit(n.right, e))))
        if isinstance(n, ast.Compare):
            left = self.visit(n.left, e)
            for op, right in zip(n.ops, n.comparators):
                value = self.visit(right, e)
                if not self.compare(op, left, value):
                    return False
                left = value
            return True
        if isinstance(n, ast.Call):
            f = n.func.id
            if f in ("all", "any", "sum", "min", "max", "distinct"):
                it = self.items(n.args[0], e)
                if f in ("all", "any"):
                    return (all if f == "all" else any)(boolean(x) for x in it)
                if f == "distinct":
                    seen = set()
                    for x in it:
                        require(type(x) in (int, str), "Expected integer or text keys")
                        self.tick(1 + (x.bit_length() // 64 if type(x) is int else len(x) // 8))
                        key = encode(x)
                        if key in seen:
                            return False
                        seen.add(key)
                    return True
                return integer({"sum": sum, "min": min, "max": max}[f](integer(x) for x in it))
            if f == "range":
                r = range(*(integer(self.visit(a, e)) for a in n.args))
                require(len(r) <= 100000, "Range too large")
                return r
            x = self.visit(n.args[0], e)
            if f == "isint":
                return type(x) is int
            if f == "islist":
                return type(x) is list
            if f == "isbool":
                return type(x) is bool
            if f == "isnull":
                return x is None
            return len(x) if f == "len" else abs(integer(x))
        raise Invalid("Unsupported expression")

    def expression(self, spec, data, answer):
        key = (spec["kind"], spec["predicate"])
        if key not in self.trees:
            self.trees[key] = parse(spec["predicate"])
        tree = self.trees[key]
        env = {"data": bounded(data), "answer": bounded(answer)}
        terms = tree.values if isinstance(tree, ast.BoolOp) else [tree]
        disjunction = isinstance(tree, ast.BoolOp) and isinstance(tree.op, ast.Or)
        for i, term in enumerate(terms):
            self.path = ["predicate", i]
            if boolean(self.visit(term, env)) == disjunction:
                if disjunction:
                    return True
                self.failure = "Failed clause: " + ast.unparse(term)[:300]
                return False
        if disjunction:
            self.path = ["predicate"]
            self.failure = "Failed clause: " + ast.unparse(tree)[:300]
            return False
        return True

    def cases(self, level, spec, answer, evaluate):
        seen = set()
        for i, case in enumerate(spec["cases"]):
            self.tick()
            key = encode([case["data"], case["answer"]])
            if key in seen:
                continue
            seen.add(key)
            self.path = []
            try:
                actual = evaluate(level - 1, answer, case["data"], case["answer"])
            finally:
                self.path = ["cases", i, *self.path]
            if actual is not case["expected"]:
                self.failure = f"Case {i+1}: expected {case['expected']} but received {actual}"
                return False
        return True

    def evaluate(self, level, spec, data, answer):
        if level == 0:
            return self.expression(spec, data, answer)
        return self.cases(level, spec, answer, self.evaluate)

    def check(self, level, spec, data, answer):
        contract(spec, level)
        if level:
            contract(answer, level - 1)
        return self.evaluate(level, spec, data, answer)


def coverage(spec, data):
    target = encode(data)
    cases = {(encode(c["data"]), encode(c["answer"])): c["expected"] for c in spec["cases"]}
    positive = sum(cases.values())
    relevant = [v for (d, _), v in cases.items() if d == target]
    return dict(total=len(spec["cases"]), distinct=len(cases), duplicates=len(spec["cases"]) - len(cases),
                positive=positive, negative=len(cases) - positive, target_positive=sum(relevant),
                target_negative=len(relevant) - sum(relevant))


def verdict(payload, run):
    machine = Machine()
    try:
        accepted = run(machine)
        code = "accepted" if accepted else ("case_mismatch" if payload["level"] else "rejected")
        reason = "Valid certificate" if accepted else (machine.failure or "Failed clause: invalid witness for validation method")
        result = dict(accepted=accepted, reason=reason, code=code, path=[] if accepted else machine.path)
        if payload["level"]:
            counts = coverage(payload["contract"], payload["data"])
            result["calibration"] = counts
            if counts["duplicates"]:
                result["reason"] += (f" · {counts['distinct']} distinct cases, "
                                     f"{counts['duplicates']} duplicate(s) ignored")
    except (ValueError, TypeError, KeyError, IndexError, ArithmeticError, SyntaxError, RecursionError) as exc:
        code = getattr(exc, "code", "invalid_input")
        label = "Invalid answer shape" if code == "invalid_shape" else type(exc).__name__
        result = dict(accepted=False, reason=f"{label}: {str(exc)[:320]}", code=code,
                      path=machine.path + getattr(exc, "path", []))
    return dict(result, steps=machine.budget - machine.steps)


def verify(payload):
    return verdict(payload, lambda m: m.check(payload["level"], payload["contract"], payload["data"], payload["answer"]))
