"""HI 3.1 Stage 4: Independent External Event Store, 3-Layer Correlation Analysis & Trace v1 Ingest Adapter."""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.tables import DailyOperationalRecord
from app.modules.hi3.models import Hi3TraceIngestLog
from app.modules.hi31.models import Hi31ExternalCorrelation, Hi31ExternalEvent
from app.modules.hi31.snapshot_service import D_HUNDRED, D_ZERO, MetricSnapshotService, q6, to_display_str, to_norm_str

VALID_EVENT_STATUSES = frozenset({"PREDICTED", "ONGOING", "ENDED", "CANCELLED", "RETRACTED"})
VALID_OBS_OR_FC = frozenset({"observed", "forecast"})

# Configurable pre/post observation windows by event_type (days)
EVENT_WINDOW_DEFAULTS: Dict[str, int] = {
    "extreme_weather": 7,
    "holiday": 7,
    "public_event": 5,
    "medical_policy": 30,
    "agricultural_season": 14,
    "public_health": 14,
}


class PayloadConflictError(ValueError):
    """Raised when the same idempotency_key is submitted with a different payload hash (HTTP 409)."""


class StaleEventVersionError(ValueError):
    """Raised when an older event version attempts to overwrite a newer version (HTTP 409)."""


def canonical_payload_hash(payload: Dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _advisory_lock_external_event(db: Session, lock_key: str) -> None:
    """Acquire PostgreSQL transaction-scoped advisory lock (no-op on SQLite)."""
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"external_events:{lock_key}"})


