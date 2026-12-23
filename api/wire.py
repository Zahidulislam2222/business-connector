"""What goes over the wire. These classes are the contract: `contract/openapi.json` is made from them, and both
apps are written against that file. Inside v1 fields are only added.

Money is a whole number of the smallest unit (pence). Quantities and percentages are decimal text. Times have a
zone. Never floating point.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints

KEPT = "\n\u200c\u200d"  # new lines, and the two joiners that Bangla letters need
EMAIL = re.compile(r"[^@\s]{1,64}@[^@\s.]+(\.[^@\s.]+)+")


def clean_text(value: Any) -> Any:
    """The same text always looks the same, and hidden or direction-changing characters are gone."""
    if not isinstance(value, str):
        return value
    text = unicodedata.normalize("NFC", value.replace("\r\n", "\n"))
    return "".join(c for c in text if c in KEPT or not unicodedata.category(c).startswith("C")).strip()


def clean_line(value: Any) -> Any:
    return " ".join(clean_text(value).split()) if isinstance(value, str) else value


def check_email(value: str) -> str:
    if value and not EMAIL.fullmatch(value):
        raise ValueError("not an email address")
    return value


def check_decimal(value: str) -> str:
    try:
        number = Decimal(value)
    except InvalidOperation as problem:
        raise ValueError("not a number") from problem
    exponent = number.as_tuple().exponent
    if not number.is_finite() or not isinstance(exponent, int) or exponent < -3:
        raise ValueError("use up to three decimals")
    return f"{number.normalize():f}"


def check_quantity(value: str) -> str:
    if not 0 < Decimal(value) <= 100_000:
        raise ValueError("a quantity is above zero and up to 100,000")
    return value


def check_percent(value: str) -> str:
    if not 0 <= Decimal(value) <= 100:
        raise ValueError("a percentage is between 0 and 100")
    return value


DecimalText = Annotated[
    str, StringConstraints(pattern=r"^\d{1,9}(\.\d{1,6})?$", max_length=16), AfterValidator(check_decimal)
]
Quantity = Annotated[DecimalText, AfterValidator(check_quantity)]
Percent = Annotated[DecimalText, AfterValidator(check_percent)]
Money = Annotated[int, Field(ge=0, le=10_000_000_000, description="In the smallest unit, such as pence")]
Version = Annotated[int, Field(ge=0, description="The version this change was made on; 0 for a new record")]


# One line of text: Line may be empty, Must may not. Text may have several lines.
Line20 = Annotated[str, BeforeValidator(clean_line), StringConstraints(max_length=20)]
Line30 = Annotated[str, BeforeValidator(clean_line), StringConstraints(max_length=30)]
Line40 = Annotated[str, BeforeValidator(clean_line), StringConstraints(max_length=40)]
Line120 = Annotated[str, BeforeValidator(clean_line), StringConstraints(max_length=120)]
Line200 = Annotated[str, BeforeValidator(clean_line), StringConstraints(max_length=200)]
Line300 = Annotated[str, BeforeValidator(clean_line), StringConstraints(max_length=300)]
Code3 = Annotated[str, BeforeValidator(clean_line), StringConstraints(min_length=3, max_length=3)]
Must20 = Annotated[str, BeforeValidator(clean_line), StringConstraints(min_length=1, max_length=20)]
Must30 = Annotated[str, BeforeValidator(clean_line), StringConstraints(min_length=1, max_length=30)]
Must40 = Annotated[str, BeforeValidator(clean_line), StringConstraints(min_length=1, max_length=40)]
Must120 = Annotated[str, BeforeValidator(clean_line), StringConstraints(min_length=1, max_length=120)]
Must300 = Annotated[str, BeforeValidator(clean_line), StringConstraints(min_length=1, max_length=300)]
Text500 = Annotated[str, BeforeValidator(clean_text), StringConstraints(max_length=500)]
Text1000 = Annotated[str, BeforeValidator(clean_text), StringConstraints(max_length=1000)]
Text2000 = Annotated[str, BeforeValidator(clean_text), StringConstraints(max_length=2000)]
Text4000 = Annotated[str, BeforeValidator(clean_text), StringConstraints(max_length=4000)]
Text8000 = Annotated[str, BeforeValidator(clean_text), StringConstraints(max_length=8000)]
Email = Annotated[str, BeforeValidator(clean_line), StringConstraints(max_length=254), AfterValidator(check_email)]
Name = Must120
Signature = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{0,700}$")]
Hash = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
Kind = Literal["quote", "invoice", "credit_note"]
State = Literal["draft", "issued", "accepted", "declined", "invoiced", "paid", "credited"]
Mark = Literal["accepted", "declined", "paid", "undo"]


class In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Out(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)


# Problems


class Problem(Out):
    model_config = ConfigDict(extra="allow")
    error: str = Field(description="A stable code. The app chooses its words by it.")
    message: str = Field(description="Plain words for people")


# Who and what


class DeviceOut(Out):
    id: UUID
    name: str = Field(description="The device's own words; show them as such")
    platform: str
    created_at: datetime
    last_used: datetime | None
    this_one: bool
    can_approve: bool


class Me(Out):
    email: str
    business: str
    timezone: str
    device: DeviceOut
    codes_left: int = Field(description="Recovery codes that still work")
    has_second_contact: bool
    account_page: str
    support_email: str


class Devices(Out):
    devices: list[DeviceOut]


class AiState(Out):
    ready: bool
    why_not: str = Field(description="A code such as ai_not_agreed, ai_off or ai_switched_off; empty when ready")
    speech_company: str
    writing_company: str
    calls_today: int
    calls_a_day: int


class Config(Out):
    server_time: datetime
    voice_max_bytes: int
    voice_max_seconds: int
    photo_max_bytes: int
    photos_per_note: int
    lines_max: int
    currencies: list[str]
    uploads_open: bool
    ai: AiState
    privacy_page: str
    help_page: str
    removal_page: str


# Records


class ProfileIn(In):
    legal_name: Line120
    trading_name: Line120
    address: Text500
    legal_address: Text500
    email: Email
    phone: Line40
    tax_label: Must20
    tax_number: Line40
    currency: Code3
    prices_include_tax: bool
    payment_words: Text1000
    terms: Text4000
    sign_off: Line200
    quote_valid_days: Annotated[int, Field(ge=1, le=365)]
    invoice_due_days: Annotated[int, Field(ge=0, le=365)]
    remind_quote_days: Annotated[int, Field(ge=0, le=90, description="0 switches these reminders off")]
    remind_invoice_days: Annotated[int, Field(ge=0, le=90)]
    messages: Annotated[
        dict[Literal["send_quote", "send_invoice", "chase_quote", "chase_invoice"], Text1000], Field(max_length=4)
    ]
    customer_source: Literal["own", "hubspot"]


class Approval(In):
    """The owner's yes to exactly one thing, signed with the key that works only after the device's unlock.

    The signature covers these five lines: `business-connector approval v1`, the command, the target id, the
    fingerprint, the key.
    """

    fingerprint: Hash
    key: UUID
    signature: Signature


class ProfileSave(In):
    version: Version
    profile: ProfileIn
    approval: Approval | None = Field(
        None, description="Needed when payment words, tax number or legal name change. Command `details`."
    )


class ProfileOut(Out):
    id: UUID
    version: int
    legal_name: str
    trading_name: str
    address: str
    legal_address: str
    email: str
    phone: str
    tax_label: str
    tax_number: str
    currency: str
    prices_include_tax: bool
    payment_words: str
    terms: str
    sign_off: str
    quote_valid_days: int
    invoice_due_days: int
    remind_quote_days: int
    remind_invoice_days: int
    messages: dict[str, str]
    customer_source: str
    ai_on: bool
    ai_agreed: bool
    details_changed: bool


class Switch(In):
    on: bool


class CustomerIn(In):
    version: Version
    name: Name
    company: Line120 = ""
    email: Email = ""
    phone: Line40 = ""
    address: Text500 = ""
    notes: Text4000 = ""


class CustomerOut(Out):
    id: UUID
    version: int
    name: str
    company: str
    email: str
    phone: str
    address: str
    notes: str


class TaxRateIn(In):
    version: Version
    name: Must40
    percent: Percent


class TaxRateOut(Out):
    id: UUID
    version: int
    name: str
    percent: str


class PriceIn(In):
    version: Version
    name: Name
    unit: Must20 = "each"
    price: Money
    tax_rate_id: UUID | None = None
    also_called: Line300 = ""


class PriceOut(Out):
    id: UUID
    version: int
    name: str
    unit: str
    price: int
    tax_rate_id: UUID | None
    also_called: str


# Notes


class CaptureIn(In):
    text: Text8000 = ""
    recorded_at: datetime
    voice_id: UUID | None = None
    photo_ids: Annotated[list[UUID], Field(max_length=20)] = Field(default_factory=list)
    customer_id: UUID | None = None
    wants_draft: bool = True


class CaptureOut(Out):
    id: UUID
    version: int
    state: Literal["uploading", "working", "drafted", "kept", "paused", "failed"]
    text: str
    recorded_at: datetime
    voice_id: UUID | None
    photo_ids: list[UUID]
    missing_files: list[UUID] = Field(description="Files this note names that have not arrived")
    customer_id: UUID | None
    heard: str
    problem: str
    document_id: UUID | None


class FileOut(Out):
    id: UUID
    kind: Literal["voice", "photo", "pdf"]
    size: int
    sha256: str


# Documents


class LineIn(In):
    id: UUID
    name: Must300
    unit: Line20 = ""
    quantity: Quantity
    price_from: Literal["list", "typed", "none"]
    price: Money | None = Field(None, description="Read only when the price was typed by the owner")
    item_id: UUID | None = None
    tax_rate_id: UUID | None = None
    take_list_price: bool = False


class DocumentIn(In):
    version: Version
    kind: Literal["quote", "invoice"]
    customer_id: UUID | None = None
    about: Line300 = ""
    notes: Text2000 = ""
    days: Annotated[int, Field(ge=0, le=365)]
    supply_on: date | None = None
    lines: Annotated[list[LineIn], Field(max_length=200)]
    capture_id: UUID | None = None
    from_quote_id: UUID | None = Field(
        default=None,
        description="Only for an invoice draft that a restore lost and the device sends again with version 0",
    )


class LineOut(Out):
    id: UUID
    name: str
    unit: str
    quantity: str
    price_from: Literal["list", "typed", "none"]
    price: int | None
    item_id: UUID | None
    tax_rate_id: UUID | None
    tax_name: str
    tax_percent: str | None
    amount: int | None = Field(description="Quantity times price, as the prices are written")
    net: int | None
    newer_price: int | None = Field(description="The list price now, when it changed since this line was made")


class TaxSum(Out):
    percent: str
    net: int
    tax: int


class HeardLine(Out):
    model_config = ConfigDict(extra="ignore")
    line: UUID
    said: str
    matched: bool
    unsure: bool
    name: str = ""
    unit: str = ""
    quantity: str = ""
    item_id: UUID | None = None
    tax_rate_id: UUID | None = None


class Heard(Out):
    model_config = ConfigDict(extra="ignore")
    text: str = Field(description="What was typed and heard")
    customer: str
    about: str = ""
    lines: list[HeardLine]
    doubts: list[str]


class CustomerWords(Out):
    name: str
    company: str
    address: str
    email: str
    phone: str


class BusinessWords(Out):
    legal_name: str
    trading_name: str
    address: str
    legal_address: str
    email: str
    phone: str
    tax_label: str
    tax_number: str
    payment_words: str
    terms: str


class DocumentOut(Out):
    id: UUID
    version: int
    kind: Kind
    state: State
    expired: bool = Field(description="A quote without an answer whose date has passed")
    made_by: Literal["owner", "ai", "claude"]
    number: str | None
    customer_id: UUID | None
    customer: CustomerWords | None
    business: BusinessWords
    about: str
    notes: str
    days: int
    supply_on: date | None
    reason: str
    currency: str
    prices_include_tax: bool
    lines: list[LineOut]
    taxes: list[TaxSum]
    net: int
    tax: int
    total: int
    complete: bool = Field(description="False while a line still needs a price")
    issued_on: date | None
    due_on: date | None = Field(description="For a quote: valid until")
    from_quote_id: UUID | None
    corrects_id: UUID | None
    corrects_number: str | None
    capture_id: UUID | None
    heard: Heard | None
    suggestion: Heard | None
    fingerprint: str = Field(description="Made by the server. Send it back to issue exactly this")
    missing: list[str] = Field(description="Codes: what is still needed before it can be issued")
    cannot_print: list[str] = Field(
        description="Letters that the PDF cannot print; they keep it from being issued"
    )
    details_changed: bool
    pdf_id: UUID | None
    chased_on: date | None
    recovered: bool


class IssueIn(In):
    approval: Approval = Field(description="Command `issue`; the target is the document's id")
    details_confirmed: bool = False


class NewId(In):
    id: UUID


class CreditIn(In):
    id: UUID
    reason: Must300


class MarkIn(In):
    key: UUID
    mark: Literal["accepted", "declined", "paid", "undo"]


class MessageIn(In):
    id: UUID
    purpose: Literal["send_quote", "send_invoice", "chase_quote", "chase_invoice"]
    by_ai: bool = False
    tone: Literal["friendly", "formal", "firm"] = "friendly"


class MessageOut(Out):
    id: UUID
    version: int
    document_id: UUID
    purpose: str
    state: Literal["writing", "ready", "shared"]
    text: str
    made_by: Literal["template", "ai"]


class ReminderOut(Out):
    document_id: UUID
    kind: Literal["quote_unanswered", "invoice_late"]
    number: str
    customer: str
    total: int
    currency: str
    days: int


class Reminders(Out):
    reminders: list[ReminderOut]
    marks_may_be_missing: bool = Field(description="True after a restore, until the owner closed the check")


# Sync


class Change(Out):
    change: int
    kind: Literal["profile", "customer", "tax_rate", "price", "document", "capture", "message"]
    id: UUID
    removed: bool
    profile: ProfileOut | None = None
    customer: CustomerOut | None = None
    tax_rate: TaxRateOut | None = None
    price: PriceOut | None = None
    document: DocumentOut | None = None
    capture: CaptureOut | None = None
    message: MessageOut | None = None


class Changes(Out):
    generation: int = Field(description="A new number means: a restore happened, load everything again")
    reload: bool = Field(description="The cursor is too old or of another generation; start again from 0")
    cursor: int
    more: bool
    changes: list[Change]
    restored_counter: int | None


# Requests from Claude


class RequestOut(Out):
    id: UUID
    what: str
    details: list[tuple[str, str]]
    state: str
    waiting: bool
    message: str
    expires_at: datetime
    fingerprint: str


class Requests(Out):
    requests: list[RequestOut]


class Decision(In):
    approval: Approval = Field(description="Command `request`; the target is the request's id")


class Refusal(In):
    fingerprint: Hash


class ActivityLine(Out):
    id: int
    at: datetime
    who: str
    what: str
    outcome: str


class ActivityPage(Out):
    lines: list[ActivityLine]
    older: int | None


# After a restore


class NumberState(Out):
    kind: Kind
    prefix: str
    next: int
    confirmed: bool
    missing: list[str]


class LastNumbers(In):
    quote: Annotated[int, Field(ge=0, le=10_000_000)]
    invoice: Annotated[int, Field(ge=0, le=10_000_000)]
    credit_note: Annotated[int, Field(ge=0, le=10_000_000)]


class LostMark(In):
    document_id: UUID
    mark: Mark


class LostLine(In):
    name: Must300
    unit: Line20
    quantity: Quantity
    price: Money
    tax_name: Line40
    tax_percent: Percent | None


class LostCustomer(In):
    name: Name
    company: Line120
    address: Text500
    email: Line300
    phone: Line40


class LostBusiness(In):
    legal_name: Line120
    trading_name: Line120
    address: Text500
    legal_address: Text500
    email: Line300
    phone: Line40
    tax_label: Line20
    tax_number: Line40
    payment_words: Text1000
    terms: Text4000


class LostDocument(In):
    id: UUID
    kind: Kind
    number: Must30
    issued_on: date
    due_on: date | None
    supply_on: date | None
    about: Line300
    notes: Text2000
    days: Annotated[int, Field(ge=0, le=365)]
    reason: Line300
    corrects: Line30 | None
    from_quote_id: UUID | None = Field(
        default=None, description="The quote that this invoice was made from, so that it is not invoiced twice"
    )
    currency: Code3
    prices_include_tax: bool
    customer: LostCustomer
    business: LostBusiness
    lines: Annotated[list[LostLine], Field(min_length=1, max_length=200)]
    sums: Annotated[list[Annotated[int, Field(ge=0, le=10**13)]], Field(min_length=3, max_length=3)]


class CheckOut(Out):
    id: UUID
    kind: Literal["mark", "document"]
    document_id: UUID | None
    number: str
    mark: Mark | None = Field(default=None, description="The mark that a device holds; null for a lost document")
    says: str
    fingerprint: str = Field(description="What the owner signs to take a document back; empty for a mark")
    document: LostDocument | None = Field(description="All of it, to be shown before the owner signs")
    cannot_print: list[str] = Field(description="Letters of this document that the PDF would show as a box")


class RestoreState(Out):
    restored_counter: int | None
    checks_open: bool
    numbers: list[NumberState]
    checks: list[CheckOut]


class Choice(In):
    apply: bool
    approval: Approval | None = Field(
        default=None,
        description="Needed to take a document back: command `restore`; the target is the check's id",
    )


class Done(Out):
    done: Literal[True] = True
