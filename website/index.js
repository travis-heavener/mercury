/******************************************************************************
 * MERCURY RELEASE PORTAL SCRIPT
 ******************************************************************************/

const urlPrefix = "https://github.com/travis-heavener/mercury/releases/tag/";
const downloadPrefix = "https://github.com/travis-heavener/mercury/releases/download/";
const MAX_DISPLAYED_RELEASES = 5;
// Used to cache agent markdown content
let cachedAgentText = "";
let cachedReleases = [];
let latestPlatform = "windows";

// Initialize DOM bindings on document ready
document.addEventListener("DOMContentLoaded", () => {
    // Animate content as it enters view when motion is permitted
    initScrollEffects();

    // Fetch release catalogue
    fetch("releases.json")
        .then((resp) => resp.json())
        .then((json) => handleReleaseJSON(json))
        .catch(() => {
            const tbody = document.getElementById("latest-downloads");
            if (tbody) tbody.innerHTML = '<tr><td colspan="3">Unable to load releases. <a href="https://github.com/travis-heavener/mercury/releases">View releases on GitHub</a>.</td></tr>';
        });

    // Bind distro selector change event
    const pDistroSelect = document.getElementById("distro-select");
    if (pDistroSelect) {
        pDistroSelect.addEventListener("change", updateDistroView);
        updateDistroView();
    }

    for (const id of ["windows-arch", "linux-platform"]) {
        document.getElementById(id)?.addEventListener("change", () => {
            handleReleaseJSON(cachedReleases);
            const table = document.getElementById(id === "windows-arch" ? "downloads-windows-table" : "downloads-linux-table");
            const count = table?.querySelectorAll(".asset-link").length ?? 0;
            announceDownloads(`${id === "windows-arch" ? "Windows" : "Linux"} releases updated: ${count} available.`);
        });
    }
    // Select detected operating system and bind platform buttons
    const ua = navigator.userAgent || "";
    const platformName = (navigator.userAgentData?.platform || navigator.platform || "").toLowerCase();
    if (!/android|iphone|ipad|ipod/i.test(ua) && !navigator.userAgentData?.mobile &&
        (platformName.startsWith("linux") || /linux/i.test(ua))) {
        latestPlatform = "linux";
    }
    // Match initial quickstart command to detected download platform
    const quickstartPlatform = document.getElementById(`quickstart-${latestPlatform}`);
    if (quickstartPlatform) quickstartPlatform.checked = true;
    // Enable command copy controls when JavaScript is available
    for (const button of document.querySelectorAll(".quickstart-copy")) {
        button.hidden = false;
        button.addEventListener("click", async () => {
            if (!navigator.clipboard?.writeText) {
                showToast("Clipboard access unavailable");
                return;
            }
            try {
                await navigator.clipboard.writeText(button.parentElement.querySelector("code").textContent);
                showToast("Command copied to clipboard");
            } catch {
                showToast("Failed to copy command");
            }
        });
    }
    for (const button of document.querySelectorAll(".latest-platform")) {
        button.addEventListener("click", () => {
            latestPlatform = button.dataset.platform;
            updateLatestDownloads();
            const count = document.querySelectorAll("#latest-downloads .latest-download-link").length;
            announceDownloads(`${button.textContent.trim()} downloads updated: ${count} available.`);
        });
    }
    updateLatestDownloads();

    // Bind navigation anchors to switch distro delivery mode
    bindNavAnchors();

    // Bind agent markdown copy button
    const pAgentButton = document.getElementById("hero-copy-agent-btn");
    if (pAgentButton) pAgentButton.addEventListener("click", handleAgentCopyClick);

    // Handle initial URL hash navigation on load
    handleHashNavigation();
    window.addEventListener("hashchange", handleHashNavigation);

    // Update current copyright year
    const pYearElem = document.getElementById("current-year");
    if (pYearElem) pYearElem.textContent = (new Date()).getFullYear().toString();
});

// Announce download changes without moving keyboard focus
const announceDownloads = (message) => {
    const status = document.getElementById("download-status");
    if (status) status.textContent = message;
};

