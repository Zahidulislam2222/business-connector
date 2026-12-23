"""Sign-in for our own apps, and the way back in for an owner who lost a phone.

These tables are outside row security: sign-in reads them before the business is known. They hold no business
content. Tokens for the apps live here and Claude's live in connector; neither side reads the other's table.
"""

from __future__ import annotations

import uuid
from typing import ClassVar

from django.db import models
from django.utils.timezone import now

from connector.models import Expiring, Tenant, User


class AppRequest(Expiring):
    """One sign-in that an app started. Used once."""

    client = models.CharField(max_length=20)
    params = models.JSONField()
    user = models.ForeignKey(User, on_delete=models.CASCADE, null=True)
    proof_hash = models.BinaryField(null=True)  # set after password and code were typed for this very sign-in


class Device(models.Model):
    """One phone or PC that an owner allowed."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT)
    user = models.ForeignKey(User, on_delete=models.PROTECT)
    client = models.CharField(max_length=20)
    name = models.CharField(max_length=60)  # the device's own words, so never trusted
    platform = models.CharField(max_length=20)
    key_thumbprint = models.CharField(max_length=43)  # every request is signed with this key (RFC 9449)
    approval_key = models.BinaryField(null=True)  # works only after the device's unlock; signs each approval
    created_at = models.DateTimeField(default=now)
    last_used = models.DateTimeField(null=True)
    removed_at = models.DateTimeField(null=True)

    class Meta:
        indexes: ClassVar = [models.Index(fields=["tenant", "-created_at"], name="devices_newest")]


class AppCode(Expiring):
    device = models.ForeignKey(Device, on_delete=models.CASCADE)
    challenge = models.CharField(max_length=128)
    redirect_url = models.CharField(max_length=300)
    used_at = models.DateTimeField(null=True)


class AppToken(Expiring):
    class Kind(models.TextChoices):
        ACCESS = "access"
        REFRESH = "refresh"

    device = models.ForeignKey(Device, on_delete=models.CASCADE)
    kind = models.CharField(max_length=10, choices=Kind.choices)


class RecoveryCode(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    code_hash = models.BinaryField(unique=True)
    used_at = models.DateTimeField(null=True)


class SecondContact(models.Model):
    """Another way to reach the owner that is not on the phone. It can be another person who agreed."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, primary_key=True)
    sealed = models.BinaryField()
    set_at = models.DateTimeField(default=now)
