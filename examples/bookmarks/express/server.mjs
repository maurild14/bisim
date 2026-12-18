// Synthetic bookmark manager (reference implementation): Express, server-rendered HTML,
// a JSON API and SQLite through the built-in node:sqlite module.
import { createHash, randomUUID } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import express from "express";

const PAGE_SIZE = 3;

const SCHEMA = `
CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE,
  display_name TEXT NOT NULL, password_sha256 TEXT NOT NULL);
CREATE TABLE bookmarks(id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id INTEGER NOT NULL
  REFERENCES users(id), title TEXT NOT NULL, url TEXT NOT NULL,
  archived INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
CREATE TABLE tags(id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id INTEGER NOT NULL,
  name TEXT NOT NULL, UNIQUE(owner_id, name));
CREATE TABLE bookmark_tags(bookmark_id INTEGER NOT NULL, tag_id INTEGER NOT NULL,
  PRIMARY KEY(bookmark_id, tag_id));
CREATE TABLE sessions(token TEXT PRIMARY KEY, user_id INTEGER NOT NULL);
CREATE TABLE idempotency(owner_id INTEGER NOT NULL, key TEXT NOT NULL,
  bookmark_id INTEGER NOT NULL, PRIMARY KEY(owner_id, key));
`;

function option(name) {
  const index = process.argv.indexOf(`--${name}`);
  return index > 0 ? process.argv[index + 1] : undefined;
}

const port = Number(option("port") ?? 0);
const dbPath = option("db");
const seedPath = option("seed");
if (!dbPath || !seedPath) {
  console.error("usage: server.mjs --port N --db FILE --seed FILE");
  process.exit(2);
}

const fresh = !existsSync(dbPath);
const db = new DatabaseSync(dbPath);
db.exec("PRAGMA busy_timeout = 5000");

function tx(work) {
  db.exec("BEGIN IMMEDIATE");
  try {
    const result = work();
    db.exec("COMMIT");
    return result;
  } catch (error) {
    db.exec("ROLLBACK");
    throw error;
  }
}

function tagIds(ownerId, names) {
  return names.map((name) => {
    db.prepare("INSERT OR IGNORE INTO tags(owner_id, name) VALUES (?, ?)").run(ownerId, name);
    return db.prepare("SELECT id FROM tags WHERE owner_id = ? AND name = ?").get(ownerId, name).id;
  });
}

function setTags(bookmarkId, ownerId, names) {
  db.prepare("DELETE FROM bookmark_tags WHERE bookmark_id = ?").run(bookmarkId);
  for (const id of tagIds(ownerId, names)) {
    db.prepare("INSERT INTO bookmark_tags(bookmark_id, tag_id) VALUES (?, ?)").run(bookmarkId, id);
  }
}

if (fresh) {
  const seed = JSON.parse(readFileSync(seedPath, "utf8"));
  db.exec(SCHEMA);
  tx(() => {
    const owners = {};
    for (const user of seed.users) {
      owners[user.username] = user.id;
      db.prepare(
        "INSERT INTO users(id, username, display_name, password_sha256) VALUES (?, ?, ?, ?)",
      ).run(user.id, user.username, user.display_name, user.password_sha256);
    }
    for (const row of seed.bookmarks) {
      db.prepare(
        "INSERT INTO bookmarks(id, owner_id, title, url, archived, created_at) VALUES (?, ?, ?, ?, ?, ?)",
      ).run(row.id, owners[row.owner], row.title, row.url, row.archived ? 1 : 0, row.created_at);
      setTags(row.id, owners[row.owner], row.tags);
    }
    for (const id of seed.deleted_ids) {
      db.prepare(
        "INSERT INTO bookmarks(id, owner_id, title, url, created_at) VALUES (?, 3, 'gone', 'https://example.test/gone', '2024-01-01T00:00:00Z')",
      ).run(id);
      db.prepare("DELETE FROM bookmarks WHERE id = ?").run(id);
    }
  });
}

const escapeHtml = (value) =>
  String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&#34;")
    .replaceAll("'", "&#39;");

function page(user, content) {
  const header = user
    ? `<span id="whoami" data-username="${escapeHtml(user.username)}">${escapeHtml(user.display_name)}</span>
<form method="post" action="/logout"><button id="logout" type="submit">Log out</button></form>`
    : "";
  return `<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Bookmarks</title></head>
<body>
<header>${header}</header>
<main>
${content}
</main>
</body>
</html>
`;
}

