"""Feature views for the mastery model.

Each row in a source is the student's running state right AFTER one attempt, stamped with
that attempt's time, built by src/features/build.py with the same formulas the model uses
(StudentState). Owner: Data and ML engineering. Freshness: updated every time a sheet is
graded and the pipeline runs; values older than the TTL are treated as missing.
"""
from datetime import timedelta
from pathlib import Path

from feast import FeatureService, FeatureView, Field, FileSource
from feast.types import Float64, Int64

from entities import skill, student, unit

DATA = Path(__file__).resolve().parents[2] / "data" / "processed" / "feast"
TTL = timedelta(days=365)  # one school year

student_skill_source = FileSource(name="student_skill_source", path=str(DATA / "student_skill.parquet"),
                                  timestamp_field="event_timestamp")
student_source = FileSource(name="student_source", path=str(DATA / "student.parquet"),
                            timestamp_field="event_timestamp")
student_unit_source = FileSource(name="student_unit_source", path=str(DATA / "student_unit.parquet"),
                                 timestamp_field="event_timestamp")

student_skill_stats = FeatureView(
    name="student_skill_stats", entities=[student, skill], ttl=TTL, source=student_skill_source, online=True,
    schema=[Field(name="skill_attempts", dtype=Int64, description="Attempts on this skill so far"),
            Field(name="skill_correct", dtype=Int64, description="Correct attempts on this skill so far"),
            Field(name="skill_acc", dtype=Float64, description="(correct + 1) / (attempts + 2)"),
            Field(name="skill_recent_acc", dtype=Float64, description="Smoothed accuracy of the last 3 attempts"),
            Field(name="last_attempt_epoch", dtype=Float64, description="Time of the last attempt (Unix seconds)")],
    tags={"owner": "data-ml", "source": "src/features/build.py"},
)

student_stats = FeatureView(
    name="student_stats", entities=[student], ttl=TTL, source=student_source, online=True,
    schema=[Field(name="student_attempts", dtype=Int64, description="All attempts so far"),
            Field(name="student_acc", dtype=Float64, description="(correct + 1) / (attempts + 2) over all skills")],
    tags={"owner": "data-ml", "source": "src/features/build.py"},
)

student_unit_stats = FeatureView(
    name="student_unit_stats", entities=[student, unit], ttl=TTL, source=student_unit_source, online=True,
    schema=[Field(name="unit_attempts", dtype=Int64, description="Attempts in this unit so far"),
            Field(name="unit_acc", dtype=Float64, description="(correct + 1) / (attempts + 2) in this unit")],
    tags={"owner": "data-ml", "source": "src/features/build.py"},
)

mastery_features = FeatureService(
    name="mastery_model_v1",
    features=[student_skill_stats, student_stats, student_unit_stats[["unit_acc"]]],
    description="Everything the XGBoost mastery model needs for a next-question prediction",
)
