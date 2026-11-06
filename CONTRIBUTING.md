# Contributing & Git Workflow

Echo uses **GitHub Flow**: `main` is always runnable, all work happens on short-lived branches, and every change lands through a pull request that passes CI. The reasoning is in [ADR 0003](docs/adr/0003-git-workflow.md).

## 1. Branches

| Branch | Purpose | Lifetime |
|---|---|---|
| `main` | Always green, always runnable. Releases are tagged here | permanent, **protected** |
| `feat/<short-name>` | New capability (`feat/wake-word`, `feat/claude-brain`) | days |
| `fix/<short-name>` | Bug fix | hours to days |
| `docs/<short-name>` | Documentation only | hours |
| `refactor/<short-name>` | Internal change, no behaviour change | days |
| `chore/<short-name>` | Tooling, dependencies, CI | hours |
| `spike/<short-name>` | Throw-away experiment. **Never merged.** Write up the findings in an ADR or issue | days |

Keep branches small. If a branch lives longer than about a week, split it.

## 2. Commits: [Conventional Commits](https://www.conventionalcommits.org/)

```
<type>(<scope>): <summary in imperative mood>

feat(skills): add play_music skill with Spotify allow-list
fix(speech): stop recorder hanging when mic is unplugged
docs(adr): record decision to use Whisper for STT
```

Types: `feat`, `fix`, `docs`, `refactor`, `test`, `chore`, `perf`, `ci`.
Scopes follow the package layout: `brain`, `speech`, `skills`, `core`, `channels`, `agent`, `config`.
A `!` after the type, or a `BREAKING CHANGE:` footer, marks a breaking change.

## 3. Day-to-day flow

```powershell
git switch main
git pull
git switch -c feat/wake-word

# ...code, then before every push:
.\.venv\Scripts\python.exe -m ruff check src tests
.\.venv\Scripts\python.exe -m pytest

git add -A
git commit -m "feat(speech): add Porcupine wake-word detector"
git push -u origin feat/wake-word
# open a PR on GitHub → CI runs → review → "Squash and merge"
```

## 4. Pull requests

- Fill in the PR template. Link the issue and the roadmap phase.
- CI (lint + tests) must pass.
- **Squash and merge**, so `main` gets exactly one Conventional Commit per PR.
- Delete the branch after merge.

### Architecture rules reviewers enforce
1. Side effects on the machine live only in `skills/`. Nothing calls `skill.run()` except `core/executor.py`.
2. New skills declare an honest `Risk`. Anything that changes or deletes user data, or sends something outward, is `CONFIRM` at minimum.
3. Concrete providers are chosen only in `app.py`. Other modules depend on protocols.
4. A structural decision means a new ADR in `docs/adr/`.
5. New behaviour comes with tests, and tests must not need a mic, speakers or network.

## 5. Protecting `main` (GitHub → Settings → Branches)

- Require a pull request before merging.
- Require the status check **CI / test** to pass.
- Require a linear history.
- Do not allow force pushes or deletion.

## 6. Releases

Versions follow [SemVer](https://semver.org/). Each roadmap phase is a minor version (see [docs/PRODUCT_PLAN.md](docs/PRODUCT_PLAN.md#8-roadmap)).

1. Bump `version` in `pyproject.toml` and `__version__` in `src/echo/__init__.py`.
2. Move the `Unreleased` notes in `CHANGELOG.md` under the new version.
3. Commit: `chore(release): v0.3.0`.
4. Tag and push:
   ```powershell
   git tag -a v0.3.0 -m "v0.3.0 - cloud brain"
   git push origin v0.3.0
   ```

Hotfixes use a `fix/*` branch off `main`, then a patch tag (`v0.3.1`).

## 7. Local setup

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env   # then add your OPENAI_API_KEY
.\.venv\Scripts\python.exe -m echo --text   # quick check without a mic
```
