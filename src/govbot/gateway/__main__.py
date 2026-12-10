"""Command line: run the gateway and manage tenants and API keys.

    python -m govbot.gateway serve [--host 127.0.0.1] [--port 8100]
    python -m govbot.gateway tenant add NAME --origin http://localhost:8000 [--origin ...] [--blocks text,table] [--inputs text,image,file] [--form FILE.json] [--rate 120] [--quota 5000]
    python -m govbot.gateway tenant list | enable ID | disable ID | origin ID URL
    python -m govbot.gateway tenant blocks ID text,table   (which block types the tenant may receive)
    python -m govbot.gateway tenant inputs ID text,image,file   (which input types the tenant may send; default text only)
    python -m govbot.gateway tenant form ID FILE.json      (register what the LLM should know about the tenant's app: its form fields)
    python -m govbot.gateway key new TENANT_ID      (the secret is printed ONCE and only its hash is stored)
    python -m govbot.gateway key list TENANT_ID | revoke KEY_ID
    python -m govbot.gateway audit [--tenant ID] [--event chat] [--limit 20]
"""
import argparse
import json
import os
import sys

from .config import Settings, load_env
from .security import hash_api_key, key_hint, new_api_key
from .store import Store


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m govbot.gateway", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve", help="run the gateway")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8100)

    t = sub.add_parser("tenant", help="manage tenants").add_subparsers(dest="sub", required=True)
    a = t.add_parser("add")
    a.add_argument("name")
    a.add_argument("--origin", action="append", required=True, help="allowed browser origin, e.g. http://localhost:8000")
    a.add_argument("--blocks", help="comma-separated block types this tenant may receive (default: text,table)")
    a.add_argument("--inputs", help="comma-separated input types the tenant may send (default: text; add image,file to allow uploads)")
    a.add_argument("--form", help="JSON file describing the tenant's form for the LLM (same as `tenant form`)")
    a.add_argument("--rate", type=int, default=120, help="requests per minute")
    a.add_argument("--quota", type=int, default=5000, help="chat turns per day")
    t.add_parser("list")
    f = t.add_parser("form")
    f.add_argument("id")
    f.add_argument("file", help='JSON: {"forms": [{"id": "profile", "fields": [{"key": "full_name", "label": "Họ và tên", "type": "text"}, ...]}]}')
    i = t.add_parser("inputs")
    i.add_argument("id")
    i.add_argument("inputs", help="comma-separated, e.g. text,image,file")
    b = t.add_parser("blocks")
    b.add_argument("id")
    b.add_argument("blocks", help="comma-separated, e.g. text,table")
    for name in ("enable", "disable"):
        t.add_parser(name).add_argument("id")
    o = t.add_parser("origin")
    o.add_argument("id")
    o.add_argument("url")

    k = sub.add_parser("key", help="manage API keys").add_subparsers(dest="sub", required=True)
    k.add_parser("new").add_argument("tenant_id")
    k.add_parser("list").add_argument("tenant_id")
    k.add_parser("revoke").add_argument("key_id")

    au = sub.add_parser("audit", help="show recent audit rows")
    au.add_argument("--tenant")
    au.add_argument("--event")
    au.add_argument("--limit", type=int, default=20)
    return p


def _read_form(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError) as e:
        raise ValueError(f"cannot read {path}: {e}") from None
    if not isinstance(data, dict) or not isinstance(data.get("forms"), list):
        raise ValueError('the form file must look like {"forms": [{"id": ..., "fields": [...]}]}')
    return data


