import logging

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string

from apps.core.models import SiteSettings

logger = logging.getLogger(__name__)


def _site_context() -> dict:
    site = SiteSettings.objects.filter(is_active=True).first()
    return {
        "site_name": site.site_name if site else "Copper Craft",
        "contact_email": site.contact_email if site else settings.DEFAULT_FROM_EMAIL,
        "currency_symbol": site.currency_symbol if site else "₹",
    }


def _send_templated_email(
    subject: str,
    to_email: str,
    txt_template: str,
    html_template: str,
    context: dict,
) -> bool:
    """Render and dispatch a safe transactional email without raising on transient failures."""
    if not to_email:
        return False

    ctx = {**_site_context(), **context}
    text_body = render_to_string(txt_template, ctx)
    html_body = render_to_string(html_template, ctx)
    from_email = getattr(settings, "DEFAULT_FROM_EMAIL", "no-reply@coppercraft.local")

    try:
        msg = EmailMultiAlternatives(
            subject=subject,
            body=text_body,
            from_email=from_email,
            to=[to_email],
        )
        msg.attach_alternative(html_body, "text/html")
        msg.send(fail_silently=False)
        return True
    except Exception:
        logger.exception("Failed to send transactional email '%s' to %s", subject, to_email)
        return False


def send_welcome_email(user) -> bool:
    """Send registration confirmation email without exposing sensitive credentials."""
    site = _site_context()
    return _send_templated_email(
        subject=f"Welcome to {site['site_name']}",
        to_email=user.email,
        txt_template="emails/welcome.txt",
        html_template="emails/welcome.html",
        context={"recipient_name": user.first_name or user.username},
    )


def send_order_confirmation_email(order) -> bool:
    """Send order creation confirmation with order summary."""
    site = _site_context()
    return _send_templated_email(
        subject=f"{site['site_name']} Order Confirmation — {order.order_number}",
        to_email=order.email,
        txt_template="emails/order_confirmation.txt",
        html_template="emails/order_confirmation.html",
        context={"order": order, "items": order.items.all()},
    )


def send_payment_result_email(order, succeeded: bool, reason: str = "") -> bool:
    """Notify customer about verified payment capture or failure."""
    site = _site_context()
    status_word = "Confirmed" if succeeded else "Action Required"
    return _send_templated_email(
        subject=f"{site['site_name']} Payment {status_word} — {order.order_number}",
        to_email=order.email,
        txt_template="emails/payment_result.txt",
        html_template="emails/payment_result.html",
        context={
            "order": order,
            "succeeded": succeeded,
            "reason": reason,
        },
    )


def send_order_status_email(order, shipment=None) -> bool:
    """Notify customer of order lifecycle, shipment tracking, delivery, or refund updates."""
    site = _site_context()
    return _send_templated_email(
        subject=f"{site['site_name']} Order Update ({order.get_status_display()}) — {order.order_number}",
        to_email=order.email,
        txt_template="emails/order_status_update.txt",
        html_template="emails/order_status_update.html",
        context={
            "order": order,
            "shipment": shipment or getattr(order, "shipment", None),
        },
    )
