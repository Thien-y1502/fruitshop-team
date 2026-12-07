import re

from django import forms

from .validators import parse_checkout_key


class CheckoutKeyField(forms.Field):
    widget = forms.HiddenInput

    def to_python(self, value):
        return parse_checkout_key(value)


class CheckoutForm(forms.Form):
    checkout_key = CheckoutKeyField(label="Mã Checkout")
    # Fingerprint of the lines and prices the customer reviewed (FR-05).
    cart_version = forms.CharField(required=False, widget=forms.HiddenInput, max_length=64)

    def clean_cart_version(self):
        value = self.cleaned_data.get("cart_version", "")
        if value and not re.fullmatch(r"[0-9a-f]{64}", value):
            raise forms.ValidationError("Phiên bản giỏ hàng không hợp lệ.")
        return value
