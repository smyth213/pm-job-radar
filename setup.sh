#!/usr/bin/env bash
# One-time setup: publishes the dashboard and turns on the daily refresh.
set -e
command -v git >/dev/null || { echo "Install Git first (git-scm.com), then run this again."; exit 1; }
command -v gh >/dev/null || { echo "Install GitHub CLI first (cli.github.com), then run: gh auth login"; exit 1; }
REPO=${1:-pm-job-radar}
[ -d .git ] || git init -q -b main
# Git refuses to save ("no commits") until it knows who you are.
if [ -z "$(git config user.email)" ]; then read -p "Your email (same one you use for GitHub): " E; git config --global user.email "$E"; fi
if [ -z "$(git config user.name)" ]; then read -p "Your name: " N; git config --global user.name "$N"; fi
git add .
git commit -qm "Job radar" || git log -1 >/dev/null 2>&1 || { echo "Could not save files (commit failed). Send me the error above."; exit 1; }
git branch -M main
OWNER=$(gh api user -q .login)
if gh repo view "$OWNER/$REPO" >/dev/null 2>&1; then
  git remote get-url origin >/dev/null 2>&1 || git remote add origin "https://github.com/$OWNER/$REPO.git"
  git push -u origin main
else
  gh repo create "$REPO" --public --source=. --push
fi
gh api -X POST "repos/$OWNER/$REPO/pages" -f "source[branch]=main" -f "source[path]=/docs" >/dev/null 2>&1 || true
sleep 8; gh workflow run "Daily job scrape" || echo "Open the repo's Actions tab and run 'Daily job scrape' once."
echo; echo "Done. Your dashboard (live in ~2 minutes): https://$OWNER.github.io/$REPO/"
echo "It refreshes itself every morning. Your resume file stays on this computer only."
