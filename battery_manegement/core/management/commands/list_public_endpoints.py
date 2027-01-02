"""Write a review list of every API endpoint that anonymous callers can reach.

    python manage.py list_public_endpoints                 # prints a summary
    python manage.py list_public_endpoints --output PUBLIC_ENDPOINTS.md

Read-only: it inspects URL patterns and view source, it never calls a view.
The "suggested" group is a keyword heuristic to speed up review, not a
decision; the owner decides who may call each endpoint.
"""

import inspect
import re
from collections import Counter, defaultdict

from django.core.management.base import BaseCommand
from django.urls import URLPattern, URLResolver, get_resolver
from rest_framework.permissions import AllowAny
from rest_framework.views import APIView

HTTP_METHODS = ("get", "post", "put", "patch", "delete")

INLINE_CHECK = re.compile(
    r"is_authenticated|IsAuthenticated|is_staff|is_superuser|role_name|permission_denied|"
    r"HTTP_AUTHORIZATION|x-api-key|verify_payment_signature|compare_digest",
)
USES_USER = re.compile(r"request\.user")

WEBHOOK = {"webhook", "callback"}
AUTH = {"login", "register", "signup", "otp", "forgot", "refresh", "reset"}
ADMIN_ACTION = {
    "approve", "reject", "terminate", "cleanup", "block", "unblock", "test", "deactivate",
    "activate", "restore", "assign", "role", "roles", "permission", "permissions", "admin",
}
MUTATION = {
    "create", "update", "delete", "add", "edit", "remove", "save", "mark", "set", "toggle",
    "upload", "submit", "softdelete", "soft",
}
MASTER = {
    "plan", "plans", "category", "categories", "subcategory", "subcategories", "brand", "unit",
    "state", "district", "taluka", "village", "banner", "offer", "offers", "hsn", "amenities",
    "amenity", "attribute", "attributes", "pricing", "boosting", "franchise", "setting", "settings",
}
SENSITIVE = {
    "bank", "agreement", "contact", "shipment", "shipments", "shipping", "order", "orders",
    "wallet", "pending", "loan", "return", "cancelled", "packing", "delivered", "marketing",
    "customer", "commission", "invoice", "profile", "subscription", "subscriptions", "payment",
    "address", "chat", "conversation", "user", "users", "notification", "fcm", "update",
}
CATALOG = {
    "categories", "category", "subcategories", "subcategory", "brand", "unit", "latest",
    "listings", "properties", "plans", "pricing", "amenities", "attributes", "filter", "options",
    "offers", "builders", "company", "companies", "suppliers", "retrieveall", "detail", "public",
    "list", "all", "count", "reel", "reels", "images", "image",
}

GROUPS = [
    "Mentions auth or role in code (review - may still be public)",
    "Admin-only candidate",
    "Changes data - admin or owner (decide)",
    "Personal / business data (restrict)",
    "Webhook (needs signature or token)",
    "Login / registration / OTP (stay public)",
    "Catalog / browse (probably public)",
    "Unclear",
]


def tokens(route, name):
    camel = re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()
    text = f"{route} {camel}".lower().replace("admin_profile", "adminprofile")
    return {t for t in re.split(r"[^a-z0-9]+", text) if t}


def walk(patterns, prefix=""):
    for p in patterns:
        if isinstance(p, URLResolver):
            yield from walk(p.url_patterns, prefix + str(p.pattern))
        elif isinstance(p, URLPattern):
            yield prefix + str(p.pattern), p.callback


def view_class(callback):
    return getattr(callback, "cls", None) or getattr(callback, "view_class", None)


def source_of(cls):
    """View source without comments (commented-out checks must not count)."""
    try:
        src = inspect.getsource(cls)
    except (OSError, TypeError):
        return ""
    lines = []
    for line in src.splitlines():
        if line.lstrip().startswith("#"):
            continue
        lines.append(re.sub(r"\s#.*$", "", line))
    return "\n".join(lines)


