"""Independent state for each configured rule during a shared replay."""

from .rules import evaluate, signal_names

MS = 1_000_000


class TemporalRule:
    def __init__(self, rule):
        self.rule = rule
        self.names = sorted(signal_names(rule["trigger"]))
        self.before_condition = rule["candidate"]["before"]
        self.after_condition = rule["candidate"]["after"]
        self.streak = self.issue_at = self.event_streak = None
        self.before = self.after = self.power_evidence = None
        self.latest_truth = None
        self.unknown_seen = False
        self.missing = set()
        self.active_evidence = []
        self.evidence = []

    def reset_streak(self):
        self.streak = self.before = None
        self.active_evidence = []

    def before_frames(self, fresh):
        if self.streak is not None and evaluate(self.rule["trigger"], fresh) is not True:
            # A refreshed value cannot bridge a gap in the previous observations.
            self.reset_streak()
            self.unknown_seen = True

    def after_frames(self, time, fresh):
        truth = self.latest_truth = evaluate(self.rule["trigger"], fresh)
        if truth is not True:
            self.reset_streak()
            if truth is None:
                self.unknown_seen = True
                self.missing.update(name for name in self.names if fresh(name) is None)
            return
        if self.streak is None:
            self.streak = time
            self.before = fresh(self.before_condition["signal"])
            self.active_evidence = [fresh(name) for name in self.names]
        if self.issue_at is None and time - self.streak >= self.rule["duration_ms"] * MS:
            self.issue_at, self.event_streak = time, self.streak
            self.evidence = [*self.active_evidence, *(fresh(name) for name in self.names)]
            self.power_evidence = self.before
        if self.issue_at is not None and self.streak == self.event_streak and evaluate(self.after_condition, fresh):
            row = fresh(self.after_condition["signal"])
            if row["t_ns"] >= self.issue_at:
                self.after = row

    def finish(self, blocked_reason, seen_any):
        state, reason, cause = "NOT_TRIGGERED", "CONDITION_NOT_MET", "NOT_EVALUATED"
        evidence, missing = list(self.evidence), set(self.missing)
        if blocked_reason:
            state, reason, evidence = "UNKNOWN", blocked_reason, []
        elif self.issue_at is not None:
            state, reason = "TRIGGERED", "DURATION_MET"
            for condition, row in ((self.before_condition, self.power_evidence), (self.after_condition, self.after)):
                if row is None:
                    missing.add(condition["signal"])
                else:
                    evidence.append(row)
            cause = "INSUFFICIENT"
            if self.power_evidence is not None and self.after is not None:
                if evaluate(self.before_condition, lambda _: self.power_evidence) is False:
                    cause = "REFUTED"
                elif self.power_evidence["t_ns"] < self.after["t_ns"]:
                    cause = "SUPPORTED"
        elif not seen_any or self.unknown_seen or self.latest_truth is True:
            state, reason = "UNKNOWN", "INSUFFICIENT_CONTINUOUS_OBSERVATION"
        unique = {(row["alias"], row["frame_seq"]): row for row in evidence if row}
        return {"id": self.rule["id"], "rule_version": self.rule["version"], "name": self.rule["name"],
                "state": state, "reason": reason, "event_t_ns": self.issue_at if state == "TRIGGERED" else None,
                "cause_state": cause, "candidate": self.rule["candidate"]["name"], "missing_signals": sorted(missing),
                "evidence": sorted(unique.values(), key=lambda row: (row["frame_seq"], row["alias"]))}
