"""Outreach rules, web app, AI wrapper."""

import email
import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from types import SimpleNamespace

from conformkit import ai, demo
from conformkit.leads import Lead, prioritise, read_csv, scan_leads, write_csv
from conformkit import outreach
from conformkit.outreach import Sender, check, draft, followups_due, plan, send, write_outbox
from conformkit.http import StaticFetcher
from conformkit.scanner import Scanner
from conformkit.server import App, serve
from conformkit.store import Store

ROOT = Path(__file__).resolve().parent.parent
SENDER = Sender(name="Dana", company="ConformKit", email="dana@conformkit.example",
                postal_address="1 Test Road, Testville", website="https://conformkit.example",
                privacy_url="https://conformkit.example/privacy")


def lead(**kw):
    base = dict(company="Acme (fictional)", domain="acme.example", country="US", source="FCC grantee register",
                contact_name="Jo Bloggs", contact_email="jo@acme.example", score=40, gaps=["security_txt", "ack_timeline"])
    base.update(kw)
    return Lead(**base)


class OutreachTests(unittest.TestCase):
    def test_security_channels_are_never_marketed_to(self):
        self.assertFalse(check(lead(contact_email="security@acme.example")).allowed)
        self.assertFalse(check(lead(contact_email="psirt.team@acme.example")).allowed)
        decision = check(lead(contact_email="jo@acme.example"), security_contacts=["mailto:jo@acme.example"])
        self.assertTrue(any("security.txt" in r for r in decision.reasons))

    def test_country_rules(self):
        self.assertTrue(check(lead(country="US")).allowed)
        self.assertTrue(check(lead(country="UK")).allowed)
        self.assertFalse(check(lead(country="DE")).allowed)
        self.assertTrue(check(lead(country="DE", basis="consent")).allowed)
        self.assertFalse(check(lead(country="AU")).allowed)
        self.assertTrue(check(lead(country="AU", basis="published")).allowed)
        self.assertTrue(check(lead(country="BE", contact_email="info@acme.example")).allowed)
        self.assertFalse(check(lead(country="BE")).allowed)
        self.assertFalse(check(lead(country="ZZ")).allowed)

    def test_suppression_source_and_repeat(self):
        self.assertFalse(check(lead(), suppression={"acme.example"}).allowed)
        self.assertFalse(check(lead(source="")).allowed)
        self.assertFalse(check(lead(), already_contacted={"acme.example"}).allowed)

    def test_draft_content(self):
        item = draft(lead(), SENDER, "https://conformkit.example/r/acme.example")
        body = item["body"]
        for expected in ("40/100", "security.txt", "acknowledgement", "https://conformkit.example/r/acme.example",
                         "1 Test Road, Testville", "unsubscribe", "FCC grantee register", "Hi Jo,"):
            self.assertIn(expected, body)
        self.assertNotIn("SBOM", body)
        sg = draft(lead(country="SG"), SENDER, "https://x.example/r")
        self.assertTrue(sg["subject"].startswith("<ADV> "))

    def test_plan_caps_and_skips(self):
        leads = [lead(domain=f"a{i}.example", contact_email=f"jo@a{i}.example") for i in range(5)]
        leads.append(lead(domain="nogaps.example", contact_email="jo@nogaps.example", gaps=[]))
        result = plan(leads, SENDER, lambda l: f"https://x.example/r/{l.domain}", daily_cap=3)
        self.assertEqual(len(result["drafts"]), 3)
        reasons = {s["domain"]: s["reasons"] for s in result["skipped"]}
        self.assertEqual(reasons["nogaps.example"], ["daily cap reached"])
        with self.assertRaises(ValueError):
            plan(leads, Sender(name="", company="", email="", postal_address="", website="", privacy_url=""),
                 lambda l: "")

    def test_outbox_and_send_guard(self):
        item = draft(lead(), SENDER, "https://x.example/r")
        with tempfile.TemporaryDirectory() as tmp:
            files = write_outbox([item], SENDER, tmp)
            msg = email.message_from_bytes(files[0].read_bytes())
            self.assertEqual(msg["To"], "jo@acme.example")
            self.assertIn("unsubscribe", msg["List-Unsubscribe"])
        with self.assertRaises(PermissionError):
            send([item], SENDER, "smtp.invalid", 465, "u", "p")


