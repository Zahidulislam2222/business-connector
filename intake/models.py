"""Notes from the owner (voice, photos, text), their files, and the work done on them."""

from __future__ import annotations

import uuid
from typing import ClassVar

from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.db.models import Q
from django.utils.timezone import now

from paperwork.models import Own, Synced

# Own business only


class File(Own):
    """Written once and never changed. The content lies encrypted under a random name outside any public folder."""

    class Kind(models.TextChoices):
        VOICE = "voice"
        PHOTO = "photo"
        PDF = "pdf"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    kind = models.CharField(max_length=5, choices=Kind.choices)
    media_type = models.CharField(max_length=40)
    size = models.IntegerField()
    sha256 = models.CharField(max_length=64)
    seconds = models.IntegerField(null=True)
    stored_as = models.CharField(max_length=40, unique=True)
    key_sealed = models.BinaryField()
    created_at = models.DateTimeField(default=now)
    delete_after = models.DateTimeField(null=True)
    gone_at = models.DateTimeField(null=True)

    class Meta:
        indexes: ClassVar = [
            models.Index(fields=["tenant", "delete_after"], name="file_due", condition=Q(gone_at=None))
        ]


class Capture(Synced):
    class State(models.TextChoices):
        UPLOADING = "uploading", "Waiting for its files"
        WORKING = "working", "Being read"
        DRAFTED = "drafted", "A draft is ready"
        KEPT = "kept", "Kept for you"
        PAUSED = "paused", "AI is paused"
        FAILED = "failed", "The draft is not ready"

    state = models.CharField(max_length=10, choices=State.choices)
    text = models.CharField(max_length=8000, default="", blank=True)
    wants_draft = models.BooleanField(default=True)
    recorded_at = models.DateTimeField()
    voice_id = models.UUIDField(null=True)
    photo_ids = ArrayField(models.UUIDField(), default=list)
    customer_id = models.UUIDField(null=True)
    heard = models.CharField(max_length=8000, default="", blank=True)
    problem = models.CharField(max_length=40, default="", blank=True)
    document_id = models.UUIDField(null=True)
    words_gone_at = models.DateTimeField(null=True)  # the voice and the heard text were deleted after their time

    class Meta:
        indexes: ClassVar = [models.Index(fields=["tenant", "change"], name="capture_change")]


class AiUse(Own):
    """Counts and cost for one business and day. No content."""

    day = models.DateField()
    calls = models.IntegerField(default=0)
    seconds = models.IntegerField(default=0)
    microdollars = models.BigIntegerField(default=0)
    drafts = models.IntegerField(default=0)
    wrong = models.IntegerField(default=0)  # "this draft was wrong"

    class Meta:
        constraints: ClassVar = [models.UniqueConstraint(fields=["tenant", "day"], name="one_use_row_a_day")]


# Outside row security: ids, states and money for all businesses together, never content


class Job(models.Model):
    class Kind(models.TextChoices):
        CAPTURE = "capture"
        PDF = "pdf"
        MESSAGE = "message"
        FORGET = "forget"  # delete a file from the disk
        LOG = "log"  # write a line of the removal log

    class State(models.TextChoices):
        WAITING = "waiting"
        RUNNING = "running"
        DONE = "done"
        FAILED = "failed"

    id = models.BigAutoField(primary_key=True)
    tenant_id = models.UUIDField()
    kind = models.CharField(max_length=10, choices=Kind.choices)
    target = models.UUIDField()
    word = models.CharField(max_length=40, default="", blank=True)  # a stored name or a record kind
    state = models.CharField(max_length=10, choices=State.choices, default=State.WAITING)
    tries = models.IntegerField(default=0)
    next_try = models.DateTimeField(default=now)
    started_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(default=now)
    problem = models.CharField(max_length=60, default="", blank=True)

    class Meta:
        indexes: ClassVar = [
            models.Index(fields=["next_try"], name="job_next", condition=Q(state__in=["waiting", "running"]))
        ]
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["tenant_id", "kind", "target", "word"],
                condition=Q(state__in=["waiting", "running"]),
                name="one_unfinished_job",
            )
        ]


class SpendMonth(models.Model):
    month = models.DateField(primary_key=True)  # its first day
    microdollars = models.BigIntegerField(default=0)


class SetAside(models.Model):
    """Money kept for one running call. A call that never reports back counts as spent in full."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    month = models.ForeignKey(SpendMonth, on_delete=models.CASCADE)
    microdollars = models.BigIntegerField()
    ends_at = models.DateTimeField()


class AiSwitch(models.Model):
    """The operator's off switch for all businesses. No row means on."""

    id = models.IntegerField(primary_key=True, default=1)
    on = models.BooleanField(default=True)
    changed_at = models.DateTimeField(default=now)
