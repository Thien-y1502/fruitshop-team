from django import forms

from .validators import parse_quantity


class QuantityField(forms.Field):
    widget = forms.NumberInput(attrs={"min": 1, "max": 100, "step": 1})

    def to_python(self, value):
        return parse_quantity(value)


class QuantityForm(forms.Form):
    quantity = QuantityField(label="Số lượng")
