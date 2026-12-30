"""
One login, several roles.

A user document has one main `role` and an optional `extra_roles` list. The main
role decides the home page and the badge; access is everything the held roles
allow, together.

Route code keeps asking `user.role == X` / `user.role in [...]`. For a person
with one role `user.role` is the plain UserRole. For a person with extra roles
it is a HeldRoles, which equals every role the person holds, so those checks
pass when ANY held role would pass.

Two things need care when writing a route:
  * A check that NARROWS what a role sees ("Sales only sees own leads") must not
    fire when another held role sees more. Use `user.limited_to(...)`.
  * Compare with a list or tuple, not a set or dict: those look up by hash and
    would only find the main role.
"""
from typing import Any, Dict, Iterable, List, Optional

from fastapi import HTTPException

MAX_EXTRA_ROLES = 5

# These logins are always single-role: outside people, and the two top roles
# whose approval must stay separate from the work they approve.
SINGLE_ROLES = ("super_admin", "general_manager", "client", "vendor", "prospect")


def _value(role: Any) -> str:
    return getattr(role, "value", role)


class HeldRoles:
    """Main role plus extra roles; equal to each one of them."""

    __slots__ = ("all",)

    def __init__(self, main: Any, extras: Iterable[Any]):
        self.all = (_value(main), *(_value(r) for r in extras))

    @property
    def value(self) -> str:
        """The main role, for storing or for code that needs exactly one."""
        return self.all[0]

    def __eq__(self, other: Any) -> bool:
        if isinstance(other, HeldRoles):
            return self.all == other.all
        return _value(other) in self.all

    def __hash__(self) -> int:
        return hash(self.value)

    def __str__(self) -> str:
        return ", ".join(self.all)

    __repr__ = __str__


def clean_extra_roles(main: Any, extras: Optional[Iterable[Any]]) -> List[str]:
    """`extras` without repeats, the main role and single roles. Empty when the main role is a single role."""
    main = _value(main)
    if main in SINGLE_ROLES:
        return []
    kept = dict.fromkeys(_value(r) for r in extras or [])
    return [r for r in kept if r != main and r not in SINGLE_ROLES][:MAX_EXTRA_ROLES]


def check_extra_roles(main: Any, extras: Iterable[Any]) -> List[str]:
    """Extra roles an admin picked, ready to store. 400 when the choice is not allowed."""
    from core.models import UserRole

    main = _value(main)
    picked = [r for r in dict.fromkeys(_value(r) for r in extras) if r != main]
    if not picked:
        return []
    known = {r.value for r in UserRole}
    unknown = [r for r in picked if r not in known]
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown role: {', '.join(map(str, unknown))}")
    single = [r for r in [main, *picked] if r in SINGLE_ROLES]
    if single:
        name = single[0].replace("_", " ").title()
        raise HTTPException(status_code=400, detail=f"{name} cannot be combined with other roles")
    if len(picked) > MAX_EXTRA_ROLES:
        raise HTTPException(status_code=400, detail=f"A person can have up to {MAX_EXTRA_ROLES} extra roles")
    return picked


def roles_of(user_doc: Optional[Dict[str, Any]]) -> Any:
    """What to compare for a raw user document: its role, or a HeldRoles when it
    has extra roles. The document must be loaded with `extra_roles`."""
    doc = user_doc or {}
    main = doc.get("role")
    extras = clean_extra_roles(main, doc.get("extra_roles"))
    return HeldRoles(main, extras) if extras else main


def holding(roles: Any) -> Dict[str, Any]:
    """Mongo filter for users who hold a role (or any of a list), as main or extra role."""
    wanted = {"$in": list(roles)} if isinstance(roles, (list, tuple, set)) else roles
    return {"$or": [{"role": wanted}, {"extra_roles": wanted}]}
