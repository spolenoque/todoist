import contextlib
import io
import unittest
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fitbit_workouts import duration, parse_time, render, title, update, workout
from habit_tracker import Event

TZ = ZoneInfo("Europe/Madrid")
NOW = datetime(2026, 12, 3, 20, 30, tzinfo=TZ)  # a Thursday evening
TODAY = date(2026, 12, 3)
CORE = "CORE_TRAINING"


def utc(local: datetime) -> datetime:
    return local.astimezone(timezone.utc)


def exercise(start: datetime, minutes: float, kind=CORE, kcal=362, bpm="126", paused=0):
    """A workout as the API returns it; `start` is in local time."""
    begin = utc(start)
    end = begin + timedelta(minutes=minutes + paused)
    e = {
        "interval": {
            "startTime": begin.strftime("%Y-%m-%dT%H:%M:%S.400Z"),
            "startUtcOffset": "3600s",
            "endTime": end.strftime("%Y-%m-%dT%H:%M:%S.400Z"),
            "endUtcOffset": "3600s",
        },
        "exerciseType": kind,
        "metricsSummary": {"heartRateZoneDurations": {"lightTime": "60s"}},
        "displayName": kind.replace("_", " ").capitalize(),
        "activeDuration": f"{round(minutes * 60)}s",
    }
    if kcal is not None:
        e["metricsSummary"]["caloriesKcal"] = kcal
    if bpm is not None:
        e["metricsSummary"]["averageHeartRateBeatsPerMinute"] = bpm
    return e


def at(day: int, hour: int = 19, minute: int = 4, month: int = 12) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=TZ)


# The real ones: two 37-minute sessions and a short one.
REAL = [
    exercise(at(2, 19, 28), 16.7, kcal=36, bpm="88"),
    exercise(at(1, 19, 4), 37),
    exercise(at(19, 17, 48, month=11), 37, kcal=356),
]


class FakeHealth:
    def __init__(self, exercises):
        self.list = exercises

    def exercises(self):
        return self.list


class FakeTodoist:
    def __init__(self, comments=(), due="2026-12-03"):
        self.comments_list = list(comments)
        self.due = due
        self.history = []  # [Event]
        self.closed = 0
        self.writes = 0

    def task(self, task_id):
        return {
            "id": task_id,
            "content": "Core Tabata",
            "due": {"date": self.due, "string": "every 2 days", "is_recurring": True},
        }

    def events(self, task_id, since):
        return [e for e in self.history if e.at.date() >= since]

    def close_task(self, task_id):
        """Like Todoist: the completion is logged and the task moves on."""
        self.closed += 1
        due = date.fromisoformat(self.due)
        self.history.append(Event(utc(NOW), "completed", due))
        self.due = (due + timedelta(days=2)).isoformat()

    def comments(self, task_id):
        return self.comments_list

    def add_comment(self, task_id, content):
        self.writes += 1
        self.comments_list.append({"id": f"c{len(self.comments_list)}", "content": content})

    def update_comment(self, comment_id, content):
        self.writes += 1
        for c in self.comments_list:
            if c["id"] == comment_id:
                c["content"] = content


