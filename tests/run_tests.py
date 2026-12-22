#!/usr/bin/env python3
"""Run timed regression tests and compare them with a known-good local baseline."""

import argparse
import json
from pathlib import Path
import sys
from time import monotonic
import unittest


class TimedResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.seconds = {}

    def startTest(self, test):
        self.started = monotonic()
        super().startTest(test)

    def stopTest(self, test):
        elapsed = monotonic() - self.started
        self.seconds[test.id()] = elapsed
        self.stream.writeln(f"  {elapsed:.3f}s {test.id()}")
        super().stopTest(test)


def regressions(current, baseline):
    """Allow 20% noise and small absolute variation in short tests."""
    problems = []
    for name, seconds in current.items():
        if name not in baseline:
            problems.append(f"{name}: no comparable baseline")
            continue
        previous = baseline[name]
        limit = previous + max(previous * 0.20, 0.10)
        if seconds > limit:
            problems.append(f"{name}: {seconds:.3f}s vs {previous:.3f}s (limit {limit:.3f}s)")
    return problems


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--record", type=Path, help="save a known-good baseline")
    mode.add_argument("--baseline", type=Path, help="compare against a known-good baseline")
    parser.add_argument("--pattern", default="test_*.py", help="unittest discovery pattern")
    options = parser.parse_args()
    reference = json.loads(options.baseline.read_text()) if options.baseline else None
    suite = unittest.defaultTestLoader.discover(str(Path(__file__).resolve().parent), pattern=options.pattern)
    started = monotonic()
    result = unittest.TextTestRunner(verbosity=1, resultclass=TimedResult).run(suite)
    elapsed = monotonic() - started
    measurement = {"pattern": options.pattern, "seconds": elapsed, "tests": result.seconds}
    print(f"Total wall time: {elapsed:.3f}s")
    if not result.wasSuccessful() or not result.testsRun or result.skipped:
        print("Performance verdict: incomplete (functional failures, no tests, or skipped tests).")
        return 1
    if options.record:
        options.record.write_text(json.dumps(measurement, indent=2) + "\n")
        print(f"Performance baseline recorded in {options.record}; comparison pending.")
        return 0
    if reference["pattern"] != options.pattern:
        parser.error("baseline and current test selection must match")
    if reference["tests"].keys() != result.seconds.keys():
        print("Performance verdict: incomplete (test selection differs from baseline).")
        return 1
    problems = regressions(result.seconds, reference["tests"])
    previous = reference["seconds"]
    if elapsed > previous + max(previous * 0.20, 1.0):
        problems.append(f"Total: {elapsed:.3f}s vs {previous:.3f}s")
    print(f"Baseline wall time: {previous:.3f}s")
    for problem in problems:
        print(problem)
    print("Performance verdict: " + ("FAIL" if problems else "PASS"))
    return int(bool(problems))


if __name__ == "__main__":
    sys.exit(main())
