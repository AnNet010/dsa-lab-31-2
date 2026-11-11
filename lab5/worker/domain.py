from decimal import Decimal, ROUND_FLOOR


def calculate_purchase(amount: Decimal) -> int:
    return int((amount * Decimal("0.05")).to_integral_value(rounding=ROUND_FLOOR))


def check_reject_reason(
    operation: dict,
    purchase: dict | None,
    existing_return: dict | None,
    balance: int,
) -> str | None:
    op_type = operation["type"]

    if op_type == "purchase":
        if purchase is not None:
            return "duplicate_purchase"
        return None

    if op_type == "return":
        if purchase is None:
            return "purchase_not_found"
        if purchase["customer_id"] != operation["customer_id"]:
            return "customer_mismatch"
        if existing_return is not None:
            return "already_returned"
        return None

    if op_type == "redeem":
        if Decimal(operation["points"]) > Decimal(operation["amount"]) * Decimal("0.30"):
            return "limit_exceeded"
        if operation["points"] > balance:
            return "insufficient_balance"
        return None

    return None


def apply_operation(
    operation: dict,
    purchase: dict | None,
    balance: int,
) -> tuple[int, int]:
    op_type = operation["type"]

    if op_type == "purchase":
        delta = calculate_purchase(Decimal(operation["amount"]))
        return delta, balance + delta

    if op_type == "return":
        delta = -purchase["points_delta"]
        return delta, balance + delta

    if op_type == "redeem":
        delta = -operation["points"]
        return delta, balance + delta

    raise ValueError(f"unknown operation type: {op_type}")