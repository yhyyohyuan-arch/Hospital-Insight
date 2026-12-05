from enum import Enum


class AnalysisResultStatus(str, Enum):
    AVAILABLE = "available"
    PARTIAL = "partial"
    INSUFFICIENT_DATA = "insufficient_data"
    NOT_COMPARABLE = "not_comparable"
    BLOCKED = "blocked"
    UNAVAILABLE = "unavailable"


class FindingLevel(str, Enum):
    FACT = "fact"
    STATISTICAL_ASSOCIATION = "statistical_association"
    HYPOTHESIS = "hypothesis"
    INTERPRETATION = "interpretation"
    UNKNOWN = "unknown"


class DataQualityStatus(str, Enum):
    COMPLETE = "complete"
    PARTIAL = "partial"
    MISSING = "missing"
    INVALID = "invalid"
    INSUFFICIENT_SAMPLE = "insufficient_sample"
    NOT_COMPARABLE = "not_comparable"
    UNKNOWN = "unknown"


class DepartmentScopeType(str, Enum):
    ALL_HOSPITAL = "all_hospital"
    SINGLE_DEPARTMENT = "single_department"
    MULTI_DEPARTMENT = "multi_department"
    UNKNOWN = "unknown"


class EvidenceSourceType(str, Enum):
    INTERNAL_METRIC = "internal_metric"
    DRG_ANALYSIS = "drg_analysis"
    EXTERNAL_EVENT = "external_event"
    HISTORICAL_COMPARISON = "historical_comparison"
    IMPROVEMENT_OBSERVATION = "improvement_observation"
    DATA_QUALITY = "data_quality"


class ConfidenceLevel(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    NOT_EVALUATED = "not_evaluated"
