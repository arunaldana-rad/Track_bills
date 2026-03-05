from django.contrib.auth.models import Group
from django.http import HttpResponseForbidden


ADMIN_GROUP = "Admin"
DATAENTRY_GROUP = "DataEntry"
VIEWER_GROUP = "Viewer"


def in_group(user, group_name: str) -> bool:
    if not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    return user.groups.filter(name=group_name).exists()


def is_admin(user) -> bool:
    return in_group(user, ADMIN_GROUP)


def is_dataentry(user) -> bool:
    # DataEntry users can also be Admin
    return in_group(user, DATAENTRY_GROUP) or is_admin(user)


def is_viewer(user) -> bool:
    # Viewer includes admins too (admins can view)
    return in_group(user, VIEWER_GROUP) or is_dataentry(user)


def forbid_if_no_dataentry(user):
    if not is_dataentry(user):
        return HttpResponseForbidden("You do not have permission to perform this action.")
    return None