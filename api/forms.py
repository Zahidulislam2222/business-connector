"""What owners may type on the pages of api/pages.py."""

from __future__ import annotations

import re
from typing import Any

from django import forms

from connector.clean import one_line
from connector.forms import secret_field
from paperwork.totals import CURRENCIES

from .wire import EMAIL

PHONE = re.compile(r"\+?[0-9 ()./-]{6,40}")


class ProveForm(forms.Form):
    password = secret_field()
    code = forms.CharField(max_length=7)


class ContactForm(forms.Form):
    contact = forms.CharField(max_length=254)

    def clean_contact(self) -> str:
        value = one_line(self.cleaned_data["contact"], 254)
        if not (EMAIL.fullmatch(value) or PHONE.fullmatch(value)):
            raise forms.ValidationError("not a contact")
        return value


def text(label: str, longest: int) -> forms.CharField:
    return forms.CharField(label=label, max_length=longest, required=False)


class DetailsForm(forms.Form):
    version = forms.IntegerField(min_value=0)
    exact = forms.RegexField(r"^[0-9a-f]{64}$", required=False)
    legal_name = text("Legal name", 120)
    trading_name = text("Trading name", 120)
    address = text("Address", 500)
    legal_address = text("Registered address", 500)
    email = text("Email", 254)
    phone = text("Phone", 40)
    tax_number = text("Tax number", 40)
    currency = forms.ChoiceField(label="Currency", choices=[(code, code) for code in CURRENCIES])
    prices_include_tax = forms.BooleanField(label="Prices include tax", required=False)
    payment_words = text("How to pay", 1000)
    terms = text("Terms", 4000)

    def clean(self) -> dict[str, Any]:
        values = super().clean() or self.cleaned_data
        return {
            name: value.replace("\r\n", "\n") if isinstance(value, str) else value
            for name, value in values.items()
        }
