"""Local preparation of fixed-scenario comparisons without provider calls."""

from pydantic import Field, ValidationError

from .jev_policy import Evidence, ExperimentInput, SoftThresholds, execution

POLICIES = ("strict", "soft", "raw")
SCOPES = ("gesture", "emotion", "joint")
ERRORS = {"missing_key", "authentication", "credits", "rate_limit", "provider_error", "timeout",
          "network", "invalid_response", "busy", "unknown_scenario", "invalid_context"}


class Sample(ExperimentInput):
    scenarioId: str = Field(max_length=32)
    jev: dict | None = None


class Experiment(ExperimentInput):
    samples: list[Sample] = Field(max_length=56)


def study_sample(record: dict) -> Evidence:
    keys = ("prediction", "confidence", "probabilities", "scoreConfidence", "faceDetected")
    fields = {key: record[key] for key in keys if key in record}
    if "scoreConfidence" not in fields:
        scores = {}
        previous = record.get("decision")
        prediction = record.get("prediction")
        if "uncertain_intensity" in record.get("adjustments", []):
            scores["emotion"] = .5
        if isinstance(previous, dict) and isinstance(prediction, dict) and previous.get("behavior") != "none":
            if previous.get("behaviorIntensity") == .35 and prediction.get("behaviorIntensity", 0) > .35:
                scores["behavior"] = .5
        fields["scoreConfidence"] = scores
    return Evidence.model_validate(fields)


def choose_pilot(rows: list[dict]) -> list[str]:
    pilot = []

    def certainty(row, dimension):
        evidence = row["evidence"]
        prediction = evidence["prediction"][dimension]
        signals = (evidence["confidence"][dimension], evidence["probabilities"][dimension].get(prediction))
        return min((signal for signal in signals if signal is not None), default=-1)

    def suppressed(row):
        predicted = row["evidence"]["prediction"]
        actual = row["conditions"]["joint"]["strict"]["decision"]
        return predicted["behavior"] != "none" and predicted["behaviorIntensity"] > 0 and actual["behavior"] == "none"

    for category in dict.fromkeys(row["category"] for row in rows):
        candidates = [row for row in rows if row["category"] == category and "evidence" in row]
        priorities = (
            lambda row: -min(certainty(row, "emotion"), certainty(row, "behavior")),
            lambda row: certainty(row, "emotion"),
            lambda row: certainty(row, "behavior"),
            lambda row: not suppressed(row),
        )
        for priority in priorities:
            if candidates:
                chosen = min(candidates, key=lambda row: (priority(row), row["scenarioId"]))
                candidates.remove(chosen)
                pilot.append(chosen["scenarioId"])
    return pilot


def prepare_study(samples: list[Sample], scenarios: dict, thresholds: SoftThresholds) -> dict:
    captured = {sample.scenarioId: sample.jev for sample in samples}
    rows = []
    for scenario in scenarios.values():
        identifier = scenario["id"]
        row = {"scenarioId": identifier, "category": scenario["category"]}
        record = captured.get(identifier)
        if record is None:
            row["error"] = "missing"
        elif "error" in record:
            code = record["error"]
            row["error"] = code if isinstance(code, str) and code in ERRORS else "invalid_response"
        else:
            try:
                evidence = study_sample(record)
                row["evidence"] = evidence.model_dump()
                row["legacy"] = "scoreConfidence" not in record
                row["conditions"] = {
                    scope: {policy: execution(evidence, policy, thresholds, scope) for policy in POLICIES}
                    for scope in SCOPES
                }
            except (ValidationError, TypeError, ValueError):
                row["error"] = "invalid_response"
        rows.append(row)
    return {"rows": rows, "pilot": choose_pilot(rows), "thresholds": {"low": thresholds.low, "high": thresholds.high}}
