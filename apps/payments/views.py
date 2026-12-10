import hashlib
import json

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import FileResponse, Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.orders.models import Order
from apps.payments.forms import UpiConfirmationForm
from apps.payments.models import Payment, PaymentScreenshot, PaymentTransaction
from apps.payments.services import (
    PaymentConfigurationError,
    PaymentVerificationError,
    amount_to_subunits,
    create_razorpay_order,
    is_razorpay_configured,
    mark_payment_failed_or_cancelled,
    process_razorpay_webhook,
    verify_and_finalize_payment,
    verify_webhook_signature,
)
from apps.payments.upi_services import (
    build_upi_deep_link,
    build_whatsapp_message,
    build_whatsapp_url,
    get_active_payment_settings,
    get_or_create_upi_payment,
    submit_customer_upi_confirmation,
)


def _get_authorized_order(request, order_number: str) -> Order:
    order = get_object_or_404(
        Order.objects.select_related("shipment").prefetch_related(
            "payments", "upi_payments__screenshots", "items"
        ),
        order_number=order_number,
    )
    if order.user != request.user and not request.user.is_staff:
        raise PermissionDenied("You do not have permission to access this order.")
    return order


@login_required
def upi_payment_view(request, order_number):
    """
    Display admin-uploaded UPI QR code, merchant UPI ID, order summary,
    UTR + screenshot upload form, and WhatsApp payment confirmation button.
    """
    order = _get_authorized_order(request, order_number)
    payment_settings = get_active_payment_settings()
    payment = get_or_create_upi_payment(order, payment_settings)

    if request.method == "POST":
        if not payment.can_submit_confirmation:
            messages.info(
                request,
                "Payment confirmation for this order has already been finalized or is under review.",
            )
            return redirect("payments:upi_payment", order_number=order.order_number)

        form = UpiConfirmationForm(request.POST, request.FILES)
        if form.is_valid():
            try:
                submit_customer_upi_confirmation(
                    payment=payment,
                    user=request.user,
                    payment_method=form.cleaned_data["payment_method"],
                    utr_reference=form.cleaned_data["utr_reference"],
                    screenshot_file=form.cleaned_data.get("screenshot"),
                )
                messages.success(
                    request,
                    "Payment details submitted! Click the WhatsApp button below to notify our team for verification.",
                )
                return redirect("payments:upi_payment", order_number=order.order_number)
            except ValidationError as exc:
                messages.error(request, exc.message)
        else:
            messages.error(request, "Please check the transaction reference and screenshot fields.")
    else:
        form = UpiConfirmationForm(
            initial={
                "payment_method": payment.payment_method or "UPI / Google Pay",
                "utr_reference": payment.utr_reference,
            }
        )

    whatsapp_message = build_whatsapp_message(order, payment=payment)
    whatsapp_url = build_whatsapp_url(payment_settings, order, payment=payment)
    upi_deep_link = build_upi_deep_link(payment_settings, order)

    return render(
        request,
        "payments/upi_payment.html",
        {
            "order": order,
            "payment": payment,
            "payment_settings": payment_settings,
            "form": form,
            "whatsapp_message": whatsapp_message,
            "whatsapp_url": whatsapp_url,
            "upi_deep_link": upi_deep_link,
            "screenshots": payment.screenshots.all(),
        },
    )


@login_required
@require_POST
def upi_whatsapp_redirect(request, order_number):
    """Record WhatsApp confirmation click and redirect to official wa.me URL."""
    order = _get_authorized_order(request, order_number)
    payment_settings = get_active_payment_settings()
    payment = get_or_create_upi_payment(order, payment_settings)

    utr = (request.POST.get("utr_reference") or payment.utr_reference or "").strip().upper()
    if utr and not payment.utr_reference:
        payment.utr_reference = utr
    payment.whatsapp_sent_at = timezone.now()
    payment.save(update_fields=["utr_reference", "whatsapp_sent_at", "updated_at"])

    whatsapp_url = build_whatsapp_url(
        payment_settings, order, payment=payment, utr_override=utr or None
    )
    if not whatsapp_url:
        messages.error(
            request,
            "WhatsApp confirmation is not currently configured by the store administrator.",
        )
        return redirect("payments:upi_payment", order_number=order.order_number)

    return redirect(whatsapp_url)


@login_required
def view_payment_screenshot(request, screenshot_id):
    """
    Securely serve an uploaded payment screenshot ONLY to authorized staff
    or the customer who owns the order.
    """
    screenshot = get_object_or_404(
        PaymentScreenshot.objects.select_related("payment__order"),
        pk=screenshot_id,
    )
    order = screenshot.payment.order
    if order.user != request.user and not request.user.is_staff:
        raise PermissionDenied("You are not authorized to view this payment screenshot.")

    if not screenshot.image:
        raise Http404("Screenshot file not found.")

    response = FileResponse(screenshot.image.open("rb"))
    response["X-Content-Type-Options"] = "nosniff"
    return response


