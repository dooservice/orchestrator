from __future__ import annotations

from dooservice_kernel.errors import ConflictError, ForbiddenError, NotFoundError


class OrganizationNotFoundError(NotFoundError):
    """Also raised for non-members, so membership cannot probe which organizations exist."""

    code = "org_not_found"
    title = "Organization Not Found"

    def __init__(self, org_id: str) -> None:
        super().__init__(f"organization {org_id} does not exist")


class OrgPermissionDeniedError(ForbiddenError):
    code = "org_permission_denied"
    title = "Organization Permission Denied"

    def __init__(self, role: str, minimum: str) -> None:
        super().__init__(f"role '{role}' is below the required '{minimum}' for this operation")


class OrgMemberNotFoundError(NotFoundError):
    code = "org_member_not_found"
    title = "Organization Member Not Found"

    def __init__(self, org_id: str, user_id: str) -> None:
        super().__init__(f"user {user_id} is not a member of organization {org_id}")


class OrgMemberAlreadyExistsError(ConflictError):
    code = "org_member_exists"
    title = "Organization Member Already Exists"

    def __init__(self, email: str) -> None:
        super().__init__(f"{email} is already a member of this organization")


class LastOrgOwnerError(ConflictError):
    code = "last_org_owner"
    title = "Last Organization Owner"

    def __init__(self, org_id: str) -> None:
        super().__init__(f"organization {org_id} would be left without an owner")


class OrgHasResourcesError(ConflictError):
    code = "org_has_resources"
    title = "Organization Still In Use"

    def __init__(self, org_id: str) -> None:
        super().__init__(f"organization {org_id} still owns projects or dedicated agents; move or delete them first")


class PersonalOrgError(ConflictError):
    """A personal organization always has exactly one member and cannot be shared or deleted."""

    code = "personal_org"
    title = "Personal Organization"

    def __init__(self, org_id: str) -> None:
        super().__init__(f"organization {org_id} is personal and does not accept members or deletion")


class RoleReachesEverythingError(ConflictError):
    code = "role_reaches_everything"
    title = "Role Reaches Everything"

    def __init__(self, role: str) -> None:
        super().__init__(f"a {role} reaches every project in the organization; there is nothing to choose")


class OwnRoleError(ConflictError):
    code = "own_role"
    title = "Own Role"

    def __init__(self) -> None:
        super().__init__("a member cannot change their own role")


class InvitationNotFoundError(NotFoundError):
    """Also raised for a token that matches nothing, so a guess learns nothing."""

    code = "invitation_not_found"
    title = "Invitation Not Found"

    def __init__(self) -> None:
        super().__init__("no invitation matches")


class InvitationExpiredError(ConflictError):
    code = "invitation_expired"
    title = "Invitation Expired"

    def __init__(self) -> None:
        super().__init__("the invitation expired; ask for it to be sent again")


class InvitationUsedError(ConflictError):
    code = "invitation_used"
    title = "Invitation Already Used"

    def __init__(self) -> None:
        super().__init__("the invitation was already accepted")


class InvitationRevokedError(ConflictError):
    code = "invitation_revoked"
    title = "Invitation Revoked"

    def __init__(self) -> None:
        super().__init__("the invitation was withdrawn")


class InvitationWrongAccountError(ForbiddenError):
    """The invitation names one address and the session belongs to another."""

    code = "invitation_wrong_account"
    title = "Invitation For Another Account"

    def __init__(self) -> None:
        super().__init__("the invitation was sent to another email address; sign in with that one")
