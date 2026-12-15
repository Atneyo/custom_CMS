from .dev import *
import environ


env = environ.Env()

test_database = DATABASES["default"]
test_database["USER"] = env("DB_TEST_USER", default="root")
test_database["PASSWORD"] = env(
    "DB_TEST_PASSWORD",
    default=env("DB_ROOT_PASSWORD", default=""),
)
test_database.setdefault("TEST", {})
test_database["TEST"]["NAME"] = env(
    "DB_TEST_NAME",
    default=f"{test_database['NAME']}_test",
)
test_database["TEST"]["CHARSET"] = "utf8mb4"
