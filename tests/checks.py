"""`check` is a plain function, so it cannot be switched off the way the assert statement can."""


def check(right: object, *shown: object) -> None:
    if not right:
        raise AssertionError(" | ".join(repr(value)[:2000] for value in shown) or "not true")


WRONG = "not what the owner typed"
