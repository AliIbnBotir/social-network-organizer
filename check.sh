#!/usr/bin/env bash
# Run the same checks a CI server would: backend tests and a dashboard build.
# Usage: ./check.sh   (needs backend/.venv and frontend/node_modules; see README)
set -euo pipefail
cd "$(dirname "$0")"
(cd backend && .venv/bin/pytest -q)
(cd frontend && npm run build)
echo "All checks passed."
