#!/usr/bin/env bash
# Use the action's own source. Keep the optional comment token out of package builds.
set -euo pipefail
token=${GH_TOKEN:-}
unset GH_TOKEN
folder=$(mktemp -d "$RUNNER_TEMP/tracemeter.XXXXXXXX")
python -m venv "$folder/env"
python="$folder/env/bin/python"
"$python" -I -m pip install --quiet --disable-pip-version-check "$GITHUB_ACTION_PATH"
pair=("--db=$CURRENT" "--baseline=$BASE")
volume=()
if [[ -n $VOLUME ]]; then volume+=("--monthly-runs=$VOLUME"); fi
"$python" -I -m tracemeter compare "${pair[@]}" --markdown "${volume[@]}" > "$folder/report.md"
limits=()
if [[ -n $COST_LIMIT ]]; then limits+=("--max-cost-increase-pct=$COST_LIMIT"); fi
if [[ -n $TIME_LIMIT ]]; then limits+=("--max-p95-increase-pct=$TIME_LIMIT"); fi
if [[ -n $ERROR_LIMIT ]]; then limits+=("--max-error-increase-pp=$ERROR_LIMIT"); fi
status=0
if (( ${#limits[@]} )); then
  "$python" -I -m tracemeter check "${pair[@]}" "${limits[@]}" || status=$?
  if (( status )); then echo -e '\n**Checks failed.** See the job log.' >> "$folder/report.md"
  else echo -e '\n**All configured limits passed.**' >> "$folder/report.md"; fi
fi
cat "$folder/report.md" >> "$GITHUB_STEP_SUMMARY"
if [[ $COMMENT == true && $SAME_REPO == true && $PR =~ ^[0-9]+$ ]]; then
  export GH_TOKEN="${token:?Supply a token for PR comments}"
  path="repos/$GITHUB_REPOSITORY/issues"
  marker='<!-- tracemeter-summary -->'
  existing=$(gh api --paginate "$path/$PR/comments" --jq '.[] | select(.user.login=="github-actions[bot]" and (.body|startswith("<!-- tracemeter-summary -->"))) | .id')
  id=${existing%%$'\n'*}
  body="$marker"$'\n'"$(cat "$folder/report.md")"
  if [[ -n $id ]]; then gh api -X PATCH "$path/comments/$id" -f body="$body" --silent
  else gh api -X POST "$path/$PR/comments" -f body="$body" --silent; fi
fi
exit "$status"
