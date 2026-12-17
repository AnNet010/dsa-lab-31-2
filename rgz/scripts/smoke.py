import json
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

BASE = "http://localhost:8000"


def call(path: str, body: dict | None = None):
    data = None if body is None else json.dumps(body).encode()
    request = Request(
        BASE + path,
        data=data,
        headers={
            "Content-Type": "application/json",
            "X-Role": "initiator",
            "X-Actor": "CI",
        },
    )
    with urlopen(request, timeout=5) as response:
        return response.status, json.load(response)


def main():
    for _ in range(60):
        try:
            if call("/health") == (200, {"status": "ok", "db": "ok"}):
                break
        except (URLError, TimeoutError, ConnectionResetError):
            pass
        time.sleep(2)
    else:
        raise RuntimeError("Health check failed")

    path = "/api/v1/purchase-requests"
    status, item = call(
        path,
        {
            "title": "Monitor",
            "department": "IT",
            "supplier": "Vendor",
            "quantity": 1,
            "amount": 100,
            "justification": "Smoke test",
        },
    )
    assert status == 201 and item["status"] == "draft"
    status, result = call(f"{path}/{item['id']}/actions/submit", {})
    assert status == 200 and result["status"] == "on_review"
    print("Smoke test passed")


if __name__ == "__main__":
    main()
