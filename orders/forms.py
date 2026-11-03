from django import forms

from .validators import parse_checkout_key


class CheckoutKeyField(forms.Field):
    widget = forms.HiddenInput

    def to_python(self, value):
        return parse_checkout_key(value)


class CheckoutForm(forms.Form):
    checkout_key = CheckoutKeyField(label="Mã Checkout")