function errorPage(user, code, message) {
  return page(user, `<h1>Error</h1>\n<p class="error" data-code="${code}">${escapeHtml(message)}</p>`);
}

const MESSAGES = {
  unauthenticated: "Sign in required",
  invalid_credentials: "Invalid credentials",
  forbidden: "Forbidden",
  not_found: "Not found",
  invalid: "Invalid input",
  already_archived: "Already archived",
  not_archived: "Not archived",
  bad_request: "Bad request",
};

function bookmarkTags(id) {
  return db
    .prepare(
      "SELECT t.name FROM tags t JOIN bookmark_tags bt ON bt.tag_id = t.id WHERE bt.bookmark_id = ? ORDER BY t.name",
    )
    .all(id)
    .map((row) => row.name);
}

function bookmarkJson(row) {
  return {
    id: row.id,
    title: row.title,
    url: row.url,
    archived: row.archived === 1,
    tags: bookmarkTags(row.id),
    created_at: row.created_at,
  };
}

function cleanTags(value) {
  const names = Array.isArray(value) ? value : String(value ?? "").split(",");
  const out = [];
  for (const item of names) {
    const name = typeof item === "string" ? item.trim() : "";
    if (name && !out.includes(name)) out.push(name);
  }
  return out;
}

function validate(title, url) {
  const t = typeof title === "string" ? title.trim() : "";
  const u = typeof url === "string" ? url.trim() : "";
  if (!t || t.length > 200 || !/^https?:\/\/\S+$/.test(u)) return null;
  return { title: t, url: u };
}

function pageNumber(value) {
  return typeof value === "string" && /^\d+$/.test(value) ? Number(value) : 1;
}

function listBookmarks(user, query) {
  const archived = query.archived === "1" ? 1 : 0;
  const tag = typeof query.tag === "string" && query.tag ? query.tag : "";
  let where = "b.owner_id = ? AND b.archived = ?";
  const params = [user.id, archived];
  if (tag) {
    where +=
      " AND EXISTS (SELECT 1 FROM bookmark_tags bt JOIN tags t ON t.id = bt.tag_id WHERE bt.bookmark_id = b.id AND t.name = ?)";
    params.push(tag);
  }
  const total = db.prepare(`SELECT COUNT(*) AS n FROM bookmarks b WHERE ${where}`).get(...params).n;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const current = Math.min(Math.max(pageNumber(query.page), 1), pages);
  const rows = db
    .prepare(`SELECT b.* FROM bookmarks b WHERE ${where} ORDER BY b.id DESC LIMIT ? OFFSET ?`)
    .all(...params, PAGE_SIZE, (current - 1) * PAGE_SIZE);
  return { items: rows.map(bookmarkJson), page: current, pages, total, tag, archived };
}

function tagCounts(user) {
  return db
    .prepare(
      `SELECT t.name AS name, COUNT(*) AS count FROM tags t
       JOIN bookmark_tags bt ON bt.tag_id = t.id JOIN bookmarks b ON b.id = bt.bookmark_id
       WHERE t.owner_id = ? AND b.archived = 0 GROUP BY t.id ORDER BY t.name`,
    )
    .all(user.id)
    .map((row) => ({ name: row.name, count: row.count }));
}

function renderList(user, query) {
  const data = listBookmarks(user, query);
  const cloud = tagCounts(user)
    .map(
      (t) =>
        `<a class="tag" data-name="${escapeHtml(t.name)}" data-count="${t.count}" href="/?tag=${encodeURIComponent(t.name)}">${escapeHtml(t.name)} (${t.count})</a>`,
    )
    .join("\n");
  const items = data.items
    .map((b) => {
      const chips = b.tags.map((t) => `<span class="chip">${escapeHtml(t)}</span>`).join("");
      const toggle = b.archived
        ? `<form method="post" action="/bookmarks/${b.id}/restore"><button class="restore" type="submit">Restore</button></form>`
        : `<form method="post" action="/bookmarks/${b.id}/archive"><button class="archive" type="submit">Archive</button></form>`;
      return `<li class="bm" data-id="${b.id}" data-archived="${b.archived ? 1 : 0}"><a class="title" href="${escapeHtml(b.url)}">${escapeHtml(b.title)}</a> <span class="tags">${chips}</span> <a class="edit" href="/bookmarks/${b.id}/edit">Edit</a> ${toggle} <form method="post" action="/bookmarks/${b.id}/delete"><button class="delete" type="submit">Delete</button></form></li>`;
    })
    .join("\n");
  return page(
    user,
    `<h1>Bookmarks</h1>
<nav id="tags">${cloud}</nav>
<p><a id="new-link" href="/new">New bookmark</a> <a id="archived-link" href="/?archived=1">Archived</a></p>
<ul id="list" data-tag="${escapeHtml(data.tag)}" data-archived="${data.archived}">
${items}
</ul>
<nav id="pager" data-page="${data.page}" data-pages="${data.pages}" data-total="${data.total}">Page ${data.page} of ${data.pages}</nav>`,
  );
}