class LeadTests(unittest.TestCase):
    def test_read_scan_rank(self):
        leads, problems = read_csv((ROOT / "data" / "sample_leads.csv").read_text())
        self.assertEqual((len(leads), problems), (3, []))
        ranked = scan_leads(leads, Scanner(fetcher=demo.fetcher()))
        self.assertEqual(ranked[0].domain, "nothing-devices.example")
        self.assertEqual(ranked[-1].domain, "good-devices.example")
        self.assertIn("nothing-devices.example", write_csv(ranked))

    def test_bad_rows(self):
        leads, problems = read_csv("company,domain\nA,\nB,b.example\nC,b.example\nD,not a domain\n")
        self.assertEqual([l.domain for l in leads], ["b.example"])
        self.assertEqual(len(problems), 3)

    def test_priority_bounds(self):
        self.assertLessEqual(prioritise(lead(score=0, markets="EU", category="router")), 100)
        self.assertGreater(prioritise(lead(score=0, markets="EU")), prioritise(lead(score=90, markets="US")))


class SubjectTests(unittest.TestCase):
    def test_subject_states_the_real_number_of_gaps(self):
        one = draft(lead(gaps=["security_txt"]), SENDER, "https://ck.example/r/acme.example")
        self.assertIn("1 public security-disclosure gap ", one["subject"] + " ")
        two = draft(lead(), SENDER, "https://ck.example/r/acme.example")
        self.assertIn("2 public security-disclosure gaps", two["subject"])

    def test_details_of_a_missing_page_are_not_listed_as_extra_gaps(self):
        item = draft(lead(gaps=["vdp", "ack_timeline", "status_updates"]), SENDER, "https://ck.example/r/acme.example")
        self.assertIn("1 public security-disclosure gap ", item["subject"] + " ")
        self.assertNotIn("your disclosure page does not say", item["body"])


class FakeSMTP:
    sent = []

    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def login(self, *args):
        pass

    def send_message(self, message):
        FakeSMTP.sent.append(message["To"])


class SendAndFollowUpTests(unittest.TestCase):
    def test_send_rechecks_suppression_and_reports_each_send(self):
        FakeSMTP.sent = []
        items = [draft(lead(), SENDER, "https://ck.example/r/acme.example"),
                 draft(lead(domain="beta.example", contact_email="al@beta.example"), SENDER, "https://ck.example/r/beta.example")]
        logged = []
        original = outreach.smtplib.SMTP_SSL
        outreach.smtplib.SMTP_SSL = FakeSMTP
        try:
            count = send(items, SENDER, "smtp.example", 465, "u", "p", confirm=True,
                         suppression={"beta.example"}, on_sent=logged.append)
        finally:
            outreach.smtplib.SMTP_SSL = original
        self.assertEqual((count, FakeSMTP.sent, [i["domain"] for i in logged]),
                         (1, ["jo@acme.example"], ["acme.example"]))

    def test_followups_wait_their_turn_and_stop_on_reply(self):
        from datetime import datetime, timezone
        now = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
        history = [
            {"domain": "a.example", "email": "jo@a.example", "step": 1, "status": "sent", "at": "2026-12-15T09:00:00+00:00"},
            {"domain": "b.example", "email": "al@b.example", "step": 1, "status": "sent", "at": "2026-12-18T09:00:00+00:00"},
            {"domain": "c.example", "email": "cy@c.example", "step": 1, "status": "sent", "at": "2026-12-01T09:00:00+00:00"},
            {"domain": "c.example", "email": "cy@c.example", "step": 1, "status": "replied", "at": "2026-12-02T09:00:00+00:00"},
            {"domain": "d.example", "email": "di@d.example", "step": 3, "status": "sent", "at": "2026-12-01T09:00:00+00:00"},
            {"domain": "e.example", "email": "ed@e.example", "step": 2, "status": "sent", "at": "2026-12-10T09:00:00+00:00"},
        ]
        due = followups_due(history, now=now, suppression={"ed@e.example"})
        self.assertEqual(due, [{"domain": "a.example", "email": "jo@a.example", "step": 2}])


