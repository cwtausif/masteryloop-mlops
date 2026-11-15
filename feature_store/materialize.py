"""Register the feature definitions and load the latest values into the online store.

  python -m feature_store.materialize          # feast apply + materialize (DVC stage: feast)

Afterwards the online store (SQLite locally) answers low-latency lookups such as
"current stats of student S0007 on skill C10-U02-S05" for the API.
"""
from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent / "feature_repo"
ROOT = REPO.parents[1]


def get_store():
    from feast import FeatureStore

    (ROOT / "data" / "feast").mkdir(parents=True, exist_ok=True)
    return FeatureStore(repo_path=str(REPO))


def definitions():
    sys.path.insert(0, str(REPO))
    import entities
    import features

    return [entities.student, entities.skill, entities.unit, features.student_skill_stats, features.student_stats,
            features.student_unit_stats, features.mastery_features]


def main() -> dict:
    store = get_store()
    store.apply(definitions())
    end = datetime.now(UTC)
    store.materialize(start_date=datetime(2000, 1, 1, tzinfo=UTC), end_date=end)
    views = [v.name for v in store.list_feature_views()]
    report = {"feature_views": sorted(views), "feature_services": [s.name for s in store.list_feature_services()],
              "materialized_until": end.isoformat(timespec="seconds"), "online_store": "sqlite (local)"}
    out = ROOT / "reports" / "feature_store.json"
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    main()
