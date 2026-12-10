import { initializeApp, getApps } from "https://www.gstatic.com/firebasejs/11.1.0/firebase-app.js";
import { getAnalytics, isSupported } from "https://www.gstatic.com/firebasejs/11.1.0/firebase-analytics.js";
import {
    getAuth,
    GoogleAuthProvider,
    getRedirectResult,
    signInWithPopup,
    signInWithRedirect,
} from "https://www.gstatic.com/firebasejs/11.1.0/firebase-auth.js";

function getCookie(name) {
    const match = document.cookie.match(new RegExp("(^|; )" + name + "=([^;]+)"));
    return match ? decodeURIComponent(match[2]) : "";
}

function formatFirebaseError(err) {
    const code = err && err.code ? String(err.code) : "";
    if (code === "auth/popup-closed-by-user") {
        return "Sign-in window was closed before completing.";
    }
    if (code === "auth/operation-not-allowed") {
        return "Google Sign-In is disabled in Firebase Console (Authentication -> Sign-in method -> Google).";
    }
    if (code === "auth/unauthorized-domain") {
        return `Domain "${window.location.hostname}" is not authorized in Firebase Console -> Authentication -> Settings -> Authorized domains.`;
    }
    if (code === "auth/network-request-failed") {
        return "Network error while contacting Google / Firebase authentication servers.";
    }
    return (err && err.message) || "Google sign-in failed. Please try again.";
}

async function exchangeTokenWithDjango(endpoint, idToken, nextUrl) {
    const csrfToken =
        document.querySelector("input[name='csrfmiddlewaretoken']")?.value ||
        getCookie("csrftoken");

    const response = await fetch(endpoint, {
        method: "POST",
        credentials: "same-origin",
        headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": csrfToken,
        },
        body: JSON.stringify({
            id_token: idToken,
            next: nextUrl,
        }),
    });

    const contentType = response.headers.get("content-type") || "";
    if (!contentType.includes("application/json")) {
        if (response.status === 403) {
            throw new Error("Session security check failed (CSRF). Please refresh the page and try again.");
        }
        if (response.status === 429) {
            throw new Error("Too many sign-in attempts. Please wait a few minutes and try again.");
        }
        throw new Error(`Server error (${response.status}) during Google sign-in.`);
    }

    const data = await response.json();
    if (!response.ok || !data.ok) {
        throw new Error(data.error || "Could not verify Firebase sign-in.");
    }
    window.location.assign(data.redirect_url || "/accounts/profile/");
}

document.addEventListener("DOMContentLoaded", async () => {
    const configEl = document.getElementById("firebase-web-config");
    if (!configEl) return;

    let firebaseConfig;
    try {
        firebaseConfig = JSON.parse(configEl.textContent);
    } catch {
        return;
    }

    if (!firebaseConfig || !firebaseConfig.apiKey || !firebaseConfig.projectId) {
        return;
    }

    const app = getApps().length ? getApps()[0] : initializeApp(firebaseConfig);

    if (firebaseConfig.measurementId) {
        isSupported()
            .then((supported) => {
                if (supported) {
                    getAnalytics(app);
                }
            })
            .catch(() => {});
    }

    const googleBtn = document.querySelector("[data-firebase-google-btn]");
    if (!googleBtn) return;

    const feedbackEl = document.querySelector("[data-firebase-feedback]");
    const endpoint = googleBtn.dataset.endpoint;
    const nextUrl = googleBtn.dataset.next || "";
    const auth = getAuth(app);
    const provider = new GoogleAuthProvider();
    provider.setCustomParameters({ prompt: "select_account" });

    // Complete redirect-based sign-in automatically if browser used fallback redirect flow
    try {
        const redirectResult = await getRedirectResult(auth);
        if (redirectResult && redirectResult.user) {
            googleBtn.classList.add("is-loading");
            googleBtn.disabled = true;
            const idToken = await redirectResult.user.getIdToken();
            await exchangeTokenWithDjango(endpoint, idToken, nextUrl);
            return;
        }
    } catch (redirectErr) {
        if (feedbackEl) {
            feedbackEl.textContent = formatFirebaseError(redirectErr);
        }
    }

    googleBtn.addEventListener("click", async () => {
        const originalText = googleBtn.dataset.originalLabel || googleBtn.textContent;
        googleBtn.dataset.originalLabel = originalText;
        googleBtn.classList.add("is-loading");
        googleBtn.disabled = true;
        if (feedbackEl) feedbackEl.textContent = "";

        try {
            const credential = await signInWithPopup(auth, provider);
            const idToken = await credential.user.getIdToken();
            await exchangeTokenWithDjango(endpoint, idToken, nextUrl);
        } catch (err) {
            if (
                err &&
                (err.code === "auth/popup-blocked" ||
                    err.code === "auth/operation-not-supported-in-this-environment")
            ) {
                try {
                    await signInWithRedirect(auth, provider);
                    return;
                } catch (redirErr) {
                    if (feedbackEl) {
                        feedbackEl.textContent = formatFirebaseError(redirErr);
                    }
                }
            } else if (feedbackEl) {
                feedbackEl.textContent = formatFirebaseError(err);
            }
            googleBtn.classList.remove("is-loading");
            googleBtn.disabled = false;
        }
    });
});
