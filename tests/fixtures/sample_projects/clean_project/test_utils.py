from utils import normalize_username
from utils import slugify


def test_slugify():
    assert slugify("Hello World") == "hello-world"


def test_normalize_username():
    assert normalize_username(" Alice Smith ") == "alice_smith"
