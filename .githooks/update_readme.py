"""Met à jour la progression du README à partir des dossiers src/<année>/dayXX/.

Lancé avant chaque commit par .githooks/pre-commit, ou à la main :
    uv run .githooks/update_readme.py

Pour chaque jour :
- le titre et les étoiles viennent de puzzle.md. S'il manque, ou si le jour n'a pas
  encore ses 2 étoiles, l'énoncé est retéléchargé avec aoc-cli (cookie de session requis) ;
- le langage vient des fichiers de solution (pour un notebook : son kernel).
puzzle.md n'étant pas versionné, un clone peut ne pas l'avoir. Dans ce cas :
- un jour dont la solution contient du code compte comme terminé (⭐⭐) ;
- le titre est lu sur la page publique du puzzle (sans cookie), une seule fois ;
- le titre et les étoiles déjà écrits dans le README ne reculent jamais.
Seul le bloc entre les marqueurs <!-- progression:... --> du README est réécrit.

Le script tient aussi à jour, dans .gitattributes (entre # linguist:start et # linguist:end),
une règle linguist-language par notebook, tirée de son kernel, pour que GitHub compte
chaque notebook dans son vrai langage (Kotlin, Python...) au lieu de « Jupyter Notebook ».

Après un nouveau clone, réactiver le hook : git config core.hooksPath .githooks
"""

import html
import json
import re
import urllib.request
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
GITATTRIBUTES = ROOT / ".gitattributes"
LINGUIST_START, LINGUIST_END = "# linguist:start", "# linguist:end"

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


def has_code(folder: Path) -> bool:
    """Vrai si un fichier de solution du dossier contient du code (pas un notebook vide)."""
    for file in folder.iterdir():
        try:
            if file.suffix == ".ipynb":
                cells = json.loads(file.read_text(encoding="utf-8")).get("cells", [])
                if any(c.get("cell_type") == "code" and "".join(c.get("source", [])).strip() for c in cells):
                    return True
            elif file.suffix in EXTENSIONS and file.read_text(encoding="utf-8").strip():
                return True
        except (OSError, ValueError):
            continue
    return False


def fetch_title(year: int, day: int) -> str | None:
    """Titre lu sur la page publique du puzzle, sans cookie ; None si hors ligne ou pas encore ouvert."""
    request = urllib.request.Request(f"https://adventofcode.com/{year}/day/{day}",
                                     headers={"User-Agent": "update_readme.py (README progress helper)"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            page = response.read().decode("utf-8", "replace")
    except (OSError, ValueError):
        return None
    match = re.search(r"--- Day \d+: (.+?) ---", page)
    return html.unescape(match.group(1)).replace("|", "/") if match else None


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
            year, number, puzzle = int(year_dir.name), int(match.group(1)), folder / "puzzle.md"
            refresh(year, number, puzzle)
            title, stars = read_puzzle(puzzle)
            if not puzzle.exists() and has_code(folder):
                stars = 2  # pas d'énoncé local : du code présent veut dire jour validé
            old_title, old_stars = previous.get((year, number), (None, 0))
            title, stars = title or old_title or fetch_title(year, number), max(stars, old_stars)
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


def linguist_rules() -> str:
    """Une règle par notebook : GitHub (Linguist) ne lit pas le kernel et compte tout en « Jupyter Notebook »."""
    rules = []
    for notebook in sorted((ROOT / "src").rglob("*.ipynb")):
        if ".ipynb_checkpoints" in notebook.parts:
            continue
        language = notebook_language(notebook)
        if language:
            path = notebook.relative_to(ROOT).as_posix()
            rules.append(f"{path.replace(' ', '[[:space:]]')} linguist-language={language.replace(' ', '-')}")
    return "\n".join(["# Généré par .githooks/update_readme.py à partir du kernel de chaque notebook", *rules])


def write_if_changed(path: Path, old: str, new: str) -> bool:
    if new == old:
        return False
    newline = "\r\n" if path.exists() and b"\r\n" in path.read_bytes() else "\n"
    path.write_text(new, encoding="utf-8", newline=newline)
    return True


def update_gitattributes() -> None:
    text = GITATTRIBUTES.read_text(encoding="utf-8") if GITATTRIBUTES.exists() else ""
    block = f"{LINGUIST_START}\n{linguist_rules()}\n{LINGUIST_END}"
    if LINGUIST_START in text and LINGUIST_END in text:
        before, rest = text.split(LINGUIST_START, 1)
        updated = before + block + rest.split(LINGUIST_END, 1)[1]
    else:
        updated = text.rstrip("\n") + ("\n\n" if text.strip() else "") + block + "\n"
    if write_if_changed(GITATTRIBUTES, text, updated):
        print(".gitattributes : langages des notebooks mis à jour")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # accents lisibles dans la sortie de git
    text = README.read_text(encoding="utf-8")
    if START not in text or END not in text:
        raise SystemExit(f"README : marqueurs {START} et {END} introuvables")
    before, rest = text.split(START, 1)
    block, after = rest.split(END, 1)
    updated = f"{before}{START}\n{render(collect(known(block)))}\n{END}{after}"
    if write_if_changed(README, text, updated):
        print("README : progression mise à jour")
    update_gitattributes()


if __name__ == "__main__":
    main()
