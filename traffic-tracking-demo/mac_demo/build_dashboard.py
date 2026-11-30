"""Recreate the dashboard from an authorized CityFlowV2 archive and saved predictions."""

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from prepare import BASE, DATA


CLIPS = (
    ("--scene", "S02"),
    ("--scene", "S01"),
    ("--scene", "S05"),
    ("--scene", "S05", "--start", "120"),
    ("--scene", "S05", "--duration", "382.4"),
)


def run(script, *arguments):
    subprocess.run([sys.executable, BASE / script, *arguments], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--archive", type=Path, help="local AIC22 Track 1 ZIP archive")
    source.add_argument("--prepared-data", type=Path, help="existing mac_demo/data directory")
    args = parser.parse_args()
    if args.archive:
        archive = args.archive.expanduser().resolve()
        if not archive.is_file():
            parser.error(f"Archive not found: {archive}")
        if DATA.is_symlink():
            parser.error("Detach the existing data symlink before preparing clips from an archive.")
        for clip in CLIPS:
            cameras = ("--all-cameras",) if clip[1] == "S02" else ()
            run("prepare.py", *clip, *cameras, "--archive", archive)
        for profile in (BASE / "profiles").glob("S05*.json"):
            target = DATA / profile.stem / "university_avenue.json"
            if not target.exists():
                shutil.copyfile(profile, target)
    elif args.prepared_data:
        prepared_data = args.prepared_data.expanduser().resolve()
        if not (prepared_data / "S05_0_1912f" / "clip.json").is_file():
            parser.error(f"Expected a prepared mac_demo/data directory: {prepared_data}")
        if not DATA.exists() and not DATA.is_symlink():
            DATA.symlink_to(prepared_data, target_is_directory=True)
        elif DATA.resolve() != prepared_data:
            parser.error(f"Existing data directory points to a different location: {DATA}")
    elif not DATA.is_dir():
        parser.error("Provide --archive or --prepared-data before building the dashboard.")

    for clip in CLIPS:
        run("dashboard/export_data.py", *clip)
    print("Dashboard ready. Run mac_demo/dashboard/serve.py --open.", flush=True)


if __name__ == "__main__":
    main()
