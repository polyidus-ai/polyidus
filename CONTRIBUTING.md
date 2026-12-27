# Contributing to Polyidus

`main` always works. Every change reaches it through a short-lived branch and a
pull request (PR). This is called GitHub Flow.

## Set up

You need Python 3.12 or later and [uv](https://docs.astral.sh/uv/).

```
uv sync
```

## Make a change

1. **Start from an up-to-date `main`.**

   ```
   git switch main
   git pull
   git switch -c feat/postgres-connector
   ```

2. **Commit in small steps** on the branch.

3. **Run the checks.** All of them must pass.

   ```
   uv run pytest
   uv run ruff check .
   uv run ruff format --check .
   uv run pyright
   ```

4. **Push the branch and open a PR.**

   ```
   git push -u origin feat/postgres-connector
   ```

   Say what changed, why, and how you tested it.

   GitHub runs the same checks on Linux and Windows.

5. **Squash and merge** once the checks pass, then delete the branch.

## Branches

- One branch has one purpose. Aim to merge it within a few days.
- Split a large feature into several PRs that each leave `main` working.
- Never commit or push directly to `main`.
- Name a branch with its type and a few words: `fix/empty-config-field`.

| Type | For |
|---|---|
| `feat` | New features |
| `fix` | Bug fixes |
| `docs` | Documents only |
| `test` | Tests only |
| `refactor` | Code changes that do not change behavior |
| `chore` | Tools and setup |

## Commit messages

We use [Conventional Commits](https://www.conventionalcommits.org): the type, a
colon, and what the commit does.

```
feat: add graph and trace commands
```

- Write it as an instruction: "add", not "added".
- Keep the first line under 72 characters. Explain why below it, if that is not
  obvious.
- Mark a change that breaks existing configs or commands with `!`, as in
  `feat!: rename the via field`, and say what users must do.

The PR title becomes the commit message on `main`, so it follows the same rules.

## Pull requests

- **Squash when merging.** `main` then has one commit per PR, which is easy to read
  and to undo.
- **Include tests** for new behavior. For a bug fix, add a test that fails without
  the fix.
- **Update the documents** in the same PR if the behavior or the config format
  changes.
- **Never commit secrets**, including in tests and examples. If it happens, replace
  the secret first; removing the commit is not enough.

## Releases

Versions follow [Semantic Versioning](https://semver.org) and are tagged on `main`,
such as `v0.1.0`. While the version starts with 0, anything may change between
minor versions, such as from 0.1 to 0.2.
