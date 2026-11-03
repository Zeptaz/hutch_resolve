from __future__ import annotations

import os
import json
import re
from dataclasses import dataclass
from urllib.parse import urlsplit
from uuid import UUID

from backend.resolve.providers.hubspot import HubSpotConfig


@dataclass(frozen=True, slots=True)
class DemoIdentity:
    credential_sha256: str
    role: str
    principal_id: str
    sandbox_id: str
    account_id: str | None = None


@dataclass(frozen=True, slots=True)
class Settings:
    database_url: str
    app_origins: frozenset[str]
    app_secret_key: bytes
    cookie_secure: bool
    session_minutes: int
    demo_identities: dict[str, DemoIdentity]
    sandbox_database_url: str | None = None
    voice_base_url: str | None = None
    voice_hmac_secret: bytes | None = None
    trusted_proxy_ips: frozenset[str] = frozenset()
    auth_guest_limit: int = 30
    auth_login_ip_limit: int = 30
    auth_login_identity_limit: int = 10
    voice_grant_encryption_key: bytes | None = None
    crm_provider: str = "mock"
    hubspot: HubSpotConfig | None = None
    package_activation_enabled: bool = False
    # Seeded one-shot faults (missing snapshots, lost responses...) are test controls. They stay off
    # unless explicitly enabled, so a demo or hosted run never degrades a customer's first answers.
    sandbox_faults_enabled: bool = False
    # Retail hotline pilot (phone calls through the telephony gateway).
    retail_enabled: bool = False
    retail_provider: str = "mock"
    retail_sandbox_id: str = "00000000-0000-0000-0000-000000000001"
    retail_secret: bytes | None = None
    retail_hotline_numbers: frozenset[str] = frozenset()
    retail_default_language: str = "en"

    @classmethod
    def from_environment(cls) -> Settings:
        database_url = os.getenv("DATABASE_URL", "").strip()
        if not database_url:
            raise RuntimeError("DATABASE_URL must be configured")
        if not database_url.startswith("postgresql+psycopg://"):
            raise RuntimeError("DATABASE_URL must use the psycopg PostgreSQL driver")
        sandbox_database_url = os.getenv("SANDBOX_DATABASE_URL", "").strip() or None
        if sandbox_database_url and not sandbox_database_url.startswith("postgresql+psycopg://"):
            raise RuntimeError("SANDBOX_DATABASE_URL must use the psycopg PostgreSQL driver")
        voice_base_url = os.getenv("VOICE_BASE_URL", "http://localhost:8088").strip().rstrip("/") or None
        if voice_base_url:
            parts = urlsplit(voice_base_url)
            try:
                port = parts.port
            except ValueError as exc:
                raise RuntimeError("VOICE_BASE_URL has an invalid port") from exc
            if (parts.scheme not in {"http", "https"} or not parts.hostname or parts.path
                    or parts.query or parts.fragment or parts.username or parts.password or port == 0):
                raise RuntimeError("VOICE_BASE_URL must be an absolute HTTP(S) origin without path, credentials, query or fragment")
            if parts.scheme == "http" and parts.hostname not in {"localhost", "127.0.0.1", "::1"}:
                raise RuntimeError("VOICE_BASE_URL must use HTTPS outside local development")
        voice_secret_text = os.getenv("VOICE_HMAC_SECRET", "")
        voice_hmac_secret = voice_secret_text.encode("utf-8") if voice_secret_text else None
        if voice_hmac_secret is not None and len(voice_hmac_secret) < 32:
            raise RuntimeError("VOICE_HMAC_SECRET must contain at least 32 bytes")
        grant_key_text = os.getenv("VOICE_GRANT_ENCRYPTION_KEY", "")
        voice_grant_encryption_key = grant_key_text.encode("utf-8") if grant_key_text else None
        if voice_grant_encryption_key is not None and len(voice_grant_encryption_key) != 32:
            raise RuntimeError("VOICE_GRANT_ENCRYPTION_KEY must contain exactly 32 bytes")
        package_flag = os.getenv("RESOLVE_PACKAGE_ACTIVATION_ENABLED", "false").strip().lower()
        if package_flag not in {"true", "false"}:
            raise RuntimeError("RESOLVE_PACKAGE_ACTIVATION_ENABLED must be true or false")
        import ipaddress
        try:
            trusted_proxy_ips = frozenset(
                ipaddress.ip_address(value.strip()).compressed
                for value in os.getenv("TRUSTED_PROXY_IPS", "").split(",")
                if value.strip()
            )
        except ValueError as exc:
            raise RuntimeError("TRUSTED_PROXY_IPS must contain comma-separated IP addresses") from exc
        limits: dict[str, int] = {}
        for name, default in (("AUTH_GUEST_LIMIT", 30), ("AUTH_LOGIN_IP_LIMIT", 30), ("AUTH_LOGIN_IDENTITY_LIMIT", 10)):
            try:
                value = int(os.getenv(name, str(default)))
            except ValueError as exc:
                raise RuntimeError(f"{name} must be a positive integer") from exc
            if not 1 <= value <= 10000:
                raise RuntimeError(f"{name} must be between 1 and 10000")
            limits[name] = value
        origins = frozenset(
            value.strip().rstrip("/")
            for value in os.getenv("APP_ORIGINS", "http://localhost:5173").split(",")
            if value.strip()
        )
        secret = os.getenv("APP_SECRET_KEY", "").encode("utf-8")
        if len(secret) < 32 or secret.lower().startswith((b"replace-with", b"change-me", b"local-only")):
            raise RuntimeError("APP_SECRET_KEY must contain at least 32 bytes")
        if not origins:
            raise RuntimeError("APP_ORIGINS must contain at least one exact origin")
        secure_setting = os.getenv("APP_COOKIE_SECURE", "false").strip().lower()
        if secure_setting not in {"true", "false"}:
            raise RuntimeError("APP_COOKIE_SECURE must be true or false")
        # Secure cookies are mandatory for any non-local deployment. Keep
        # plain HTTP cookies available only for localhost development.
        local_http_origins = True
        for origin in origins:
            parts = urlsplit(origin)
            if (parts.scheme != "http" or parts.hostname not in {"localhost", "127.0.0.1", "::1"}
                    or parts.path or parts.query or parts.fragment or parts.username or parts.password):
                local_http_origins = False
                break
        if not local_http_origins and secure_setting != "true":
            raise RuntimeError("APP_COOKIE_SECURE=true is required outside localhost HTTP development")
        raw_identities = os.getenv("DEMO_IDENTITIES_JSON", "{}").strip()
        try:
            parsed = json.loads(raw_identities)
        except json.JSONDecodeError as exc:
            raise RuntimeError("DEMO_IDENTITIES_JSON must be valid JSON") from exc
        if not isinstance(parsed, dict):
            raise RuntimeError("DEMO_IDENTITIES_JSON must be an object")
        identities: dict[str, DemoIdentity] = {}
        for name, value in parsed.items():
            if not isinstance(name, str) or not isinstance(value, dict):
                raise RuntimeError("Each demo identity must be a named object")
            digest = value.get("credential_sha256", "")
            role = value.get("role")
            sandbox_id = value.get("sandbox_id")
            account_id = value.get("account_id")
            principal_id = value.get("principal_id", name)
            if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
                raise RuntimeError(f"Demo identity {name!r} needs a SHA-256 credential hash")
            if role not in {"CUSTOMER", "AGENT"}:
                raise RuntimeError(f"Demo identity {name!r} role must be CUSTOMER or AGENT")
            if not isinstance(sandbox_id, str) or not sandbox_id:
                raise RuntimeError(f"Demo identity {name!r} needs a sandbox_id")
            if role == "CUSTOMER" and (not isinstance(account_id, str) or not account_id):
                raise RuntimeError(f"Customer demo identity {name!r} needs an account_id")
            if role == "AGENT" and account_id is not None:
                raise RuntimeError(f"Agent demo identity {name!r} cannot have an account_id")
            try:
                UUID(sandbox_id)
                if account_id is not None:
                    UUID(account_id)
            except (ValueError, TypeError) as exc:
                raise RuntimeError(f"Demo identity {name!r} has an invalid sandbox/account UUID") from exc
            identities[name] = DemoIdentity(
                credential_sha256=digest.lower(),
                role=role,
                principal_id=str(principal_id),
                sandbox_id=sandbox_id,
                account_id=account_id,
            )
        faults_flag = os.getenv("SANDBOX_FAULTS_ENABLED", "false").strip().lower()
        if faults_flag not in {"true", "false"}:
            raise RuntimeError("SANDBOX_FAULTS_ENABLED must be true or false")
        crm_provider = os.getenv("CRM_PROVIDER", "mock").strip().lower() or "mock"
        if crm_provider not in {"mock", "hubspot"}:
            raise RuntimeError("CRM_PROVIDER must be mock or hubspot")
        hubspot = HubSpotConfig.from_environment() if crm_provider == "hubspot" else None
        retail_flag = os.getenv("RESOLVE_RETAIL_ENABLED", "false").strip().lower()
        if retail_flag not in {"true", "false"}:
            raise RuntimeError("RESOLVE_RETAIL_ENABLED must be true or false")
        retail_provider = os.getenv("RETAIL_PROVIDER", "mock").strip().lower() or "mock"
        if retail_provider not in {"mock", "http"}:
            raise RuntimeError("RETAIL_PROVIDER must be mock or http")
        retail_secret_text = os.getenv("RETAIL_SECRET_KEY", "")
        retail_secret = retail_secret_text.encode("utf-8") if retail_secret_text else None
        if retail_flag == "true" and (retail_secret is None or len(retail_secret) != 32):
            raise RuntimeError("RETAIL_SECRET_KEY must contain exactly 32 bytes when the retail hotline is enabled")
        retail_sandbox_id = os.getenv("RETAIL_SANDBOX_ID", "00000000-0000-0000-0000-000000000001").strip()
        try:
            UUID(retail_sandbox_id)
        except ValueError as exc:
            raise RuntimeError("RETAIL_SANDBOX_ID must be a UUID") from exc
        retail_numbers = frozenset(v.strip() for v in os.getenv("RETAIL_HOTLINE_NUMBERS", "").split(",") if v.strip())
        retail_language = os.getenv("RETAIL_DEFAULT_LANGUAGE", "en").strip().lower()
        if retail_language not in {"en", "si", "ta"}:
            raise RuntimeError("RETAIL_DEFAULT_LANGUAGE must be en, si or ta")
        return cls(
            database_url=database_url,
            app_origins=origins,
            app_secret_key=secret,
            cookie_secure=secure_setting == "true",
            session_minutes=30,
            demo_identities=identities,
            sandbox_database_url=sandbox_database_url,
            voice_base_url=voice_base_url,
            voice_hmac_secret=voice_hmac_secret,
            trusted_proxy_ips=trusted_proxy_ips,
            auth_guest_limit=limits["AUTH_GUEST_LIMIT"],
            auth_login_ip_limit=limits["AUTH_LOGIN_IP_LIMIT"],
            auth_login_identity_limit=limits["AUTH_LOGIN_IDENTITY_LIMIT"],
            voice_grant_encryption_key=voice_grant_encryption_key,
            crm_provider=crm_provider,
            hubspot=hubspot,
            package_activation_enabled=package_flag == "true",
            sandbox_faults_enabled=faults_flag == "true",
            retail_enabled=retail_flag == "true",
            retail_provider=retail_provider,
            retail_sandbox_id=retail_sandbox_id,
            retail_secret=retail_secret,
            retail_hotline_numbers=retail_numbers,
            retail_default_language=retail_language,
        )
