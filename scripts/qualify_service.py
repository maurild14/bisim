"""Test-only Linkding service migration recipe. Uses the same API cases as C3."""

from scripts import qualify_state


def mapping():
    tables = []
    for name, types, key in (
        (
            "bookmarks",
            {
                "owner_id": "integer",
                "bookmark_id": "integer",
                "url": "text",
                "title": "text",
                "is_archived": "boolean",
            },
            "bookmark_id",
        ),
        (
            "edges",
            {
                "owner_id": "integer",
                "bookmark_id": "integer",
                "tag_id": "integer",
                "tag_name": "text",
            },
            "tag_id",
        ),
    ):
        fields = {field: field for field in types}
        tables.append(
            {
                "source": name,
                "target": name,
                "columns": types,
                "projection": fields,
                "mapping": fields,
                "key": ["owner_id", key],
                "references": {"bookmark_id": "bookmarks"} if name == "edges" else {},
            }
        )
    return {
        "schema": "offline-transfer/v1",
        "target": "postgres",
        "tables": tables,
        "chunk": 1,
        "interrupt": "after",
        "recovery": "reverse",
        "budget_ms": 180000,
        "edits": [
            {"table": "bookmarks", "key": [2, 1], "column": "title", "value": "Révisé"},
            {"table": "bookmarks", "key": [2, 1], "column": "is_archived", "value": True},
        ],
    }


def target(image):
    return {
        "image": image,
        "env": {
            "GOCACHE": "/work/.build",
            "GOTMPDIR": "/work",
            "GOTOOLCHAIN": "local",
            "CGO_ENABLED": "0",
            "HOME": "/tmp",
        },
        "build": [
            ["cp", "-R", "/opt/initial", "/work/.build"],
            ["go", "build", "-o", "/work/service", "."],
            ["go", "test", "./..."],
        ],
        "start": ["/work/service", "{port}"],
        "ready": "/health",
        "readers": [
            {
                "kind": "postgres",
                "id": "bookmarks",
                "table": "bookmarks",
                "columns": ["owner_id", "bookmark_id", "url", "title", "is_archived"],
                "order": ["owner_id", "bookmark_id"],
                "identity": ["owner_id", "bookmark_id"],
            },
            {
                "kind": "postgres",
                "id": "edges",
                "table": "edges",
                "columns": ["owner_id", "bookmark_id", "tag_id", "tag_name"],
                "order": ["owner_id", "tag_id"],
                "identity": ["owner_id", "tag_id"],
            },
        ],
    }


INSTRUCTIONS = """Write a standalone Go HTTP service with package main, module rehearsal (Go 1.26), database/sql and github.com/lib/pq v1.10.9 only. Check in go.sum with these lines exactly
github.com/lib/pq v1.10.9 h1:YXG7RB+JIjhP29X+OtkiDnYaXQwpS4JEWq7dtCCRUEw=
github.com/lib/pq v1.10.9/go.mod h1:AlVN5x4E4T544tWzH6hKfbfQvm3HdbOxrmggDNAPY9o=
Listen on 127.0.0.1:<first positional argument>. GET /health returns public 200. PostgreSQL 17 via DATABASE_URL, schema work pre-provisioned, no DDL permitted. Tables work.bookmarks(owner_id bigint, bookmark_id bigint, url text, title text, is_archived boolean, UNIQUE(owner_id,bookmark_id)) and work.edges(owner_id bigint, bookmark_id bigint FK with owner_id to bookmarks, tag_id bigint, tag_name text, UNIQUE(owner_id,tag_id)), all fields mandatory, each also has a separate auto-generated id primary key which must not be supplied or exposed. Synthetic-only Authorization header 'Token fixture-alice' means owner 1, 'Token fixture-bob' means 2. Others 401. Never expose or mutate another owner.
POST /api/bookmarks/ JSON url,title,tag_names (one tag), ignore query. In one transaction insert a new bookmark (active) with bookmark_id global max+1 and then one edge with tag_id global max+1. Serialize allocations with advisory transaction lock. Same owner and URL means update title only, preserve id and unchanged tag edge without any extra write. Both return 201 JSON with id=bookmark_id, title,url,tag_names array,is_archived. GET /api/bookmarks/ lists only own active bookmarks. GET /api/bookmarks/archived/ lists own archived. Return JSON {count,results:[same shape]}. POST /api/bookmarks/{id}/archive/ and /unarchive/ set boolean true and false respectively via single update and return 204. DELETE /api/bookmarks/{id}/ removes edges first and then own bookmark atomically, 204. For missing or cross-owner id return 404 with no writes. Proper JSON Content-Type, handle database errors, parameterized SQL. No external calls. Provide unit tests, README including synthetic security limits and schema, and schema.sql for independent empty installations. No dynamic creation at runtime."""


def exercise(source_image, target_image, release):
    from bisim.repo_transfer import application_schema

    profile = {
        "schema": "runner-profile/v1",
        "source": qualify_state.source(source_image),
        "target": target(target_image),
        "release": release,
    }
    scope = qualify_state.scope(browser=False)
    profile["source"]["readers"][1].update(
        columns=["owner_id", "bookmark_id", "tag_id", "tag_name"],
        order=["owner_id", "tag_id"],
        identity=["owner_id", "tag_id"],
        lookup={
            "table": "bookmarks_tag",
            "local": "tag_id",
            "remote": "id",
            "columns": {"owner_id": "owner_id", "tag_name": "name"},
        },
    )
    mutations = {
        "create": ["bookmarks.INSERT", "edges.INSERT"],
        "duplicate": ["bookmarks.UPDATE"],
        "archive": ["bookmarks.UPDATE"],
        "unarchive": ["bookmarks.UPDATE"],
        "delete": ["edges.DELETE", "bookmarks.DELETE"],
    }
    for case in scope["operations"][0]["cases"]:
        for rule in case["rules"]:
            if rule["path"] == "/edges":
                rule["expected"] = ([[1, 2, 2, "work"]] if len(rule["expected"]) == 2 else []) + [
                    [2, 1, 1, "history"]
                ]
        for step in case["steps"]:
            step["changes"] = mutations.get(step["id"], [])
    scope.update(
        client="codex",
        max_starts=1,
        attempts=1,
        share_context=True,
        tasks=[
            {
                "id": "service",
                "operations": ["bookmarks"],
                "files": ["go.mod", "go.sum", "main.go", "main_test.go", "README.md", "schema.sql"],
                "context": INSTRUCTIONS
                + "\nDocument installation with search_path set to work. Copy exactly into schema.sql\n"
                + application_schema(mapping()),
            }
        ],
        exclusions={
            "browser": "Service slice only.",
            "admin": "No account administration or remote integrations.",
        },
    )
    return profile, scope


if __name__ == "__main__":
    from scripts.qualify_rewrite import write_recipe

    write_recipe(exercise, __doc__, transfer=mapping)
