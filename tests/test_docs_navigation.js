"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

// Simulate documentation anchors and sidebar groups
const events = {};
const menuEvents = {};
const scrolls = [];
const navigation = { open: false };
const desktopParent = {};
const mobileParent = {};
let focused = false;
const menu = {
    open: false,
    addEventListener: (type, callback) => { menuEvents[type] = callback; },
    contains: (target) => target.insideMenu === true,
    querySelector: () => ({ focus: () => { focused = true; } })
};
const headings = ["port", "fastcgi", "schema"].map((id, index) => ({
    id,
    index,
    compareDocumentPosition(other) { return other.index > this.index ? 4 : 2; },
    scrollIntoView(options) { scrolls.push({ id, ...options }); }
}));
const makeGroup = (id, parent) => ({
    open: true,
    parentElement: parent,
    querySelectorAll: () => [{ getAttribute: () => `#${id}` }]
});
const groups = [makeGroup("port", desktopParent), makeGroup("fastcgi", desktopParent),
    makeGroup("port", mobileParent), makeGroup("fastcgi", mobileParent)];
const content = {
    contains: (target) => headings.includes(target),
    querySelectorAll: () => headings
};
const document = {
    querySelectorAll: () => groups,
    querySelector: (selector) => ({ ".docs-content": content, ".docs-sidebar > details": navigation,
        ".docs-mobile-menu": menu }[selector]),
    getElementById: (id) => headings.find((heading) => heading.id === id),
    addEventListener: (type, callback) => { events[type] = callback; }
};
let reducedMotion = false;
let mobile = false;
const window = {
    location: { hash: "" },
    matchMedia: (query) => ({ matches: query.includes("max-width") ? mobile : reducedMotion }),
    scrollTo: (options) => scrolls.push(options),
    addEventListener: (type, callback) => { events[type] = callback; }
};

vm.runInNewContext(fs.readFileSync("website/docs/index.js", "utf8"), {
    document, window, Node: { DOCUMENT_POSITION_FOLLOWING: 4 }
});

// Check initial, valid, nested, invalid, and reduced-motion navigation
events.DOMContentLoaded();
assert.deepEqual(groups.map((group) => group.open), [true, false, true, false]);
assert.equal(scrolls.at(-1).top, 0);
assert.equal(scrolls.at(-1).behavior, "smooth");

window.location.hash = "#fastcgi";
events.hashchange();
assert.deepEqual(groups.map((group) => group.open), [false, true, false, true]);
assert.equal(scrolls.at(-1).id, "fastcgi");
assert.equal(navigation.open, true);

window.location.hash = "#schema";
events.hashchange();
assert.deepEqual(groups.map((group) => group.open), [false, true, false, true]);
assert.equal(scrolls.at(-1).id, "schema");

reducedMotion = true;
window.location.hash = "#missing";
events.hashchange();
assert.deepEqual(groups.map((group) => group.open), [true, false, true, false]);
assert.equal(scrolls.at(-1).top, 0);
assert.equal(scrolls.at(-1).behavior, "instant");

window.location.hash = "#%broken";
events.hashchange();
assert.deepEqual(groups.map((group) => group.open), [true, false, true, false]);
assert.equal(scrolls.at(-1).top, 0);

mobile = true;
window.location.hash = "#fastcgi";
events.hashchange();
assert.deepEqual(groups.map((group) => group.open), [false, true, false, true]);
assert.equal(navigation.open, true);
assert.equal(scrolls.at(-1).id, "fastcgi");

// Check mobile menu dismissal and keyboard focus
menu.open = true;
menuEvents.click({ target: { closest: () => ({}) } });
assert.equal(menu.open, false);
menu.open = true;
events.click({ target: { insideMenu: false } });
assert.equal(menu.open, false);
menu.open = true;
events.keydown({ key: "Escape" });
assert.equal(menu.open, false);
assert.equal(focused, true);
console.log("Documentation navigation checks passed");