function renderForm(user, action, values, token) {
  const hidden = token ? `<input type="hidden" name="token" value="${token}">` : "";
  return page(
    user,
    `<h1>${token ? "New bookmark" : "Edit bookmark"}</h1>
<form method="post" action="${action}">
${hidden}
<label>Title <input id="title" name="title" value="${escapeHtml(values.title)}"></label>
<label>URL <input id="url" name="url" value="${escapeHtml(values.url)}"></label>
<label>Tags <input id="tags-input" name="tags" value="${escapeHtml(values.tags)}"></label>
<button id="save" type="submit">Save</button>
</form>`,
  );
}

function renderLogin(message) {
  const error = message
    ? `<p class="error" data-code="invalid_credentials">${escapeHtml(message)}</p>`
    : "";
  return page(
    null,
    `<h1>Sign in</h1>
${error}
<form method="post" action="/login">
<label>Username <input id="username" name="username"></label>
<label>Password <input id="password" name="password" type="password"></label>
<button id="login-submit" type="submit">Sign in</button>
</form>`,
  );
}

function sessionToken(req) {
  for (const part of (req.headers.cookie ?? "").split(";")) {
    const [name, ...rest] = part.trim().split("=");
    if (name === "sid") return rest.join("=");
  }
  return "";
}

function currentUser(req) {
  const token = sessionToken(req);
  if (!token) return null;
  return (
    db
      .prepare(
        "SELECT u.id, u.username, u.display_name FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token = ?",
      )
      .get(token) ?? null
  );
}

const publicUser = (user) => ({ id: user.id, username: user.username, display_name: user.display_name });

function startSession(res, user) {
  const token = randomUUID().replaceAll("-", "");
  db.prepare("INSERT INTO sessions(token, user_id) VALUES (?, ?)").run(token, user.id);
  res.setHeader("Set-Cookie", `sid=${token}; Path=/; HttpOnly; SameSite=Lax`);
}

function endSession(req, res) {
  const token = sessionToken(req);
  if (token) db.prepare("DELETE FROM sessions WHERE token = ?").run(token);
  res.setHeader("Set-Cookie", "sid=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax");
}

function checkLogin(username, password) {
  const user = db.prepare("SELECT * FROM users WHERE username = ?").get(String(username ?? ""));
  const hash = createHash("sha256").update(`bisim-pilot:${password ?? ""}`).digest("hex");
  return user && user.password_sha256 === hash ? user : null;
}

function insertBookmark(user, fields, tags, key) {
  return tx(() => {
    if (key) {
      const known = db
        .prepare("SELECT bookmark_id FROM idempotency WHERE owner_id = ? AND key = ?")
        .get(user.id, key);
      if (known) {
        const row = db.prepare("SELECT * FROM bookmarks WHERE id = ?").get(known.bookmark_id);
        return { replay: true, row };
      }
    }
    const created = new Date().toISOString().replace(/\.\d+Z$/, "Z");
    const result = db
      .prepare("INSERT INTO bookmarks(owner_id, title, url, created_at) VALUES (?, ?, ?, ?)")
      .run(user.id, fields.title, fields.url, created);
    const id = Number(result.lastInsertRowid);
    setTags(id, user.id, tags);
    if (key) {
      db.prepare("INSERT INTO idempotency(owner_id, key, bookmark_id) VALUES (?, ?, ?)").run(
        user.id,
        key,
        id,
      );
    }
    return { replay: false, row: db.prepare("SELECT * FROM bookmarks WHERE id = ?").get(id) };
  });
}

