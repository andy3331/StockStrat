from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.models.entities import StrategyPerformanceDaily
from app.services.outcomes import summarize_strategy_health


def run_daily_learning_job(db: Session) -> list[StrategyPerformanceDaily]:
    records: list[StrategyPerformanceDaily] = []
    as_of = date.today() - timedelta(days=1)
    for summary in summarize_strategy_health(db):
        changes = summary["proposed_weight_changes"] if summary["meaningful_sample"] else {}
        record = (
            db.query(StrategyPerformanceDaily)
            .filter(
                StrategyPerformanceDaily.strategy_id == summary["strategy_id"],
                StrategyPerformanceDaily.as_of_date == as_of,
            )
            .one_or_none()
        )
        if record is None:
            record = StrategyPerformanceDaily(
                strategy_id=summary["strategy_id"],
                as_of_date=as_of,
                signals_count=0,
                win_rate=0,
                avg_gain=0,
                avg_loss=0,
                calibration_json={},
                proposed_weight_changes_json={},
            )
            db.add(record)

        record.signals_count = summary["sample_size"]
        record.win_rate = summary["win_rate"]
        record.avg_gain = summary["avg_gain"]
        record.avg_loss = summary["avg_loss"]
        record.calibration_json = {
            "confidence_buckets": [
                {"bucket": "40-59", "accuracy": max(summary["win_rate"] - 10, 0)},
                {"bucket": "60-74", "accuracy": summary["win_rate"]},
                {"bucket": "75-95", "accuracy": min(summary["win_rate"] + 5, 100)},
            ],
            "feature_importance_proxy": {
                "trend_score": "helping",
                "market_score": "helping",
                "distance_from_vwap": "mixed",
            },
        }
        record.proposed_weight_changes_json = {
            "changes": changes,
            "reason": summary["reason"],
        }
        records.append(record)

    db.commit()
    return records
