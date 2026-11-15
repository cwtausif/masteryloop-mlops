"""Entities: who or what a feature describes."""
from feast import Entity, ValueType

student = Entity(name="student", join_keys=["student_id"], value_type=ValueType.STRING,
                 description="Pseudonymous student ID (never a real name)")
skill = Entity(name="skill", join_keys=["skill_id"], value_type=ValueType.STRING,
               description="Curriculum skill, e.g. C10-U02-S05")
unit = Entity(name="unit", join_keys=["unit_id"], value_type=ValueType.STRING,
              description="Textbook unit within the student's class, e.g. U04")
