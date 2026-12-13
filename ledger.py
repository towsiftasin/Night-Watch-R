"""Phase 2 - money rules for one night. Pure Python, no web code.

"available" is the balance a customer can still spend. A HOLD lowers it
immediately (the money is reserved). That is why Night 0 shows
balance_after = 65000 for a 15000 HOLD on an 80000 balance.
"""

# TODO(verify): the exact text of a freeze action must be checked against the
# Problem Statement's response-format section. It is a single constant on purpose.
FREEZE_ACTION = "FREEZE_ACCOUNT"


def dhaka_hour_key(ts):
    """'2026-12-10T23:20:00+06:00' -> '2026-12-10T23'.

    Every timestamp is validated to end in +06:00 (Dhaka), so its first
    13 characters are already the Dhaka date and hour.
    """
    return ts[:13]


class Ledger:
    def __init__(self, accounts, hold_capacity_per_hour):
        self.available = {a["account_id"]: a["balance"] for a in accounts}
        self.hold_capacity_per_hour = hold_capacity_per_hour
        self.frozen = set()          # permanent for the night
        self.holds = {}              # seq -> hold record (see reserve)
        self.hold_counts = {}        # dhaka hour key -> number of final HOLDs
        self.fraud_payees = set()    # payee account ids confirmed as fraud

    # ---- reading
    def balance(self, account_id):
        return self.available[account_id]

    def is_frozen(self, account_id):
        return account_id in self.frozen

    def has_funds(self, account_id, amount):
        return not (self.available[account_id] < amount)

    # ---- money moving
    def credit(self, account_id, amount):
        """Credits always apply, even into a frozen account."""
        self.available[account_id] += amount
        return self.available[account_id]

    def debit(self, account_id, amount):
        self.available[account_id] -= amount
        return self.available[account_id]

    def freeze(self, account_id):
        self.frozen.add(account_id)

    # ---- hold capacity (never restored, even when a hold is resolved)
    def capacity_left(self, ts):
        used = self.hold_counts.get(dhaka_hour_key(ts), 0)
        return used < self.hold_capacity_per_hour

    def count_hold(self, ts):
        key = dhaka_hour_key(ts)
        self.hold_counts[key] = self.hold_counts.get(key, 0) + 1

    # ---- holds
    def reserve(self, seq, account_id, amount, receiver=None):
        """Open a hold: lower available now. receiver = INTERNAL payee or None."""
        self.holds[seq] = {"account_id": account_id, "amount": amount,
                           "receiver": receiver, "status": "OPEN"}
        return self.debit(account_id, amount)

    def release_hold(self, seq):
        """FRAUD verdict. Returns True only if an OPEN hold was released."""
        hold = self.holds.get(seq)
        if hold is None or hold["status"] != "OPEN":
            return False
        self.available[hold["account_id"]] += hold["amount"]
        hold["status"] = "RELEASED"
        return True

    def capture_hold(self, seq):
        """LEGIT verdict. The money is already out of available; credit an
        INTERNAL receiver. Returns True only if an OPEN hold was captured."""
        hold = self.holds.get(seq)
        if hold is None or hold["status"] != "OPEN":
            return False
        hold["status"] = "CAPTURED"
        if hold["receiver"] is not None:
            self.credit(hold["receiver"], hold["amount"])
        return True

    def mark_fraud_payee(self, payee_account_id):
        self.fraud_payees.add(payee_account_id)