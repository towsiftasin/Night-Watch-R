"""Phase 2/3 - the ordered record of every processed event of one night.

Rule features read this. An event is added AFTER it has been processed, so
while the rule engine evaluates an event, that event is not in the history
yet. History is never cleared (RULES_UPDATE does not touch it).
"""

from datetime import datetime


class History:
    def __init__(self):
        self.entries = []      # in processing (= seq) order
        self._by_seq = {}      # seq -> entry

    def add(self, event, decision=None, reason_codes=None):
        entry = {
            "seq": event["seq"],
            "type": event["type"],
            "ts": event["ts"],
            "dt": datetime.fromisoformat(event["ts"]),   # for window maths
            "event": event,
            "decision": decision,
            "reason_codes": reason_codes,
        }
        self.entries.append(entry)
        self._by_seq[event["seq"]] = entry
        return entry

    def get(self, seq):
        """Entry for this seq, or None if that seq was never processed."""
        return self._by_seq.get(seq)

    def __len__(self):
        return len(self.entries)