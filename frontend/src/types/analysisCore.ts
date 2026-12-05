/**
 * Stage A shared frontend contract types aligned with backend analysis_core,
 * executive_brief, external_events, and improvement_tracking schemas.
 *
 * Foundation types only — no UI pages or routes are wired in Stage A.
 */

export type AnalysisResultStatus =
  | 'available'
  | 'partial'
  | 'insufficient_data'
  | 'not_comparable'
  | 'blocked'
  | 'unavailable';

export type FindingLevel =
  | 'fact'
  | 'statistical_association'
  | 'hypothesis'
  | 'interpretation'
  | 'unknown';

export type DataQualityStatus =
  | 'complete'
  | 'partial'
  | 'missing'
  | 'invalid'
  | 'insufficient_sample'
  | 'not_comparable'
  | 'unknown';

export type DepartmentScopeType =
  | 'all_hospital'
  | 'single_department'
  | 'multi_department'
  | 'unknown';

export type EvidenceSourceType =
  | 'internal_metric'
  | 'drg_analysis'
  | 'external_event'
  | 'historical_comparison'
  | 'improvement_observation'
  | 'data_quality';

export type ConfidenceLevel = 'high' | 'medium' | 'low' | 'not_evaluated';

export interface DepartmentScopeRef {
  department_scope: DepartmentScopeType;
  department_ids: number[];
  department_names: string[];
}

export interface EvidenceRecord {
  evidence_id: string;
  evidence_type: EvidenceSourceType;
  source_module: string;
  source_record_ref: string;
  metric_id: string;
  observed_value?: string | null;
  reference_value?: string | null;
  delta_value?: string | null;
  delta_ratio?: string | null;
  unit: string;
  period: string;
  comparison_period?: string | null;
  department_scope: DepartmentScopeType;
  department_ids: number[];
  dimensions: Record<string, unknown>;
  calculation_method: string;
  calculation_version: string;
  data_quality_status: DataQualityStatus;
  confidence: ConfidenceLevel;
  limitations: string;
  demo_only: boolean;
}

export interface AnalysisFinding {
  finding_level: FindingLevel;
  statement: string;
  evidence_refs: string[];
  limitations?: string | null;
}

export interface AnalysisResult {
  analysis_id: string;
  analysis_type: string;
  title: string;
  summary: string;
  metric_ids: string[];
  analysis_period: string;
  comparison_period?: string | null;
  department_scope: DepartmentScopeType;
  department_ids: number[];
  department_names: string[];
  dimensions: Record<string, unknown>;
  result_status: AnalysisResultStatus;
  findings: AnalysisFinding[];
  evidence_refs: string[];
  limitations: string[];
  data_quality_status: DataQualityStatus;
  calculation_version: string;
  generated_at: string;
  demo_only: boolean;
}

export type BriefType =
  | 'risk_alert'
  | 'opportunity_highlight'
  | 'cost_anomaly'
  | 'external_correlation'
  | 'improvement_update'
  | 'data_quality_warning';

export type ImportanceLevel = 'critical' | 'high' | 'medium' | 'low';

export type BriefBusinessStatus =
  | 'draft'
  | 'active'
  | 'updated'
  | 'resolved'
  | 'expired'
  | 'dismissed';

export type BriefUserReadStatus = 'unread' | 'viewed' | 'acknowledged';

export interface ExecutiveBrief {
  brief_id: string;
  source_analysis_id: string;
  brief_type: BriefType;
  title: string;
  summary: string;
  importance: ImportanceLevel;
  confidence: ConfidenceLevel;
  business_status: BriefBusinessStatus;
  user_read_status: BriefUserReadStatus;
  converted_case_id?: string | null;
  department_scope: DepartmentScopeRef;
  time_window: string;
  evidence_refs: string[];
  recommended_actions: string[];
  limitations: string[];
  demo_only: boolean;
  created_at: string;
  expires_at?: string | null;
}

export type ExternalEventType =
  | 'weather_extreme'
  | 'epidemic_surge'
  | 'public_holiday'
  | 'policy_change'
  | 'traffic_disruption'
  | 'major_public_event';

export type ExternalEventStatus = 'forecast' | 'observed' | 'cancelled';

export type CorrectionStatus = 'original' | 'corrected' | 'retracted';

export interface ExternalEvent {
  event_id: string;
  source_system: string;
  source_event_id: string;
  event_type: ExternalEventType;
  event_name: string;
  region_code: string;
  start_time: string;
  end_time: string;
  status: ExternalEventStatus;
  correction_status: CorrectionStatus;
  version: number;
  severity_level?: string | null;
  confidence: ConfidenceLevel;
  demo_only: boolean;
  attributes: Record<string, string>;
  notes?: string | null;
}

export type ImprovementCaseStatus = 'draft' | 'active' | 'observing' | 'closed' | 'cancelled';

export type ImprovementDirection = 'lower_is_better' | 'higher_is_better';

export type ImprovementEffectStatus =
  | 'improved'
  | 'unchanged'
  | 'worsened'
  | 'inconclusive'
  | 'not_comparable';

export interface ImprovementCase {
  case_id: string;
  title: string;
  source_analysis_id: string;
  source_brief_id?: string | null;
  target_metric_id: string;
  improvement_direction: ImprovementDirection;
  department_scope: DepartmentScopeRef;
  owner_role: string;
  status: ImprovementCaseStatus;
  created_at: string;
  demo_only: boolean;
}

export interface ImprovementBaseline {
  baseline_id: string;
  case_id: string;
  metric_id: string;
  unit: string;
  window_label: string;
  baseline_value: string;
  sample_size: number;
  data_quality: DataQualityStatus;
  captured_at: string;
}

export interface ImprovementObservation {
  observation_id: string;
  case_id: string;
  baseline_id: string;
  metric_id: string;
  unit: string;
  window_label: string;
  observed_value: string;
  sample_size: number;
  delta_value?: string | null;
  delta_ratio?: string | null;
  effect_status: ImprovementEffectStatus;
  confidence: ConfidenceLevel;
  data_quality: DataQualityStatus;
  non_causal_note: string;
  limitations: string[];
  observed_at: string;
}
