#!/usr/bin/env bash
set -euo pipefail
psql -v ON_ERROR_STOP=1 -f /sql/90_smoke_tests.sql
