#!/usr/bin/env bash
# Runs ON THE SERVER (called by CI over SSH): update the code to the given
# commit, rebuild and restart the API, wait until it answers.
#   bash ~/kirana/deploy/deploy-api.sh <commit-sha>
# .env, deploy/.env (API_DOMAIN) and deploy/web/ are not in git and are kept.
set -euo pipefail

SHA="${1:?usage: deploy-api.sh <commit-sha>}"
cd "$HOME/kirana"

git fetch --quiet origin main
# Only move forward along main (never discard history on the server).
git merge --ff-only --quiet "$SHA"
echo "code at $(git log --oneline -1)"

cd deploy
docker compose up -d --build --remove-orphans api caddy
docker image prune -f >/dev/null   # drop old image layers (small disk)

# Wait for the new API to answer through Caddy (HTTPS, like users).
DOMAIN="$(grep -E '^API_DOMAIN=' .env | cut -d= -f2)"
for i in $(seq 1 30); do
  if curl -fsS -m 5 "https://${DOMAIN}/health" >/dev/null 2>&1; then
    echo "healthy after ${i} check(s): https://${DOMAIN}/health"
    exit 0
  fi
  sleep 3
done
echo "API did not become healthy; last log lines:" >&2
docker compose logs --tail 40 api >&2
exit 1