def run(api, exercises, minutes=30, now=NOW, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return update(api, FakeHealth(exercises), "t1", now, CORE, minutes, **kwargs)


class RenderTest(unittest.TestCase):
    def test_render(self):
        self.assertEqual(
            run(FakeTodoist(), REAL),
            "\n".join(
                [
                    "💪 **Core training**, over 30 min",
                    "Sessions: **2** since 19 Nov 2026, 2 in the last 30 days",
                    "Total: 1 h 14 min, 718 kcal",
                    "Average: 37 min, 359 kcal, 126 bpm",
                    "Last: Tue 1 Dec, 37 min, 362 kcal, 126 bpm",
                ]
            ),
        )

    def test_without_a_minimum_every_session_counts(self):
        content = run(FakeTodoist(), REAL, minutes=0)
        self.assertTrue(content.startswith("💪 **Core training**\n"))
        self.assertIn("Sessions: **3**", content)
        self.assertIn("Last: Wed 2 Dec, 17 min, 36 kcal, 88 bpm", content)

    def test_no_sessions_yet(self):
        self.assertEqual(run(FakeTodoist(), []), "💪 **Core training**, over 30 min\nSessions: none yet")

    def test_the_last_30_days_include_today(self):
        old = [exercise(at(3, month=11), 37), exercise(at(4, month=11), 37), exercise(at(3, 9, 0), 37)]
        self.assertIn("Sessions: **3** since 3 Nov 2026, 2 in the last 30 days", run(FakeTodoist(), old))

    def test_leaves_out_what_the_fitbit_didnt_measure(self):
        content = run(FakeTodoist(), [exercise(at(1), 37, kcal=None, bpm=None), exercise(at(2), 41, bpm=None)])
        self.assertIn("Total: 1 h 18 min, 362 kcal", content)
        self.assertIn("Average: 39 min, 362 kcal\n", content)  # kcal over the sessions that have it
        self.assertIn("Last: Wed 2 Dec, 41 min, 362 kcal", content)
        content = run(FakeTodoist(), [exercise(at(1), 37, kcal=None, bpm=None)])
        self.assertIn("Total: 37 min\n", content)
        self.assertIn("Last: Tue 1 Dec, 37 min", content)

    def test_has_no_links_for_todoist_to_attach_a_preview_card_to(self):
        self.assertNotIn("://", run(FakeTodoist(), REAL))

    def test_durations(self):
        self.assertEqual(
            [duration(s) for s in (0, 89, 59 * 60 + 29, 3600, 74 * 60, 10 * 3600 + 20)],
            ["0 min", "1 min", "59 min", "1 h", "1 h 14 min", "10 h"],
        )

    def test_title_from_the_type(self):
        self.assertEqual(title("STRENGTH_TRAINING"), "💪 **Strength training**")


class WorkoutTest(unittest.TestCase):
    def test_counts_only_the_type_and_over_the_minimum_without_pauses(self):
        exercises = [
            exercise(at(1), 30),  # exactly 30 isn't over
            exercise(at(1), 45, kind="STRENGTH_TRAINING"),
            exercise(at(2), 25, paused=20),  # 45 minutes long, 25 of them active
            exercise(at(3, 9, 0), 30.5),
        ]
        self.assertIn("Sessions: **1**", run(FakeTodoist(), exercises))

    def test_without_an_active_duration_the_whole_interval_counts(self):
        e = exercise(at(1), 37, paused=3)
        del e["activeDuration"]
        self.assertEqual(workout(e).seconds, 40 * 60)

    def test_reads_any_precision_of_seconds(self):
        expected = datetime(2026, 12, 2, 18, 28, 26, 800000, tzinfo=timezone.utc)
        for value in ("2026-12-02T18:28:26.8Z", "2026-12-02T18:28:26.800Z", "2026-12-02T18:28:26.800000123Z"):
            self.assertEqual(parse_time(value), expected)
        self.assertEqual(parse_time("2026-11-17T16:29:24Z"), datetime(2026, 11, 17, 16, 29, 24, tzinfo=timezone.utc))


class UpdateTest(unittest.TestCase):
    def test_adds_the_comment_once_then_keeps_it_up_to_date(self):
        api = FakeTodoist(due="2026-12-05")
        run(api, REAL[1:])
        run(api, REAL)
        run(api, REAL + [exercise(at(3, 18, 0), 38)])
        self.assertEqual(len(api.comments_list), 1)
        self.assertIn("Sessions: **3**", api.comments_list[0]["content"])

    def test_leaves_the_other_comments_alone(self):
        stats = {"id": "s", "content": "[📊](habit://habit-tracker:v4:…) **Habit stats**"}
        calories = {"id": "k", "content": "🔥 **Calories burned**\n…"}
        api = FakeTodoist([dict(stats), dict(calories)])
        run(api, REAL)
        self.assertEqual(api.comments_list[:2], [stats, calories])
        self.assertTrue(api.comments_list[2]["content"].startswith("💪 **Core training**"))

    def test_a_real_run_keeps_the_numbers_out_of_the_public_log(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            update(FakeTodoist(), FakeHealth(REAL + [exercise(at(3, 18, 0), 38)]), "t1", NOW, CORE, 30)
        self.assertEqual(out.getvalue(), "updated: Core Tabata\n")

    def test_dry_run_writes_nothing_and_completes_nothing(self):
        api = FakeTodoist()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            update(api, FakeHealth([exercise(at(3, 18, 0), 38)]), "t1", NOW, CORE, 30, dry_run=True)
        self.assertEqual((api.writes, api.closed), (0, 0))
        self.assertIn("It would be marked done for today.", out.getvalue())


class CompleteTest(unittest.TestCase):
    TODAYS = exercise(at(3, 18, 0), 38)

    def test_a_session_today_marks_it_done_once(self):
        api = FakeTodoist()
        run(api, REAL + [self.TODAYS])
        run(api, REAL + [self.TODAYS], now=NOW + timedelta(hours=1))
        self.assertEqual(api.closed, 1)
        self.assertEqual(api.due, "2026-12-05")

    def test_a_short_session_today_doesnt(self):
        api = FakeTodoist()
        run(api, REAL + [exercise(at(3, 18, 0), 17)])
        self.assertEqual(api.closed, 0)

    def test_a_session_yesterday_doesnt_count_for_today(self):
        api = FakeTodoist(due="2026-12-02")  # overdue since yesterday
        run(api, [exercise(at(2, 20, 0), 38)])
        self.assertEqual(api.closed, 0)

    def test_the_day_is_the_one_the_session_started_on_in_your_timezone(self):
        api = FakeTodoist()
        # 00:30 in Madrid is still yesterday in UTC.
        run(api, [exercise(at(3, 0, 30), 38)])
        self.assertEqual(api.closed, 1)
        api = FakeTodoist(due="2026-12-04")
        run(api, [exercise(at(3, 23, 50), 38)], now=at(4, 0, 50))
        self.assertEqual(api.closed, 0)

    def test_an_overdue_task_is_marked_done_today(self):
        api = FakeTodoist(due="2026-11-21")
        run(api, [self.TODAYS])
        self.assertEqual(api.closed, 1)

    def test_a_task_done_ahead_isnt_done_again(self):
        api = FakeTodoist(due="2026-12-05")
        run(api, [self.TODAYS])
        self.assertEqual(api.closed, 0)

    def test_already_done_today_is_left_alone(self):
        api = FakeTodoist(due="2026-12-05")
        api.history.append(Event(utc(NOW - timedelta(hours=3)), "completed", TODAY))
        run(api, [self.TODAYS])
        self.assertEqual(api.closed, 0)

    def test_a_completion_you_took_back_today_is_not_redone(self):
        api = FakeTodoist(due="2026-12-03")
        api.history += [
            Event(utc(NOW - timedelta(hours=2)), "completed", TODAY),
            Event(utc(NOW - timedelta(hours=1)), "uncompleted"),
        ]
        run(api, [self.TODAYS])
        self.assertEqual(api.closed, 0)


if __name__ == "__main__":
    unittest.main()