function removeBookmark(id) {
  db.prepare("DELETE FROM bookmark_tags WHERE bookmark_id = ?").run(id);
  db.prepare("DELETE FROM idempotency WHERE bookmark_id = ?").run(id);
  db.prepare("DELETE FROM bookmarks WHERE id = ?").run(id);
}

const app = express();
app.disable("x-powered-by");
app.use(express.json({ limit: "64kb" }));
app.use(express.urlencoded({ extended: false, limit: "64kb" }));

const apiFail = (res, status, code) => res.status(status).json({ error: code });
const htmlFail = (res, user, status, code) =>
  res.status(status).type("html").send(errorPage(user, code, MESSAGES[code]));

// Load a bookmark for an API or HTML route. Returns [row, failureCode].
function owned(user, idParam) {
  const row = /^\d+$/.test(idParam)
    ? db.prepare("SELECT * FROM bookmarks WHERE id = ?").get(Number(idParam))
    : undefined;
  if (!row) return [null, "not_found"];
  if (row.owner_id !== user.id) return [null, "forbidden"];
  return [row, null];
}

const STATUS = { unauthenticated: 401, forbidden: 403, not_found: 404, invalid: 422 };

// ---- JSON API -------------------------------------------------------------------------

app.post("/api/login", (req, res) => {
  const user = checkLogin(req.body?.username, req.body?.password);
  if (!user) return apiFail(res, 401, "invalid_credentials");
  startSession(res, user);
  res.status(200).json({ user: publicUser(user) });
});

app.post("/api/logout", (req, res) => {
  endSession(req, res);
  res.status(204).end();
});

app.get("/api/me", (req, res) => {
  const user = currentUser(req);
  if (!user) return apiFail(res, 401, "unauthenticated");
  res.json({ user: publicUser(user) });
});

app.get("/api/tags", (req, res) => {
  const user = currentUser(req);
  if (!user) return apiFail(res, 401, "unauthenticated");
  res.json({ tags: tagCounts(user) });
});

app.get("/api/bookmarks", (req, res) => {
  const user = currentUser(req);
  if (!user) return apiFail(res, 401, "unauthenticated");
  const { items, page: current, pages, total } = listBookmarks(user, req.query);
  res.json({ items, page: current, pages, total });
});

app.post("/api/bookmarks", (req, res) => {
  const user = currentUser(req);
  if (!user) return apiFail(res, 401, "unauthenticated");
  const fields = validate(req.body?.title, req.body?.url);
  if (!fields) return apiFail(res, 422, "invalid");
  const key = (req.get("idempotency-key") ?? "").slice(0, 128);
  const { replay, row } = insertBookmark(user, fields, cleanTags(req.body?.tags), key);
  if (!row) return apiFail(res, 409, "invalid");
  res.status(replay ? 200 : 201).json({ bookmark: bookmarkJson(row) });
});

app.get("/api/bookmarks/:id", (req, res) => {
  const user = currentUser(req);
  if (!user) return apiFail(res, 401, "unauthenticated");
  const [row, failure] = owned(user, req.params.id);
  if (failure) return apiFail(res, STATUS[failure], failure);
  res.json({ bookmark: bookmarkJson(row) });
});

app.put("/api/bookmarks/:id", (req, res) => {
  const user = currentUser(req);
  if (!user) return apiFail(res, 401, "unauthenticated");
  const [row, failure] = owned(user, req.params.id);
  if (failure) return apiFail(res, STATUS[failure], failure);
  const fields = validate(req.body?.title, req.body?.url);
  if (!fields) return apiFail(res, 422, "invalid");
  const updated = tx(() => {
    db.prepare("UPDATE bookmarks SET title = ?, url = ? WHERE id = ?").run(
      fields.title,
      fields.url,
      row.id,
    );
    setTags(row.id, user.id, cleanTags(req.body?.tags));
    return db.prepare("SELECT * FROM bookmarks WHERE id = ?").get(row.id);
  });
  res.json({ bookmark: bookmarkJson(updated) });
});

function transition(target) {
  return (req, res) => {
    const user = currentUser(req);
    if (!user) return apiFail(res, 401, "unauthenticated");
    const [row, failure] = owned(user, req.params.id);
    if (failure) return apiFail(res, STATUS[failure], failure);
    if (row.archived === target) {
      return apiFail(res, 409, target ? "already_archived" : "not_archived");
    }
    db.prepare("UPDATE bookmarks SET archived = ? WHERE id = ?").run(target, row.id);
    res.json({ bookmark: bookmarkJson(db.prepare("SELECT * FROM bookmarks WHERE id = ?").get(row.id)) });
  };
}
app.post("/api/bookmarks/:id/archive", transition(1));
app.post("/api/bookmarks/:id/restore", transition(0));

