# Contributing to TechNest Assist

Thanks for helping improve TechNest Assist. Contributions should preserve the project’s safety, review, and data-grounding behavior.

## Before you start

- Check the README and `NEXT_SESSION_HANDOFF.md` for current setup instructions and project status.
- For substantial changes, open an issue or discussion first so the intended behavior can be agreed on.
- Do not include credentials, personal data, private customer information, or other sensitive material in issues, pull requests, tests, or commits.

## Set up the project

This project uses Python and Docker Compose. On Windows, create and activate a virtual environment, then install the development dependencies:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
```

Start only the local services needed for your work. For example:

```powershell
docker compose up -d postgres qdrant mailpit
```

Check the README for service configuration, environment variables, and any additional setup required by the change.

## Make a change

- Keep changes focused and follow existing naming, formatting, and error-handling patterns.
- Add or update tests for behavior you change.
- Keep SQL parameterized and read-only unless a change explicitly requires otherwise.
- Keep answers grounded in verified catalog or retrieved source data; do not make unsupported claims.
- Preserve human review and approval requirements. Do not send email without explicit approval; use Mailpit for local email testing.
- Keep credentials in environment variables or approved local configuration. Never commit secrets or place them in logs.
- Update relevant documentation when behavior, setup, or configuration changes.
- Avoid committing generated files, local databases, reports, virtual environments, or unrelated worktree changes.

## Run checks

Before submitting, run the full test suite and quality checks:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m black --check .
.\.venv\Scripts\python.exe -m ruff check .
git diff --check
```

If you changed a specific area, run its focused tests as well. If a check fails, investigate whether the failure is related to your change and describe any unresolved issue in the pull request.

## Submit a pull request

- Use a clear title and explain the problem and solution.
- Summarize the behavior change and list the tests and checks you ran.
- Include screenshots or sample output for UI changes when useful, ensuring they contain no sensitive information.
- Call out configuration changes, migration needs, and known limitations.
- Keep the pull request focused and do not include unrelated local changes.

## Reporting security vulnerabilities

Please do not report vulnerabilities in public issues or pull requests. Follow the private reporting instructions in [`SECURITY.md`](SECURITY.md).
