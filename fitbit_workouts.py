#!/usr/bin/env python3
"""Workouts of one type, from a Fitbit through the Google Health API.

Keeps one comment on a Todoist task up to date with totals for the workouts of
one type that lasted over a given time, and marks the task done for today once
there's one today:

  💪 Core training, over 30 min
  Sessions: 12 since 19 Nov 2026, 5 in the last 30 days
  Total: 7 h 24 min, 4,308 kcal
  Average: 37 min, 359 kcal, 126 bpm
  Last: Tue 1 Dec, 37 min, 362 kcal, 126 bpm

A workout counts for the day it started on. The task is only marked done while
today's occurrence is open: not when you've done it ahead, and not when it was
completed today already (even if that was taken back). Every run reads all the
workouts again, so the totals follow workouts edited or deleted in the app.

It signs in to Google with the token from `fitbit_calories.py --authorize`.

Usage:
  python3 fitbit_workouts.py --task ID_OR_LINK --type CORE_TRAINING [--longer-than MINUTES] [--dry-run]
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta

from fitbit_calories import ENV_FILE, GoogleHealth, kcal, open_today
from habit_tracker import Todoist, load_dotenv, parse_utc, resolve_timezone, task_id_from

RECENT_DAYS = 30


@dataclass
class Workout:
    start: datetime
    seconds: float  # without the pauses
    kcal: float | None = None
    bpm: float | None = None  # the average heart rate


def parse_time(value: str) -> datetime:
    """An API timestamp. Python 3.9 only reads 3 or 6 digits of a second's
    fraction, and Google may send up to 9."""
    return parse_utc(re.sub(r"\.(\d+)", lambda m: "." + m[1][:6].ljust(6, "0"), value))


def workout(exercise: dict) -> Workout:
    interval = exercise["interval"]
    start = parse_time(interval["startTime"])
    if exercise.get("activeDuration"):
        seconds = float(exercise["activeDuration"].rstrip("s"))
    else:
        seconds = (parse_time(interval["endTime"]) - start).total_seconds()
    summary = exercise.get("metricsSummary") or {}
    bpm = summary.get("averageHeartRateBeatsPerMinute")
    return Workout(start, seconds, summary.get("caloriesKcal") or None, float(bpm) if bpm else None)


def title(kind: str) -> str:
    """Also how the script finds its comment: CORE_TRAINING's starts with
    "💪 **Core training**". No links: Todoist attaches a preview card to them."""
    return f"💪 **{kind.replace('_', ' ').capitalize()}**"


def duration(seconds: float) -> str:
    hours, minutes = divmod(round(seconds / 60), 60)
    if not hours:
        return f"{minutes} min"
    return f"{hours} h {minutes} min" if minutes else f"{hours} h"


def mean(values: list[float | None]) -> float | None:
    known = [v for v in values if v]
    return sum(known) / len(known) if known else None


def figures(seconds: float, kcal_value: float | None, bpm: float | None) -> str:
    """"37 min, 362 kcal, 126 bpm", leaving out what the Fitbit didn't measure."""
    parts = [duration(seconds)]
    if kcal_value:
        parts.append(f"{kcal(kcal_value)} kcal")
    if bpm:
        parts.append(f"{round(bpm)} bpm")
    return ", ".join(parts)


def render(sessions: list[Workout], kind: str, minutes: int, now: datetime) -> str:
    """The comment for the workouts that count, given in any order."""
    tz, today = now.tzinfo, now.date()
    head = title(kind) + (f", over {minutes} min" if minutes else "")
    if not sessions:
        return f"{head}\nSessions: none yet"
    sessions = sorted(sessions, key=lambda w: w.start)
    days = [w.start.astimezone(tz).date() for w in sessions]
    recent = sum(1 for day in days if day > today - timedelta(days=RECENT_DAYS))
    total_kcal = sum(w.kcal for w in sessions if w.kcal)
    first, last = days[0], days[-1]
    return "\n".join(
        [
            head,
            f"Sessions: **{len(sessions)}** since {first.day} {first:%b %Y}, {recent} in the last {RECENT_DAYS} days",
            f"Total: {duration(sum(w.seconds for w in sessions))}"
            + (f", {kcal(total_kcal)} kcal" if total_kcal else ""),
            "Average: " + figures(
                sum(w.seconds for w in sessions) / len(sessions),
                mean([w.kcal for w in sessions]),
                mean([w.bpm for w in sessions]),
            ),
            f"Last: {last:%a} {last.day} {last:%b}, " + figures(sessions[-1].seconds, sessions[-1].kcal, sessions[-1].bpm),
        ]
    )


def update(api, health, task_id: str, now: datetime, kind: str, minutes: int = 0, dry_run: bool = False) -> str:
    """Write the totals of the `kind` workouts that lasted over `minutes` into
    the task's comment, and mark the task done for today once there's one
    today."""
    task = api.task(task_id)
    tz, today = now.tzinfo, now.date()
    of_kind = [workout(e) for e in health.exercises() if e.get("exerciseType") == kind]
    sessions = [w for w in of_kind if w.seconds > minutes * 60]
    content = render(sessions, kind, minutes, now)
    complete = any(w.start.astimezone(tz).date() == today for w in sessions) and open_today(api, task, now)
    ours = [c for c in api.comments(task_id) if c.get("content", "").startswith(title(kind))]
    if dry_run:
        print(f"--- {task['content']} ({task_id})\n{content}\n")
        if complete:
            print("It would be marked done for today.\n")
        return content
    if complete:
        api.close_task(task_id)
    if ours:
        api.update_comment(ours[-1]["id"], content)
    else:
        api.add_comment(task_id, content)
    # Just the name: the workflow logs of this repository are public.
    print(f"updated: {task['content']}")
    return content


def main() -> int:
    load_dotenv(ENV_FILE)
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--task", metavar="ID_OR_LINK", required=True,
        help="the task to keep the comment on and mark done (its ID or Todoist link)",
    )
    parser.add_argument(
        "--type", metavar="TYPE", required=True,
        help="the workout type as Google Health names it, e.g. CORE_TRAINING, RUNNING or STRENGTH_TRAINING",
    )
    parser.add_argument(
        "--longer-than", metavar="MINUTES", type=int, default=0,
        help="only count workouts that lasted over this many minutes, pauses not included",
    )
    parser.add_argument("--dry-run", action="store_true", help="print the comment instead of writing it")
    args = parser.parse_args()

    needed = ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REFRESH_TOKEN", "TODOIST_API_TOKEN")
    missing = [v for v in needed if not os.environ.get(v)]
    if missing:
        print(f"{', '.join(missing)} not set (env vars or .env next to this script)", file=sys.stderr)
        return 2
    kind = re.sub(r"[\s-]+", "_", args.type.strip()).upper()  # "core training" works too

    try:
        api = Todoist(os.environ["TODOIST_API_TOKEN"])
        health = GoogleHealth(
            os.environ["GOOGLE_CLIENT_ID"], os.environ["GOOGLE_CLIENT_SECRET"], os.environ["GOOGLE_REFRESH_TOKEN"]
        )
        now = datetime.now(resolve_timezone(api))
        update(api, health, task_id_from(args.task), now, kind, args.longer_than, args.dry_run)
        return 0
    except RuntimeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
