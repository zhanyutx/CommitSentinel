from typing import Any


def build_profile(user: dict[str, Any] | None) -> dict[str, str]:
    email = user["email"].strip().lower()
    return {"email": email}
