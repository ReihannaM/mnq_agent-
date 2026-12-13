"""Settings. Credentials come from environment variables only, never from files in the repo."""

from __future__ import annotations

import os
from dataclasses import dataclass

REQUIRED_ENV = (
    "TRADOVATE_NAME",
    "TRADOVATE_PASSWORD",
    "TRADOVATE_APP_ID",
    "TRADOVATE_APP_VERSION",
    "TRADOVATE_CID",
    "TRADOVATE_SEC",
)


@dataclass(frozen=True)
class Credentials:
    name: str
    password: str
    app_id: str
    app_version: str
    cid: str
    sec: str

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "Credentials":
        env = dict(os.environ if env is None else env)
        missing = [k for k in REQUIRED_ENV if not env.get(k)]
        if missing:
            raise RuntimeError(f"missing environment variables: {', '.join(missing)}")
        return cls(
            name=env["TRADOVATE_NAME"],
            password=env["TRADOVATE_PASSWORD"],
            app_id=env["TRADOVATE_APP_ID"],
            app_version=env["TRADOVATE_APP_VERSION"],
            cid=env["TRADOVATE_CID"],
            sec=env["TRADOVATE_SEC"],
        )

    def __repr__(self) -> str:  # keep secrets out of logs and tracebacks
        return f"Credentials(name={self.name!r}, password=***, sec=***)"