def suggest(route, name, has_inline):
    t = tokens(route, name)
    if has_inline:
        return GROUPS[0]
    if t & WEBHOOK:
        return GROUPS[4]
    if t & AUTH:
        return GROUPS[5]
    if t & ADMIN_ACTION:
        return GROUPS[1]
    if t & MUTATION:
        return GROUPS[1] if t & MASTER else GROUPS[2]
    if t & SENSITIVE or any(w.startswith("enquir") for w in t):
        return GROUPS[3]
    if t & CATALOG:
        return GROUPS[6]
    return GROUPS[7]


class Command(BaseCommand):
    help = "List API endpoints reachable without a login."

    def add_arguments(self, parser):
        parser.add_argument("--output", help="Write a Markdown report to this file.")

    def handle(self, *args, **options):
        rows, total = [], 0
        for route, callback in walk(get_resolver().url_patterns):
            cls = view_class(callback)
            if cls is None or not (inspect.isclass(cls) and issubclass(cls, APIView)):
                continue
            total += 1
            perms = [p.__name__ for p in getattr(cls, "permission_classes", [])]
            if perms and set(perms) != {"AllowAny"}:
                continue  # has a real permission class
            src = source_of(cls)
            has_inline = bool(INLINE_CHECK.search(src))
            methods = [m.upper() for m in HTTP_METHODS if hasattr(cls, m)]
            rows.append({
                "route": "/" + route.lstrip("^").replace("$", ""),
                "view": cls.__name__,
                "app": cls.__module__.split(".")[0],
                "methods": ",".join(methods) or "-",
                "perms": ",".join(perms) or "(none)",
                "inline": has_inline,
                "uses_user": bool(USES_USER.search(src)),
                "suggest": suggest(route, cls.__name__, has_inline),
            })

        rows.sort(key=lambda r: (GROUPS.index(r["suggest"]), r["app"], r["route"]))
        by_group = Counter(r["suggest"] for r in rows)
        self.stdout.write(f"{len(rows)} public of {total} API endpoints")
        for group, n in by_group.most_common():
            self.stdout.write(f"  {group}: {n}")

        if options["output"]:
            self.write_markdown(options["output"], rows, total)
            self.stdout.write(self.style.SUCCESS(f"Wrote {options['output']}"))

    def write_markdown(self, path, rows, total):
        groups = defaultdict(list)
        for r in rows:
            groups[r["suggest"]].append(r)
        order = GROUPS
        by_app = Counter(r["app"] for r in rows)
        lines = [
            "# Public endpoints review",
            "",
            f"Generated by `python manage.py list_public_endpoints --output PUBLIC_ENDPOINTS.md`. "
            f"**{len(rows)} of {total}** API endpoints can be called without a login "
            "(no permission class, or only `AllowAny`).",
            "",
            "The groups are a **keyword guess to speed up review, not a decision**. "
            "For each row choose: `admin` (admin token), `user` (any logged-in user, usually also "
            "scoped to their own data), `public` (leave open) or `signed` (webhook with its own signature/token).",
            "",
            "Columns: *own check* = the view code (comments ignored) mentions authentication, a role, a token or a "
            "signature. It is only a text match (e.g. `request.user.is_authenticated` used to pick an optional "
            "author): the endpoint is still open to anonymous callers, so verify before trusting it; *uses request.user* = it reads the caller "
            "but is not forced to be logged in (an anonymous call would crash or misbehave).",
            "",
            "## Count by app",
            "",
            "| App | Public endpoints |", "|---|---|",
        ]
        lines += [f"| {app} | {n} |" for app, n in by_app.most_common()]
        for group in order:
            items = groups.get(group)
            if not items:
                continue
            lines += ["", f"## {group} ({len(items)})", "",
                      "| Decision | Route | View | App | Methods | Own check | Uses request.user |",
                      "|---|---|---|---|---|---|---|"]
            for r in items:
                lines.append(
                    f"| | `{r['route']}` | {r['view']} | {r['app']} | {r['methods']} | "
                    f"{'yes' if r['inline'] else ''} | {'yes' if r['uses_user'] else ''} |"
                )
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
