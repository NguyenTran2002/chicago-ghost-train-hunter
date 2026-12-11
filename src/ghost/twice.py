"""Ask it twice (D8): the weekly ghost rate per line from the DuckDB SQL path and from the MongoDB MQL path.

The two paths share only the raw inputs (the archive Parquet and the GTFS text files) and the written definition
(docs/ghost-definition.md). They must agree exactly, to 6 decimal places.

Run: `uv run python -m ghost.twice` (after `uv run python -m ghost.load_atlas`).
"""
import json
import sys

from ghost.config import ANALYSIS_END, ANALYSIS_START, REPO_ROOT
from ghost.duck import connect, weekly_ghost_rate_sql
from ghost.mql import weekly_ghost_rate_mql
from ghost.store import AtlasError

FINDINGS = REPO_ROOT / "app" / "findings.json"


def twice_report(con, db, start: str = ANALYSIS_START, end: str = ANALYSIS_END) -> list[dict]:
    """Per line: {route_id, sql, mql, equal}. Writes the MQL rates into `twice.mql` of app/findings.json when that
    file exists (it is produced by the findings step)."""
    sql = weekly_ghost_rate_sql(con, start, end)
    mql = weekly_ghost_rate_mql(db, start, end)
    report = [{"route_id": r, "sql": sql.get(r), "mql": mql.get(r), "equal": sql.get(r) == mql.get(r)}
              for r in sorted(set(sql) | set(mql))]
    if FINDINGS.exists():
        findings = json.loads(FINDINGS.read_text())
        findings.setdefault("twice", {})["mql"] = dict(sorted(mql.items()))
        FINDINGS.write_text(json.dumps(findings, indent=2) + "\n")
    return report


def main() -> None:
    from ghost.load_atlas import atlas_db

    try:
        report = twice_report(connect(), atlas_db())
    except AtlasError as ex:  # class and code only, never a host
        print(ex)
        sys.exit(1)
    for r in report:
        print(f"{r['route_id']:5} sql={r['sql']} mql={r['mql']} {'equal' if r['equal'] else 'DIFFERENT'}")
    print("all equal" if all(r["equal"] for r in report) else "THE PATHS DISAGREE")


if __name__ == "__main__":
    main()