// Reveal sections and benchmark bars once as they enter the viewport
const initScrollEffects = () => {
    if (!("IntersectionObserver" in window) || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

    const items = document.querySelectorAll(".features-heading, .feature-card, #latest-release-div, .download-table-wrapper, .compat-footnote");
    const observer = new IntersectionObserver((entries) => {
        for (const entry of entries) {
            if (!entry.isIntersecting) continue;
            entry.target.classList.remove("reveal-pending");
            entry.target.classList.add("reveal-visible");
            observer.unobserve(entry.target);
        }
    }, { threshold: 0, rootMargin: "0px 0px -32px 0px" });
    for (const item of items) {
        item.classList.add("reveal-pending");
        observer.observe(item);
    }

    const barObserver = new IntersectionObserver((entries) => {
        for (const entry of entries) {
            if (!entry.isIntersecting) continue;
            entry.target.classList.add("bars-visible");
            barObserver.unobserve(entry.target);
        }
    }, { threshold: 0 });
    for (const group of document.querySelectorAll(".benchmark-group")) barObserver.observe(group);
};

// Used to switch Linux delivery mode and optionally scroll to target
const setDistroMode = (mode, targetId) => {
    const pDistroSelect = document.getElementById("distro-select");
    if (!pDistroSelect) return;

    pDistroSelect.value = mode;
    updateDistroView();

    if (targetId) {
        const pTarget = document.getElementById(targetId);
        if (pTarget) {
            const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
            pTarget.scrollIntoView({ behavior: reduceMotion ? "instant" : "smooth" });
        }
    }
};

// Used to bind click events on navigation anchors
const bindNavAnchors = () => {
    const pBuildAnchors = document.querySelectorAll("a[href='#build'], a[href='#build-instructions']");
    for (let i = 0; i < pBuildAnchors.length; ++i) {
        pBuildAnchors[i].addEventListener("click", (event) => {
            event.preventDefault();
            setDistroMode("diy", "build-instructions");
            history.pushState(null, "", event.currentTarget.getAttribute("href"));
        });
    }

    const pLinuxAnchors = document.querySelectorAll("a[href='#linux'], a[href='#linux-download-table']");
    for (let i = 0; i < pLinuxAnchors.length; ++i) {
        pLinuxAnchors[i].addEventListener("click", (event) => {
            event.preventDefault();
            setDistroMode("download", "linux-download-table");
            history.pushState(null, "", event.currentTarget.getAttribute("href"));
        });
    }
};

// Used to handle URL hash navigation state
const handleHashNavigation = () => {
    const hash = window.location.hash;
    if (hash === "#build" || hash === "#build-instructions") {
        setDistroMode("diy", "build-instructions");
    } else if (hash === "#linux" || hash === "#linux-download-table") {
        setDistroMode("download", "linux-download-table");
    }
};

// Used to toggle Linux downloads table vs build instructions
const updateDistroView = () => {
    const pDistroSelect = document.getElementById("distro-select");
    const pLinuxTable = document.getElementById("downloads-linux-table");
    const pBuildInstructions = document.getElementById("build-instructions");
    if (!pDistroSelect || !pLinuxTable || !pBuildInstructions) return;

    const val = (pDistroSelect.value || "").toString().trim();
    const pScrollContainer = pLinuxTable.closest(".table-scroll-container") || pLinuxTable;
    const pPlatformSelector = document.getElementById("linux-platform-selector");
    if (pPlatformSelector) pPlatformSelector.style.display = val === "download" ? "" : "none";

    if (val === "download") {
        pScrollContainer.style.display = "";
        pBuildInstructions.style.display = "none";
    } else {
        pScrollContainer.style.display = "none";
        pBuildInstructions.style.display = "block";
    }
};

// Used to resolve Linux archive asset prefix based on release version
// (Releases v0.28.4 - v0.29.2 use Debian_X.X.X.tar.gz instead of Linux_X.X.X.tar.gz)
const getLinuxPrefix = (name) => {
    const parts = name.substring(1).split(".");
    const major = parseInt(parts[0], 10);
    const minor = parseInt(parts[1], 10);
    const patch = parseInt(parts[2], 10);

    return (major === 0 &&
        (
            (minor === 28 && patch >= 4) ||
            (minor === 29 && patch <= 2)
        )) ? "Debian" : "Linux";
};

// Used to handle copy Markdown for AI agents
const handleAgentCopyClick = async (event) => {
    const pButton = event.currentTarget;
    if (!navigator.clipboard || !navigator.clipboard.writeText) {
        showToast("Clipboard access unavailable");
        return;
    }

    try {
        if (!cachedAgentText) {
            const resp = await fetch("llms.txt");
            if (!resp.ok) throw new Error("Failed to load llms.txt");
            cachedAgentText = await resp.text();
        }

        await navigator.clipboard.writeText(cachedAgentText);
        showToast("Copied Markdown for agents");

        // Provide temporary visual confirmation
        const pSpan = pButton.querySelector("span");
        if (pSpan) {
            const originalText = pSpan.textContent;
            pSpan.textContent = "Copied!";
            setTimeout(() => {
                pSpan.textContent = originalText;
            }, 2000);
        }
    } catch {
        showToast("Failed to copy Markdown");
    }
};

// Used to copy SHA-256 hash digest to system clipboard
const handleHashClick = async (event) => {
    const pTarget = event.currentTarget;
    const fullHash = pTarget.getAttribute("data-full-hash");
    if (!fullHash) return;

    if (!navigator.clipboard || !navigator.clipboard.writeText) {
        showToast("Clipboard access unavailable");
        return;
    }

    try {
        await navigator.clipboard.writeText(fullHash);
        showToast("SHA-256 copied to clipboard");
    } catch {
        showToast("Failed to copy hash");
    }
};

// Returns a hash copy button for a release archive
const createHashButton = (hash, label) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "hash-copy";
    const shortHash = `${hash.slice(0, 6)}…${hash.slice(-6)} ⧉`;
    button.textContent = shortHash;
    button.setAttribute("data-full-hash", hash);
    button.setAttribute("aria-label", `${shortHash} Copy SHA-256 for ${label}`);
    button.title = "Copy SHA-256 hash";
    button.addEventListener("click", handleHashClick);
    return button;
};

