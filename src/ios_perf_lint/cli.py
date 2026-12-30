# SPDX-License-Identifier: CC0-1.0 OR 0BSD
"""ios-perf-lint: static frame-rate lint for Swift (UIKit and SwiftUI) apps.

Usage:
    ios-perf-lint [PATH]                   check against the baseline (exit 1 on anything new)
    ios-perf-lint --report [PATH]          every hit, grouped by rule, ignoring the baseline
    ios-perf-lint --write-baseline [PATH]  record today's hits as the baseline (adopt at today's count)
    ios-perf-lint --ratchet [PATH]         lower the baseline to what is left (it never goes up)
    ios-perf-lint --list-rules             the rules, their categories and whether they are on
    ios-perf-lint --selftest               every rule against its examples (bites the bad, passes the good)

Options:
    --config FILE   the config (default: PATH/.ios-perf-lint.toml, if present)
    --format FMT    text (default), github (workflow annotations) or json
    --jobs N        worker processes (default: CPU count)

Silence one site with a reason, on the line or the line above:
    // ios-perf-lint:allow <rule-id> <why this one is fine>
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__, _engine, _house
from ._rules import RULE_BY_ID, RULES

DOCS_URL = "https://github.com/future-church-company/ios-perf-lint/blob/master/docs/rules/{id}.md"
CONFIG_NAME = ".ios-perf-lint.toml"
DEFAULT_EXCLUDE = [
    "**/Tests/**", "**/*Tests/**", "**/UITests/**", "**/.build/**", "**/Pods/**", "**/Carthage/**",
    "**/DerivedData/**", "**/*.generated.swift", "**/Package.swift",
]


@dataclass
class Config:
    root: Path
    include: list[str] = field(default_factory=lambda: ["**/*.swift"])
    exclude: list[str] = field(default_factory=lambda: list(DEFAULT_EXCLUDE))
    baseline: str = ".ios-perf-lint-baseline.json"
    enable: set[str] = field(default_factory=set)
    disable: set[str] = field(default_factory=set)
    strict: set[str] = field(default_factory=set)
    allow_paths: dict[str, list[str]] = field(default_factory=dict)
    names: dict = field(default_factory=dict)
    legacy_allow_marker: str | None = None

    def enabled(self, rule_id: str) -> bool:
        if rule_id in self.disable:
            return False
        return RULE_BY_ID[rule_id].default or rule_id in self.enable or "all" in self.enable


def _toml(path: Path) -> dict:
    try:
        import tomllib
    except ModuleNotFoundError:  # Python < 3.11
        raise SystemExit("ios-perf-lint: reading a config needs Python 3.11 or later (tomllib)")
    with path.open("rb") as f:
        return tomllib.load(f)


def load_config(root: Path, config_path: Path | None) -> Config:
    cfg = Config(root=root)
    path = config_path or (root / CONFIG_NAME)
    if not path.is_file():
        if config_path is not None:
            raise SystemExit(f"ios-perf-lint: no config at {path}")
        return cfg
    data = _toml(path)
    scan = data.get("scan", {})
    if "root" in scan:
        cfg.root = (path.parent / scan["root"]).resolve()
    cfg.include = list(scan.get("include", cfg.include))
    cfg.exclude = list(scan.get("exclude", cfg.exclude))
    cfg.baseline = scan.get("baseline", cfg.baseline)
    rules = data.get("rules", {})
    cfg.enable = set(rules.get("enable", []))
    cfg.disable = set(rules.get("disable", []))
    cfg.strict = set(rules.get("strict", []))
    cfg.allow_paths = {k: list(v) for k, v in rules.get("allow_paths", {}).items()}
    for rid in cfg.enable | cfg.disable | cfg.strict | set(cfg.allow_paths):
        if rid != "all" and rid not in RULE_BY_ID:
            raise SystemExit(f"ios-perf-lint: unknown rule {rid!r} in {path}")
    cfg.names = data.get("names", {})
    cfg.legacy_allow_marker = data.get("suppress", {}).get("legacy_marker")
    if cfg.baseline and not os.path.isabs(cfg.baseline):
        cfg.baseline = str((path.parent / cfg.baseline).resolve())
    return cfg


def _match(rel: str, pattern: str) -> bool:
    if pattern.startswith("re:"):
        return re.search(pattern[3:], rel) is not None
    if fnmatch.fnmatchcase(rel, pattern):
        return True
    # `**/` also matches at the top level
    return pattern.startswith("**/") and fnmatch.fnmatchcase(rel, pattern[3:])


def swift_files(cfg: Config) -> list[tuple[str, Path]]:
    out = []
    for path in sorted(cfg.root.rglob("*.swift")):
        rel = path.relative_to(cfg.root).as_posix()
        if any(_match(rel, p) for p in cfg.include) and not any(_match(rel, p) for p in cfg.exclude):
            out.append((rel, path))
    return out


# --- scanning -----------------------------------------------------------------------------------------------------

def _prepass(src: str) -> tuple[set, set, dict, set, set]:
    clean = _engine.strip_swift(src)
    pairs = _engine.match_braces(clean)
    decoding = _engine.collect_decoding_funcs(clean, pairs) if _engine.RX_DECODE_SITE.search(src) else set()
    plain = set(_engine._func_spans(clean, pairs)) - decoding if decoding else set(re.findall(r"\bfunc\s+(\w+)", src))
    supers = _engine.collect_class_supers(clean) if "class" in src else {}
    raster = set()
    if _engine.has_raster_token(src) and _engine.RX_RASTER.search(src):
        raster = _engine.collect_raster_helpers(clean, pairs)
    return decoding, plain, supers, raster, _engine.collect_main_types(src, clean=clean)


def _scan_one(item: tuple[str, str]) -> list[tuple]:
    rel, src = item
    return [(h.rule, h.path, h.line, h.snippet) for h in _engine.scan_text(rel, src)]


def _map(fn, items: list, jobs: int) -> list:
    if jobs < 2 or len(items) < 40:
        return [fn(it) for it in items]
    import multiprocessing
    try:
        with multiprocessing.get_context("fork").Pool(jobs) as pool:
            return pool.map(fn, items, chunksize=max(1, len(items) // (jobs * 4)))
    except (OSError, ValueError):
        return [fn(it) for it in items]


def scan_sources(sources: dict[str, str], jobs: int = 1) -> list[_engine.Hit]:
    """Every hit (before config filtering) across `sources` ({relative path: text}); cross-file facts first."""
    for s in (_engine.MAIN_TYPES, _engine.CLASS_SUPER, _engine.RASTER_HELPERS, _engine.DECODING_FUNCS):
        s.clear()
    plain_names: set[str] = set()
    for decoding, plain, supers, raster, main in _map(_prepass, list(sources.values()), jobs):
        _engine.DECODING_FUNCS.update(decoding)
        plain_names.update(plain)
        _engine.CLASS_SUPER.update(supers)
        _engine.RASTER_HELPERS.update(raster)
        _engine.MAIN_TYPES.update(main)
    _engine.DECODING_FUNCS.difference_update(plain_names | _engine.DECODE_NAME_STOPLIST)
    rows = _map(_scan_one, list(sources.items()), jobs)
    return [_engine.Hit(*h) for file_rows in rows for h in file_rows]


def filter_hits(hits: list[_engine.Hit], cfg: Config) -> list[_engine.Hit]:
    out = []
    for h in hits:
        if not cfg.enabled(h.rule):
            continue
        if any(_match(h.path, p) for p in cfg.allow_paths.get(h.rule, [])):
            continue
        out.append(h)
    return out


def scan(cfg: Config, jobs: int) -> tuple[list[_engine.Hit], int]:
    _house.configure(cfg.names, cfg.legacy_allow_marker)
    files = swift_files(cfg)
    sources = {rel: p.read_text(encoding="utf-8", errors="replace") for rel, p in files}
    return filter_hits(scan_sources(sources, jobs), cfg), len(files)


# --- baseline -----------------------------------------------------------------------------------------------------

def baseline_data(hits: list[_engine.Hit]) -> dict:
    counts: dict[str, Counter] = defaultdict(Counter)
    for h in hits:
        counts[h.path][h.rule] += 1
    return {
        "version": 1,
        "tool": "ios-perf-lint",
        "description": "Per-file, per-rule counts. They may only go down: run --ratchet after fixing.",
        "total": len(hits),
        "files": {p: dict(sorted(counts[p].items())) for p in sorted(counts)},
    }


def load_baseline(path: Path) -> dict:
    if not path.is_file():
        return {"files": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    for rel, rules in data.get("files", {}).items():
        for rid in rules:
            if rid not in RULE_BY_ID:
                raise SystemExit(f"ios-perf-lint: unknown rule {rid!r} in {path} ({rel})")
    return data


def evaluate(hits: list[_engine.Hit], baseline: dict, strict: set[str]):
    files = baseline.get("files", {})
    grouped: dict[tuple[str, str], list] = defaultdict(list)
    for h in hits:
        grouped[(h.path, h.rule)].append(h)
    regressions, improvements = [], []
    for key in sorted(set(grouped) | {(p, r) for p, rs in files.items() for r in rs}):
        rel, rid = key
        allowed = 0 if rid in strict else files.get(rel, {}).get(rid, 0)
        actual = len(grouped.get(key, []))
        if actual > allowed:
            regressions.append((rel, rid, allowed, grouped[key]))
        elif actual < allowed:
            improvements.append((rel, rid, allowed, actual))
    return regressions, improvements


# --- output -------------------------------------------------------------------------------------------------------

def _gh_escape(s: str) -> str:
    return s.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def emit(h: _engine.Hit, fmt: str, prefix: str, out) -> None:
    spec = RULE_BY_ID[h.rule]
    if fmt == "github":
        msg = f"{spec.title}. {spec.why} Fix: {spec.fix} ({DOCS_URL.format(id=h.rule)})"
        print(f"::error file={prefix}{h.path},line={h.line},title={h.rule}::{_gh_escape(msg)}", file=out)
    else:
        print(f"{prefix}{h.path}:{h.line}: error: [{h.rule}] {spec.title}", file=out)
        print(f"    why: {spec.why}", file=out)
        print(f"    fix: {spec.fix}", file=out)
        print(f"    see: {DOCS_URL.format(id=h.rule)}", file=out)


def report(hits: list[_engine.Hit], nfiles: int, ms: float) -> str:
    by_rule = Counter(h.rule for h in hits)
    lines = [f"ios-perf-lint {__version__}: {len(hits)} hit(s) in {nfiles} file(s), {ms:.0f} ms", ""]
    for spec in RULES:
        if by_rule.get(spec.id):
            lines.append(f"{by_rule[spec.id]:6d}  {spec.id:34s} {spec.title}")
    lines.append("")
    for h in sorted(hits, key=lambda h: (h.rule, h.path, h.line)):
        lines.append(f"{h.path}:{h.line}: [{h.rule}] {h.snippet.strip()[:160]}")
    return "\n".join(lines)


# --- selftest -----------------------------------------------------------------------------------------------------

def selftest() -> int:
    _house.configure({}, None)
    cases = json.loads((Path(__file__).with_name("_cases.json")).read_text(encoding="utf-8"))
    failures: list[str] = []
    bites: Counter = Counter()
    for c in cases:
        for s in (_engine.MAIN_TYPES, _engine.CLASS_SUPER, _engine.RASTER_HELPERS, _engine.DECODING_FUNCS):
            s.clear()
        got = _engine.scan_text(c["path"], c["code"])
        rules = [h.rule for h in got]
        if c["kind"] == "hit":
            if c["rule"] in rules:
                bites[c["rule"]] += 1
            else:
                failures.append(f"[expected {c['rule']}] {c['name']}: got {rules}")
        elif c["kind"] == "not":
            if c["rule"] in rules:
                failures.append(f"[expected no {c['rule']}] {c['name']}")
        else:
            got = [h for h in got if h.rule != "offscreen-pass"]
            if got:
                failures.append(f"[expected clean] {c['name']}: got {[(h.rule, h.line) for h in got]}")
    # allow comments: a reason is required
    code = "func f() {\n    // ios-perf-lint:allow main-thread-block a test fixture\n    Thread.sleep(forTimeInterval: 1)\n}\n"
    if any(h.rule == "main-thread-block" for h in _engine.scan_text("Sources/A.swift", code)):
        failures.append("[allow] an allow comment with a reason did not silence the hit")
    code = "func f() {\n    // ios-perf-lint:allow main-thread-block\n    Thread.sleep(forTimeInterval: 1)\n}\n"
    if not any(h.rule == "main-thread-block" for h in _engine.scan_text("Sources/A.swift", code)):
        failures.append("[allow] an allow comment without a reason silenced the hit")
    # the ratchet
    H = _engine.Hit
    two = [H("main-thread-block", "A.swift", 1, ""), H("main-thread-block", "A.swift", 2, "")]
    base = baseline_data(two)
    if evaluate(two, base, set()) != ([], []):
        failures.append("[ratchet] equal counts must pass")
    reg, imp = evaluate(two[:1], base, set())
    if reg or len(imp) != 1:
        failures.append("[ratchet] a lower count must pass and report the improvement")
    reg, _ = evaluate(two + [H("main-thread-block", "A.swift", 3, "")], base, set())
    if len(reg) != 1:
        failures.append("[ratchet] a higher count must fail")
    reg, _ = evaluate(two + [H("unbounded-opqueue", "B.swift", 1, "")], base, set())
    if len(reg) != 1 or reg[0][0] != "B.swift":
        failures.append("[ratchet] a new file must fail")
    reg, _ = evaluate(two, base, {"main-thread-block"})
    if len(reg) != 1:
        failures.append("[ratchet] a strict rule must fail even when baselined")
    missing = [r.id for r in RULES if not bites[r.id]]
    if missing:
        failures.append(f"[coverage] rules with no biting example: {missing}")
    for f in failures:
        print(f, file=sys.stderr)
    if failures:
        print(f"ios-perf-lint selftest: FAILED ({len(failures)})", file=sys.stderr)
        return 1
    print(f"ios-perf-lint selftest: ok ({len(RULES)} rules, {len(cases)} examples, allow comments, ratchet)")
    return 0


# --- entry point --------------------------------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    opts: dict[str, str] = {}
    flags: set[str] = set()
    paths: list[str] = []
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("--config", "--format", "--jobs"):
            if i + 1 >= len(args):
                print(f"ios-perf-lint: {a} needs a value", file=sys.stderr)
                return 2
            opts[a] = args[i + 1]
            i += 2
            continue
        if a.startswith("--"):
            flags.add(a)
        else:
            paths.append(a)
        i += 1
    known = {"--report", "--write-baseline", "--ratchet", "--list-rules", "--selftest", "--help", "--version"}
    if flags - known or len(paths) > 1:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    if "--help" in flags:
        print(__doc__.strip())
        return 0
    if "--version" in flags:
        print(__version__)
        return 0
    if "--selftest" in flags:
        return selftest()
    if "--list-rules" in flags:
        for r in RULES:
            print(f"{r.id:34s} {r.category:12s} {'on ' if r.default else 'off'}  {r.title}")
        return 0
    fmt = opts.get("--format", "text")
    if fmt not in ("text", "github", "json"):
        print("ios-perf-lint: --format is text, github or json", file=sys.stderr)
        return 2
    root = Path(paths[0] if paths else ".").resolve()
    cfg = load_config(root, Path(opts["--config"]).resolve() if "--config" in opts else None)
    jobs = int(opts.get("--jobs", os.cpu_count() or 1))
    # paths are printed relative to where the command runs
    try:
        prefix = cfg.root.relative_to(Path.cwd().resolve()).as_posix()
        prefix = "" if prefix == "." else prefix + "/"
    except ValueError:
        prefix = str(cfg.root) + "/"
    t0 = time.perf_counter()
    hits, nfiles = scan(cfg, jobs)
    ms = (time.perf_counter() - t0) * 1000
    baseline_path = Path(cfg.baseline) if os.path.isabs(cfg.baseline) else cfg.root / cfg.baseline

    if "--report" in flags:
        if fmt == "json":
            print(json.dumps([h.__dict__ for h in hits], indent=1))
        else:
            print(report(hits, nfiles, ms))
        return 0
    if "--write-baseline" in flags:
        strict_hits = [h for h in hits if h.rule in cfg.strict]
        if strict_hits:
            for h in strict_hits:
                emit(h, fmt, prefix, sys.stderr)
            print("ios-perf-lint: strict rules can't be baselined; fix these first.", file=sys.stderr)
            return 1
        data = baseline_data(hits)
        baseline_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        print(f"ios-perf-lint: wrote {baseline_path.name}: {data['total']} hit(s) in {len(data['files'])} file(s)")
        return 0

    baseline = load_baseline(baseline_path)
    regressions, improvements = evaluate(hits, baseline, cfg.strict)
    if "--ratchet" in flags:
        if regressions:
            print("ios-perf-lint: can't ratchet while there are new hits; fix them first.", file=sys.stderr)
            return 1
        data = baseline_data(hits)
        baseline_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        print(f"ios-perf-lint: ratcheted {baseline_path.name} down to {data['total']} hit(s)")
        return 0

    if fmt == "json":
        print(json.dumps({
            "new": [h.__dict__ for _, _, _, hs in regressions for h in hs],
            "fixed": [{"path": p, "rule": r, "baseline": a, "now": n} for p, r, a, n in improvements],
        }, indent=1))
        return 1 if regressions else 0
    for rel, rid, allowed, rule_hits in regressions:
        for h in rule_hits:
            emit(h, fmt, prefix, sys.stdout)
        if allowed:
            print(f"  ^ {rel} [{rid}]: {len(rule_hits)} now, baseline allows {allowed}")
    if regressions:
        n = sum(len(hs) - a for _, _, a, hs in regressions)
        print(f"ios-perf-lint: {n} new hit(s). Fix them, or allow one with a reason: "
              f"// ios-perf-lint:allow <rule> <why>")
        return 1
    note = ""
    if improvements:
        fixed = sum(a - n for _, _, a, n in improvements)
        note = f"; {fixed} baselined hit(s) fixed, run --ratchet to lock that in"
    print(f"ios-perf-lint: ok ({len(hits)} baselined hit(s) in {nfiles} file(s), {ms:.0f} ms{note})")
    return 0
