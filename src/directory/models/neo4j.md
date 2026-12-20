# Delete HAS_CONVENTION relationships, use Entry property named convention instead
MATCH (entry:Entry)-[:HAS_EFFECTOR]->(effector:Effector), (effector)-[rel:HAS_CONVENTION]->(c:Convention) SET entry.convention=c.name DELETE rel;
