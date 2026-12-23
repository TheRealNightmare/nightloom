#!/usr/bin/env bash
# One-time (and safe to repeat) setup of the GitHub repository's settings,
# labels and branches. Needs the GitHub CLI signed in as a repository admin:
#
#   scripts/github-setup.sh            # shows what it would do
#   scripts/github-setup.sh --apply    # does it
#
# It turns on "Automatically delete head branches" and Discussions, creates
# the labels the issue templates and triage use, and deletes remote branches
# that are fully merged into main and have no open pull request. Nothing else
# is touched; main and branches with work not on main are always kept. The
# social preview image (docs/images/social-preview.png) is uploaded by hand.
set -euo pipefail

REPO="${NIGHTLOOM_REPO:-TheRealNightmare/nightloom}"
APPLY=0
if [[ "${1:-}" == "--apply" ]]; then
	APPLY=1
elif [[ $# -gt 0 ]]; then
	echo "Usage: $0 [--apply]" >&2
	exit 2
fi

run() {
	if [[ $APPLY -eq 1 ]]; then
		"$@"
	else
		printf 'would run:'
		printf ' %q' "$@"
		printf '\n'
	fi
}

echo "== Repository settings ($REPO)"
run gh api -X PATCH "repos/$REPO" \
	-F delete_branch_on_merge=true \
	-F has_discussions=true \
	--silent

echo "== Labels"
# name|colour|description
LABELS=(
	"triage|ededed|Not looked at yet"
	"shuttle|5319e7|A Shuttle: new data source or a change to one"
	"area: api|0e8a16|FastAPI backend (apps/api)"
	"area: worker|0e8a16|Celery worker and jobs (apps/worker)"
	"area: web|0e8a16|Web UI (apps/web)"
	"area: extension|0e8a16|Browser extension (apps/extension)"
	"area: shuttles|0e8a16|Built-in Shuttles and the SDK (shuttles/, packages/sdk)"
	"area: core|0e8a16|Entity model and rules (packages/core)"
	"area: registry|0e8a16|Community Shuttle index (registry/)"
	"area: deploy|0e8a16|Docker Compose, images, deployment"
	"area: docs|0e8a16|Documentation"
	"area: ethics|b60205|Guardrails and acceptable use"
)
for entry in "${LABELS[@]}"; do
	IFS='|' read -r name colour description <<<"$entry"
	run gh label create "$name" --repo "$REPO" --color "$colour" --description "$description" --force
done

echo "== Merged branches"
open_heads=$(gh api "repos/$REPO/pulls?state=open&per_page=100" --paginate --jq '.[].head.ref')
kept=0
deleted=0
while IFS= read -r branch; do
	[[ -z "$branch" || "$branch" == "main" ]] && continue
	if grep -qxF "$branch" <<<"$open_heads"; then
		echo "keep $branch (open pull request)"
		kept=$((kept + 1))
		continue
	fi
	ahead=$(gh api "repos/$REPO/compare/main...$branch" --jq '.ahead_by')
	if [[ "$ahead" != "0" ]]; then
		echo "keep $branch ($ahead commits not on main)"
		kept=$((kept + 1))
		continue
	fi
	run gh api -X DELETE "repos/$REPO/git/refs/heads/$branch" --silent
	deleted=$((deleted + 1))
done < <(gh api "repos/$REPO/branches?per_page=100" --paginate --jq '.[].name')

if [[ $APPLY -eq 1 ]]; then
	echo "Done: $deleted branches deleted, $kept kept."
else
	echo "Dry run: $deleted branches would be deleted, $kept kept. Run with --apply to do it."
fi
echo "One step the API cannot do: upload docs/images/social-preview.png under"
echo "Settings -> General -> Social preview."
