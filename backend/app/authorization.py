from hmac import compare_digest
from typing import Annotated

from fastapi import HTTPException, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import Settings

bearer = HTTPBearer(auto_error=False)


def operator_access(settings: Settings):
    def require_operator(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Security(bearer)],
    ) -> None:
        secret = settings.operator_token
        if secret is None or len(secret.get_secret_value()) < 24:
            raise HTTPException(503, "Set a workspace access token of at least 24 characters.")
        if credentials is None or not compare_digest(
            credentials.credentials.encode(), secret.get_secret_value().encode()
        ):
            raise HTTPException(401, "Enter the workspace access token.",
                                headers={"WWW-Authenticate": "Bearer"})

    return require_operator
