"""Registration reservation with inactive accounts and email verification."""
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction

from .identity import identifier_hash
from .models import RegistrationEmailOutbox, RegistrationReservation


def begin_registration(username, email, password):
    """Returns True on creation, False for pre-existing username/email.

    The caller MUST return identical public responses regardless of this value.
    New users cannot log in until their email address is verified.
    """
    User = get_user_model()
    username = username.strip()
    email = email.strip().casefold()
    username_key = identifier_hash("reserved_username", username)
    email_key = identifier_hash("reserved_email", email)

    if (User.objects.filter(username__iexact=username).exists()
            or User.objects.filter(email__iexact=email).exists()):
        return False

    try:
        with transaction.atomic():
            # App-level check for users created outside TV1; unique reservation
            # keys protect concurrent TV1 requests on a transactional database.
            if (User.objects.filter(username__iexact=username).exists()
                    or User.objects.filter(email__iexact=email).exists()):
                return False
            user = User(username=username, email=email, is_active=False,
                        is_staff=False, is_superuser=False)
            user.set_password(password)
            user.save()
            RegistrationReservation.objects.create(
                user=user, username_key=username_key, email_key=email_key,
            )
            RegistrationEmailOutbox.objects.create(user=user)
    except IntegrityError:
        # Concurrent request / case-insensitive identifier reservation.
        return False
    return True


def queue_resend(username, email):
    """No raw-email log, no account existence result to client."""
    User = get_user_model()
    user = User.objects.filter(username__iexact=username.strip(),
                               email__iexact=email.strip(), is_active=False,
                               is_staff=False, is_superuser=False,
                               tv1_registration_reservation__isnull=False).first()
    if user is None:
        return
    with transaction.atomic():
        outbox, _ = RegistrationEmailOutbox.objects.select_for_update().get_or_create(user=user)
        outbox.sent_at = None
        outbox.attempts = 0
        outbox.last_attempt_at = None
        outbox.save(update_fields=["sent_at", "attempts", "last_attempt_at"])
