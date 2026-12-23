"""The business's own records. Every table here holds business content and has row security (migration 0002)."""

from __future__ import annotations

import uuid
from typing import ClassVar

from django.db import models
from django.db.models import Q
from django.utils.timezone import now

from connector.models import Tenant, User


class Own(models.Model):
    """A row of one business."""

    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT)

    class Meta:
        abstract = True


class Synced(Own):
    """A record that devices keep a copy of. The device makes the id, so sending it twice is safe."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    version = models.IntegerField(default=1)
    change = models.BigIntegerField()
    created_at = models.DateTimeField(default=now)
    updated_at = models.DateTimeField(default=now)
    removed_at = models.DateTimeField(null=True)

    class Meta:
        abstract = True


class SyncState(models.Model):
    """One counter for each business. A restore raises the generation, and every device loads all again."""

    tenant = models.OneToOneField(Tenant, on_delete=models.PROTECT, primary_key=True)
    counter = models.BigIntegerField(default=0)
    generation = models.IntegerField(default=1)
    oldest_cursor = models.BigIntegerField(default=0)  # removal marks up to here are purged
    restored_counter = models.BigIntegerField(null=True)  # the counter of the backup that was restored
    checks_open = models.BooleanField(default=False)


class Profile(Synced):
    class Source(models.TextChoices):
        OWN = "own", "This service's own list"
        HUBSPOT = "hubspot", "HubSpot"

    legal_name = models.CharField(max_length=120, default="", blank=True)
    trading_name = models.CharField(max_length=120, default="", blank=True)
    address = models.CharField(max_length=500, default="", blank=True)
    legal_address = models.CharField(max_length=500, default="", blank=True)
    email = models.CharField(max_length=254, default="", blank=True)
    phone = models.CharField(max_length=40, default="", blank=True)
    tax_label = models.CharField(max_length=20, default="VAT")
    tax_number = models.CharField(max_length=40, default="", blank=True)
    currency = models.CharField(max_length=3, default="GBP")
    prices_include_tax = models.BooleanField(default=False)
    payment_words = models.CharField(max_length=1000, default="", blank=True)
    terms = models.CharField(max_length=4000, default="", blank=True)
    sign_off = models.CharField(max_length=200, default="", blank=True)
    quote_valid_days = models.IntegerField(default=30)
    invoice_due_days = models.IntegerField(default=14)
    remind_quote_days = models.IntegerField(default=5)
    remind_invoice_days = models.IntegerField(default=1)
    messages = models.JSONField(default=dict)  # the owner's own words for each kind of message
    customer_source = models.CharField(max_length=10, choices=Source.choices, default=Source.HUBSPOT)
    ai_agreed_at = models.DateTimeField(null=True)
    ai_on = models.BooleanField(default=False)
    details_changed = models.BooleanField(default=False)  # payment words, tax number or legal name; owner confirms

    class Meta:
        constraints: ClassVar = [models.UniqueConstraint(fields=["tenant"], name="one_profile_each")]


class Customer(Synced):
    name = models.CharField(max_length=120)
    company = models.CharField(max_length=120, default="", blank=True)
    email = models.CharField(max_length=254, default="", blank=True)
    phone = models.CharField(max_length=40, default="", blank=True)
    address = models.CharField(max_length=500, default="", blank=True)
    notes = models.CharField(max_length=4000, default="", blank=True)
    hubspot_id = models.CharField(max_length=20, default="", blank=True)

    class Meta:
        indexes: ClassVar = [models.Index(fields=["tenant", "change"], name="customer_change")]


class TaxRate(Synced):
    name = models.CharField(max_length=40)
    percent = models.DecimalField(max_digits=6, decimal_places=3)

    class Meta:
        indexes: ClassVar = [models.Index(fields=["tenant", "change"], name="taxrate_change")]
        constraints: ClassVar = [
            models.CheckConstraint(condition=Q(percent__gte=0, percent__lte=100), name="percent_makes_sense")
        ]


class PriceItem(Synced):
    name = models.CharField(max_length=120)
    unit = models.CharField(max_length=20, default="each")
    price = models.BigIntegerField()  # in the smallest unit, such as pence
    tax_rate = models.ForeignKey(TaxRate, on_delete=models.PROTECT, null=True)
    also_called = models.CharField(max_length=300, default="", blank=True)

    class Meta:
        indexes: ClassVar = [models.Index(fields=["tenant", "change"], name="priceitem_change")]
        constraints: ClassVar = [models.CheckConstraint(condition=Q(price__gte=0), name="price_not_negative")]


class Document(Synced):
    """A quote, an invoice or a credit note. After it is issued the database refuses to edit it."""

    class Kind(models.TextChoices):
        QUOTE = "quote", "Quote"
        INVOICE = "invoice", "Invoice"
        CREDIT_NOTE = "credit_note", "Credit note"

    class State(models.TextChoices):
        DRAFT = "draft", "Draft"
        ISSUED = "issued", "Issued"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"
        INVOICED = "invoiced", "Invoiced"
        PAID = "paid", "Paid"
        CREDITED = "credited", "Credited"

    class Maker(models.TextChoices):
        OWNER = "owner", "You"
        AI = "ai", "AI"
        CLAUDE = "claude", "Claude"

    kind = models.CharField(max_length=12, choices=Kind.choices)
    state = models.CharField(max_length=10, choices=State.choices, default=State.DRAFT)
    made_by = models.CharField(max_length=10, choices=Maker.choices, default=Maker.OWNER)
    customer_id = models.UUIDField(null=True)  # the customer may be removed later; the issued copy stays
    about = models.CharField(max_length=300, default="", blank=True)
    notes = models.CharField(max_length=2000, default="", blank=True)
    days = models.IntegerField()  # a quote is valid, or an invoice is due, this many days after issue
    supply_on = models.DateField(null=True)
    reason = models.CharField(max_length=300, default="", blank=True)
    currency = models.CharField(max_length=3)
    prices_include_tax = models.BooleanField(default=False)
    net = models.BigIntegerField(default=0)
    tax = models.BigIntegerField(default=0)
    total = models.BigIntegerField(default=0)
    from_quote = models.ForeignKey("self", on_delete=models.PROTECT, null=True, related_name="invoices")
    lost_quote_id = models.UUIDField(null=True)  # after a restore: the quote of this invoice, not here (yet)
    corrects = models.ForeignKey("self", on_delete=models.PROTECT, null=True, related_name="credit_notes")
    capture_id = models.UUIDField(null=True)
    heard = models.JSONField(null=True)  # what the AI understood; shown while it is a draft
    suggestion = models.JSONField(null=True)  # an AI result that came after the owner wrote the quote by hand

    # Set once, when it is issued
    sequence = models.IntegerField(null=True)
    number = models.CharField(max_length=30, null=True)
    issued_at = models.DateTimeField(null=True)
    issued_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True)
    issued_on = models.DateField(null=True)
    due_on = models.DateField(null=True)  # for a quote: valid until
    customer_copy = models.JSONField(null=True)
    business_copy = models.JSONField(null=True)
    fingerprint = models.CharField(max_length=64, default="", blank=True)
    paper_version = models.IntegerField(default=1)
    recovered = models.BooleanField(default=False)

    # May still change after issue
    pdf_id = models.UUIDField(null=True)
    chased_on = models.DateField(null=True)

    class Meta:
        indexes: ClassVar = [
            models.Index(fields=["tenant", "change"], name="document_change"),
            models.Index(fields=["tenant", "kind", "state", "due_on"], name="document_open"),
        ]
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["tenant", "kind", "sequence"], name="number_used_once"),
            models.UniqueConstraint(fields=["tenant", "kind", "number"], name="number_text_used_once"),
            models.UniqueConstraint(
                fields=["from_quote"], condition=Q(removed_at=None, kind="invoice"), name="one_invoice_for_a_quote"
            ),
            models.UniqueConstraint(
                fields=["corrects"], condition=Q(removed_at=None), name="one_credit_note_for_an_invoice"
            ),
            models.UniqueConstraint(
                fields=["tenant", "capture_id"], condition=Q(removed_at=None), name="one_draft_for_a_note"
            ),
            models.CheckConstraint(condition=Q(net__gte=0, tax__gte=0, total__gte=0), name="sums_not_negative"),
            models.CheckConstraint(
                condition=Q(state="draft", number=None, issued_at=None)
                | Q(
                    ~Q(state="draft"),
                    number__isnull=False,
                    sequence__isnull=False,
                    issued_at__isnull=False,
                    issued_by__isnull=False,
                ),
                name="issued_has_a_number",
            ),
            models.CheckConstraint(
                condition=~Q(kind="credit_note") | Q(corrects__isnull=False), name="credit_note_names_its_invoice"
            ),
        ]


class DocumentLine(Own):
    class PriceFrom(models.TextChoices):
        LIST = "list", "From the price list"
        TYPED = "typed", "Typed by the owner"
        NONE = "none", "Needs a price"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    document = models.ForeignKey(Document, on_delete=models.PROTECT, related_name="lines")
    position = models.IntegerField()
    item_id = models.UUIDField(null=True)  # the item may be removed later; the line keeps its own copy
    name = models.CharField(max_length=300)
    unit = models.CharField(max_length=20, default="", blank=True)
    quantity = models.DecimalField(max_digits=9, decimal_places=3)
    price = models.BigIntegerField(null=True)
    price_from = models.CharField(max_length=5, choices=PriceFrom.choices)
    tax_rate_id = models.UUIDField(null=True)
    tax_name = models.CharField(max_length=40, default="", blank=True)
    tax_percent = models.DecimalField(max_digits=6, decimal_places=3, null=True)
    net = models.BigIntegerField(null=True)

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["document", "position"], name="line_order", deferrable=models.Deferrable.DEFERRED
            ),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="quantity_above_zero"),
            models.CheckConstraint(condition=Q(price=None) | Q(price__gte=0), name="line_price_not_negative"),
            models.CheckConstraint(
                condition=Q(price_from="none", price=None) | (~Q(price_from="none") & Q(price__isnull=False)),
                name="price_has_a_source",
            ),
        ]


class NumberCounter(Own):
    kind = models.CharField(max_length=12, choices=Document.Kind.choices)
    prefix = models.CharField(max_length=10)
    next = models.IntegerField(default=1)
    confirmed = models.BooleanField(default=True)  # false after a restore, until the owner confirms the numbers

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["tenant", "kind"], name="one_counter_each"),
            models.CheckConstraint(condition=Q(next__gte=1), name="counter_starts_at_one"),
        ]


class Message(Synced):
    """Words the owner may send from their own phone or PC. This service sends nothing."""

    class Purpose(models.TextChoices):
        SEND_QUOTE = "send_quote", "Send a quote"
        SEND_INVOICE = "send_invoice", "Send an invoice"
        CHASE_QUOTE = "chase_quote", "Ask about a quote"
        CHASE_INVOICE = "chase_invoice", "Remind of an invoice"

    class State(models.TextChoices):
        WRITING = "writing", "Being written"
        READY = "ready", "Ready"
        SHARED = "shared", "Shared by you"

    document = models.ForeignKey(Document, on_delete=models.PROTECT)
    purpose = models.CharField(max_length=15, choices=Purpose.choices)
    state = models.CharField(max_length=10, choices=State.choices, default=State.READY)
    text = models.CharField(max_length=2000, default="", blank=True)
    made_by = models.CharField(max_length=10, default="template")  # template or ai
    tone = models.CharField(max_length=20, default="friendly")

    class Meta:
        indexes: ClassVar = [models.Index(fields=["tenant", "change"], name="message_change")]


class CommandKey(Own):
    """The first answer to a command, so that a repeat gets the same answer and does nothing."""

    key = models.UUIDField()
    body_hash = models.BinaryField()
    status = models.IntegerField()
    answer = models.JSONField()
    at = models.DateTimeField(default=now)

    class Meta:
        constraints: ClassVar = [models.UniqueConstraint(fields=["tenant", "key"], name="command_runs_once")]


class PurgedId(Own):
    """The bare id of a record that is gone, so that a device which was away cannot bring it back."""

    record = models.UUIDField()
    at = models.DateTimeField(default=now)

    class Meta:
        constraints: ClassVar = [models.UniqueConstraint(fields=["tenant", "record"], name="purged_once")]


class RestoreCheck(Own):
    """After a restore: a mark or an edit that a device still holds and the server lost. The owner decides."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    document = models.ForeignKey(Document, on_delete=models.PROTECT, null=True)
    kind = models.CharField(max_length=10)  # mark or document
    claimed = models.JSONField()
    at = models.DateTimeField(default=now)
    closed_at = models.DateTimeField(null=True)
    applied = models.BooleanField(default=False)


class RemovalRequest(Own):
    """The owner asked to remove the business. A step with another database account does it when it is due."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    asked_by = models.ForeignKey(User, on_delete=models.PROTECT)
    asked_at = models.DateTimeField(default=now)
    due_at = models.DateTimeField()
    cancelled_at = models.DateTimeField(null=True)

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["tenant"], condition=Q(cancelled_at=None), name="one_open_removal")
        ]
