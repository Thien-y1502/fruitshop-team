from django import template

register = template.Library()


@register.filter
def order_error_messages(value):
    if value is None:
        return []

    if isinstance(value, str):
        return [value] if value else []

    if isinstance(value, (list, tuple)):
        return [
            str(message)
            for message in value
            if message is not None
        ]

    return [str(value)]