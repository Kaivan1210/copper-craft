document.addEventListener("DOMContentLoaded", () => {
    const header = document.querySelector("[data-sticky-header]");
    const navToggle = document.querySelector("[data-nav-toggle]");
    const primaryNav = document.getElementById("primary-navigation");

    if (header) {
        const updateHeaderScroll = () => {
            header.classList.toggle("is-scrolled", window.scrollY > 12);
        };
        updateHeaderScroll();
        window.addEventListener("scroll", updateHeaderScroll, { passive: true });
    }

    if (navToggle && primaryNav) {
        const closeMobileNav = () => {
            navToggle.setAttribute("aria-expanded", "false");
            primaryNav.classList.remove("is-open");
        };

        navToggle.addEventListener("click", () => {
            const expanded = navToggle.getAttribute("aria-expanded") === "true";
            navToggle.setAttribute("aria-expanded", String(!expanded));
            primaryNav.classList.toggle("is-open");
        });

        document.addEventListener("keydown", (event) => {
            if (event.key === "Escape" && primaryNav.classList.contains("is-open")) {
                closeMobileNav();
                navToggle.focus();
            }
        });
    }

    // Accessible Categories Dropdown
    document.querySelectorAll("[data-dropdown]").forEach((dropdown) => {
        const trigger = dropdown.querySelector("[data-dropdown-trigger]");
        if (!trigger) return;

        const setOpen = (open) => {
            dropdown.classList.toggle("is-open", open);
            trigger.setAttribute("aria-expanded", String(open));
        };

        trigger.addEventListener("click", (event) => {
            event.stopPropagation();
            const isOpen = dropdown.classList.contains("is-open");
            setOpen(!isOpen);
        });

        document.addEventListener("click", (event) => {
            if (!dropdown.contains(event.target)) {
                setOpen(false);
            }
        });

        dropdown.addEventListener("keydown", (event) => {
            if (event.key === "Escape") {
                setOpen(false);
                trigger.focus();
            }
        });
    });

    // Dismissible notifications
    document.querySelectorAll("[data-alert-close]").forEach((button) => {
        button.addEventListener("click", () => {
            const alertBox = button.closest("[data-alert]");
            if (alertBox) {
                alertBox.remove();
            }
        });
    });

    // Loading state for action buttons
    document.querySelectorAll("[data-loading-form]").forEach((form) => {
        form.addEventListener("submit", () => {
            const btn = form.querySelector("button[type='submit']");
            if (btn && btn.dataset.loadingLabel) {
                btn.classList.add("is-loading");
                btn.textContent = btn.dataset.loadingLabel;
            }
        });
    });

    // Progressive AJAX Wishlist toggle
    document.querySelectorAll("[data-wishlist-form]").forEach((form) => {
        form.addEventListener("submit", async (event) => {
            event.preventDefault();
            const button = form.querySelector("button");
            const formData = new FormData(form);
            try {
                const response = await fetch(form.action, {
                    method: "POST",
                    headers: { "X-Requested-With": "XMLHttpRequest" },
                    body: formData,
                });
                if (!response.ok) {
                    form.submit();
                    return;
                }
                const data = await response.json();
                if (button) {
                    button.classList.toggle("is-saved", Boolean(data.added));
                    button.setAttribute("aria-pressed", String(Boolean(data.added)));
                }
                document.querySelectorAll("[data-wishlist-count]").forEach((badge) => {
                    badge.textContent = data.wishlist_count;
                });
            } catch {
                form.submit();
            }
        });
    });

    // Progressive AJAX Newsletter subscription
    document.querySelectorAll("[data-newsletter-form]").forEach((form) => {
        form.addEventListener("submit", async (event) => {
            event.preventDefault();
            const feedback = form.querySelector("[data-newsletter-feedback]");
            const submitBtn = form.querySelector("button[type='submit']");
            const originalText = submitBtn ? submitBtn.textContent : "";

            try {
                const response = await fetch(form.action, {
                    method: "POST",
                    headers: { "X-Requested-With": "XMLHttpRequest" },
                    body: new FormData(form),
                });
                const data = await response.json();
                if (feedback) {
                    feedback.textContent = data.message || "";
                }
                if (data.ok) {
                    form.reset();
                }
            } catch {
                form.submit();
            } finally {
                if (submitBtn) {
                    submitBtn.classList.remove("is-loading");
                    submitBtn.textContent = originalText;
                }
            }
        });
    });

    // Product detail multi-image gallery thumbnail switcher
    document.querySelectorAll("[data-gallery]").forEach((gallery) => {
        const mainImg = gallery.querySelector("[data-gallery-main]");
        const thumbs = gallery.querySelectorAll("[data-gallery-thumb]");
        if (!mainImg || !thumbs.length) return;

        thumbs.forEach((thumb) => {
            thumb.addEventListener("click", () => {
                const newSrc = thumb.dataset.imageUrl;
                const newAlt = thumb.dataset.imageAlt || "";
                if (newSrc) {
                    mainImg.src = newSrc;
                    mainImg.alt = newAlt;
                }
                thumbs.forEach((btn) => btn.classList.remove("is-active"));
                thumb.classList.add("is-active");
            });
        });
    });

    // Dashboard select-all checkbox
    const selectAll = document.querySelector("[data-select-all]");
    if (selectAll) {
        selectAll.addEventListener("change", () => {
            document.querySelectorAll("input[name='product_ids']").forEach((box) => {
                box.checked = selectAll.checked;
            });
        });
    }

    // Dashboard multi-image upload preview
    const imageInput = document.querySelector("[data-image-upload]");
    const previewGrid = document.querySelector("[data-image-preview-grid]");
    if (imageInput && previewGrid) {
        imageInput.addEventListener("change", () => {
            previewGrid.innerHTML = "";
            Array.from(imageInput.files || []).forEach((file) => {
                if (!file.type.startsWith("image/")) return;
                const reader = new FileReader();
                reader.onload = (e) => {
                    const card = document.createElement("div");
                    card.className = "image-preview-card";
                    const img = document.createElement("img");
                    img.src = e.target.result;
                    img.alt = file.name;
                    const caption = document.createElement("div");
                    caption.textContent = file.name.slice(0, 14);
                    card.appendChild(img);
                    card.appendChild(caption);
                    previewGrid.appendChild(card);
                };
                reader.readAsDataURL(file);
            });
        });
    }

    // Cart quantity stepper (- / +) respecting min and max stock
    document.querySelectorAll("[data-qty-stepper]").forEach((stepper) => {
        const input = stepper.querySelector("input[type='number']");
        const minus = stepper.querySelector("[data-qty-minus]");
        const plus = stepper.querySelector("[data-qty-plus]");
        if (!input) return;

        const min = Number(input.getAttribute("min") || 0);
        const maxAttr = input.getAttribute("max");
        const max = maxAttr !== null && maxAttr !== "" ? Number(maxAttr) : Infinity;

        if (minus) {
            minus.addEventListener("click", () => {
                const current = Number(input.value || 1);
                input.value = String(Math.max(min, current - 1));
            });
        }
        if (plus) {
            plus.addEventListener("click", () => {
                const current = Number(input.value || 1);
                input.value = String(Math.min(max, current + 1));
            });
        }
    });

    // Checkout saved address vs new address toggle
    const addressRadios = document.querySelectorAll("[data-address-choice]");
    const newAddressFields = document.querySelector("[data-new-address-fields]");
    if (addressRadios.length && newAddressFields) {
        const syncAddressVisibility = () => {
            const selected = document.querySelector("[data-address-choice]:checked");
            const showNew = !selected || selected.value === "new";
            newAddressFields.style.display = showNew ? "block" : "none";
        };
        syncAddressVisibility();
        addressRadios.forEach((radio) =>
            radio.addEventListener("change", syncAddressVisibility)
        );
    }

    // Copy Merchant UPI ID (with fallback for non-HTTPS local origins)
    document.querySelectorAll("[data-copy-upi]").forEach((btn) => {
        btn.addEventListener("click", async () => {
            const upiId = btn.dataset.copyUpi || "";
            const feedback = document.querySelector("[data-copy-feedback]");
            let copied = false;
            try {
                if (navigator.clipboard && window.isSecureContext) {
                    await navigator.clipboard.writeText(upiId);
                    copied = true;
                }
            } catch {
                copied = false;
            }
            if (!copied) {
                try {
                    const tmp = document.createElement("textarea");
                    tmp.value = upiId;
                    tmp.setAttribute("readonly", "");
                    tmp.style.position = "fixed";
                    tmp.style.left = "-9999px";
                    document.body.appendChild(tmp);
                    tmp.select();
                    copied = document.execCommand("copy");
                    document.body.removeChild(tmp);
                } catch {
                    copied = false;
                }
            }
            if (copied) {
                const orig = btn.dataset.origText || btn.textContent;
                btn.dataset.origText = orig;
                btn.textContent = "Copied!";
                setTimeout(() => {
                    btn.textContent = orig;
                }, 2000);
                if (feedback) feedback.textContent = `Copied UPI ID: ${upiId}`;
            } else if (feedback) {
                feedback.textContent = `UPI ID: ${upiId}`;
            }
        });
    });

    // Enlarge UPI QR Modal
    const qrModal = document.getElementById("qr-enlarge-modal");
    if (qrModal) {
        document.querySelectorAll("[data-qr-modal-open]").forEach((btn) => {
            btn.addEventListener("click", () => {
                qrModal.hidden = false;
            });
        });
        document.querySelectorAll("[data-qr-modal-close]").forEach((btn) => {
            btn.addEventListener("click", () => {
                qrModal.hidden = true;
            });
        });
        document.addEventListener("keydown", (event) => {
            if (event.key === "Escape" && !qrModal.hidden) {
                qrModal.hidden = true;
            }
        });
    }

    // Admin QR Upload Preview before Save
    const qrInput = document.querySelector("[data-qr-upload]");
    const qrPreviewBox = document.querySelector("[data-qr-preview-box]");
    if (qrInput && qrPreviewBox) {
        qrInput.addEventListener("change", () => {
            const file = qrInput.files && qrInput.files[0];
            if (!file || !file.type.startsWith("image/")) return;
            const reader = new FileReader();
            reader.onload = (e) => {
                qrPreviewBox.innerHTML = `<img src="${e.target.result}" alt="Preview QR" class="qr-frame__img">`;
            };
            reader.readAsDataURL(file);
        });
    }

    // Customer Payment Screenshot Upload Preview
    const shotInput = document.querySelector("[data-screenshot-input]");
    const shotPreview = document.querySelector("[data-screenshot-preview]");
    if (shotInput && shotPreview) {
        shotInput.addEventListener("change", () => {
            shotPreview.innerHTML = "";
            const file = shotInput.files && shotInput.files[0];
            if (!file || !file.type.startsWith("image/")) return;
            const reader = new FileReader();
            reader.onload = (e) => {
                const img = document.createElement("img");
                img.src = e.target.result;
                img.alt = "Selected payment screenshot preview";
                shotPreview.appendChild(img);
            };
            reader.readAsDataURL(file);
        });
    }

    // Live-sync UTR input with WhatsApp message preview & hidden field
    const utrInput = document.querySelector("[data-utr-input]");
    const waPreview = document.getElementById("whatsapp-message-preview");
    const waHidden = document.querySelector("[data-wa-utr-hidden]");
    if (utrInput && waPreview) {
        const baseLines = waPreview.textContent;
        utrInput.addEventListener("input", () => {
            const val = utrInput.value.trim().toUpperCase() || "[Enter UTR / Transaction ID]";
            waPreview.textContent = baseLines.replace(
                /UPI Transaction Reference \/ UTR: .*/,
                `UPI Transaction Reference / UTR: ${val}`
            );
            if (waHidden) {
                waHidden.value = utrInput.value.trim().toUpperCase();
            }
        });
    }
});
