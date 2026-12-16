"""Met à jour la progression du README à partir des dossiers src/<année>/dayXX/.

Lancé avant chaque commit par .githooks/pre-commit, ou à la main :
    uv run .githooks/update_readme.py

Pour chaque jour :
- le titre et les étoiles viennent de puzzle.md. S'il manque, ou si le jour n'a pas
  encore ses 2 étoiles, l'énoncé est retéléchargé avec aoc-cli (cookie de session requis) ;
- le langage vient des fichiers de solution (pour un notebook : son kernel).
puzzle.md n'étant pas versionné, un autre clone peut ne pas l'avoir : le titre et les
étoiles déjà écrits dans le README sont alors conservés (jamais de retour en arrière).
Seul le bloc entre les marqueurs <!-- progression:... --> du README est réécrit.

Après un nouveau clone, réactiver le hook : git config core.hooksPath .githooks
"""

import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
START, END = "<!-- progression:start -->", "<!-- progression:end -->"

EXTENSIONS = {
    ".py": "Python", ".java": "Java", ".rs": "Rust", ".cpp": "C++", ".c": "C",
    ".kt": "Kotlin", ".go": "Go", ".js": "JavaScript", ".ts": "TypeScript",
    ".cs": "C#", ".hs": "Haskell", ".ml": "OCaml", ".rb": "Ruby", ".lua": "Lua",
}
KERNELS = {"python": "Python", "java": "Java", "rust": "Rust", "c++": "C++", "cpp": "C++", "c": "C"}
STARS = {0: "en cours", 1: "⭐", 2: "⭐⭐"}


class Day(NamedTuple):
    number: int
    folder: Path
    title: str | None
    languages: list[str]
    stars: int


def days_in(year: int) -> int:
    """Depuis 2025, Advent of Code dure 12 jours au lieu de 25."""
    return 12 if year >= 2025 else 25


def notebook_language(path: Path) -> str | None:
    try:
        meta = json.loads(path.read_text(encoding="utf-8")).get("metadata", {})
    except (OSError, ValueError):
        return None
    name = (meta.get("kernelspec", {}).get("language") or meta.get("language_info", {}).get("name") or "").lower()
    if name.startswith("c++"):
        name = "c++"
    return KERNELS.get(name, name.capitalize() or None)


def languages(folder: Path) -> list[str]:
    found = []
    for file in sorted(folder.iterdir()):
        language = notebook_language(file) if file.suffix == ".ipynb" else EXTENSIONS.get(file.suffix)
        if language and language not in found:
            found.append(language)
    return found


def read_puzzle(path: Path) -> tuple[str | None, int]:
    """(titre, étoiles) d'un puzzle.md écrit par aoc-cli."""
    if not path.exists():
        return None, 0
    text = path.read_text(encoding="utf-8")
    match = re.search(r"--- Day \d+: (.+?) ---", text)
    title = match.group(1).replace("\\", "").replace("|", "/") if match else None
    if "Both parts of this puzzle are complete" in text:
        return title, 2  # aussi le dernier jour, dont la partie 2 n'a pas de réponse
    return title, min(text.count("Your puzzle answer was"), 2)


def refresh(year: int, day: int, puzzle: Path) -> None:
    """Retélécharge l'énoncé d'un jour pas terminé : la partie 2 et les étoiles y apparaissent."""
    if read_puzzle(puzzle)[1] == 2 or shutil.which("aoc") is None:
        return
    if puzzle.exists() and time.time() - puzzle.stat().st_mtime < 60:
        return  # téléchargé il y a moins d'une minute : on ménage le serveur
    with tempfile.TemporaryDirectory() as tmp:
        fresh = Path(tmp) / "puzzle.md"
        command = ["aoc", "download", "--year", str(year), "--day", str(day),
                   "--puzzle-only", "--puzzle-file", str(fresh), "--quiet"]
        try:
            ok = subprocess.run(command, capture_output=True, timeout=30).returncode == 0
        except subprocess.TimeoutExpired:
            ok = False
        if not ok or not fresh.exists():
            print(f"{year} jour {day} : énoncé non téléchargé (aoc-cli a échoué)")
            return
        # Sans cookie valide, l'énoncé arrive sans les réponses : on ne remplace pas par moins avancé.
        if read_puzzle(fresh)[1] >= read_puzzle(puzzle)[1]:
            shutil.copyfile(fresh, puzzle)


