from enum import StrEnum


class Role(StrEnum):
    TENANT = "tenant"
    LANDLORD = "landlord"
    LENDER = "lender"
    CHAMA_ADMIN = "chama_admin"
    CHAMA_MEMBER = "chama_member"
    PLATFORM_ADMIN = "platform_admin"


ALL_ROLES: tuple[str, ...] = tuple(r.value for r in Role)

# Roles a visitor may pick for themselves at registration. Everything else is
# granted by an operator (see app/cli.py).
SELF_SERVICE_ROLES: frozenset[Role] = frozenset({Role.TENANT, Role.LANDLORD, Role.CHAMA_MEMBER})
