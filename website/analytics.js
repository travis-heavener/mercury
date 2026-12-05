/******************************************************************************
 * SHARED WEBSITE ANALYTICS
 ******************************************************************************/

// Load analytics and bind preference control on each page
(() => {
    const OPT_OUT_KEY = "mercury-analytics-opt-out";
    let enabled = false;
    let storageAvailable = true;

    // Fail closed when browser storage cannot be read
    try {
        enabled = localStorage.getItem(OPT_OUT_KEY) !== "1";
    } catch {
        storageAvailable = false;
    }

    if (enabled) {
        const pAnalytics = document.createElement("script");
        pAnalytics.src = "/_vercel/insights/script.js";
        pAnalytics.defer = true;
        document.head.appendChild(pAnalytics);
    }

    document.addEventListener("DOMContentLoaded", () => {
        const pStatus = document.getElementById("analytics-status");
        const pToggle = document.getElementById("analytics-toggle");
        if (!pStatus || !pToggle) return;

        if (!storageAvailable) {
            pStatus.textContent = "Analytics is disabled because browser storage is unavailable.";
            return;
        }

        pStatus.textContent = enabled ? "Analytics is enabled." : "Analytics is disabled.";
        pToggle.textContent = enabled ? "Disable analytics" : "Enable analytics";
        pToggle.hidden = false;
        pToggle.addEventListener("click", () => {
            try {
                if (enabled) localStorage.setItem(OPT_OUT_KEY, "1");
                else localStorage.removeItem(OPT_OUT_KEY);
                window.location.reload();
            } catch {
                pStatus.textContent = "Unable to save analytics preference.";
            }
        });
    });
})();
