from pathlib import Path

WORKFLOW = Path(".github/workflows/deploy.yml")


def test_deploy_runs_near_six_and_retries_hourly_afterward_eastern() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")

    assert 'cron: "17 6-23 * * *"' in workflow
    assert 'timezone: "America/New_York"' in workflow
    assert "Wait for today's approved FUN! art artifact" in workflow
    assert "Download today's approved FUN! art and content" in workflow
    assert "--require-prepared-art" in workflow


def test_fun_art_is_generated_overnight_and_retried_until_saved_as_a_dated_artifact() -> None:
    workflow = Path(".github/workflows/prepare-fun-art.yml").read_text(encoding="utf-8")

    assert 'cron: "7 0-23 * * *"' in workflow
    assert 'timezone: "America/New_York"' in workflow
    assert "--retry-art-until-approved" in workflow
    assert "tdsp-fun-${{ steps.edition.outputs.date }}" in workflow
    assert "Check whether today's art artifact is already ready" in workflow
    assert "actions/upload-artifact@v4" in workflow


def test_scheduled_retry_skips_only_after_all_editions_are_live() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")

    assert "publication-check:" in workflow
    assert "MISSING_EDITIONS" in workflow
    assert "current/football/edition.json" in workflow
    assert "current/ncaaf/edition.json" in workflow
    assert "current/nhl/edition.json" in workflow
    assert "current/nba/edition.json" in workflow
    assert "current/puzzles/edition.json" in workflow
    assert "GENERATED_DATE" in workflow
    assert 'echo "should_publish=false" >> "$GITHUB_OUTPUT"' in workflow
    assert "needs: publication-check" in workflow
    assert "needs.publication-check.outputs.should_publish == 'true'" in workflow


def test_push_and_manual_runs_still_publish() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")

    assert 'if [[ "$EVENT_NAME" != "schedule" ]]' in workflow
    assert 'echo "should_publish=true" >> "$GITHUB_OUTPUT"' in workflow


def test_mlb_is_seasonal_and_does_not_block_offseason_publication() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")

    assert "include_mlb: ${{ steps.publication.outputs.include_mlb }}" in workflow
    assert 'if [[ "$MONTH_DAY" > "02-29" && "$MONTH_DAY" < "10-30" ]]' in workflow
    assert 'if [[ "$NAME" == "MLB" && "$INCLUDE_MLB" != "true" ]]' in workflow
    assert "needs.publication-check.outputs.include_mlb" in workflow
    assert "python scripts/generate_market_editions.py --skip-baseball" in workflow
    assert "ASSEMBLE_ARGS+=(--exclude-mlb)" in workflow


def test_publish_date_is_separate_from_coverage_date() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")

    assert 'date -d \'yesterday\' +%F' in workflow
    assert 'PUBLICATION_DATE="$(TZ=America/New_York date +%F)"' in workflow
    assert 'echo "PUBLICATION_DATE=$PUBLICATION_DATE" >> "$GITHUB_ENV"' in workflow
    assert '--edition-date "$PUBLICATION_DATE"' in workflow
    assert workflow.count('--publication-date "$PUBLICATION_DATE"') == 2
    assert 'src.nhl.generator --date "$PUBLICATION_DATE"' in workflow
    assert 'src.nba.generator --date "$PUBLICATION_DATE"' in workflow


def test_deploy_generates_and_assembles_nba() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")

    assert "python -m src.nba.generator" in workflow
    assert "--nba-market-dir build/nba-markets" in workflow
    assert "/subscriber/current/nba/edition.json" in workflow


def test_deploy_generates_and_assembles_mens_hoops() -> None:
    workflow = Path(".github/workflows/deploy.yml").read_text()
    assert "python -m src.mens_hoops.generator" in workflow
    assert "--mens-hoops-market-dir build/mens-hoops-markets" in workflow
    assert "/subscriber/current/mens-hoops/edition.json" in workflow


def test_deploy_generates_and_assembles_puzzles() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")
    assert "python -m src.puzzles.generator" in workflow
    assert "--puzzles-dir build/puzzles" in workflow
    assert "/subscriber/current/puzzles/edition.json" in workflow
    assert "--previous-edition-json /tmp/current-puzzles-edition.json" in workflow
    assert "${{ github.run_id }}" in workflow


def test_deploy_preserves_and_archives_immutable_daily_puzzle_assets() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")

    assert workflow.count('--exclude "subscriber/archive/puzzles/*"') == 2
    assert 'ARCHIVE_PREFIX="subscriber/archive/puzzles/${PUBLICATION_DATE}"' in workflow
    assert 'ARCHIVE_PREFIX="${ARCHIVE_PREFIX}/revision-${ARCHIVE_REVISION}"' in workflow
    assert "Refusing to replace immutable puzzle archive object" in workflow
    assert '"public,max-age=31536000,immutable"' in workflow
    assert 'subscriber/archive/puzzles/history.json' in workflow
    assert 'HISTORY_CACHE="build/ai-cache/puzzle-daily/history-archive.json"' in workflow
    assert '"no-cache,max-age=0,must-revalidate"' in workflow
    assert 'CURRENT_EDITION_KEY="subscriber/current/puzzles/edition.json"' in workflow
    assert "/tmp/current-puzzles-edition.json --only-show-errors" in workflow
    assert "jq -S 'del(.generated_at)'" in workflow
    assert 's3://${SITE_BUCKET}/archive" build/puzzle-history-seed' in workflow
    assert "--history-seed-dir build/puzzle-history-seed" in workflow
    assert "build/puzzles/edition.json" in workflow
    assert '"build/puzzles/sportzballz-${PUBLICATION_DATE}.png"' in workflow
