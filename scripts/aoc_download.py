"""Télécharge l'énoncé et l'input d'un jour Advent of Code avec aoc-cli.

Usage :
    uv run scripts/aoc_download.py

Menu (flèches puis Entrée) :
    Date : 2026     changer l'année
    Jour : 1        changer le jour
    Télécharger     src/<année>/dayXX/puzzle.md, et input.txt s'il manque
    Quitter

Prérequis : aoc-cli (cargo install aoc-cli) et ton cookie de session dans ~/.adventofcode.session.
"""

import datetime as dt
import shutil
import subprocess
from pathlib import Path

import questionary
from questionary import Choice, Style

ROOT = Path(__file__).resolve().parent.parent
SESSION_FILE = Path.home() / ".adventofcode.session"
FIRST_YEAR = 2015

STYLE = Style(
    [
        ("qmark", "fg:#ffff66 bold"),
        ("question", "bold"),
        ("pointer", "fg:#00cc00 bold"),
        ("highlighted", "fg:#00cc00 bold"),
        ("answer", "fg:#ffff66 bold"),
    ]
)


def current_edition() -> int:
    """L'édition en cours : l'année courante en décembre, sinon la précédente."""
    today = dt.date.today()
    return today.year if today.month == 12 else today.year - 1


def days_in(year: int) -> int:
    """Depuis 2025, Advent of Code dure 12 jours au lieu de 25."""
    return 12 if year >= 2025 else 25


def default_day(year: int) -> int:
    today = dt.date.today()
    if year == today.year and today.month == 12:
        return min(today.day, days_in(year))
    return 1


def day_dir(year: int, day: int) -> Path:
    return ROOT / "src" / str(year) / f"day{day:02d}"


def has(path: Path) -> bool:
    return path.exists() and path.stat().st_size > 0


def status(year: int, day: int) -> str:
    folder = day_dir(year, day)
    mark = {True: "✓", False: "✗"}
    return f"énoncé {mark[has(folder / 'puzzle.md')]}  input {mark[has(folder / 'input.txt')]}"


def run(command: list[str]) -> bool:
    return subprocess.run(command).returncode == 0


def download(year: int, day: int) -> None:
    if shutil.which("aoc") is None:
        print("aoc-cli est introuvable : cargo install aoc-cli")
        return
    if not SESSION_FILE.exists():
        print(f"Cookie de session manquant : colle la valeur du cookie « session » dans {SESSION_FILE}")
        return

    folder = day_dir(year, day)
    created = not folder.exists()
    folder.mkdir(parents=True, exist_ok=True)
    base = ["aoc", "download", "--year", str(year), "--day", str(day), "--quiet", "--overwrite"]

    # L'énoncé est toujours retéléchargé : la partie 2 y apparaît une fois la partie 1 résolue.
    puzzle_ok = run(base + ["--puzzle-only", "--puzzle-file", str(folder / "puzzle.md")])
    # L'input ne change jamais : on ne le télécharge que s'il manque.
    input_file = folder / "input.txt"
    input_ok = has(input_file) or run(base + ["--input-only", "--input-file", str(input_file)])

    if created and not any(folder.iterdir()):
        folder.rmdir()  # rien n'a pu être téléchargé : pas de dossier vide
    if puzzle_ok and input_ok:
        print(f"✓ {folder.relative_to(ROOT).as_posix()} : {status(year, day)}")


def ask_year(year: int, **prompt_kwargs) -> int:
    last = current_edition()

    def valid(text: str) -> bool | str:
        if text.isdigit() and FIRST_YEAR <= int(text) <= last:
            return True
        return f"Une année entre {FIRST_YEAR} et {last}"

    answer = questionary.text("Date :", default=str(year), validate=valid, qmark=">", style=STYLE, **prompt_kwargs).ask()
    return int(answer) if answer else year


def ask_day(year: int, day: int, **prompt_kwargs) -> int:
    last = days_in(year)

    def valid(text: str) -> bool | str:
        if text.isdigit() and 1 <= int(text) <= last:
            return True
        return f"Un jour entre 1 et {last}"

    answer = questionary.text("Jour :", default=str(day), validate=valid, qmark=">", style=STYLE, **prompt_kwargs).ask()
    return int(answer) if answer else day


def main(**prompt_kwargs) -> None:
    year = current_edition()
    day = default_day(year)
    focus = "download"
    while True:
        action = questionary.select(
            "Advent of Code",
            choices=[
                Choice(f"Date : {year}", "year"),
                Choice(f"Jour : {day}", "day"),
                Choice(f"Télécharger   ({status(year, day)})", "download"),
                Choice("Quitter", "quit"),
            ],
            default=focus,
            qmark="*",
            pointer=">",
            instruction="(↑ ↓ puis Entrée)",
            style=STYLE,
            **prompt_kwargs,
        ).ask()
        if action in (None, "quit"):
            return
        if action == "year":
            year = ask_year(year, **prompt_kwargs)
            day = min(day, days_in(year))
            focus = "day"
        elif action == "day":
            day = ask_day(year, day, **prompt_kwargs)
            focus = "download"
        else:
            download(year, day)
            focus = "day"


if __name__ == "__main__":
    main()