@login_required
def payment_checkout(request, order_number):
    """Display the server-backed Razorpay checkout page, or redirect to active UPI QR payment."""
    order = _get_authorized_order(request, order_number)
    if order.status != Order.Status.PENDING:
        return redirect("payments:payment_status", order_number=order.order_number)

    gateway_ready = is_razorpay_configured()
    if not gateway_ready:
        payment_settings = get_active_payment_settings()
        if payment_settings and payment_settings.enable_qr_payment:
            get_or_create_upi_payment(order, payment_settings)
            return redirect("payments:upi_payment", order_number=order.order_number)
    txn = None
    gateway_error = ""

    if gateway_ready:
        try:
            txn = create_razorpay_order(order)
        except (PaymentConfigurationError, Exception) as exc:
            gateway_error = str(exc)

    return render(
        request,
        "payments/payment_checkout.html",
        {
            "order": order,
            "payment": txn,
            "gateway_ready": gateway_ready and txn is not None,
            "gateway_error": gateway_error,
            "razorpay_key_id": getattr(settings, "RAZORPAY_KEY_ID", ""),
            "amount_subunits": amount_to_subunits(order.total_amount),
        },
    )


@login_required
@require_POST
def razorpay_callback(request, order_number):
    """Verify Razorpay payment signature and server payment status before marking paid."""
    order = _get_authorized_order(request, order_number)
    rp_order_id = (request.POST.get("razorpay_order_id") or "").strip()
    rp_payment_id = (request.POST.get("razorpay_payment_id") or "").strip()
    rp_signature = (request.POST.get("razorpay_signature") or "").strip()

    try:
        txn = verify_and_finalize_payment(
            order, rp_order_id, rp_payment_id, rp_signature
        )
    except (PaymentVerificationError, PaymentConfigurationError, Exception) as exc:
        messages.error(request, f"Payment verification could not be completed: {exc}")
        return redirect("payments:payment_status", order_number=order.order_number)

    if txn.status == PaymentTransaction.Status.SUCCEEDED:
        messages.success(
            request,
            f"Payment verified! Order {order.order_number} is confirmed.",
        )
    elif txn.status == PaymentTransaction.Status.AUTHORIZED:
        messages.info(
            request,
            "Payment authorized and awaiting final gateway capture.",
        )
    else:
        messages.warning(request, "Payment is currently pending confirmation.")
    return redirect("payments:payment_status", order_number=order.order_number)


@login_required
@require_POST
def razorpay_cancel_or_fail(request, order_number):
    """Record failed or customer-cancelled payment attempt without marking order paid."""
    order = _get_authorized_order(request, order_number)
    rp_order_id = (request.POST.get("razorpay_order_id") or "").strip()
    reason = (request.POST.get("reason") or "Payment cancelled by customer.").strip()
    action_type = request.POST.get("status", "cancelled")

    txn = order.payments.filter(provider="razorpay", provider_order_id=rp_order_id).first()
    if txn:
        target_status = (
            PaymentTransaction.Status.FAILED
            if action_type == "failed"
            else PaymentTransaction.Status.CANCELLED
        )
        mark_payment_failed_or_cancelled(order, txn, target_status, reason)

    messages.warning(
        request,
        "Your payment was not completed. You can retry payment anytime from your order.",
    )
    return redirect("payments:payment_status", order_number=order.order_number)


@csrf_exempt
@require_POST
def razorpay_webhook(request):
    """Receive, verify, and idempotently process Razorpay webhook events."""
    signature = request.headers.get("X-Razorpay-Signature", "")
    raw_body = request.body

    if not verify_webhook_signature(raw_body, signature):
        return HttpResponse("Invalid webhook signature.", status=400)

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return HttpResponseBadRequest("Invalid JSON payload.")

    event_id = (
        request.headers.get("X-Razorpay-Event-Id")
        or hashlib.sha256(raw_body).hexdigest()
    )
    process_razorpay_webhook(event_id, payload)
    return HttpResponse("OK", status=200)


@login_required
def payment_status(request, order_number):
    """Display authoritative payment state (UPI or Razorpay) and order summary."""
    order = _get_authorized_order(request, order_number)
    latest_payment = order.payments.first()
    upi_payment = order.upi_payments.first()
    return render(
        request,
        "payments/payment_status.html",
        {
            "order": order,
            "payment": latest_payment,
            "upi_payment": upi_payment,
        },
    )
