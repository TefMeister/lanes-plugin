"""release_date.py - is an app that Lanes did not install itself already the newest release? (0.126.0, issue #10)

Lanes writes its version note (lanes-release.txt) only when it installs an app itself. An app installed from its own
release page (the zip's install.ps1) has no note, so Lanes used to call it missing or out of date although it was the
newest. Without a note, the installed program file's date is compared with the newest release's publish date: a file
no older than that release (less a few days, the time between building and publishing) came from it. Nothing is
written into the app's folder. An older file stays "version unknown", and the newest is offered.
"""
import datetime
import os

SLACK_DAYS = 3          # a release is built up to a few days before it is published


def published(rel):
    """The release's publish time as seconds since 1970, or None."""
    stamp = (rel or {}).get("published_at") or (rel or {}).get("created_at")
    if not stamp:
        return None
    try:
        return datetime.datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=datetime.timezone.utc).timestamp()
    except ValueError:
        return None


def is_that_release(program_file, rel):
    """True when the installed program file is no older than the release (less SLACK_DAYS)."""
    when = published(rel)
    if when is None or not os.path.isfile(program_file):
        return False
    return os.path.getmtime(program_file) >= when - SLACK_DAYS * 86400


def judge(folder, program_file, rel, marker="lanes-release.txt"):
    """For an installed app with no note: the release tag it is judged to be, or "" (unknown). Nothing is written
    into the app's folder: a developer's own build installed by hand is never labelled as a release."""
    if not rel or not rel.get("tag_name") or not is_that_release(program_file, rel):
        return ""
    return rel["tag_name"]