class ExternalEventService:
    """Manages HI 3.1 external events (manual or Trace v1) and 3-layer correlation analysis."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def ingest_event(
        self,
        payload: Dict[str, Any],
        ingest_channel: str = "manual",
        idempotency_key: Optional[str] = None,
    ) -> Tuple[Hi31ExternalEvent, str]:
        """Idempotently ingest, update, or retract an external event in a single atomic transaction.

        Returns (event_row, action) where action is 'created' | 'idempotent_replay' | 'updated'.
        """
        status_val = str(payload.get("status", "")).upper()
        if status_val not in VALID_EVENT_STATUSES:
            raise ValueError(f"非法事件状态: {status_val}，允许值: {sorted(VALID_EVENT_STATUSES)}")
        obs_fc = str(payload.get("observed_or_forecast", "observed")).lower()
        if obs_fc not in VALID_OBS_OR_FC:
            raise ValueError(f"非法 observed_or_forecast: {obs_fc}")
        if status_val == "PREDICTED" and obs_fc != "forecast":
            raise ValueError("status='PREDICTED' 时 observed_or_forecast 必须为 'forecast'")
        try:
            conf = Decimal(str(payload.get("confidence", "0.80")))
        except InvalidOperation as exc:
            raise ValueError("非法 confidence 数值，必须为 [0.00, 1.00] 范围内的数字") from exc
        if conf < D_ZERO or conf > Decimal("1"):
            raise ValueError("confidence 必须在 [0.00, 1.00] 范围内")

        event_id = str(payload["event_id"]).strip()
        version = int(payload.get("version", 1))
        if version < 1:
            raise ValueError("version 必须 >= 1")

        start_dt = self._parse_dt(payload["start_time"])
        end_dt = self._parse_dt(payload["end_time"]) if payload.get("end_time") else None
        if end_dt is not None and end_dt < start_dt:
            raise ValueError("end_time 不得早于 start_time")
        pub_dt = self._parse_dt(payload["published_at"]) if payload.get("published_at") else None
        obs_dt = self._parse_dt(payload.get("observed_at") or payload["start_time"])

        eff_idem_key = idempotency_key or f"{event_id}:v{version}"
        p_hash = canonical_payload_hash(payload)

        # Acquire PostgreSQL transaction-level advisory locks in deterministic sorted order (deadlock-free)
        for lk in sorted({eff_idem_key, f"ev:{event_id}"}):
            _advisory_lock_external_event(self.db, lk)

        # 1a. Check permanent Append-Only ingest log for historical idempotency replay (even after v2 upgrade)
        hist_log = (
            self.db.query(Hi3TraceIngestLog)
            .filter(
                Hi3TraceIngestLog.ingest_type == "external_events",
                Hi3TraceIngestLog.idempotency_key == eff_idem_key,
            )
            .first()
        )
        if hist_log is not None:
            meta = json.loads(hist_log.response_json or "{}")
            if meta.get("payload_hash") and meta["payload_hash"] != p_hash:
                raise PayloadConflictError(f"幂等键 '{eff_idem_key}' 已存在但请求载荷不一致 (HTTP 409)")
            ev_now = self.db.query(Hi31ExternalEvent).filter(Hi31ExternalEvent.event_id == event_id).first()
            if ev_now is not None:
                return ev_now, "idempotent_replay"

        # 1b. Check active event row idempotency key
        by_idem = (
            self.db.query(Hi31ExternalEvent)
            .filter(Hi31ExternalEvent.idempotency_key == eff_idem_key)
            .first()
        )
        if by_idem is not None:
            if by_idem.request_payload_hash and by_idem.request_payload_hash != p_hash:
                raise PayloadConflictError(
                    f"幂等键 '{eff_idem_key}' 已存在但请求载荷不一致 (HTTP 409)"
                )
            return by_idem, "idempotent_replay"

        now_utc = datetime.now(timezone.utc)
        existing = self.db.query(Hi31ExternalEvent).filter(Hi31ExternalEvent.event_id == event_id).first()

        if existing is not None:
            if version < existing.version:
                raise StaleEventVersionError(
                    f"事件 '{event_id}' 拒绝旧版本 v{version} 覆盖当前版本 v{existing.version}"
                )
            if version == existing.version:
                if existing.request_payload_hash and existing.request_payload_hash != p_hash:
                    raise PayloadConflictError(f"事件 '{event_id}' v{version} 载荷冲突 (HTTP 409)")
                return existing, "idempotent_replay"

            # Version upgrade / retraction -> append prior snapshot to version_history_json (never lose history)
            history = json.loads(existing.version_history_json or "[]")
            history.append({
                "version": existing.version,
                "status": existing.status,
                "observed_or_forecast": existing.observed_or_forecast,
                "event_name": existing.event_name,
                "region": existing.region,
                "start_time": existing.start_time.isoformat(),
                "end_time": existing.end_time.isoformat() if existing.end_time else None,
                "confidence": existing.confidence,
                "updated_at": existing.updated_at.isoformat(),
            })
            existing.version_history_json = json.dumps(history, ensure_ascii=False)
            existing.event_type = str(payload["event_type"])
            existing.event_name = str(payload["event_name"])
            existing.region = str(payload["region"])
            existing.start_time = start_dt
            existing.end_time = end_dt
            existing.published_at = pub_dt
            existing.observed_at = obs_dt
            existing.status = status_val
            existing.observed_or_forecast = obs_fc
            existing.source = str(payload["source"])
            existing.description = str(payload.get("description", ""))
            existing.confidence = to_display_str(conf) or "0.80"
            existing.version = version
            existing.idempotency_key = eff_idem_key
            existing.request_payload_hash = p_hash
            existing.raw_summary_json = json.dumps(payload, ensure_ascii=False, default=str)
            existing.updated_at = now_utc
            self._log_trace_ingest(eff_idem_key, ingest_channel, "accepted", event_id, version, p_hash)
            self.db.commit()
            self.db.refresh(existing)
            return existing, "updated"

        row = Hi31ExternalEvent(
            event_id=event_id,
            event_type=str(payload["event_type"]),
            event_name=str(payload["event_name"]),
            region=str(payload["region"]),
            start_time=start_dt,
            end_time=end_dt,
            published_at=pub_dt,
            observed_at=obs_dt,
            status=status_val,
            observed_or_forecast=obs_fc,
            source=str(payload["source"]),
            description=str(payload.get("description", "")),
            confidence=to_display_str(conf) or "0.80",
            version=version,
            ingest_channel=ingest_channel,
            idempotency_key=eff_idem_key,
            request_payload_hash=p_hash,
            version_history_json="[]",
            raw_summary_json=json.dumps(payload, ensure_ascii=False, default=str),
            created_at=now_utc,
            updated_at=now_utc,
        )
        try:
            with self.db.begin_nested():
                self.db.add(row)
                self._log_trace_ingest(eff_idem_key, ingest_channel, "accepted", event_id, version, p_hash)
                self.db.flush()
            self.db.commit()
            self.db.refresh(row)
            return row, "created"
        except IntegrityError:
            self.db.rollback()
            again = (
                self.db.query(Hi31ExternalEvent)
                .filter(
                    (Hi31ExternalEvent.idempotency_key == eff_idem_key)
                    | (Hi31ExternalEvent.event_id == event_id)
                )
                .first()
            )
            if again is not None:
                if again.request_payload_hash and again.request_payload_hash != p_hash:
                    raise PayloadConflictError(f"并发幂等键冲突: '{eff_idem_key}' (HTTP 409)")
                return again, "idempotent_replay"
            raise

    def _log_trace_ingest(
        self, idem_key: str, channel: str, ingest_status: str, event_id: str, version: int, p_hash: str
    ) -> None:
        if channel != "trace_ingest_v1":
            return
        exists = (
            self.db.query(Hi3TraceIngestLog)
            .filter(Hi3TraceIngestLog.idempotency_key == idem_key)
            .first()
        )
        if exists is None:
            self.db.add(
                Hi3TraceIngestLog(
                    ingest_type="external_events",
                    idempotency_key=idem_key,
                    contract_version="1.0",
                    target_version_code=f"{event_id}:v{version}",
                    records_ingested=1,
                    response_json=json.dumps(
                        {"event_id": event_id, "version": version, "payload_hash": p_hash},
                        ensure_ascii=False,
                    ),
                    status=ingest_status,
                )
            )

    def analyze_correlation(
        self,
        event_id: str,
        metric_id: str = "hosp_outpatient_visits",
        department_id: Optional[int] = None,
        hospital_region: Optional[str] = None,
        window_days: Optional[int] = None,
        data_batch_version: Optional[str] = None,
    ) -> Hi31ExternalCorrelation:
        """3-layer external event correlation analysis (Pre / During / Post windows, batch-isolated).

        Excludes forecast/retracted events from historical correlation; never claims causality.
        """
        field_map = {
            "hosp_outpatient_visits": "outpatient_visits",
            "hosp_discharges": "discharges",
            "hosp_medical_revenue": "medical_revenue",
        }
        if metric_id not in field_map:
            raise ValueError(f"不支持的外部关联指标: '{metric_id}'，当前仅支持: {sorted(field_map.keys())}")
        col_name = field_map[metric_id]

        ev = self.db.query(Hi31ExternalEvent).filter(Hi31ExternalEvent.event_id == event_id).first()
        if ev is None:
            raise KeyError(f"外部事件不存在: {event_id}")

        w_days = window_days or EVENT_WINDOW_DEFAULTS.get(ev.event_type, 7)

        # 1. Forecast or retracted/cancelled events cannot enter historical correlation
        if ev.observed_or_forecast == "forecast" or ev.status in ("PREDICTED", "CANCELLED", "RETRACTED"):
            return self._save_correlation(
                ev=ev, metric_id=metric_id, department_id=department_id, w_days=w_days,
                obs_avg=None, ref_avg=None, delta_pct=None, status="excluded_forecast",
                overlaps=[],
                notes=f"事件状态为 {ev.status} ({ev.observed_or_forecast})，按规范排除于历史关联测算之外。",
                layers={
                    "observed_facts": "未执行历史指标对照（事件尚未确认发生或已撤销）。",
                    "correlation_evidence": [],
                    "analytical_judgment": "预测或已撤销事件不构成历史经营影响证据。",
                },
            )

        # 2. Region match check (if hospital_region provided, do not blindly match unrelated regions)
        if hospital_region and hospital_region.strip() not in ev.region and ev.region not in hospital_region.strip():
            return self._save_correlation(
                ev=ev, metric_id=metric_id, department_id=department_id, w_days=w_days,
                obs_avg=None, ref_avg=None, delta_pct=None, status="region_unmatched",
                overlaps=[],
                notes=f"事件区域 '{ev.region}' 与医院服务区域 '{hospital_region}' 不匹配，不予关联。",
                layers={
                    "observed_facts": "区域不匹配，未计算指标关联。",
                    "correlation_evidence": [],
                    "analytical_judgment": "区域无明确重合，不能认定该外部事件影响本院经营。",
                },
            )

        # 3. Strict batch-isolated Pre / During / Post daily averages from daily_operational_records
        batch_id, resolved_batch_code = MetricSnapshotService(self.db)._resolve_ops_batch(data_batch_version)
        ev_start: date = ev.start_time.date()
        ev_end: date = ev.end_time.date() if ev.end_time else (ev_start + timedelta(days=w_days - 1))
        ref_end = ev_start - timedelta(days=1)
        ref_start = ref_end - timedelta(days=w_days - 1)
        post_start = ev_end + timedelta(days=1)
        post_end = ev_end + timedelta(days=w_days)

        def _window_daily_avg(d_start: date, d_end: date) -> Tuple[Optional[Decimal], int]:
            q = self.db.query(DailyOperationalRecord).filter(
                DailyOperationalRecord.batch_id == batch_id,
                DailyOperationalRecord.record_date >= d_start,
                DailyOperationalRecord.record_date <= d_end,
            )
            if department_id is not None:
                q = q.filter(DailyOperationalRecord.department_id == department_id)
            rows = q.all()
            by_day: Dict[date, Decimal] = {}
            for r in rows:
                v = getattr(r, col_name, None)
                if v is not None:
                    by_day[r.record_date] = by_day.get(r.record_date, D_ZERO) + Decimal(str(v))
            if not by_day:
                return None, 0
            return q6(sum(by_day.values(), D_ZERO) / Decimal(len(by_day))), len(by_day)

        obs_avg, obs_days = _window_daily_avg(ev_start, ev_end)
        ref_avg, ref_days = _window_daily_avg(ref_start, ref_end)
        post_avg, post_days = _window_daily_avg(post_start, post_end)

        # Monthly operational records are anchored on the 1st of each month; if a short default
        # window misses the previous/next month anchor, widen reference/post window to 35 days.
        if window_days is None and obs_days > 0 and (ref_days == 0 or post_days == 0):
            wide = max(w_days, 35)
            if ref_days == 0:
                ref_start = ref_end - timedelta(days=wide - 1)
                ref_avg, ref_days = _window_daily_avg(ref_start, ref_end)
            if post_days == 0:
                post_end = post_start + timedelta(days=wide - 1)
                post_avg, post_days = _window_daily_avg(post_start, post_end)

        # Check overlapping active observed events in same window (exclude RETRACTED/CANCELLED/PREDICTED)
        overlaps = [
            o.event_id
            for o in self.db.query(Hi31ExternalEvent)
            .filter(
                Hi31ExternalEvent.event_id != ev.event_id,
                Hi31ExternalEvent.observed_or_forecast == "observed",
                Hi31ExternalEvent.status.in_(["ONGOING", "ENDED"]),
                Hi31ExternalEvent.start_time <= datetime.combine(ev_end, datetime.max.time(), tzinfo=timezone.utc),
            )
            .all()
            if (o.end_time is None or o.end_time.date() >= ev_start)
        ]

        if obs_avg is None or ref_avg is None or ref_avg == D_ZERO:
            return self._save_correlation(
                ev=ev, metric_id=metric_id, department_id=department_id, w_days=w_days,
                obs_avg=obs_avg, ref_avg=ref_avg, delta_pct=None, status="insufficient_sample",
                overlaps=overlaps,
                notes="事件窗或对照窗缺少足够有效数据，无法计算变化率。",
                layers={
                    "observed_facts": f"事件窗有效天数={obs_days}，对照窗有效天数={ref_days}，样本不足。",
                    "correlation_evidence": [{"event_id": ev.event_id, "version": ev.version, "confidence": ev.confidence}],
                    "analytical_judgment": "数据不足，尚不能确认是否存在统计关联。",
                },
            )

        delta_pct = q6(((obs_avg - ref_avg) / abs(ref_avg)) * D_HUNDRED)
        confounding = ["季节性与周末节假日波动", "院内排班与业务调整"]
        if overlaps:
            confounding.append(f"同期存在重叠外部事件: {', '.join(overlaps)}")

        abs_pct = abs(delta_pct)
        strength = "较明显统计关联" if abs_pct >= Decimal("10") else "无明显统计波动"
        layers = {
            "data_batch_version": resolved_batch_code,
            "windows": {
                "pre_ref": {"start": ref_start.isoformat(), "end": ref_end.isoformat(), "avg": to_display_str(ref_avg), "days": ref_days},
                "during_event": {"start": ev_start.isoformat(), "end": ev_end.isoformat(), "avg": to_display_str(obs_avg), "days": obs_days},
                "post_recovery": {"start": post_start.isoformat(), "end": post_end.isoformat(), "avg": to_display_str(post_avg), "days": post_days},
            },
            "observed_facts": f"批次 {resolved_batch_code} 指标 {metric_id}：事件前({ref_start}~{ref_end})日均 {to_display_str(ref_avg)}，事件中({ev_start}~{ev_end})日均 {to_display_str(obs_avg)}（变化 {to_display_str(delta_pct)}%），事件后恢复窗({post_start}~{post_end})日均 {to_display_str(post_avg) if post_avg is not None else '暂无数据'}。",
            "correlation_evidence": [
                {
                    "event_id": ev.event_id,
                    "event_name": ev.event_name,
                    "region": ev.region,
                    "version": ev.version,
                    "source": ev.source,
                    "confidence": ev.confidence,
                }
            ],
            "analytical_judgment": f"观察到{strength}（变化 {to_display_str(delta_pct)}%）；替代解释包括：{'、'.join(confounding)}。存在时间与区域上的关联，尚不能确认因果关系。",
        }
        return self._save_correlation(
            ev=ev, metric_id=metric_id, department_id=department_id, w_days=w_days,
            obs_avg=obs_avg, ref_avg=ref_avg, delta_pct=delta_pct, status="computed",
            overlaps=overlaps, notes="；".join(confounding), layers=layers,
        )

    def _save_correlation(
        self,
        ev: Hi31ExternalEvent,
        metric_id: str,
        department_id: Optional[int],
        w_days: int,
        obs_avg: Optional[Decimal],
        ref_avg: Optional[Decimal],
        delta_pct: Optional[Decimal],
        status: str,
        overlaps: List[str],
        notes: str,
        layers: Dict[str, Any],
    ) -> Hi31ExternalCorrelation:
        now_utc = datetime.now(timezone.utc)
        row = Hi31ExternalCorrelation(
            event_id=ev.event_id,
            metric_id=metric_id,
            department_id=department_id,
            window_method="pre_post",
            event_window_days=w_days,
            reference_window_days=w_days,
            observed_avg=to_norm_str(obs_avg),
            reference_avg=to_norm_str(ref_avg),
            delta_ratio_pct=to_norm_str(delta_pct),
            correlation_status=status,
            overlapping_events_json=json.dumps(overlaps, ensure_ascii=False),
            confounding_notes=notes,
            analysis_layers_json=json.dumps(layers, ensure_ascii=False),
            created_at=now_utc,
            updated_at=now_utc,
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row

    def auto_scan_seasonal_events(
        self,
        metric_id: str = "hosp_discharges",
        region: str = "本院服务区域",
        department_id: Optional[int] = None,
        data_batch_version: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Auto-generate canonical Chinese seasonal/epidemic/agricultural external events
        covering the hospital's actual operational data range and run 3-layer correlation analysis.
        """
        batch_id, resolved_batch_code = MetricSnapshotService(self.db)._resolve_ops_batch(data_batch_version)
        dates = [
            r[0]
            for r in self.db.query(DailyOperationalRecord.record_date)
            .filter(DailyOperationalRecord.batch_id == batch_id)
            .distinct()
            .all()
            if r[0] is not None
        ]
        if not dates:
            raise ValueError("当前尚无经营日报数据，请先在「数据导入」上传经营数据后再执行自动分析。")

        min_d, max_d = min(dates), max(dates)
        years = sorted({d.year for d in dates})
        from app.models.tables import Hospital

        hosp = self.db.query(Hospital).first()
        profile = getattr(hosp, "region_climate_profile", "default") or "default"
        # Regional spring-planting & autumn-harvest windows (start_month, end_month)
        ag_profiles = {
            "south": ((3, 4), (10, 11)),
            "southwest": ((4, 5), (8, 9)),
            "north": ((4, 5), (9, 10)),
            "default": ((4, 5), (9, 10)),
        }
        (sp_m1, sp_m2), (ah_m1, ah_m2) = ag_profiles.get(profile, ag_profiles["default"])
        # Exact lunar Spring Festival dates 2022–2035
        cny_dates = {
            2022: date(2022, 2, 1),
            2023: date(2023, 1, 22),
            2024: date(2024, 2, 10),
            2025: date(2025, 1, 29),
            2026: date(2026, 2, 17),
            2027: date(2027, 2, 6),
            2028: date(2028, 1, 26),
            2029: date(2029, 2, 13),
            2030: date(2030, 2, 3),
            2031: date(2031, 1, 23),
            2032: date(2032, 2, 11),
            2033: date(2033, 1, 31),
            2034: date(2034, 2, 19),
            2035: date(2035, 2, 8),
        }

        templates: List[Tuple[str, str, str, date, date, str]] = []
        for yr in years:
            cny = cny_dates.get(yr, date(yr, 2, 1))
            sp_end_day = 30 if sp_m2 in (4, 6, 9, 11) else 31
            ah_end_day = 30 if ah_m2 in (4, 6, 9, 11) else 31
            templates.extend([
                (
                    f"SEASON-{yr}-SPRING-FESTIVAL",
                    "public_holiday",
                    f"{yr}年临近春节与返乡出院潮",
                    date(yr, cny.month, 1),
                    date(yr, cny.month, 28),
                    "临近春节期间择期手术推迟、住院患者集中提前出院，通常伴随住院/出院量阶段性下滑。",
                ),
                (
                    f"SEASON-{yr}-SPRING-PLANTING",
                    "agricultural_season",
                    f"{yr}年农村春耕播种农忙期",
                    date(yr, sp_m1, 1),
                    date(yr, sp_m2, sp_end_day),
                    f"农村春耕播种农忙季（{sp_m1}-{sp_m2}月，地区配置：{profile}），非急诊住院与择期就医需求易出现阶段性回落。",
                ),
                (
                    f"SEASON-{yr}-AUTUMN-HARVEST",
                    "agricultural_season",
                    f"{yr}年农村秋收农忙期",
                    date(yr, ah_m1, 1),
                    date(yr, ah_m2, ah_end_day),
                    f"农村秋收农忙季（{ah_m1}-{ah_m2}月，地区配置：{profile}），县域及周边农村患者住院意愿下降，农忙结束后常出现补看病回升。",
                ),
                (
                    f"SEASON-{yr}-WINTER-FLU",
                    "epidemic",
                    f"{yr}年冬春季流感与呼吸道高发期",
                    date(yr, 11, 1),
                    date(yr, 12, 31),
                    "秋冬季气温骤降与流感/呼吸道感染高发，门急诊量及呼吸/儿科入院人次通常明显上升。",
                ),
            ])

        now_utc = datetime.now(timezone.utc)
        upserted = 0
        analyzed: List[Dict[str, Any]] = []
        for ev_id, ev_type, ev_name, s_d, e_d, desc in templates:
            if e_d < min_d or s_d > max_d:
                continue
            existing = self.db.query(Hi31ExternalEvent).filter(Hi31ExternalEvent.event_id == ev_id).first()
            start_dt = datetime.combine(s_d, datetime.min.time(), tzinfo=timezone.utc)
            end_dt = datetime.combine(e_d, datetime.max.time().replace(microsecond=0), tzinfo=timezone.utc)
            if existing is None:
                ev = Hi31ExternalEvent(
                    event_id=ev_id,
                    event_type=ev_type,
                    event_name=ev_name,
                    region=region,
                    start_time=start_dt,
                    end_time=end_dt,
                    published_at=now_utc,
                    observed_at=now_utc,
                    status="ENDED",
                    observed_or_forecast="observed",
                    source="节令与外部因素自动识别",
                    description=desc,
                    confidence="0.90",
                    version=1,
                    ingest_channel="seasonal_auto",
                    version_history_json="[]",
                )
                self.db.add(ev)
                self.db.flush()
            upserted += 1

            corr = self.analyze_correlation(
                event_id=ev_id,
                metric_id=metric_id,
                department_id=department_id,
                data_batch_version=resolved_batch_code,
            )
            analyzed.append({
                "event_id": ev_id,
                "event_name": ev_name,
                "event_type": ev_type,
                "correlation_status": corr.correlation_status,
                "delta_ratio_pct": corr.delta_ratio_pct,
                "observed_avg": corr.observed_avg,
                "reference_avg": corr.reference_avg,
            })

        self.db.commit()
        computed_cnt = sum(1 for a in analyzed if a["correlation_status"] == "computed")
        return {
            "data_batch_version": resolved_batch_code,
            "metric_id": metric_id,
            "years_covered": years,
            "events_scanned": upserted,
            "correlations_computed": computed_cnt,
            "results": analyzed,
        }

    def get_recent_week_brief(self, ref_date: Optional[date] = None) -> Dict[str, Any]:
        """Return recent-7-day external events (Trace + seasonal alerts) with historical impact from DB."""
        today = ref_date or date.today()
        win_start = today - timedelta(days=7)
        win_end = today + timedelta(days=7)
        now_utc = datetime.now(timezone.utc)
        week_ago_utc = now_utc - timedelta(days=7)

        # 1. Determine active/upcoming seasonal rule for current 7-day window (region-aware)
        cny_dates = {
            2022: date(2022, 2, 1),
            2023: date(2023, 1, 22),
            2024: date(2024, 2, 10),
            2025: date(2025, 1, 29),
            2026: date(2026, 2, 17),
            2027: date(2027, 2, 6),
            2028: date(2028, 1, 26),
            2029: date(2029, 2, 13),
            2030: date(2030, 2, 3),
            2031: date(2031, 1, 23),
            2032: date(2032, 2, 11),
            2033: date(2033, 1, 31),
            2034: date(2034, 2, 19),
            2035: date(2035, 2, 8),
        }
        cny = cny_dates.get(today.year, date(today.year, 2, 1))
        next_cny = cny_dates.get(today.year + 1, date(today.year + 1, 2, 1))
        days_to_cny = (cny - today).days if (cny - today).days >= -15 else (next_cny - today).days

        from app.models.tables import Hospital
        hosp = self.db.query(Hospital).first()
        profile = (hosp.region_climate_profile if hosp and hosp.region_climate_profile else "default").strip().lower()

        if profile == "south":
            agri_rules = [
                (
                    "SPRING-PLANTING",
                    "agricultural_season",
                    "南方春插育秧农忙期",
                    today.month in (3, 4),
                    "down",
                    "南方春插农忙期非急诊住院意愿下降，建议加强慢病随访与农闲期复诊预约。",
                ),
                (
                    "DOUBLE-RUSH",
                    "agricultural_season",
                    "南方双抢农忙与高温期",
                    today.month in (7, 8),
                    "down",
                    "双抢农忙叠加高温，农村择期住院回落但热射病/心脑急诊抬头，建议做好急诊备班。",
                ),
            ]
        elif profile == "north":
            agri_rules = [
                (
                    "SPRING-PLANTING",
                    "agricultural_season",
                    "北方春耕播种农忙期",
                    today.month in (4, 5),
                    "down",
                    "北方春耕农忙季非急诊住院意愿下降，建议加强慢病随访与农闲期复诊预约。",
                ),
                (
                    "AUTUMN-HARVEST",
                    "agricultural_season",
                    "北方秋收农忙期",
                    today.month in (9, 10),
                    "down",
                    "秋收农忙季住院量易阶段性回落，农忙结束后常出现补看病小高峰，建议做好床位弹性排班。",
                ),
            ]
        elif profile == "southwest":
            agri_rules = [
                (
                    "SPRING-PLANTING",
                    "agricultural_season",
                    "西南春播插秧农忙期",
                    today.month in (4, 5),
                    "down",
                    "西南插秧农忙季非急诊住院意愿下降，建议加强慢病随访与农闲期复诊预约。",
                ),
                (
                    "AUTUMN-HARVEST",
                    "agricultural_season",
                    "西南秋收农忙期",
                    today.month in (8, 9),
                    "down",
                    "秋收农忙季住院量易阶段性回落，建议提前衔接节后复诊。",
                ),
            ]
        else:
            agri_rules = [
                (
                    "SPRING-PLANTING",
                    "agricultural_season",
                    "农村春耕播种农忙期",
                    today.month in (4, 5),
                    "down",
                    "春耕农忙季农村患者非急诊住院意愿下降，建议加强慢病随访与农闲期复诊预约。",
                ),
                (
                    "AUTUMN-HARVEST",
                    "agricultural_season",
                    "农村秋收农忙期",
                    today.month in (9, 10),
                    "down",
                    "秋收农忙季住院量易阶段性回落，农忙结束后常出现补看病小高峰，建议做好床位弹性排班。",
                ),
            ]

        seasonal_rules = [
            (
                "SPRING-FESTIVAL",
                "public_holiday",
                "临近春节与返乡出院潮",
                -10 <= days_to_cny <= 25,
                "down",
                "临近春节期间择期住院减少、患者集中提前出院，建议提前排布手术档期与节后复诊衔接。",
            ),
            *agri_rules,
            (
                "WINTER-FLU",
                "epidemic",
                "冬春季流感与呼吸道高发期",
                today.month in (11, 12, 1),
                "up",
                "流感与呼吸道感染高发，门急诊及呼吸/儿科入院易上升，建议提前备足床位、抗病毒药与值班人力。",
            ),
        ]

        # Pull historical seasonal correlations already computed in DB
        all_corrs = (
            self.db.query(Hi31ExternalCorrelation)
            .filter(Hi31ExternalCorrelation.correlation_status == "computed")
            .order_by(Hi31ExternalCorrelation.id.desc())
            .all()
        )
        latest_corr_by_event: Dict[str, Hi31ExternalCorrelation] = {}
        for c in all_corrs:
            latest_corr_by_event.setdefault(c.event_id, c)

        alerts: List[Dict[str, Any]] = []
        for code, ev_type, title, is_active, direction, advice in seasonal_rules:
            if not is_active:
                continue
            hist_deltas: List[float] = []
            hist_labels: List[str] = []
            for ev_id, c in sorted(latest_corr_by_event.items()):
                if ev_id.startswith("SEASON-") and ev_id.endswith(code) and c.delta_ratio_pct:
                    val = float(c.delta_ratio_pct)
                    yr = ev_id.split("-")[1]
                    hist_deltas.append(val)
                    hist_labels.append(f"{yr}年 {'+' if val >= 0 else ''}{val:.1f}%")
            avg_delta = round(sum(hist_deltas) / len(hist_deltas), 2) if hist_deltas else None
            hist_summary = (
                f"本院历年同期出院人次平均变动 {'+' if avg_delta >= 0 else ''}{avg_delta:.2f}%（{'、'.join(hist_labels)}）"
                if avg_delta is not None
                else "暂未运行历年对照（可在外部环境页面一键扫描）"
            )
            alerts.append({
                "id": f"ACTIVE-{code}",
                "source_type": "seasonal",
                "event_type": ev_type,
                "title": f"{title}（当前窗口）",
                "window": f"{win_start.isoformat()} ~ {win_end.isoformat()}",
                "expected_direction": direction,
                "historical_avg_delta_pct": avg_delta,
                "historical_summary": hist_summary,
                "advice": advice,
            })

        # 2. Recent 7-day Trace-pushed or manually recorded external events (active now OR pushed in last 7 days)
        recent_events = (
            self.db.query(Hi31ExternalEvent)
            .filter(Hi31ExternalEvent.ingest_channel != "seasonal_auto")
            .order_by(Hi31ExternalEvent.updated_at.desc())
            .limit(10)
            .all()
        )
        for ev in recent_events:
            ev_upd = ev.updated_at.replace(tzinfo=timezone.utc) if ev.updated_at.tzinfo is None else ev.updated_at
            ev_s = ev.start_time.date()
            ev_e = ev.end_time.date() if ev.end_time else ev_s
            is_recent = (ev_upd >= week_ago_utc) or (ev_s <= win_end and ev_e >= win_start)
            if not is_recent:
                continue
            c = latest_corr_by_event.get(ev.event_id)
            delta_val = float(c.delta_ratio_pct) if (c and c.delta_ratio_pct) else None
            alerts.append({
                "id": ev.event_id,
                "source_type": ev.ingest_channel,
                "event_type": ev.event_type,
                "title": ev.event_name[:60] + ("…" if len(ev.event_name) > 60 else ""),
                "window": f"{ev_s.isoformat()} ~ {ev_e.isoformat()}",
                "expected_direction": "up" if (delta_val is not None and delta_val > 0) else ("down" if (delta_val is not None and delta_val < 0) else "neutral"),
                "historical_avg_delta_pct": round(delta_val, 2) if delta_val is not None else None,
                "historical_summary": (
                    f"同期对照变动 {'+' if delta_val >= 0 else ''}{delta_val:.2f}%"
                    if delta_val is not None
                    else f"来源：{ev.source} · 区域：{ev.region}（已接入待测算）"
                ),
                "advice": (ev.description or "").replace("\n", " ").strip()[:100] or "请在外部环境关联分析页查看详情并执行三层对照。",
            })

        return {
            "as_of_date": today.isoformat(),
            "window": f"{win_start.isoformat()} ~ {today.isoformat()}",
            "count": len(alerts),
            "items": alerts,
        }

    @staticmethod
    def _parse_dt(val: Any) -> datetime:
        if isinstance(val, datetime):
            return val if val.tzinfo else val.replace(tzinfo=timezone.utc)
        dt = datetime.fromisoformat(str(val).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