app.delete("/api/bookmarks/:id", (req, res) => {
  const user = currentUser(req);
  if (!user) return apiFail(res, 401, "unauthenticated");
  const [row] = owned(user, req.params.id);
  if (row) tx(() => removeBookmark(row.id));
  res.status(204).end();
});

// ---- HTML -----------------------------------------------------------------------------

function guard(handler) {
  return (req, res) => {
    const user = currentUser(req);
    if (!user) return res.redirect(303, "/login");
    return handler(req, res, user);
  };
}

app.get("/login", (req, res) => res.type("html").send(renderLogin("")));

app.post("/login", (req, res) => {
  const user = checkLogin(req.body?.username, req.body?.password);
  if (!user) {
    return res.status(401).type("html").send(renderLogin(MESSAGES.invalid_credentials));
  }
  startSession(res, user);
  res.redirect(303, "/");
});

app.post("/logout", (req, res) => {
  endSession(req, res);
  res.redirect(303, "/login");
});

app.get("/", guard((req, res, user) => res.type("html").send(renderList(user, req.query))));

app.get(
  "/new",
  guard((req, res, user) =>
    res
      .type("html")
      .send(renderForm(user, "/bookmarks", { title: "", url: "", tags: "" }, randomUUID())),
  ),
);

app.post(
  "/bookmarks",
  guard((req, res, user) => {
    const fields = validate(req.body?.title, req.body?.url);
    if (!fields) return htmlFail(res, user, 422, "invalid");
    const token = typeof req.body?.token === "string" ? req.body.token.slice(0, 128) : "";
    insertBookmark(user, fields, cleanTags(req.body?.tags), token ? `form:${token}` : "");
    res.redirect(303, "/");
  }),
);

app.get(
  "/bookmarks/:id/edit",
  guard((req, res, user) => {
    const [row, failure] = owned(user, req.params.id);
    if (failure) return htmlFail(res, user, STATUS[failure], failure);
    const values = { title: row.title, url: row.url, tags: bookmarkTags(row.id).join(", ") };
    res.type("html").send(renderForm(user, `/bookmarks/${row.id}`, values, ""));
  }),
);

app.post(
  "/bookmarks/:id",
  guard((req, res, user) => {
    const [row, failure] = owned(user, req.params.id);
    if (failure) return htmlFail(res, user, STATUS[failure], failure);
    const fields = validate(req.body?.title, req.body?.url);
    if (!fields) return htmlFail(res, user, 422, "invalid");
    tx(() => {
      db.prepare("UPDATE bookmarks SET title = ?, url = ? WHERE id = ?").run(
        fields.title,
        fields.url,
        row.id,
      );
      setTags(row.id, user.id, cleanTags(req.body?.tags));
    });
    res.redirect(303, "/");
  }),
);

for (const [name, target] of [
  ["archive", 1],
  ["restore", 0],
]) {
  app.post(
    `/bookmarks/:id/${name}`,
    guard((req, res, user) => {
      const [row, failure] = owned(user, req.params.id);
      if (failure) return htmlFail(res, user, STATUS[failure], failure);
      if (row.archived === target) {
        return htmlFail(res, user, 409, target ? "already_archived" : "not_archived");
      }
      db.prepare("UPDATE bookmarks SET archived = ? WHERE id = ?").run(target, row.id);
      res.redirect(303, "/");
    }),
  );
}

app.post(
  "/bookmarks/:id/delete",
  guard((req, res, user) => {
    const [row] = owned(user, req.params.id);
    if (row) tx(() => removeBookmark(row.id));
    res.redirect(303, "/");
  }),
);

app.use((req, res) => {
  if (req.path.startsWith("/api/")) return apiFail(res, 404, "not_found");
  return htmlFail(res, currentUser(req), 404, "not_found");
});

app.use((error, req, res, next) => {
  if (res.headersSent) return next(error);
  const status = error?.status === 400 || error?.status === 413 ? error.status : 500;
  return apiFail(res, status, status === 500 ? "internal" : "bad_request");
});

app.listen(port, "127.0.0.1", () => {
  console.log("ready");
});
