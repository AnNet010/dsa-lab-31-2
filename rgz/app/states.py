from app.errors import DomainError

EDITABLE = {"title", "department", "supplier", "quantity", "amount", "justification"}


def require(condition: bool, detail: str):
    if not condition:
        raise DomainError(422, "invalid_transition_data", detail)


class State:
    actions: dict[str, str] = {}

    def available(self, role: str) -> list[str]:
        return [action for action, owner in self.actions.items() if owner == role]

    def execute(self, item, action: str, role: str, data: dict):
        if action not in self.actions:
            raise DomainError(409, "invalid_state", "Action unavailable in this state")
        if self.actions[action] != role:
            raise DomainError(403, "forbidden", "Role cannot perform this action")
        getattr(self, action)(item, data)

    @staticmethod
    def only(data: dict, allowed: set[str]):
        require(set(data) <= allowed, "Unexpected fields for action")
        require(all(value is not None for value in data.values()), "Null field")


class Draft(State):
    actions = {"submit": "initiator"}

    def submit(self, item, data: dict):
        self.only(data, EDITABLE)
        require(data.get("amount", item.amount) > 0, "Amount must be positive")
        for field, value in data.items():
            setattr(item, field, value)
        item.status = "on_review"


class Revision(Draft):
    actions = {"submit": "initiator"}


class OnReview(State):
    actions = {
        "return_changes": "manager",
        "approve": "manager",
        "reject": "manager",
        "expire": "system",
    }

    def return_changes(self, item, data: dict):
        self.only(data, set())
        item.status = "revision"

    def approve(self, item, data: dict):
        self.only(data, set())
        item.budget_ok = None
        item.supplier_ok = None
        item.status = "checks"

    def reject(self, item, data: dict):
        self.only(data, set())
        item.status = "rejected"

    def expire(self, item, data: dict):
        self.only(data, set())
        item.status = "expired"


class Checks(State):
    actions = {
        "check_budget": "finance",
        "check_supplier": "procurement",
        "finalize": "system",
    }

    def check_budget(self, item, data: dict):
        self.only(data, {"budget_ok"})
        require("budget_ok" in data, "budget_ok is required")
        if item.budget_ok is not None:
            raise DomainError(409, "already_checked", "Budget already checked")
        item.budget_ok = data["budget_ok"]

    def check_supplier(self, item, data: dict):
        self.only(data, {"supplier_ok"})
        require("supplier_ok" in data, "supplier_ok is required")
        if item.supplier_ok is not None:
            raise DomainError(409, "already_checked", "Supplier already checked")
        item.supplier_ok = data["supplier_ok"]

    def finalize(self, item, data: dict):
        self.only(data, set())
        require(
            item.budget_ok is not None and item.supplier_ok is not None,
            "Both checks must be completed",
        )
        item.status = "ready" if (item.budget_ok and item.supplier_ok) else "rejected"


class Ready(State):
    actions = {"complete": "procurement"}

    def complete(self, item, data: dict):
        self.only(data, set())
        item.status = "completed"


class Rejected(State):
    pass


class Expired(State):
    pass


class Completed(State):
    pass


STATES = {
    "draft": Draft,
    "on_review": OnReview,
    "revision": Revision,
    "checks": Checks,
    "ready": Ready,
    "rejected": Rejected,
    "expired": Expired,
    "completed": Completed,
}
