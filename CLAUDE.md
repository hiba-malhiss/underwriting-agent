# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

# Underwriting Agent — working rules

A health insurance eligibility-screening demo on Azure (Blob Storage, AI Search, Foundry, Document
Intelligence, Azure OpenAI, MySQL Flexible Server). It **recommends**; an underwriter **decides**.
Synthetic data only — never real customer or patient data.

## Commands

Backend (run from `backend/`; `uv` project, Python 3.13, venv in `backend/.venv`; settings read
from `backend/.env`, template in `.env.example`):

```
uv sync                                         # install deps (incl. dev group)
.venv/bin/uvicorn app.main:app --reload --port 8001
.venv/bin/ruff format . && .venv/bin/ruff check .
.venv/bin/pytest                                # all tests
.venv/bin/pytest tests/rules/test_evaluator.py::test_name   # one test
```

Frontend (run from `frontend/`): `npm run dev` (port 5174, proxies `/documents`, `/rules`,
`/health` to the backend on 8001), `npm run build` (`tsc -b` + Vite build).

## How the pieces fit

- `main.py` `lifespan` builds every shared client once and puts it on `app.state`. Each Azure
  service is **optional**: if its setting is empty (Document Intelligence, OpenAI, MySQL, AI
  Search indexers), its client is `None` and the app still starts. `/health` reports what's up.
- Documents are kept per **document type** (applicant documents, requirements/guidelines), each
  in its own Blob container with an optional AI Search indexer; `documents/dependencies.py`
  builds one store and indexer per type.
- MySQL signs in with an Entra token (no password); tables are created on startup (no
  migrations in v1). Repositories are built per request from `app.state.db_sessions`.
- Tests need no Azure: API tests use `TestClient` with `app.dependency_overrides` to inject
  fakes; repository tests use in-memory `sqlite+aiosqlite`. `tests/` mirrors `app/`.

## Backend architecture (`backend/app/`)

```
core/            settings, base errors (AppError), global error handler, small helpers
infrastructure/  everything that talks to Azure (credential, storage/, search/, database, llm,
                 document_reader)
<feature>/       one package per feature, same layout: controller, service, dependencies,
                 schemas, plus feature files (types, validation, …)
main.py          composition root only: shared clients + module wiring
```

- **A big feature splits by responsibility inside its own folder**, only when it really has many
  files (`documents/` stays flat). `rules/`: controller, service, dependencies, schemas at its
  root, then `domain/` (format, checks, evaluator: no LLM, no database), `generation/` (LLM
  prompts, extraction steps, repair loop) and `persistence/` (repository, tables). `domain/`
  imports neither of the other two.
- **Dependency rule:** `feature → infrastructure → core`. `core` imports no app module;
  `infrastructure` imports no feature.
- **Controller** = HTTP only. **Service** = business rules, plain Python (no FastAPI, no settings).
  **dependencies.py** = the `Depends` wiring and building the module's clients.
- **Errors:** raise exceptions that subclass `core.errors.AppError` (they carry their status
  code). No `try/except` in routes; `core/error_handlers.py` answers them all.
- **Abstractions:** add an interface (Protocol) only when there are two real implementations. A
  test fake alone is not a reason: type with the concrete class and pass fakes in tests. No
  layers that only forward calls.
- **Azure sign-in:** one shared credential (`infrastructure/azure_credential.py`). No keys or
  secrets in code; Managed Identity on Azure, browser sign-in locally.

## Naming and clean code

- **A name says what the thing is or does, without reading its body.** Functions start with a
  verb for what they do (`build_decline_conditions`, `check_rules`, `find_problems`); values and
  fields name what they hold and why (`no_rule_reason`, not `reason`; `not_handled`, not
  `missed`; `already_exist`, not `skipped`). No vague words (`data`, `info`, `item`, `handle`,
  `process`) and no abbreviations. Booleans read as yes/no (`is_new`, `has_…`); lists are plural.
- Rename when the meaning changes, everywhere (backend, API, frontend, tests).
- **No examples or test material in app code:** comments, docstrings and LLM prompts describe the
  behaviour in general terms; concrete cases belong in `tests/` only. App modules and classes are
  never named like tests (`*_tests.py`, `Test*`).

## Frontend (`frontend/`)

Vite + React + TypeScript, shadcn/ui + Tailwind, react-router, axios, TanStack Query.
`components/<area>/<Component>/`, `pages/`.

- **`api/<resource>.ts`, one module per backend resource:** the axios calls **and** all its
  TanStack Query code (query keys, `useXQuery`, `useXMutation`), so any component can reuse them.
  No separate `hooks/` folder for server data.
- Mutations invalidate the related query keys in `onSuccess` (return the promise, so
  `mutateAsync` resolves after the refetch). Components call `mutateAsync` in `try/catch` and show
  the toast; the api module shows no UI.
Page paths must never start with an API path that Vite proxies (or a refresh hits the backend).

## Plan

`docs/PLAN.md` is the build plan: the steps from scratch, per version (v1 / v2 / v3). Read it
before starting work. It holds no progress; keep it a plan (update it when the plan changes).
`docs/DECISIONS.md` records what testing on real guideline PDFs taught us (problem → fix →
commit); its principle: **the prompt guides, the code checks, the human approves** — prefer a
check in code over a longer prompt. `docs/azure-map.md` shows how the Azure resources and
identities connect.

## Working style

- Go step by step; explain each step. Read a file before changing it — the user edits often.
- Don't change Azure resources without asking first. Read-only checks are fine; list anything
  changed.
- Before finishing: `ruff format`, `ruff check`, `pytest` (backend); `npm run build` (frontend).
- Commit only when asked. Short commit message. Never add a Co-Authored-By line.
