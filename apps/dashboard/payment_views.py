from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render

from apps.accounts.permissions import staff_required
from apps.payments.forms import PaymentSettingsForm, StaffPaymentVerificationForm
from apps.payments.models import Payment, PaymentSettings
from apps.payments.upi_services import staff_verify_payment


@staff_required
def payment_settings_view(request):
    """Admin dashboard view to upload/preview/replace/delete UPI QR and manage WhatsApp & UPI settings."""
    instance = (
        PaymentSettings.objects.filter(is_active=True).first()
        or PaymentSettings.objects.first()
    )

    if request.method == "POST":
        form = PaymentSettingsForm(request.POST, request.FILES, instance=instance)
        if form.is_valid():
            obj = form.save(commit=False)
            if form.cleaned_data.get("delete_qr_code") and not request.FILES.get("qr_code_image"):
                if obj.qr_code_image:
                    obj.qr_code_image.delete(save=False)
                obj.qr_code_image = None
            obj.save()
            messages.success(
                request,
                "UPI QR Code, merchant details, and WhatsApp confirmation settings saved.",
            )
            return redirect("dashboard:payment_settings")
        messages.error(request, "Please correct the highlighted payment settings below.")
    else:
        form = PaymentSettingsForm(instance=instance)

    return render(
        request,
        "dashboard/payment_settings.html",
        {"form": form, "payment_settings": instance},
    )


@staff_required
def payment_verification_list_view(request):
    """Staff queue of customer UPI payments awaiting or completing manual verification."""
    payments = (
        Payment.objects.select_related("order", "order__user")
        .prefetch_related("screenshots", "order__items")
        .order_by("-submitted_at", "-created_at")
    )

    q = (request.GET.get("q") or "").strip()
    status = (request.GET.get("status") or "").strip()

    if q:
        payments = payments.filter(
            Q(order__order_number__icontains=q)
            | Q(utr_reference__icontains=q)
            | Q(order__shipping_full_name__icontains=q)
            | Q(order__shipping_phone__icontains=q)
            | Q(payment_reference__icontains=q)
        )
    if status:
        payments = payments.filter(status=status)

    paginator = Paginator(payments, 20)
    page_obj = paginator.get_page(request.GET.get("page"))

    query_params = request.GET.copy()
    query_params.pop("page", None)

    return render(
        request,
        "dashboard/payment_verification_list.html",
        {
            "payments": page_obj.object_list,
            "page_obj": page_obj,
            "query": q,
            "active_status": status,
            "status_choices": Payment.Status.choices,
            "query_string": query_params.urlencode(),
        },
    )


@staff_required
def payment_verification_detail_view(request, payment_id):
    """Inspect UTR, protected screenshots, order details, and approve/reject payment."""
    payment = get_object_or_404(
        Payment.objects.select_related("order", "order__user").prefetch_related(
            "screenshots",
            "verifications__verified_by",
            "order__items",
        ),
        pk=payment_id,
    )

    if request.method == "POST":
        form = StaffPaymentVerificationForm(request.POST)
        if form.is_valid():
            try:
                staff_verify_payment(
                    payment=payment,
                    staff_user=request.user,
                    decision=form.cleaned_data["decision"],
                    bank_reference_checked=form.cleaned_data.get("bank_reference_checked", ""),
                    rejection_reason=form.cleaned_data.get("rejection_reason", ""),
                    internal_notes=form.cleaned_data.get("internal_notes", ""),
                )
                messages.success(
                    request,
                    f"Payment {payment.payment_reference} updated to {payment.get_status_display()}.",
                )
                return redirect(
                    "dashboard:payment_verification_detail", payment_id=payment.pk
                )
            except ValidationError as exc:
                messages.error(request, exc.message)
        else:
            messages.error(request, "Please correct the verification form errors below.")
    else:
        form = StaffPaymentVerificationForm(
            initial={"bank_reference_checked": payment.utr_reference}
        )

    return render(
        request,
        "dashboard/payment_verification_detail.html",
        {
            "payment": payment,
            "order": payment.order,
            "screenshots": payment.screenshots.all(),
            "verifications": payment.verifications.all(),
            "form": form,
        },
    )
