// Browser driver for the Bisim pilot journeys. It reads one JSON command per line on stdin and
// answers with one JSON line on stdout. Each named context is an isolated browser context with
// its own cookie jar, so one actor in one scenario never shares state with another.
import { createRequire } from "node:module";
import { createInterface } from "node:readline";

const require = createRequire(new URL("../viewer/package.json", import.meta.url));
const { chromium, request: apiRequest } = require("@playwright/test");

const browser = await chromium.launch({ headless: true });
const contexts = new Map();

function extract() {
  const text = (node) => (node ? node.textContent.trim() : null);
  const whoami = document.querySelector("#whoami");
  const error = document.querySelector("p.error");
  const pager = document.querySelector("#pager");
  const list = document.querySelector("#list");
  const form = document.querySelector("form input#title");
  return {
    path: location.pathname + location.search,
    heading: text(document.querySelector("h1")),
    whoami: whoami ? { username: whoami.dataset.username, name: text(whoami) } : null,
    error: error ? { code: error.dataset.code, text: text(error) } : null,
    tags: [...document.querySelectorAll("#tags a.tag")].map((a) => ({
      name: a.dataset.name,
      count: Number(a.dataset.count),
    })),
    list: list ? { tag: list.dataset.tag, archived: Number(list.dataset.archived) } : null,
    rows: [...document.querySelectorAll("#list li.bm")].map((li) => ({
      id: Number(li.dataset.id),
      archived: Number(li.dataset.archived),
      title: text(li.querySelector("a.title")),
      url: li.querySelector("a.title").getAttribute("href"),
      tags: [...li.querySelectorAll(".chip")].map((c) => text(c)),
      actions: [...li.querySelectorAll("button")].map((b) => b.className),
    })),
    pager: pager
      ? {
          page: Number(pager.dataset.page),
          pages: Number(pager.dataset.pages),
          total: Number(pager.dataset.total),
        }
      : null,
    form: form
      ? {
          title: document.querySelector("#title").value,
          url: document.querySelector("#url").value,
          tags: document.querySelector("#tags-input").value,
        }
      : null,
    outline: outline(),
  };

  // Application-independent view: text fragments, links and forms in document order.
  function outline() {
    const squeeze = (value) => (value ?? "").replace(/\s+/g, " ").trim();
    const texts = [];
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      const value = squeeze(walker.currentNode.nodeValue);
      if (value && !walker.currentNode.parentElement.closest("script,style,noscript,template"))
        texts.push(value);
    }
    const field = (item) => ({
      name: item.name,
      type: item.type,
      value: item.value,
      checked: Boolean(item.checked),
      disabled: item.disabled,
    });
    return {
      title: squeeze(document.title),
      texts,
      links: [...document.querySelectorAll("a[href]")].map((a) => ({
        text: squeeze(a.textContent),
        href: a.getAttribute("href").trim(),
      })),
      forms: [...document.querySelectorAll("form")].map((form) => ({
        action: (form.getAttribute("action") ?? "").trim(),
        method: form.method,
        fields: [...form.elements].map(field),
      })),
    };
  }
}

async function open({ ctx, base }) {
  if (contexts.has(ctx)) throw new Error("context exists");
  const context = await browser.newContext({ baseURL: base });
  const page = await context.newPage();
  page.setDefaultTimeout(5000);
  const state = { context, page, base, last: { status: null }, trail: [] };
  // Both applications are untrusted: their pages load nothing from outside.
  await context.route(
    (url) => url.origin !== new URL(base).origin,
    (route) => route.abort(),
  );
  page.on("request", (req) => {
    if (req.isNavigationRequest() && req.frame() === page.mainFrame()) {
      const url = new URL(req.url());
      state.trail.push({ method: req.method(), path: url.pathname + url.search });
    }
  });
  page.on("response", (response) => {
    const req = response.request();
    if (req.isNavigationRequest() && req.frame() === page.mainFrame()) {
      state.last = { status: response.status() };
    }
  });
  contexts.set(ctx, state);
  return {};
}