// Used to generate release table row element
const genRow = (name, timeString, downloadUrl, suffix, fullHash) => {
    const pRow = document.createElement("tr");

    pRow.innerHTML = `
        <td data-label="Version"><a class="version-link" href="${urlPrefix + name}">${name}</a></td>
        <td data-label="Released"><span class="date-badge">${timeString}</span></td>
        <td data-label="SHA-256" class="hash-digest"></td>
        <td data-label="Download"><a class="asset-link" href="${downloadUrl}"><span>${suffix}</span></a></td>
    `;

    const digest = pRow.querySelector(".hash-digest");
    if (fullHash) digest.appendChild(createHashButton(fullHash, `${name} ${suffix}`));
    else digest.textContent = "–";

    return pRow;
};

// Used to populate release download tables from JSON array
const handleReleaseJSON = (releases) => {
    const pWinTbody = document.querySelector("#downloads-windows-table > tbody");
    const pLinuxTbody = document.querySelector("#downloads-linux-table > tbody");
    if (!pWinTbody || !pLinuxTbody || !releases || releases.length === 0) return;
    cachedReleases = releases;
    pWinTbody.replaceChildren();
    pLinuxTbody.replaceChildren();
    const windowsArch = document.getElementById("windows-arch").value;
    const linuxPlatform = document.getElementById("linux-platform").value;
    const linuxTargets = {
        "glibc-x86_64": ["linuxHash", null],
        "glibc-arm64": ["linuxHashArm64", "Linux_arm64"],
        "musl-x86_64": ["linuxMuslHash", "Linux_musl_x86_64"],
        "musl-arm64": ["linuxMuslHashArm64", "Linux_musl_arm64"]
    };
    const [linuxKey, linuxPrefix] = linuxTargets[linuxPlatform];

    // Filter to most recent releases
    const recent = releases.slice(0, MAX_DISPLAYED_RELEASES);

    // Populate rows
    for (let i = 0; i < recent.length; ++i) {
        const item = recent[i];
        const name = item.name;
        const date = item.date;
        const winHash = item[windowsArch === "arm64" ? "winHashArm64" : "winHash"] || "";
        const linuxHash = item[linuxKey] || "";

        // Resolve asset filenames and download URLs
        const winSuffix = (windowsArch === "arm64" ? "Windows_arm64_" : "Windows_") + name.replaceAll(".", "_") + ".zip";
        const linuxSuffix = `${linuxPrefix || getLinuxPrefix(name)}_` + name.replaceAll(".", "_") + ".tar.gz";
        const winUrl = downloadPrefix + name + "/" + winSuffix;
        const linuxUrl = downloadPrefix + name + "/" + linuxSuffix;

        // Format locale timestamp
        const timeString = new Date(date).toLocaleDateString("en-US");

        // Append generated elements to respective tables
        const pWinRow = genRow(name, timeString, winUrl, winSuffix, winHash);
        const pLinuxRow = genRow(name, timeString, linuxUrl, linuxSuffix, linuxHash);

        if (windowsArch === "x64" || winHash) pWinTbody.appendChild(pWinRow);
        if (linuxPlatform === "glibc-x86_64" || linuxHash) pLinuxTbody.appendChild(pLinuxRow);
    }

    for (const tbody of [pWinTbody, pLinuxTbody]) {
        if (!tbody.children.length) {
            const row = document.createElement("tr");
            row.innerHTML = '<td colspan="4">No matching binaries in recent releases.</td>';
            tbody.appendChild(row);
        }
    }

    // Update latest release table
    updateLatestDownloads();
};

