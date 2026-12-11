# CI/CD and Releases

Three GitHub Actions workflows: **CI** checks every pull request, **Release** builds and publishes images when a version tag is pushed, and **Wiki** publishes `docs/` to this wiki when `main` changes. Third-party actions are pinned to commit SHAs, with the tag in a comment.

| Workflow | File | Runs on | Does |
|---|---|---|---|
| CI | [`ci.yml`](../.github/workflows/ci.yml) | PRs to `main`; called by Release | Backend lint and tests, frontend type check, lint and build, docs link check, Trivy |
| Release | [`release.yml`](../.github/workflows/release.yml) | Push of a `v*` tag | Checks the tag, runs CI, pushes images to GHCR, creates the GitHub Release |
| Wiki | [`wiki.yml`](../.github/workflows/wiki.yml) | Push to `main` touching `docs/`; manual | Rebuilds the wiki from `docs/` |

## CI

Four jobs run in parallel. A new push to the same PR cancels the run in progress.

| Job | Steps |
|---|---|
| Backend (ruff, pytest) | `uv sync --locked`, `ruff check`, `ruff format --check`, `pytest` |
| Frontend (tsc, eslint, build) | `npm ci`, `tsc -b`, `npm run lint`, `npm run build` |
| Docs (wiki links) | `build_wiki.py --check`: every link between pages and to repo files must resolve |
| Trivy | Builds both Docker images without pushing, then scans the repo and the images |

Trivy reports all HIGH and CRITICAL findings to the repository's **Security → Code scanning** tab. It only fails the build on a leaked secret, or on a CRITICAL vulnerability that has a fix available. Image scans skip OS packages with no fix yet, since nothing can be done about those.

Before pushing, `cd backend && uv run ruff check --fix && uv run ruff format` fixes most backend lint findings. See [Testing](Testing.md).

## Releasing

Releases are cut from `main` by pushing a semantic version tag.

```bash
git checkout main && git pull
scripts/release.sh patch   # or minor / major
```

[`scripts/release.sh`](../scripts/release.sh) refuses to run off `main`, with uncommitted changes, or when local `main` differs from `origin/main`. It works out the next version from the latest `vX.Y.Z` tag on `main`, lists the PRs going out, asks for confirmation and pushes an annotated tag. Pushing a tag by hand (`git tag v2.7.0 && git push origin v2.7.0`) works the same way.

### Choosing the bump

| Bump | When |
|---|---|
| `patch` | Fixes and small improvements, no new features |
| `minor` | New features, backwards compatible |
| `major` | Breaking changes: anything that needs action before or after deploying |

### What the Release workflow does

1. **Check tag.** [`release_notes.py`](../.github/scripts/release_notes.py) fails within seconds unless the tag is exactly the next patch, minor or major version after the previous release and is on `main`. Nothing is built if it fails. It also previews the release notes in the job summary.
2. **Checks.** Runs the whole CI workflow against the tagged commit.
3. **Build and release.** Builds and pushes `ghcr.io/jerealeksanteri/skilta-piikki-backend` and `-frontend`, each tagged with the version and `latest`, then creates a GitHub Release titled `vX.Y.Z (bump)`.

The release notes:

- start with what the bump type means
- list the PRs merged since the previous release, grouped by their conventional-commit title: breaking changes, new features, fixes, performance, under the hood (`chore`, `ci`, `build`, `refactor`, `test`, `docs`, `style`), other
- list the database migrations the release adds
- warn when the bump type doesn't match the contents, for example a `patch` release that contains a `feat:` PR

This is why PR titles must follow the conventional format: see [Contributing](Contributing.md).

After a release, deploy it: see [Deployment](Deployment.md).

## Wiki publishing

`docs/` is the source of truth for this wiki. On every push to `main` that changes `docs/`, the publishing script or the workflow, the Wiki workflow:

1. Clones `<repo>.wiki.git` with the workflow's own token (`contents: write`).
2. Runs [`build_wiki.py`](../.github/scripts/build_wiki.py), which replaces the wiki's files with the pages in `docs/`:
   - `docs/Page-Name.md` becomes the wiki page **Page Name**. `Home.md` is the front page and `_Sidebar.md` the sidebar.
   - Links between pages (`[x](Data-Model.md#users)`) become wiki links (`Data-Model#users`).
   - Links into the repo (`[x](../backend/app/main.py)`) become GitHub links on `main`.
   - A footer is added naming the commit the pages were built from.
   - Pages deleted from `docs/` are deleted from the wiki.
3. Commits and pushes, if anything changed.

It can also be run by hand from the Actions tab (**Wiki → Run workflow**).

Edits made in the wiki's web editor are overwritten by the next publish, so always edit `docs/`.

**First-time setup:** GitHub only creates a wiki's git repository after the first page is saved in the web UI. On a fresh repository, open the **Wiki** tab, create any page once, then run the Wiki workflow. The workflow fails with a message saying this if the wiki repo doesn't exist yet.

To build the wiki locally and look at the output:

```bash
python3 .github/scripts/build_wiki.py --check            # links only
mkdir -p /tmp/wiki && python3 .github/scripts/build_wiki.py --out /tmp/wiki
```
