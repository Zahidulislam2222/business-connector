"""Tables. The ones marked "own business only" are also protected by row security in Postgres (migration 0002)."""

from __future__ import annotations

import uuid
from typing import ClassVar

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils.crypto import salted_hmac
from django.utils.timezone import now


class Tenant(models.Model):
    """One business."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    name = models.CharField(max_length=120)
    timezone = models.CharField(max_length=64)
    created_at = models.DateTimeField(default=now)


class UserManager(BaseUserManager["User"]):
    def get_by_natural_key(self, username: str | None) -> User:
        return self.get(email=username)


class User(AbstractBaseUser):
    """An owner. Signs in with email, password and authenticator code."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT)
    email = models.CharField(max_length=254, unique=True)
    totp_sealed = models.BinaryField(null=True)
    totp_last_step = models.BigIntegerField(default=0)
    failed_logins = models.IntegerField(default=0)
    locked_until = models.DateTimeField(null=True)
    created_at = models.DateTimeField(default=now)
    session_epoch = models.IntegerField(default=0, db_default=0)  # raising it ends every web session of this owner

    USERNAME_FIELD = "email"
    objects: ClassVar[UserManager] = UserManager()

    def get_session_auth_hash(self) -> str:
        """Django compares this value on every page. At 0 it is Django's own, so older sessions stay valid."""
        own = super().get_session_auth_hash()
        if not self.session_epoch:
            return own
        text = f"{own}:{self.session_epoch}"
        return salted_hmac("connector.session_epoch", text, algorithm="sha256").hexdigest()

    class Meta:
        constraints: ClassVar = [models.CheckConstraint(condition=Q(email=Lower("email")), name="email_is_lower")]


class Expiring(models.Model):
    """Found by the hash of a secret, so a copy of the table does not give the secret away."""

    token_hash = models.BinaryField(primary_key=True)
    expires_at = models.DateTimeField(db_index=True)

    class Meta:
        abstract = True


class Invite(Expiring):
    user = models.ForeignKey(User, on_delete=models.PROTECT)
    totp_sealed = models.BinaryField()
    used_at = models.DateTimeField(null=True)


class ClaudeClient(models.Model):
    client_id = models.CharField(max_length=200, primary_key=True)
    sealed = models.BinaryField()
    created_at = models.DateTimeField(default=now)
    last_used = models.DateTimeField(default=now)


class ClaudeRequest(Expiring):
    """Claude asks for access; waits for the owner's decision."""

    client = models.ForeignKey(ClaudeClient, on_delete=models.CASCADE)
    params = models.JSONField()


class Grant(models.Model):
    """The owner's permission for one Claude connection."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT)
    user = models.ForeignKey(User, on_delete=models.PROTECT)
    client = models.ForeignKey(ClaudeClient, on_delete=models.PROTECT)
    client_name = models.CharField(max_length=80)
    scopes = ArrayField(models.CharField(max_length=40))
    created_at = models.DateTimeField(default=now)
    last_used = models.DateTimeField(null=True)
    revoked_at = models.DateTimeField(null=True)


class ClaudeCode(Expiring):
    grant = models.ForeignKey(Grant, on_delete=models.PROTECT)
    data = models.JSONField()
    used_at = models.DateTimeField(null=True)


class ClaudeToken(Expiring):
    class Kind(models.TextChoices):
        ACCESS = "access"
        REFRESH = "refresh"

    grant = models.ForeignKey(Grant, on_delete=models.PROTECT)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    scopes = ArrayField(models.CharField(max_length=40))
    resource = models.CharField(max_length=300)
    used_at = models.DateTimeField(null=True)


class ConnectState(Expiring):
    """One attempt to connect a tool, tied to the owner who started it."""

    user = models.ForeignKey(User, on_delete=models.CASCADE)
    session_hash = models.BinaryField()
    provider = models.CharField(max_length=10)
    verifier = models.CharField(max_length=100)


# Own business only


class Connection(models.Model):
    class Status(models.TextChoices):
        CONNECTED = "connected"
        NEEDS_RECONNECT = "needs_reconnect"

    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT)
    provider = models.CharField(max_length=10)
    status = models.CharField(max_length=20, choices=Status.choices)
    sealed = models.BinaryField()
    label = models.CharField(max_length=100)
    connected_at = models.DateTimeField(default=now)

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["tenant", "provider"], name="one_connection_each"),
            models.CheckConstraint(
                condition=Q(provider__in=["hubspot", "google", "stripe"]), name="known_provider"
            ),
        ]


class BookingCalendar(models.Model):
    """Not a secret: lets a reconnected Google account keep using the same booking calendar."""

    tenant = models.OneToOneField(Tenant, on_delete=models.PROTECT, primary_key=True)
    calendar_id = models.CharField(max_length=300)


class Action(models.Model):
    """One exact change that Claude asked for. The database refuses to edit it after it is stored."""

    class Kind(models.TextChoices):
        BOOKING = "booking", "Add a booking"
        CANCEL_BOOKING = "cancel_booking", "Cancel a booking"
        NEW_CUSTOMER = "new_customer", "Add a customer"
        QUOTE_DRAFT = "quote_draft", "Make a quote draft"

    class State(models.TextChoices):
        WAITING = "waiting", "Waiting for the owner"
        SENDING = "sending", "Being done now"
        DONE = "done", "Done"
        FAILED = "failed", "Not done"
        UNSURE = "unsure", "Not sure yet"
        REFUSED = "refused", "Refused by the owner"
        EXPIRED = "expired", "Expired without approval"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT)
    kind = models.CharField(max_length=20, choices=Kind.choices)
    payload = models.JSONField()
    payload_hash = models.CharField(max_length=64)
    state = models.CharField(max_length=10, choices=State.choices, default=State.WAITING)
    requested_by = models.ForeignKey(Grant, on_delete=models.PROTECT)
    created_at = models.DateTimeField(default=now)
    expires_at = models.DateTimeField()
    decided_at = models.DateTimeField(null=True)
    decided_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True)
    finished_at = models.DateTimeField(null=True)
    message = models.CharField(max_length=300, default="")
    receipt = models.CharField(max_length=300, default="")

    class Meta:
        indexes: ClassVar = [
            models.Index(fields=["tenant", "-created_at"], name="actions_newest"),
            models.Index(
                fields=["tenant", "state"], name="actions_open", condition=Q(state__in=["sending", "unsure"])
            ),
        ]
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["tenant", "payload_hash"], condition=Q(state="waiting"), name="one_waiting_copy"
            ),
            models.CheckConstraint(
                condition=Q(state__in=["waiting", "expired"]) | Q(decided_by__isnull=False),
                name="decided_by_someone",
            ),
        ]


class Activity(models.Model):
    """The owner's list. The app's database account can add lines but not change or remove them."""

    class Actor(models.TextChoices):
        CLAUDE = "claude", "Claude"
        AI = "ai", "AI"
        OWNER = "owner", "You"
        SYSTEM = "system", "System"

    id = models.BigAutoField(primary_key=True)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT)
    at = models.DateTimeField(default=now)
    actor = models.CharField(max_length=10, choices=Actor.choices)
    action = models.CharField(max_length=100)
    outcome = models.CharField(max_length=20)
    detail = models.JSONField(default=dict)

    class Meta:
        indexes: ClassVar = [models.Index(fields=["tenant", "-id"], name="activity_newest")]
