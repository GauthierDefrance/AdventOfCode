"""(Ré)enregistre les kernels Jupyter Rust et C/C++ auprès du Jupyter du projet (Windows).

Python et Java s'installent avec `uv sync`. Ce script s'occupe des deux autres :

  Rust     evcxr_jupyter, installé avec : cargo install --locked evcxr_jupyter
           Le kernel.json ajoute au PATH le dossier de la DLL std de Rust, sans quoi
           Windows refuse de charger le code compilé (« LoadLibraryExW failed »).

  C / C++  xeus-cpp, qui tourne dans WSL : sous Windows, le JIT de LLVM ne sait pas lier
           la bibliothèque standard C++ de Microsoft (iostream, string…). Installation dans WSL :
               micromamba create -r ~/micromamba -n xeus-cpp -c conda-forge xeus-cpp
           Jupyter lance le kernel via wsl.exe ; le dossier du notebook reste le dossier de travail.

Usage :
    uv run scripts/install_kernels.py
"""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

WSL_DISTRO = "Ubuntu"
WSL_ENV = "~/micromamba/envs/xeus-cpp"
WSL_KERNELS = {"xcpp20": "C++20 (WSL)", "xc17": "C17 (WSL)"}

# Traduit le fichier de connexion Windows en chemin WSL, puis lance le kernel avec les
# arguments de son kernel.json Linux (où @CF@ marque la place du fichier de connexion).
WSL_BRIDGE = (
    'cf=$(wslpath -u "$1"); shift; args=(); '
    'for a in "$@"; do [ "$a" = @CF@ ] && a=$cf; args+=("$a"); done; '
    'exec "${args[@]}"'
)


def install_spec(name: str, spec: dict) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        spec_dir = Path(tmp) / name
        spec_dir.mkdir()
        (spec_dir / "kernel.json").write_text(json.dumps(spec, indent=2), encoding="utf-8")
        subprocess.run(
            [sys.executable, "-m", "jupyter", "kernelspec", "install", str(spec_dir), "--user", "--name", name],
            check=True,
        )


def rust_spec() -> dict:
    exe = shutil.which("evcxr_jupyter")
    if exe is None:
        raise RuntimeError("evcxr_jupyter introuvable : cargo install --locked evcxr_jupyter")
    sysroot = subprocess.check_output(["rustc", "--print", "sysroot"], text=True).strip()
    host = next(
        line.split()[1]
        for line in subprocess.check_output(["rustc", "-vV"], text=True).splitlines()
        if line.startswith("host:")
    )
    std_dir = Path(sysroot) / "lib" / "rustlib" / host / "lib"
    if not any(std_dir.glob("std-*.dll")):
        raise RuntimeError(f"DLL std de Rust introuvable dans {std_dir}")
    return {
        "argv": [exe, "--control_file", "{connection_file}"],
        "display_name": "Rust",
        "language": "rust",
        "interrupt_mode": "message",
        "env": {"PATH": f"{std_dir};${{PATH}}"},
    }


def wsl_spec(name: str, display_name: str) -> dict:
    command = f"cat {WSL_ENV}/share/jupyter/kernels/{name}/kernel.json"
    result = subprocess.run(
        ["wsl.exe", "-d", WSL_DISTRO, "-e", "bash", "-lc", command],
        capture_output=True,
        encoding="utf-8",
    )
    if result.returncode != 0:
        raise RuntimeError(f"kernel {name} introuvable dans WSL ({WSL_ENV}) : installe xeus-cpp avec micromamba")
    linux = json.loads(result.stdout)
    argv = ["@CF@" if arg == "{connection_file}" else arg for arg in linux["argv"]]
    return {
        "argv": ["wsl.exe", "-d", WSL_DISTRO, "-e", "bash", "-c", WSL_BRIDGE, "xeus-wsl", "{connection_file}", *argv],
        "display_name": display_name,
        "language": linux["language"],
        "metadata": linux.get("metadata", {}),
    }


def main() -> None:
    failures = []
    specs = [("rust", rust_spec)] + [(name, lambda n=name, d=d: wsl_spec(n, d)) for name, d in WSL_KERNELS.items()]
    for name, build in specs:
        try:
            install_spec(name, build())
        except (RuntimeError, OSError, subprocess.CalledProcessError) as error:
            failures.append(f"{name} : {error}")
    for failure in failures:
        print(f"ÉCHEC {failure}", file=sys.stderr)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
