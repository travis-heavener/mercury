"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const source = fs.readFileSync("website/analytics.js", "utf8");
const key = "mercury-analytics-opt-out";

// Verify both page templates load shared script and expose preference control
for (const [path, script] of [["website/index.html", "analytics.js"], ["build_tools/docs/docs_template.html", "../analytics.js"]]) {
    const html = fs.readFileSync(path, "utf8");
    assert.ok(html.includes(`src="${script}"`));
    assert.ok(html.includes('id="analytics-status"'));
    assert.ok(html.includes('id="analytics-toggle"'));
}

// Exercise shared preference state as each page loads
const loadPage = (storage, blocked = false, failWrite = false) => {
    const scripts = [];
    const status = {};
    const toggle = { hidden: true, addEventListener: (type, callback) => { toggle.click = callback; } };
    let ready;
    let reloads = 0;
    const document = {
        head: { appendChild: (script) => scripts.push(script.src) },
        createElement: () => ({}),
        addEventListener: (type, callback) => { if (type === "DOMContentLoaded") ready = callback; },
        getElementById: (id) => id === "analytics-status" ? status : toggle
    };
    const localStorage = {
        getItem: (name) => { if (blocked) throw new Error("blocked"); return storage.get(name) || null; },
        setItem: (name, value) => { if (failWrite) throw new Error("blocked"); storage.set(name, value); },
        removeItem: (name) => { if (failWrite) throw new Error("blocked"); storage.delete(name); }
    };
    const window = { location: { reload: () => { reloads++; } } };
    vm.runInNewContext(source, { document, localStorage, window });
    ready();
    return { scripts, status, toggle, get reloads() { return reloads; } };
};

const storage = new Map();
let home = loadPage(storage);
assert.deepEqual(home.scripts, ["/_vercel/insights/script.js"]);
assert.equal(home.toggle.textContent, "Disable analytics");
home.toggle.click();
assert.equal(storage.get(key), "1");
assert.equal(home.reloads, 1);

// Keep homepage preference when navigating to documentation
let docs = loadPage(storage);
assert.deepEqual(docs.scripts, []);
assert.equal(docs.toggle.textContent, "Enable analytics");
docs.toggle.click();
assert.equal(storage.has(key), false);
assert.equal(docs.reloads, 1);
home = loadPage(storage);
assert.deepEqual(home.scripts, ["/_vercel/insights/script.js"]);

docs = loadPage(new Map(), true);
assert.deepEqual(docs.scripts, []);
assert.equal(docs.toggle.hidden, true);
assert.match(docs.status.textContent, /storage is unavailable/);

docs = loadPage(new Map(), false, true);
docs.toggle.click();
assert.equal(docs.reloads, 0);
assert.match(docs.status.textContent, /Unable to save/);
console.log("Shared website analytics checks passed");