function pick(ctx) {
  const state = contexts.get(ctx);
  if (!state) throw new Error("unknown context");
  return state;
}

async function settled(state) {
  await state.page.waitForLoadState("load");
  return { status: state.last.status };
}

async function sendRequest(state, args) {
  const options = { maxRedirects: 0, failOnStatusCode: false, headers: args.headers ?? {} };
  if (args.json !== undefined) options.data = args.json;
  if (args.form !== undefined) options.form = args.form;
  let api = state?.context.request;
  let own = null;
  if (typeof args.cookie === "string" || !state) {
    own = await apiRequest.newContext({
      baseURL: args.base ?? state.base,
      extraHTTPHeaders: args.cookie ? { cookie: `sid=${args.cookie}` } : {},
    });
    api = own;
  }
  try {
    const response = await api.fetch(args.path, { method: args.method, ...options });
    const headers = response.headers();
    const text = await response.text();
    let json = null;
    try {
      json = text ? JSON.parse(text) : null;
    } catch {
      json = null;
    }
    return {
      status: response.status(),
      location: headers.location ?? null,
      setCookie: headers["set-cookie"] ?? null,
      contentType: (headers["content-type"] ?? "").split(";")[0],
      json,
      text: json === null ? text.slice(0, 2000) : null,
    };
  } finally {
    if (own) await own.dispose();
  }
}

const commands = {
  open,
  async goto({ ctx, path }) {
    const state = pick(ctx);
    state.last = { status: null };
    await state.page.goto(path);
    return settled(state);
  },
  async reload({ ctx }) {
    const state = pick(ctx);
    state.last = { status: null };
    await state.page.reload();
    return settled(state);
  },
  async fill({ ctx, selector, value }) {
    const item = pick(ctx).page.locator(selector).first();
    const kind = await item.evaluate((node) => (node.tagName === "SELECT" ? "select" : node.type));
    if (kind === "select") await item.selectOption(value);
    else if (kind === "checkbox" || kind === "radio")
      await item.setChecked(!["", "0", "false", "off"].includes(value));
    else await item.fill(value);
    return {};
  },
  async click({ ctx, selector }) {
    const state = pick(ctx);
    state.last = { status: null };
    await state.page.click(selector);
    return settled(state);
  },
  async value({ ctx, selector }) {
    return { value: await pick(ctx).page.inputValue(selector) };
  },
  async read({ ctx }) {
    const state = pick(ctx);
    const page = await state.page.evaluate(extract);
    page.outline.requests = state.trail.splice(0);
    return { page };
  },
  async cookie({ ctx }) {
    const cookies = await pick(ctx).context.cookies();
    return { value: cookies.find((c) => c.name === "sid")?.value ?? null };
  },
  async request(args) {
    return sendRequest(args.ctx ? pick(args.ctx) : null, args);
  },
  async close({ ctx }) {
    const state = pick(ctx);
    contexts.delete(ctx);
    await state.context.close();
    return {};
  },
  async ping() {
    return { version: browser.version() };
  },
};

const lines = createInterface({ input: process.stdin });
const pending = new Set();
for await (const line of lines) {
  if (!line.trim()) continue;
  const message = JSON.parse(line);
  if (message.cmd === "quit") break;
  const job = (async () => {
    let reply;
    try {
      reply = { id: message.id, ok: true, result: await commands[message.cmd](message.args ?? {}) };
    } catch (error) {
      reply = { id: message.id, ok: false, error: String(error.message ?? error).slice(0, 300) };
    }
    process.stdout.write(`${JSON.stringify(reply)}\n`);
  })();
  pending.add(job);
  job.finally(() => pending.delete(job));
}
await Promise.allSettled(pending);
for (const state of contexts.values()) await state.context.close();
await browser.close();
