"""Episodic memory compaction engine (Tier 0 -> Tier 1 -> Tier 2 -> Tier 3)."""

from __future__ import annotations

import uuid
from collections import defaultdict

from ltm_agent.models import CompactionTier, EpisodicEvent, utc_now_iso
from ltm_agent.store import MemoryStore


def compute_salience(event: EpisodicEvent) -> float:
    """Compute a normalized [0.0, 1.0] salience score for an episodic event."""
    score = 0.0
    if event.important:
        score += 0.4
    if event.referenced_by_decision:
        score += 0.3
    if event.event_type in ("code_change_decision", "approval_decision"):
        score += 0.2
    if event.result in ("failed", "behavior_preservation_failed", "passed"):
        score += 0.1
    return min(1.0, round(score, 2))


def should_survive_permanently(event: EpisodicEvent) -> bool:
    """Permanent retention criteria for Tier 3 promotion."""
    return (
        event.important
        or event.event_type in ("code_change_decision", "approval_decision")
        or event.result in ("failed", "behavior_preservation_failed", "passed")
        or event.referenced_by_decision
    )


class CompactionEngine:
    """Compacts raw episodic events across Tier 0 -> 1 -> 2 -> 3 while archiving originals."""

    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    def compact_raw_events(self, project_id: str) -> dict[str, int]:
        """Archive raw events, promote high-salience to Tier 3, and create Tier 1 daily summaries."""
        rows = self.store.query_all(
            "SELECT * FROM episodic_events WHERE project_id = ? AND tier = ? AND archived = 0",
            (project_id, int(CompactionTier.RAW)),
        )
        promoted = 0
        archived = 0
        daily_buckets: dict[str, list[EpisodicEvent]] = defaultdict(list)
        now = utc_now_iso()

        with self.store.transaction():
            for r in rows:
                event = EpisodicEvent(
                    event_id=r["event_id"],
                    project_id=r["project_id"],
                    event_type=r["event_type"],
                    description=r["description"],
                    files_affected=self.store.from_json(r["files_affected"]),
                    result=r["result"],
                    timestamp=r["timestamp"],
                    tier=CompactionTier(r["tier"]),
                    important=bool(r["important"]),
                    archived=bool(r["archived"]),
                    referenced_by_decision=bool(r["referenced_by_decision"]),
                )
                self.store.execute(
                    "INSERT OR IGNORE INTO episodic_archive (event_id, payload, archived_at) VALUES (?, ?, ?)",
                    (event.event_id, self.store.to_json(r), now),
                )
                archived += 1

                if should_survive_permanently(event):
                    self.store.execute(
                        "UPDATE episodic_events SET tier = ? WHERE event_id = ?",
                        (int(CompactionTier.PERMANENT), event.event_id),
                    )
                    promoted += 1
                else:
                    self.store.execute(
                        "UPDATE episodic_events SET tier = ?, archived = 1 WHERE event_id = ?",
                        (int(CompactionTier.DAILY), event.event_id),
                    )
                    day_key = event.timestamp[:10]
                    daily_buckets[day_key].append(event)

            daily_summaries = 0
            for day_key, events in daily_buckets.items():
                summary_id = f"EVT-DAY-{day_key}-{uuid.uuid4().hex[:6].upper()}"
                self.store.execute(
                    """
                    INSERT INTO episodic_events
                    (event_id, project_id, event_type, description, files_affected, result,
                     timestamp, tier, important, archived, referenced_by_decision)
                    VALUES (?, ?, 'daily_summary', ?, '[]', 'summarized', ?, ?, 0, 0, 0)
                    """,
                    (
                        summary_id,
                        project_id,
                        f"Daily summary for {day_key}: {len(events)} routine events compacted.",
                        f"{day_key}T23:59:59Z",
                        int(CompactionTier.DAILY),
                    ),
                )
                daily_summaries += 1

        return {
            "archived": archived,
            "promoted_permanent": promoted,
            "daily_summaries": daily_summaries,
        }
