# Privacy policy

This policy covers Daily Calories (`fitbit_calories.py` and
`fitbit_workouts.py` in this repository), personal scripts. Their owner is
their only user, and they aren't offered to anyone else.

## What it reads

With the owner's permission, they read two things from the Google Health API:
the total calories burned on each of the last 7 days, and the recorded
workouts (their type, time, length, calories and average heart rate). The
permission they hold (`googlehealth.activity_and_fitness.readonly`) covers
other activity data too, but the scripts don't request it.

## Where the data goes

The numbers are written into comments on the owner's Todoist tasks, where
Todoist stores them. When the day's calories are over the owner's goal, or
the day has had the chosen workout, the scripts also mark the task done. The
numbers aren't sent anywhere else, and they aren't sold or shared. They're
kept out of this repository's workflow logs, which are public, and so is
whether a task was marked done.

The token that lets the scripts read the data is kept in a local `.env` file and
in this repository's GitHub secrets. It's never committed to the repository.

## Removing access

The owner can remove the scripts' access at any time at
<https://myaccount.google.com/permissions>, and remove the numbers by deleting
the comments.

## Contact

Open an issue in this repository.