ROW = re.compile(r"\[([^\]]*)\]\(https://adventofcode\.com/(\d+)/day/(\d+)\)\s*\|[^|\n]*\|([^|\n]*)\|")


def known(block: str) -> dict[tuple[int, int], tuple[str | None, int]]:
    """(titre, étoiles) déjà affichés dans le README, par (année, jour)."""
    found = {}
    for title, year, day, stars in ROW.findall(block):
        found[int(year), int(day)] = (None if title == f"Jour {int(day)}" else title, min(stars.count("⭐"), 2))
    return found


def collect(previous: dict[tuple[int, int], tuple[str | None, int]]) -> dict[int, list[Day]]:
    years = {}
    for year_dir in sorted((ROOT / "src").iterdir()):
        if not (year_dir.is_dir() and year_dir.name.isdigit()):
            continue
        days = []
        for folder in sorted(year_dir.iterdir()):
            match = re.fullmatch(r"day(\d+)", folder.name)
            if not (folder.is_dir() and match):
                continue
            number, puzzle = int(match.group(1)), folder / "puzzle.md"
            refresh(int(year_dir.name), number, puzzle)
            title, stars = read_puzzle(puzzle)
            old_title, old_stars = previous.get((int(year_dir.name), number), (None, 0))
            title, stars = title or old_title, max(stars, old_stars)
            days.append(Day(number, folder, title, languages(folder), stars))
        if days:
            years[int(year_dir.name)] = days
    return years


def width(text: str) -> int:
    """Largeur affichée : un emoji comme ⭐ prend deux colonnes."""
    return sum(2 if unicodedata.east_asian_width(char) in "WF" else 1 for char in text)


def table(header: list[str], align: str, rows: list[list[str]]) -> str:
    """Tableau markdown aligné ; align : une lettre par colonne, c (centré) ou l (gauche)."""
    widths = [max(3, *(width(row[i]) for row in [header, *rows])) for i in range(len(header))]
    rule = [":" + "-" * (w - 2) + ":" if a == "c" else "-" * w for w, a in zip(widths, align)]
    return "\n".join("| " + " | ".join(cell + " " * (w - width(cell)) for cell, w in zip(row, widths)) + " |"
                     for row in [header, rule, *rows])


def render(years: dict[int, list[Day]]) -> str:
    summary = []
    sections = []
    for year in sorted(years, reverse=True):
        days = years[year]
        used = list(dict.fromkeys(language for day in days for language in day.languages))
        stars = sum(day.stars for day in days)
        summary.append([f"[{year}](src/{year})", ", ".join(used) or "—", f"{stars} / {2 * days_in(year)} ⭐"])
        rows = [
            [
                f"[{day.number}]({day.folder.relative_to(ROOT).as_posix()})",
                f"[{day.title or f'Jour {day.number}'}](https://adventofcode.com/{year}/day/{day.number})",
                ", ".join(day.languages) or "—",
                STARS[day.stars],
            ]
            for day in days
        ]
        sections.append(f'### <img src="ressources/sapin.svg" alt="" height="28"> {year}\n\n'
                        + table(["Jour", "Puzzle", "Langage", "Étoiles"], "cllc", rows))
    return "\n\n".join([table(["Année", "Langages", "Étoiles"], "clc", summary), *sections])


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # accents lisibles dans la sortie de git
    text = README.read_text(encoding="utf-8")
    if START not in text or END not in text:
        raise SystemExit(f"README : marqueurs {START} et {END} introuvables")
    before, rest = text.split(START, 1)
    block, after = rest.split(END, 1)
    updated = f"{before}{START}\n{render(collect(known(block)))}\n{END}{after}"
    if updated != text:
        newline = "\r\n" if b"\r\n" in README.read_bytes() else "\n"
        README.write_text(updated, encoding="utf-8", newline=newline)
        print("README : progression mise à jour")


if __name__ == "__main__":
    main()
