"""Command line: run the gateway and manage tenants and API keys.

    python -m govbot.gateway serve [--host 127.0.0.1] [--port 8100]
    python -m govbot.gateway tenant add NAME --origin http://localhost:8000 [--origin ...] [--blocks text,question,...] [--rate 120] [--quota 5000]
    python -m govbot.gateway tenant list | enable ID | disable ID | origin ID URL
    python -m govbot.gateway key new TENANT_ID      (the secret is printed ONCE and only its hash is stored)
    python -m govbot.gateway key list TENANT_ID | revoke KEY_ID
    python -m govbot.gateway audit [--tenant ID] [--event chat] [--limit 20]
"""
import argparse
import json
import os
import sys

from .config import Settings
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
    a.add_argument("--blocks", help="comma-separated block types this tenant may receive (default: all)")
    a.add_argument("--rate", type=int, default=120, help="requests per minute")
    a.add_argument("--quota", type=int, default=5000, help="chat turns per day")
    t.add_parser("list")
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


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "serve":
        import uvicorn

        from .app import create_app
        uvicorn.run(create_app(Settings.from_env()), host=args.host, port=args.port)
        return 0

    store = Store(os.environ.get("GOVBOT_DB", Settings.db_path))
    try:
        if args.cmd == "tenant":
            if args.sub == "add":
                blocks = [b.strip() for b in args.blocks.split(",")] if args.blocks else None
                t = store.create_tenant(args.name, args.origin, blocks, args.rate, args.quota)
                print(f"tenant created: {t.id}   origins: {', '.join(store.origins_of(t.id))}")
            elif args.sub == "list":
                for t in store.list_tenants():
                    print(f"{t.id}  {'active' if t.active else 'DISABLED'}  {t.name}  rate={t.rate_per_min}/min quota={t.daily_quota}/day  origins={','.join(store.origins_of(t.id))}")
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
