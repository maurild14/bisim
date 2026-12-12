"""Comprueba el mapa documental sin red. Solo --sync escribe CLAUDE.md."""

import argparse
import posixpath
import re
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "AGENTS.md"
MIRROR = ROOT / "CLAUDE.md"
INDEX = "docs/README.md"
PLAN = "docs/implementacion.md"
LINK = re.compile(r"!?\[[^\]\n]*\]\(([^)\n]+)\)")


def headings(markdown):
    for title in re.findall(r"^#{1,6} +(.+)$", markdown, re.M):
        yield re.sub(r"[^\w -]", "", title.lower().strip()).replace(" ", "-")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sync", action="store_true", help="Copiar AGENTS.md si cambió")
    args = parser.parse_args()
    if not GUIDE.is_file() or GUIDE.is_symlink() or MIRROR.is_symlink():
        parser.error("Usá archivos normales en la raíz para las dos guías.")
    opening = GUIDE.read_text(encoding="utf-8").split("## ", 1)[0]
    if "Privacidad y seguridad" not in opening or "Let the design speak for itself" not in opening:
        parser.error("Mantené privacidad, seguridad y diseño al inicio de la guía.")
    if not MIRROR.is_file() or GUIDE.read_bytes() != MIRROR.read_bytes():
        if not args.sync:
            parser.error("Las guías difieren. Revisá los cambios y ejecutá con --sync.")
        MIRROR.write_bytes(GUIDE.read_bytes())

    files = {
        p.relative_to(ROOT).as_posix(): p
        for folder in (ROOT, ROOT / "docs", ROOT / ".github" / "workflows")
        for p in (folder.glob("*") if folder == ROOT else folder.rglob("*"))
        if p.is_file() and p.resolve().is_relative_to(ROOT) and not p.is_symlink()
    }
    docs = {
        name: p.read_text(encoding="utf-8")
        for name, p in files.items() if name.endswith(".md")
    }
    errors = []
    phases = re.findall(r"^## Fase (.+)$", docs.get(PLAN, ""), re.M)
    if phases != ["1", "2", "3", "4", "5"]:
        errors.append(f"{PLAN} debe contener las fases 1 a 5, una vez y en orden.")

    routes = set()
    for name, body in docs.items():
        for match in LINK.finditer(body):
            link = match.group(1)
            if link.startswith("https://"):
                continue
            path, _, anchor = unquote(link).partition("#")
            target = name
            if path:
                target = posixpath.normpath(posixpath.join(posixpath.dirname(name), path))
            line = body.count("\n", 0, match.start()) + 1
            if target not in files:
                errors.append(f"{name}, línea {line}, tiene un enlace local sin destino.")
            elif anchor and anchor not in headings(docs.get(target, "")):
                errors.append(f"{name}, línea {line}, apunta a una sección inexistente de {target}.")
            if name == INDEX:
                routes.add(target)

    for name in docs:
        if name.startswith("docs/") and name != INDEX and name not in routes:
            errors.append(f"Agregá {name} al índice {INDEX}.")
    if errors:
        raise SystemExit("\n".join(errors))
    print(f"OK · {len(docs)} Markdown · guías idénticas · enlaces locales · 5 fases")


if __name__ == "__main__":
    main()