// Used to display latest downloads for selected operating system
const updateLatestDownloads = () => {
    for (const button of document.querySelectorAll(".latest-platform")) {
        button.setAttribute("aria-pressed", String(button.dataset.platform === latestPlatform));
    }
    const tbody = document.getElementById("latest-downloads");
    if (!tbody || !cachedReleases.length) return;
    const latest = cachedReleases[0];
    const tag = document.getElementById("latest-release-link");
    if (tag) {
        tag.textContent = latest.name;
        tag.href = urlPrefix + latest.name;
    }
    const version = latest.name.replaceAll(".", "_");
    const builds = latestPlatform === "windows" ? [
        ["x64", "winHash", "Windows", ".zip", true],
        ["ARM64", "winHashArm64", "Windows_arm64", ".zip", false]
    ] : [
        ["x86_64 · glibc", "linuxHash", getLinuxPrefix(latest.name), ".tar.gz", true],
        ["ARM64 · glibc", "linuxHashArm64", "Linux_arm64", ".tar.gz", false],
        ["x86_64 · musl", "linuxMuslHash", "Linux_musl_x86_64", ".tar.gz", false],
        ["ARM64 · musl", "linuxMuslHashArm64", "Linux_musl_arm64", ".tar.gz", false]
    ];

    tbody.replaceChildren();
    for (const [label, hashKey, prefix, extension, legacy] of builds) {
        if (!legacy && !latest[hashKey]) continue;
        const row = document.createElement("tr");
        const build = document.createElement("td");
        const digest = document.createElement("td");
        const download = document.createElement("td");
        const link = document.createElement("a");
        const filename = `${prefix}_${version}${extension}`;
        build.textContent = label;
        const hash = latest[hashKey];
        if (hash) {
            digest.appendChild(createHashButton(hash, `${latestPlatform} ${label}`));
        } else {
            digest.textContent = "–";
        }
        link.href = `${downloadPrefix}${latest.name}/${filename}`;
        link.className = "latest-download-link";
        link.textContent = "Download";
        link.setAttribute("aria-label", `Download ${latestPlatform} ${label} (${filename})`);
        download.appendChild(link);
        row.appendChild(build);
        row.appendChild(digest);
        row.appendChild(download);
        tbody.appendChild(row);
    }
};

// Used to display transient feedback toast
const showToast = (msg) => {
    // Remove existing toasts
    const pExisting = document.querySelectorAll(".toast");
    for (let i = 0; i < pExisting.length; ++i) {
        pExisting[i].remove();
    }

    // Construct toast container
    const pModal = document.createElement("div");
    pModal.className = "toast";
    pModal.setAttribute("role", "status");

    // Append message label
    const pText = document.createElement("p");
    pText.textContent = msg;
    pModal.appendChild(pText);

    // Append animated timer bar
    const pProgress = document.createElement("div");
    pProgress.className = "progress-bar";
    pModal.appendChild(pProgress);

    document.body.appendChild(pModal);

    // Schedule fade out and removal
    setTimeout(() => {
        pModal.classList.add("fade-out");
        setTimeout(() => pModal.remove(), 200);
    }, 2600);
};
