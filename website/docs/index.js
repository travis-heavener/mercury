/******************************************************************************
 * CONFIGURATION REFERENCE NAVIGATION
 ******************************************************************************/

// Synchronize sidebar categories and scroll position with URL anchor
const syncDocsNavigation = () => {
    const groups = [...document.querySelectorAll(".docs-group")];
    if (!groups.length) return;

    let anchor = "";
    try {
        anchor = decodeURIComponent(window.location.hash.slice(1));
    } catch {
        // Treat malformed URL encoding as an invalid anchor
    }

    const target = anchor ? document.getElementById(anchor) : null;
    const content = document.querySelector(".docs-content");
    const validTarget = target && content && content.contains(target) ? target : null;
    const links = new Map();
    for (const group of groups) {
        for (const link of group.querySelectorAll('a[href^="#"]')) {
            const href = link.getAttribute("href").slice(1);
            if (!links.has(href)) links.set(href, []);
            links.get(href).push(group);
        }
    }

    let activeGroups = validTarget ? links.get(anchor) : null;
    if (validTarget && !activeGroups) {
        // Match nested headings to their nearest preceding listed setting
        for (const heading of content.querySelectorAll("h1[id], h2[id], h3[id], h4[id], h5[id], h6[id]")) {
            if (heading !== validTarget && !(heading.compareDocumentPosition(validTarget) & Node.DOCUMENT_POSITION_FOLLOWING)) break;
            if (links.has(heading.id)) activeGroups = links.get(heading.id);
        }
    }
    if (!activeGroups) {
        // Select first category in each navigation when anchor is absent or unknown
        const parents = new Set();
        activeGroups = groups.filter((group) => {
            if (parents.has(group.parentElement)) return false;
            parents.add(group.parentElement);
            return true;
        });
    }
    for (const group of groups) group.open = activeGroups.includes(group);
    const navigation = document.querySelector(".docs-sidebar > details");
    if (navigation) navigation.open = true;

    const behavior = window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth";
    if (validTarget) validTarget.scrollIntoView({ behavior, block: "start" });
    else window.scrollTo({ top: 0, behavior });
};

// Close mobile menu after selection, outside clicks, or Escape
document.addEventListener("DOMContentLoaded", () => {
    syncDocsNavigation();
    const menu = document.querySelector(".docs-mobile-menu");
    if (!menu) return;

    menu.addEventListener("click", (event) => {
        if (event.target.closest("a")) menu.open = false;
    });
    document.addEventListener("click", (event) => {
        if (menu.open && !menu.contains(event.target)) menu.open = false;
    });
    document.addEventListener("keydown", (event) => {
        if (event.key === "Escape" && menu.open) {
            menu.open = false;
            menu.querySelector("summary").focus();
        }
    });
});
window.addEventListener("hashchange", () => {
    syncDocsNavigation();
    const menu = document.querySelector(".docs-mobile-menu");
    if (menu) menu.open = false;
});