def main(argv: list[str] | None = None) -> int:
    load_env()                                   # GOVBOT_* settings may live in a .env next to where the command is run
    args = build_parser().parse_args(argv)
    if args.cmd == "serve":
        import uvicorn

        from .app import create_app
        settings = Settings.from_env()
        print(f"[database: {os.path.abspath(settings.db_path)}]  [llm: {settings.llm_url or 'built-in stub'}]", file=sys.stderr)
        uvicorn.run(create_app(settings), host=args.host, port=args.port)
        return 0

    db_path = os.path.abspath(os.environ.get("GOVBOT_DB", Settings.db_path))
    print(f"[database: {db_path}]", file=sys.stderr)        # shown so a wrong folder or .env is obvious
    store = Store(db_path)
    try:
        if args.cmd == "tenant":
            if args.sub == "add":
                blocks = [b.strip() for b in args.blocks.split(",")] if args.blocks else None
                schema = _read_form(args.form) if args.form else None
                inputs = [x.strip() for x in args.inputs.split(",") if x.strip()] if args.inputs else None
                t = store.create_tenant(args.name, args.origin, blocks, args.rate, args.quota, inputs)
                if schema is not None:
                    store.set_form_schema(t.id, schema)
                print(f"tenant created: {t.id}   origins: {', '.join(store.origins_of(t.id))}")
            elif args.sub == "form":
                if not store.get_tenant(args.id):
                    print("unknown tenant", args.id, file=sys.stderr)
                    return 1
                store.set_form_schema(args.id, _read_form(args.file))
                print("form registered for", args.id)
            elif args.sub == "inputs":
                if not store.get_tenant(args.id):
                    print("unknown tenant", args.id, file=sys.stderr)
                    return 1
                store.set_inputs(args.id, [x.strip() for x in args.inputs.split(",") if x.strip()])
                print("inputs for", args.id + ":", ",".join(store.get_tenant(args.id).allowed_inputs))
            elif args.sub == "blocks":
                if not store.get_tenant(args.id):
                    print("unknown tenant", args.id, file=sys.stderr)
                    return 1
                store.set_blocks(args.id, [b.strip() for b in args.blocks.split(",") if b.strip()])
                print("blocks for", args.id + ":", ",".join(store.get_tenant(args.id).allowed_blocks))
            elif args.sub == "list":
                for t in store.list_tenants():
                    n = sum(len(f.get("fields") or []) for f in (t.form_schema.get("forms") or []) if isinstance(f, dict))
                    print(f"{t.id}  {'active' if t.active else 'DISABLED'}  {t.name}  rate={t.rate_per_min}/min quota={t.daily_quota}/day  "
                          f"blocks={','.join(t.allowed_blocks)}  inputs={','.join(t.allowed_inputs)}  form={n} fields  origins={','.join(store.origins_of(t.id))}")
            elif args.sub in ("enable", "disable"):
                store.set_active(args.id, args.sub == "enable")
                print(args.sub + "d", args.id)
            elif args.sub == "origin":
                store.add_origin(args.id, args.url)
                print("origins:", ", ".join(store.origins_of(args.id)))
        elif args.cmd == "key":
            if args.sub == "new":
                if not store.get_tenant(args.tenant_id):
                    print("unknown tenant", args.tenant_id, file=sys.stderr)
                    return 1
                key = new_api_key()
                kid = store.add_key(args.tenant_id, hash_api_key(key), key_hint(key))
                print(f"key id: {kid}\nsecret key (shown only once, keep it on the host BACKEND, never in the browser):\n{key}")
            elif args.sub == "list":
                for r in store.list_keys(args.tenant_id):
                    print(f"{r['id']}  {'active' if r['active'] else 'REVOKED'}  {r['hint']}  created={r['created_at']}  last_used={r['last_used_at']}")
            elif args.sub == "revoke":
                print("revoked" if store.revoke_key(args.key_id) else "no such key")
        elif args.cmd == "audit":
            for r in reversed(store.audit_rows(args.tenant, args.event, args.limit)):
                print(f"{r['ts']}  {r['tenant_id'] or '-':<14} {r['event']:<8} {r['status']:<16} {json.dumps(r['detail'], ensure_ascii=False)}")
    except ValueError as e:
        print("error:", e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
