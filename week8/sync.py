#!/usr/bin/env python3
"""Week 7 assignment E2, with the Week 8 gate: make the lab API hold exactly what intent.yaml says,
but only after wic2005-intent.yang (through validate.py) has accepted intent.yaml.

    python3 sync.py intent.yaml --dry-run   # print the plan, change nothing
    python3 sync.py intent.yaml             # plan, apply, then read back and check

Environment (never written in this file):
    LAB_USERNAME, LAB_PASSWORD   required
    LAB_API_URL                  default http://api:8000

Idea: read the current state, work out a plan (what to create, change, delete), apply it with
operations that are safe to retry, then read the state back and say whether it matches.
On a second run the API already matches, so the plan is empty and no write is sent.
"""
import argparse
import os
import random
import sys
import time
import uuid

import requests
import yaml

from validate import validate

API = os.environ.get("LAB_API_URL", "http://api:8000").rstrip("/")
MAX_TRIES = 6
IDEMPOTENT = {"GET", "PUT", "DELETE"}  # repeating these leaves the server in the same state


def die(msg):
    sys.exit(f"error: {msg}")


# ---------------------------------------------------------------- reading intent.yaml

def load_intent(path):
    """Gate first, then read. The YANG model (through validate.py) decides whether intent.yaml is
    valid: if it isn't, print why and stop here, before the plan and before any request.
    Once it passed, the data is known to be good; this only puts it in the form the plan uses."""
    ok, msg = validate(path)
    if not ok:
        print(f"INVALID: {path} does not match the model, nothing was sent to the API")
        print(msg)
        sys.exit(1)
    with open(path) as f:
        data = yaml.safe_load(f)
    vlans = [{"id": v["id"], "name": v["name"]} for v in data["vlans"]]
    acl = [{
        "action": e["action"],
        "src": e["src"],
        "dst": e["dst"],
        "protocol": e.get("protocol", "any"),
        "port": e.get("port"),
        "description": e["description"],
    } for e in data["acl"]]
    return vlans, acl


def acl_key(e):
    """What makes two ACL entries 'the same'. Both sides go through this, so defaults match
    (protocol any, no port = None, no description = "")."""
    return (e["action"], e["src"], e["dst"], e.get("protocol") or "any", e.get("port"),
            e.get("description") or "")


# ---------------------------------------------------------------- talking to the API

class Client:
    """A logged-in session with the lab API; every request goes through send()."""

    def __init__(self):
        self.token = None
        self.requests = 0  # every HTTP request sent, retries included

    def login(self):
        try:
            user, password = os.environ["LAB_USERNAME"], os.environ["LAB_PASSWORD"]
        except KeyError:
            die("set LAB_USERNAME and LAB_PASSWORD in the environment first")
        # Logging in only hands out a token, so repeating it is harmless: retry it like a GET.
        for attempt in range(1, MAX_TRIES + 1):
            self.requests += 1
            try:
                r = requests.post(f"{API}/api/v1/auth/token",
                                  json={"username": user, "password": password}, timeout=5)
            except (requests.ConnectionError, requests.Timeout) as e:
                self.backoff(attempt, f"login: no response ({type(e).__name__})")
                continue
            if r.status_code == 429:
                wait = float(r.headers.get("Retry-After", "1"))
                print(f"  attempt {attempt}: login 429, waiting {wait}s")
                time.sleep(wait)
                continue
            if r.status_code == 503:
                self.backoff(attempt, "login 503")
                continue
            if r.status_code != 200:
                die(f"login failed: {r.status_code} {r.text}")
            self.token = r.json()["token"]
            print(f"logged in as {user}")
            return
        die(f"gave up logging in after {MAX_TRIES} tries")

    @staticmethod
    def backoff(attempt, why):
        wait = 2 ** (attempt - 1) + random.random()
        print(f"  attempt {attempt}: {why}, waiting {wait:.1f}s")
        time.sleep(wait)

    def send(self, method, url, body=None, key=None):
        """Send one request and return the response, however many tries it takes.

        What may be repeated:
          401  the request was refused, so: log in again, send it again (any method);
          429  refused too: wait Retry-After, send it again (any method);
          503 or no response  the change MAY have happened, so only repeat it if repeating is
          safe: GET, PUT and DELETE are idempotent, and a POST is safe only with an
          Idempotency-Key (the same key on every try). Otherwise stop, loudly.
        """
        if not url.startswith("http"):
            url = API + url
        safe = method in IDEMPOTENT or key is not None
        if self.token is None:
            self.login()
        for attempt in range(1, MAX_TRIES + 1):
            headers = {"Authorization": f"Bearer {self.token}"}  # built per try: new token after 401
            if key:
                headers["Idempotency-Key"] = key
            self.requests += 1
            try:
                r = requests.request(method, url, json=body, headers=headers, timeout=5)
            except (requests.ConnectionError, requests.Timeout) as e:
                if not safe:
                    die(f"{method} {url}: no response, and it is not safe to repeat without an "
                        "Idempotency-Key")
                self.backoff(attempt, f"no response ({type(e).__name__})")
                continue
            if r.status_code == 401:
                print(f"  attempt {attempt}: 401, logging in again")
                self.login()
                continue
            if r.status_code == 429:
                wait = float(r.headers.get("Retry-After", "1"))
                print(f"  attempt {attempt}: 429, waiting {wait}s")
                time.sleep(wait)
                continue
            if r.status_code == 503:
                if not safe:
                    die(f"{method} {url}: 503, and it is not safe to repeat without an "
                        "Idempotency-Key")
                self.backoff(attempt, "503")
                continue
            return r
        die(f"gave up on {method} {url} after {MAX_TRIES} tries")

    def get_list(self, path):
        """Read a whole collection, following 'next' links if there are any."""
        items, url = [], path
        while url:
            r = self.send("GET", url)
            expect(r, 200)
            body = r.json()
            if isinstance(body, list):
                return body
            items.extend(body["items"])
            url = body.get("next")
        return items

    def read_state(self):
        return self.get_list("/api/v1/vlans"), self.get_list("/api/v1/acl/entries")


