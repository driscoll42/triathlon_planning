"""Prepare and score manual paired trials. Never time automation as human evidence."""
import argparse
import csv
import math
from pathlib import Path
from statistics import median

CASES = {
    "pilot": ("missing plan", "date gap", "rest", "unresolved upload", "scheduled session",
              "reduced readiness", "completed day", "pain", "illness", "break"),
    "morning": ("stress 3", "illness yes", "pain heel 2", "stiffness worse", "sleep interrupted",
                "stress 2 and illness no", "correct stress 4 to 3", "pain knee 6",
                "stiffness better", "stress 1 and pain 0"),
    "outcome": ("completed effort 5", "shortened for time", "missed due to travel", "effort 7 only",
                "completed with override indoor", "correct effort 5 to 4", "shortened effort 3",
                "prior day completed", "second session effort 6", "missed due to work"),
}


def pairs(group):
    candidate = "pilot" if group == "pilot" else "web"
    for i, scenario in enumerate(CASES[group]):
        for interface in ((candidate, "cli") if i % 2 else ("cli", candidate)):
            yield scenario, interface


def worksheet(path, group):
    with path.open("x", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(("scenario", "interface", "human_seconds", "correct"))
        for scenario, interface in pairs(group):
            writer.writerow((scenario, interface, "", ""))


def score(path, group):
    with path.open(newline="", encoding="utf-8-sig") as file:
        rows = list(csv.DictReader(file))
    if [(row["scenario"], row["interface"]) for row in rows] != list(pairs(group)):
        raise ValueError("Need ten matched pairs in the assigned order.")
    times = [[], []]
    for row in rows:
        seconds = float(row["human_seconds"])
        if not math.isfinite(seconds) or seconds <= 0 or row["correct"] not in {"0", "1"}:
            raise ValueError("Supply positive human seconds and correctness as 0 or 1.")
        times[row["interface"] != "cli"].append(seconds)
    cli, candidate = map(median, times)
    correct = sum(int(row["correct"]) for row in rows if row["interface"] != "cli")
    return {"cli_median": cli, "candidate_median": candidate, "candidate_correct": correct,
            "passed": correct == 10 and candidate < 20 and (group != "pilot" or candidate < cli)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", choices=CASES)
    parser.add_argument("path", type=Path)
    parser.add_argument("--score", action="store_true")
    args = parser.parse_args()
    if args.score:
        print(score(args.path, args.group))
    else:
        worksheet(args.path, args.group)
