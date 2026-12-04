from .base import BaseConfig, env, role_names


class Config(BaseConfig):
    LOG_LEVEL = env("LOG_LEVEL", "DEBUG")
    DB_CONNECTION_STRING = env.str("DATABASE_URL", "sqlite:///./warehouse.db")
    CORS_ORIGINS: list[str] = env.list(
        "CORS_ORIGINS", ["http://localhost:3000", "http://localhost:5173"]
    )
    DOCS_ENABLED = env.bool("DOCS_ENABLED", True)
    # Local runs over plain HTTP, also towards the SigNoz collector
    AUTH_COOKIE_SECURE = env.bool("AUTH_COOKIE_SECURE", False)
    OTEL_EXPORTER_OTLP_INSECURE = env.bool("OTEL_EXPORTER_OTLP_INSECURE", True)
    # The seed's admin logs in with its password alone; set ADMIN to try the
    # second factor (S9.5). The platform console asks it anyway
    AUTH_TWO_FACTOR_REQUIRED_ROLES: list[str] = role_names(
        "AUTH_TWO_FACTOR_REQUIRED_ROLES", []
    )
    # Mailpit (faclab-infra) has no TLS
    SMTP_REQUIRE_TLS = env.bool("SMTP_REQUIRE_TLS", False)
