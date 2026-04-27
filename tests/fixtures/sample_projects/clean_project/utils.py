def slugify(value: str) -> str:
    return value.strip().lower().replace(" ", "-")


def normalize_username(value: str) -> str:
    return value.strip().lower().replace(" ", "_")
