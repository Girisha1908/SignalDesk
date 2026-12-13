"""The demo's five fictional customers, with their yearly revenue (ARR) and
size tier.

Used two ways, plain code only (no AI):
- When Claude creates one of these accounts in the demo workspace (slug
  "northwind"), services/accounts.upsert_account calls apply() to fill in ARR
  and tier, so requests show revenue right after the samples are logged
  (the Excel export request: Zippy 18L + Kestrel 24L + Lumen 9L = ₹51L).
- The test-only sample data in scripts/seed.py builds its accounts from here.

Any other workspace is never touched.
"""

from dataclasses import dataclass

from sqlalchemy.orm import Session

DEMO_SLUG = "northwind"  # same as scripts.seed.WORKSPACE_SLUG


@dataclass(frozen=True)
class DemoAccount:
    name: str
    domain: str
    arr: int        # whole rupees per year
    tier: str       # stored in accounts.segment: enterprise | mid_market | smb


DEMO_ACCOUNTS = (
    DemoAccount("Zippy Rides", "zippyrides.demo", 18_00_000, "mid_market"),          # bike-taxi app
    DemoAccount("Kestrel Health", "kestrelhealth.demo", 24_00_000, "enterprise"),    # hospital chain
    DemoAccount("Lumen Jewels", "lumenjewels.demo", 9_00_000, "smb"),                # D2C jewellery brand
    DemoAccount("Tunebox Audio", "tunebox.demo", 12_00_000, "mid_market"),           # audio streaming app
    DemoAccount("Deskhive Coworking", "deskhive.demo", 15_00_000, "enterprise"),     # coworking chain
)


def lookup(name: str | None, domain: str | None) -> DemoAccount | None:
    """The demo account with this name (case and spacing ignored) or domain."""
    key = " ".join((name or "").lower().split())
    dom = (domain or "").lower().strip()
    for demo in DEMO_ACCOUNTS:
        if key == demo.name.lower() or (dom and dom == demo.domain):
            return demo
    return None


def apply(session: Session, workspace_slug: str, account, actor: str = "system") -> bool:
    """Fill ARR and tier on an account Claude just created, if it is one of the
    demo customers in the demo workspace. Returns True when it filled them."""
    from app.services import activity  # here, so the seed can import this module freely

    if workspace_slug != DEMO_SLUG:
        return False
    demo = lookup(account.name, account.domain)
    if demo is None:
        return False
    account.arr, account.segment = demo.arr, demo.tier
    account.domain = account.domain or demo.domain
    session.flush()
    activity.record(session, account.workspace_id, actor, "demo_autofill", "account", account.id,
                    {"name": account.name, "arr": demo.arr, "segment": demo.tier, "account_id": account.id})
    return True