class UnreadableLeadTests(unittest.TestCase):
    def test_unreadable_site_becomes_a_scan_error_with_no_gaps(self):
        leads = scan_leads([lead(domain="down.example", score=None, gaps=[])],
                           Scanner(fetcher=StaticFetcher({}, default_status=0)))
        self.assertTrue(leads[0].scan_error.startswith("not checked"))
        self.assertEqual(leads[0].gaps, [])


class AppTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        Path(self.tmp.name, "index.html").write_text("<!DOCTYPE html><title>t</title>")
        self.app = App(store=Store(), scanner_factory=lambda: Scanner(fetcher=demo.fetcher()),
                       web_dir=self.tmp.name, public_url="https://ck.example", admin_token="s3cret",
                       scan_limit=(2, 3600))

    def tearDown(self):
        self.app.store.close()
        self.tmp.cleanup()

    def post(self, path, data, client="1.2.3.4"):
        reply = self.app.handle("POST", path, {}, json.dumps(data).encode(), client)
        body = json.loads(reply.body) if reply.headers["Content-Type"] == "application/json" else reply.body
        return reply.status, body

    def test_unreadable_site_is_not_cached_or_graded(self):
        self.app.scanner_factory = lambda: Scanner(fetcher=StaticFetcher({}, default_status=503))
        status, body = self.post("/api/scan", {"domain": "down.example"})
        self.assertEqual((status, body["grade"], body["conclusive"]), (200, "?", False))
        self.assertFalse(self.post("/api/scan", {"domain": "down.example"})[1]["cached"])
        report = self.app.handle("GET", "/r/down.example", {}, b"", "1.2.3.4")
        self.assertIn(b"Not graded", report.body)
        self.assertNotIn(b"start the free pack", report.body)
        self.assertEqual(report.headers["X-Robots-Tag"], "noindex, nofollow")

    def test_scan_cache_report_and_limits(self):
        status, body = self.post("/api/scan", {"domain": "partial-devices.example"})
        self.assertEqual((status, body["score"], body["cached"]), (200, 50, False))
        self.assertEqual(body["report_url"], "https://ck.example/r/partial-devices.example")
        status, body = self.post("/api/scan", {"domain": "https://partial-devices.example/x"})
        self.assertTrue(body["cached"])
        report = self.app.handle("GET", "/r/partial-devices.example", {}, b"", "1.2.3.4")
        self.assertIn(b"partial-devices.example", report.body)
        self.assertEqual(self.post("/api/scan", {"domain": "bad domain"})[0], 400)
        self.assertEqual(self.post("/api/scan", {"domain": "good-devices.example"})[0], 200)
        self.assertEqual(self.post("/api/scan", {"domain": "nothing-devices.example"})[0], 429)

    def test_generators(self):
        status, body = self.post("/api/classify", {"product": {"name": "Cam", "description": "baby monitor"}})
        self.assertEqual(body["eu_cra"]["cra_class"], "important_class_i")
        status, body = self.post("/api/pack", {"profile": demo.PROFILE})
        self.assertEqual(status, 200)
        names = zipfile.ZipFile(io.BytesIO(body)).namelist()
        self.assertIn(".well-known/security.txt", names)
        self.assertIn("README.txt", names)
        status, body = self.post("/api/securitytxt", {"contacts": ["security@x.example"],
                                                      "policy": "https://x.example/p"})
        self.assertTrue(body["validation"]["valid"])
        status, body = self.post("/api/securitytxt/validate", {"text": "Contact: x"})
        self.assertFalse(body["valid"])

    def test_sbom_endpoint(self):
        sbom = json.loads((ROOT / "data" / "sample_sbom.cdx.json").read_text())
        status, body = self.post("/api/sbom", {"sbom": sbom, "check": True})
        self.assertEqual((status, body["quality"]["score"]), (200, 65))
        self.assertIn("vuln_check_error", body)

    def test_signup_events_and_stats(self):
        self.assertEqual(self.post("/api/signup", {"email": "a@b.example", "plan": "growth"})[0], 400)
        status, body = self.post("/api/signup", {"email": "a@b.example", "plan": "growth", "consent": True})
        self.assertTrue(body["new"])
        self.assertEqual(self.post("/api/signup", {"email": "x", "consent": True})[0], 400)
        self.assertEqual(self.post("/api/event", {"kind": "plan_clicked", "ref": "growth"})[0], 204)
        self.assertEqual(self.post("/api/event", {"kind": "drop table"})[0], 400)
        self.assertEqual(self.app.handle("GET", "/api/stats", {}, b"", "x").status, 401)
        stats = self.app.handle("GET", "/api/stats", {"authorization": "Bearer s3cret"}, b"", "x")
        data = json.loads(stats.body)
        self.assertEqual(data["signups"], 1)
        self.assertEqual(data["funnel"]["steps"]["plan_clicked"]["events"], 1)
        self.assertEqual(data["funnel"]["signups_by_plan"], {"growth": 1})

    def test_real_http_server(self):
        httpd = serve(self.app, "127.0.0.1", 0)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(base + "/healthz", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertIn("frame-ancestors 'none'", resp.headers["Content-Security-Policy"])
            with opener.open(base + "/", timeout=5) as resp:
                self.assertIn(b"<title>t</title>", resp.read())
            req = urllib.request.Request(base + "/api/classify", data=b"{}", method="POST",
                                         headers={"Content-Type": "text/plain"})
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                opener.open(req, timeout=5)
            self.assertEqual(ctx.exception.code, 415)
        finally:
            httpd.shutdown()
            httpd.server_close()


class FakeMessages:
    def __init__(self, response):
        self.response, self.kwargs = response, None

    def create(self, **kwargs):
        self.kwargs = kwargs
        return self.response


def fake_client(stop_reason="end_turn", iterations=None, text="## Fix first\n1. Publish security.txt"):
    response = SimpleNamespace(
        stop_reason=stop_reason, model="claude-opus-5-5", _request_id="req_test",
        content=[SimpleNamespace(type="text", text=text)] if stop_reason != "refusal" else [],
        usage=SimpleNamespace(iterations=iterations or []),
        stop_details=SimpleNamespace(category="cyber", explanation="") if stop_reason == "refusal" else None,
    )
    messages = FakeMessages(response)
    return SimpleNamespace(beta=SimpleNamespace(messages=messages)), messages


class AITests(unittest.TestCase):
    def setUp(self):
        self.scan = Scanner(fetcher=demo.fetcher()).scan("partial-devices.example").to_dict()

    def test_request_shape_and_data_minimisation(self):
        client, messages = fake_client()
        result = ai.remediation_memo(self.scan, client=client)
        self.assertEqual(result["text"], "## Fix first\n1. Publish security.txt")
        self.assertFalse(result["fallback_used"])
        kw = messages.kwargs
        self.assertEqual(kw["model"], "claude-opus-5-5")
        self.assertEqual(kw["betas"], ["server-side-fallback-2026-07-01"])
        self.assertEqual(kw["fallbacks"], "default")
        self.assertEqual(kw["output_config"], {"effort": "medium"})
        self.assertNotIn("thinking", kw)
        sent = kw["messages"][0]["content"]
        self.assertNotIn("evidence", sent)
        self.assertNotIn("security@partial-devices.example", sent)

    def test_refusal_and_fallback(self):
        client, _ = fake_client(stop_reason="refusal")
        with self.assertRaises(ai.AIRefused):
            ai.remediation_memo(self.scan, client=client)
        client, _ = fake_client(iterations=[SimpleNamespace(type="message"), SimpleNamespace(type="fallback_message")])
        self.assertTrue(ai.remediation_memo(self.scan, client=client)["fallback_used"])

    def test_triage_payload(self):
        client, messages = fake_client()
        ai.triage_notes({"component": "log4j-core", "version": "2.14.1", "vuln_id": "GHSA-jfh8-c2jp-5v3q",
                         "aliases": ["CVE-2021-44228"], "secret": "x"}, {"name": "Bridge", "versions": ["1.4.2"]},
                        client=client)
        payload = json.loads(messages.kwargs["messages"][0]["content"])
        self.assertNotIn("secret", payload["alert"])


if __name__ == "__main__":
    unittest.main()