def expect(r, *codes):
    if r.status_code not in codes:
        die(f"{r.request.method} {r.url}: got {r.status_code} {r.text.strip()[:200]}, "
            f"expected {'/'.join(map(str, codes))}")


# ---------------------------------------------------------------- the plan

def make_plan(cur_vlans, cur_acl, want_vlans, want_acl):
    """Compare what the API has with what the file says. Returns a list of (action, item).
    Pure function: it reads nothing and changes nothing."""
    plan = []

    have = {v["id"]: v["name"] for v in cur_vlans}
    for v in want_vlans:
        if v["id"] not in have:
            plan.append(("create-vlan", v))
        elif have[v["id"]] != v["name"]:
            plan.append(("change-vlan", v))
    wanted_ids = {v["id"] for v in want_vlans}
    for vid in sorted(have):
        if vid != 1 and vid not in wanted_ids:  # VLAN 1 belongs to the API
            plan.append(("delete-vlan", {"id": vid, "name": have[vid]}))

    # ACL entries can only be appended or deleted, and order matters (first match wins).
    # Keep the longest run of entries that already match the file, in order, from the top;
    # delete everything after it, and append what is missing. This also removes duplicates.
    keep = 0
    while (keep < len(cur_acl) and keep < len(want_acl)
           and acl_key(cur_acl[keep]) == acl_key(want_acl[keep])):
        keep += 1
    for e in cur_acl[keep:]:
        plan.append(("delete-acl", e))
    for e in want_acl[keep:]:
        plan.append(("add-acl", e))
    return plan


def describe(action, item):
    if action in ("create-vlan", "change-vlan", "delete-vlan"):
        sign = {"create-vlan": "+", "change-vlan": "~", "delete-vlan": "-"}[action]
        return f"{sign} {action.split('-')[0]} VLAN {item['id']} {item['name']}"
    sign = "+" if action == "add-acl" else "-"
    port = f"/{item['port']}" if item.get("port") else ""
    ident = f" (id {item['id']})" if "id" in item else ""
    return (f"{sign} {'add' if action == 'add-acl' else 'delete'} ACL {item['action']} "
            f"{item['src']} -> {item['dst']} {item.get('protocol') or 'any'}{port} "
            f"[{item.get('description') or ''}]{ident}")


def apply(c, plan):
    for action, item in plan:
        print(describe(action, item))
        if action in ("create-vlan", "change-vlan"):
            r = c.send("PUT", f"/api/v1/vlans/{item['id']}", {"name": item["name"]})
            expect(r, 200, 201)
        elif action == "delete-vlan":
            r = c.send("DELETE", f"/api/v1/vlans/{item['id']}")
            expect(r, 204, 404)  # 404: already gone, e.g. an earlier try's reply was lost
        elif action == "delete-acl":
            r = c.send("DELETE", f"/api/v1/acl/entries/{item['id']}")
            expect(r, 204, 404)
        elif action == "add-acl":
            body = {k: v for k, v in item.items() if v is not None}
            key = str(uuid.uuid4())  # chosen ONCE per addition, before the first attempt
            r = c.send("POST", "/api/v1/acl/entries", body, key=key)
            expect(r, 201)


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description="Make the lab API match intent.yaml")
    ap.add_argument("intent")
    ap.add_argument("--dry-run", action="store_true", help="print the plan and change nothing")
    args = ap.parse_args()

    want_vlans, want_acl = load_intent(args.intent)
    c = Client()
    cur_vlans, cur_acl = c.read_state()
    plan = make_plan(cur_vlans, cur_acl, want_vlans, want_acl)

    print(f"API has {len(cur_vlans)} VLANs and {len(cur_acl)} ACL entries; "
          f"{args.intent} wants {len(want_vlans) + 1} VLANs (with VLAN 1) and {len(want_acl)} ACL entries.")
    if not plan:
        print("plan: empty, the API already matches")
    else:
        print(f"plan: {len(plan)} change(s)")
        for action, item in plan:
            print("  " + describe(action, item))
    if args.dry_run:
        print("dry run: nothing was changed")
        return

    if plan:
        print("applying:")
        apply(c, plan)

    cur_vlans, cur_acl = c.read_state()
    leftover = make_plan(cur_vlans, cur_acl, want_vlans, want_acl)
    if leftover:
        print("CHECK FAILED: the API does not match the file. Still to do:")
        for action, item in leftover:
            print("  " + describe(action, item))
        print(f"({c.requests} requests sent)")
        sys.exit(1)
    print(f"CHECK OK: the API matches {args.intent} ({c.requests} requests sent)")


if __name__ == "__main__":
    main()
