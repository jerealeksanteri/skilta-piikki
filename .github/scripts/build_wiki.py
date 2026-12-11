"""Turn docs/ into GitHub wiki pages.

Run by the Wiki workflow on every push to main that touches docs/, and by CI
on PRs (with --check) so a broken link fails before it is merged:

    python3 .github/scripts/build_wiki.py --check
    python3 .github/scripts/build_wiki.py --out wiki --repo owner/name --sha abc123

docs/ is the source of truth. Each docs/Page-Name.md becomes the wiki page
"Page Name". Links are written so they also work when browsing docs/ on
GitHub, and rewritten for the wiki:

    [Data model](Data-Model.md#users)   ->  [Data model](Data-Model#users)
    [ledger.py](../backend/app/x.py)    ->  https://github.com/<repo>/blob/main/backend/app/x.py
    [routers](../backend/app/routers/)  ->  https://github.com/<repo>/tree/main/backend/app/routers/

It fails if a link points at a page or repo path that doesn't exist. With
--out, everything in that directory except .git is replaced, so pages
removed from docs/ disappear from the wiki, and a _Footer.md saying where
the pages come from is added.
"""

import argparse
import re
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

# [text](target) — the target has no spaces or parentheses in these docs.
LINK_RE = re.compile(r"(\]\()([^)\s]+)(\))")
FENCE_RE = re.compile(r"^\s*(```|~~~)")
INLINE_CODE_RE = re.compile(r"(`[^`]*`)")


def heading_anchors(text: str) -> set[str]:
    """The #anchors GitHub gives a page's headings (duplicates get -1, -2, ...)."""
    anchors: set[str] = set()
    in_fence = False
    for line in text.splitlines():
        if FENCE_RE.match(line):
            in_fence = not in_fence
        m = None if in_fence else re.match(r"^#{1,6}\s+(.+?)\s*#*\s*$", line)
        if not m:
            continue
        title = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", m.group(1))  # [text](url) -> text
        slug = re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-")
        candidate, n = slug, 0
        while candidate in anchors:
            n += 1
            candidate = f"{slug}-{n}"
        anchors.add(candidate)
    return anchors


def rewrite_target(target: str, pages: dict[str, set[str]], repo: str, errors: list[str], where: str) -> str:
    if re.match(r"^[a-z][a-z0-9+.-]*:", target):
        return target  # absolute URL or mailto:

    path, _, anchor = target.partition("#")
    if not path:
        page = where.split(":")[0].removeprefix("docs/").removesuffix(".md")
        if anchor not in pages.get(page, set()):
            errors.append(f"{where}: {target} (no such heading on this page)")
        return target
    anchor = f"#{anchor}" if anchor else ""

    if path.startswith("../"):
        repo_path = path[len("../") :]
        if not (REPO_ROOT / repo_path).exists():
            errors.append(f"{where}: {target} (no such file in the repo)")
            return target
        kind = "tree" if (REPO_ROOT / repo_path).is_dir() else "blob"
        return f"https://github.com/{repo}/{kind}/main/{repo_path}{anchor}"

    if path.endswith(".md") and "/" not in path:
        page = path[: -len(".md")]
        if page not in pages:
            errors.append(f"{where}: {target} (no such page in docs/)")
            return target
        if anchor and anchor[1:] not in pages[page]:
            errors.append(f"{where}: {target} (no such heading on {page})")
        return f"{page}{anchor}"

    # Anything else (an image next to the pages, say) is published as is.
    if not (REPO_ROOT / "docs" / path).exists():
        errors.append(f"{where}: {target} (no such file in docs/)")
    return target


def convert(text: str, pages: dict[str, set[str]], repo: str, errors: list[str], name: str) -> str:
    out = []
    in_fence = False
    for lineno, line in enumerate(text.splitlines(keepends=True), start=1):
        if FENCE_RE.match(line):
            in_fence = not in_fence
        if not in_fence:
            where = f"docs/{name}:{lineno}"
            # Odd-numbered parts are `inline code`, left as written.
            parts = INLINE_CODE_RE.split(line)
            for i in range(0, len(parts), 2):
                parts[i] = LINK_RE.sub(
                    lambda m, where=where: (
                        m.group(1) + rewrite_target(m.group(2), pages, repo, errors, where) + m.group(3)
                    ),
                    parts[i],
                )
            line = "".join(parts)
        out.append(line)
    return "".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--src", default=str(REPO_ROOT / "docs"))
    parser.add_argument("--out", help="wiki checkout to write into (omit with --check)")
    parser.add_argument("--repo", default="jerealeksanteri/skilta-piikki", help="owner/name for source links")
    parser.add_argument("--sha", default="", help="commit the pages are built from, shown in the footer")
    parser.add_argument("--check", action="store_true", help="only check the links")
    args = parser.parse_args()

    src = Path(args.src)
    pages = sorted(src.glob("*.md"))
    if not pages:
        sys.exit(f"No pages in {src}")
    texts = {p.name: p.read_text(encoding="utf-8") for p in pages}
    anchors = {p.stem: heading_anchors(texts[p.name]) for p in pages}
    if "Home" not in anchors:
        sys.exit(f"{src}/Home.md is missing: it is the wiki's front page")

    errors: list[str] = []
    converted = {name: convert(text, anchors, args.repo, errors, name) for name, text in texts.items()}
    if errors:
        print("Broken links:", *errors, sep="\n  ", file=sys.stderr)
        sys.exit(1)

    if args.check:
        print(f"{len(pages)} pages, all links resolve.")
        return
    if not args.out:
        sys.exit("--out is required unless --check is given")

    out = Path(args.out)
    for entry in out.iterdir():
        if entry.name == ".git":
            continue
        shutil.rmtree(entry) if entry.is_dir() else entry.unlink()

    for name, text in converted.items():
        (out / name).write_text(text, encoding="utf-8")
    # Images and other files next to the pages.
    for entry in src.iterdir():
        if entry.suffix == ".md":
            continue
        dest = out / entry.name
        shutil.copytree(entry, dest) if entry.is_dir() else shutil.copy2(entry, dest)

    commit = f" at [`{args.sha[:7]}`](https://github.com/{args.repo}/commit/{args.sha})" if args.sha else ""
    (out / "_Footer.md").write_text(
        f"Built from [`docs/`](https://github.com/{args.repo}/tree/main/docs){commit}. "
        "Edit the pages there: changes made in the wiki are overwritten on the next push to `main`.\n",
        encoding="utf-8",
    )
    print(f"Wrote {len(pages)} pages to {out}.")


if __name__ == "__main__":
    main()
