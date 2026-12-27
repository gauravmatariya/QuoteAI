"""Shared FastAPI Annotated dependency aliases for API v1 routers."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import Depends
from pymongo.asynchronous.database import AsyncDatabase

from backend.app.core.config import Settings, get_settings
from backend.app.core.security import (
    AuthContext,
    get_auth_context,
    get_db_dependency,
    require_roles,
    require_workspace,
)
from backend.app.models.schemas import Role

DbDep = Annotated[AsyncDatabase[dict[str, Any]], Depends(get_db_dependency)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
AuthCtxDep = Annotated[AuthContext, Depends(get_auth_context)]
WorkspaceCtxDep = Annotated[AuthContext, Depends(require_workspace)]
OwnerCtxDep = Annotated[AuthContext, Depends(require_roles(Role.OWNER))]
OwnerApproverCtxDep = Annotated[AuthContext, Depends(require_roles(Role.OWNER, Role.APPROVER))]
CatalogCtxDep = Annotated[AuthContext, Depends(require_roles(Role.OWNER, Role.CATALOG_MANAGER))]
SalesCtxDep = Annotated[AuthContext, Depends(require_roles(Role.OWNER, Role.SALES_REP))]
AliasCtxDep = Annotated[
    AuthContext, Depends(require_roles(Role.OWNER, Role.SALES_REP, Role.CATALOG_MANAGER))
]
IssueCtxDep = Annotated[
    AuthContext, Depends(require_roles(Role.OWNER, Role.APPROVER, Role.SALES_REP))
]
JobControlCtxDep = Annotated[
    AuthContext, Depends(require_roles(Role.OWNER, Role.SALES_REP, Role.CATALOG_MANAGER))
]
