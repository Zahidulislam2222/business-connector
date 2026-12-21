"""What owners may type. The pages show these fields; the rules are checked here."""

from __future__ import annotations

from typing import Any

from django import forms


def secret_field() -> forms.CharField:
    return forms.CharField(max_length=200, strip=False)


class SignInForm(forms.Form):
    email = forms.CharField(max_length=254)
    password = secret_field()
    code = forms.CharField(max_length=7)


class WelcomeForm(forms.Form):
    password = secret_field()
    again = secret_field()
    code = forms.CharField(max_length=7)

    def clean(self) -> dict[str, Any]:
        values = super().clean() or self.cleaned_data
        if values.get("password") != values.get("again"):
            raise forms.ValidationError("The two passwords are not the same.")
        return values


class KeyForm(forms.Form):
    key = forms.CharField(max_length=300)
