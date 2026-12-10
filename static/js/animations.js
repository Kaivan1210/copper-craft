document.addEventListener("DOMContentLoaded", () => {
    // Full-Width 5-Slide Multi-Theme Copper Craft Hero Banner Slider
    const slider = document.querySelector("[data-hero-slider]");
    if (slider) {
        const slides = Array.from(slider.querySelectorAll("[data-hero-slide]"));
        const dots = Array.from(slider.querySelectorAll("[data-hero-dot]"));
        const prevBtn = slider.querySelector("[data-hero-prev]");
        const nextBtn = slider.querySelector("[data-hero-next]");
        let activeIdx = 0;
        let autoTimer = null;

        const goToSlide = (index) => {
            if (!slides.length) return;
            activeIdx = (index + slides.length) % slides.length;
            slides.forEach((slide, i) => {
                const isCurr = i === activeIdx;
                slide.classList.toggle("is-active", isCurr);
                slide.setAttribute("aria-hidden", String(!isCurr));
            });
            dots.forEach((dot, i) => {
                const isCurr = i === activeIdx;
                dot.classList.toggle("is-active", isCurr);
                dot.setAttribute("aria-selected", String(isCurr));
            });
            slider.dataset.slideIndex = String(activeIdx);
        };

        const stopCycle = () => {
            if (autoTimer) {
                window.clearInterval(autoTimer);
                autoTimer = null;
            }
        };

        const startCycle = () => {
            if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
                return;
            }
            stopCycle();
            autoTimer = window.setInterval(() => {
                goToSlide(activeIdx + 1);
            }, 4500);
        };

        if (prevBtn) {
            prevBtn.addEventListener("click", () => {
                goToSlide(activeIdx - 1);
                startCycle();
            });
        }
        if (nextBtn) {
            nextBtn.addEventListener("click", () => {
                goToSlide(activeIdx + 1);
                startCycle();
            });
        }
        dots.forEach((dot) => {
            dot.addEventListener("click", () => {
                const idx = parseInt(dot.dataset.heroDot || "0", 10);
                goToSlide(idx);
                startCycle();
            });
        });

        slider.addEventListener("mouseenter", stopCycle);
        slider.addEventListener("mouseleave", startCycle);
        goToSlide(0);
        startCycle();
    }

    if (typeof window.gsap === "undefined") {
        return;
    }

    const prefersReducedMotion = window.matchMedia(
        "(prefers-reduced-motion: reduce)"
    ).matches;
    if (prefersReducedMotion) {
        return;
    }

    if (typeof window.ScrollTrigger !== "undefined") {
        window.gsap.registerPlugin(window.ScrollTrigger);
    }

    const hero = document.querySelector("[data-gsap-hero]");
    if (hero) {
        const heroTargets = hero.querySelectorAll(".hero-luxury__content > *");
        if (heroTargets.length) {
            window.gsap.from(heroTargets, {
                y: 22,
                opacity: 0,
                duration: 0.75,
                stagger: 0.09,
                ease: "power3.out",
                clearProps: "transform,opacity",
            });
        }
    }

    document.querySelectorAll("[data-gsap-stagger]").forEach((grid) => {
        const children = grid.children;
        if (!children.length) return;

        const animationConfig = {
            y: 18,
            opacity: 0,
            duration: 0.55,
            stagger: 0.07,
            ease: "power2.out",
            clearProps: "transform,opacity",
        };

        if (typeof window.ScrollTrigger !== "undefined") {
            animationConfig.scrollTrigger = {
                trigger: grid,
                start: "top 86%",
                once: true,
            };
        }

        window.gsap.from(children, animationConfig);
    });
});
