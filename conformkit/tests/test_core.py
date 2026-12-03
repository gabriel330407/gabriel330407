"""security.txt, HTTP guards, scanner and classifier."""

import unittest
from datetime import date, datetime, timezone

from conformkit import demo, securitytxt
from conformkit.classifier import classify
from conformkit.http import RobotsCache, StaticFetcher, UnsafeURL, validate_url
from conformkit.scanner import Scanner, normalize_domain

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)


class SecurityTxtTests(unittest.TestCase):
    def test_generate_round_trip_is_valid(self):
        text = securitytxt.generate(["security@x.example"], policy="https://x.example/policy", now=NOW,
                                    canonical=["https://x.example/.well-known/security.txt"])
        parsed = securitytxt.parse(text, now=NOW, source_url="https://x.example/.well-known/security.txt")
        self.assertTrue(parsed.valid, parsed.errors)
        self.assertEqual(parsed.contacts, ["mailto:security@x.example"])
        self.assertEqual(parsed.policy, "https://x.example/policy")
        self.assertEqual(parsed.warnings, [])
        self.assertEqual((parsed.expires - NOW).days, 360)

    def test_missing_contact_and_expires(self):
        parsed = securitytxt.parse("Policy: https://x.example/p\n", now=NOW)
        self.assertIn("missing required Contact field", parsed.errors)
        self.assertIn("missing required Expires field", parsed.errors)

    def test_expired(self):
        parsed = securitytxt.parse("Contact: mailto:a@b.example\nExpires: 2025-01-01T00:00:00Z\n", now=NOW)
        self.assertFalse(parsed.valid)
        self.assertTrue(any(e.startswith("file expired on 2025-01-01") for e in parsed.errors))

    def test_signed_file(self):
        text = ("-----BEGIN PGP SIGNED MESSAGE-----\nHash: SHA256\n\nContact: mailto:a@b.example\n"
                "Expires: 2027-06-01T00:00:00Z\n-----BEGIN PGP SIGNATURE-----\nabc\n-----END PGP SIGNATURE-----\n")
        parsed = securitytxt.parse(text, now=NOW)
        self.assertTrue(parsed.signed)
        self.assertTrue(parsed.valid, parsed.errors)

    def test_far_expiry_and_bad_contact(self):
        parsed = securitytxt.parse("Contact: a@b.example\nExpires: 2029-01-01T00:00:00Z\n", now=NOW)
        self.assertTrue(any("URI" in e for e in parsed.errors))
        self.assertTrue(any("more than a year" in w for w in parsed.warnings))


class HttpGuardTests(unittest.TestCase):
    def test_blocks_unsafe_targets(self):
        for url in ("file:///etc/passwd", "http://127.0.0.1/", "http://169.254.169.254/latest/meta-data",
                    "http://[::1]/", "http://user:pw@example.com/", "http://foo.localhost/", "http://10.0.0.5/",
                    "http://[::ffff:127.0.0.1]/", "gopher://example.com/"):
            with self.subTest(url=url), self.assertRaises(UnsafeURL):
                validate_url(url, resolve=False)
        with self.assertRaises(UnsafeURL):
            validate_url("http://example.com:8080/", resolve=False)

    def test_allows_public_targets(self):
        validate_url("https://8.8.8.8/", resolve=False)
        validate_url("https://example.com/security", resolve=False)

    def test_static_fetcher_follows_redirects(self):
        fetcher = StaticFetcher({"https://a.example/x": (301, {"Location": "/y"}, ""),
                                 "https://a.example/y": (200, {"content-type": "text/plain"}, "ok")})
        resp = fetcher.get("https://a.example/x")
        self.assertEqual((resp.status, resp.final_url, resp.text), (200, "https://a.example/y", "ok"))

    def test_robots(self):
        fetcher = StaticFetcher({"https://a.example/robots.txt": (200, {}, "User-agent: *\nDisallow: /private\n")})
        robots = RobotsCache(fetcher)
        self.assertFalse(robots.allowed("https://a.example/private/x"))
        self.assertTrue(robots.allowed("https://a.example/security"))
        self.assertTrue(robots.allowed("https://a.example/.well-known/security.txt"))


class UnreadableSiteTests(unittest.TestCase):
    """A site the scanner cannot read must never be reported as missing its disclosures."""
    HTML = {"content-type": "text/html"}

    def scan(self, routes, default_status=404):
        return Scanner(fetcher=StaticFetcher(routes, default_status=default_status), now=NOW).scan("maker.example")

    def assert_not_graded(self, result):
        self.assertFalse(result.conclusive)
        self.assertEqual(result.grade, "?")
        self.assertEqual(result.gaps(), [])
        self.assertEqual([f.id for f in result.findings if f.status == "fail"], [])
        self.assertIn("not evidence", result.summary)

    def test_unreachable_site_is_not_graded(self):
        self.assert_not_graded(self.scan({}, default_status=0))

    def test_blocked_site_is_not_graded(self):
        result = self.scan({}, default_status=403)
        self.assert_not_graded(result)
        self.assertIn("HTTP 403", result.summary)

    def test_script_only_home_page_is_not_graded(self):
        shell = b'<html><body><div id="root"></div><script src="/app.js"></script></body></html>'
        self.assert_not_graded(self.scan({"https://maker.example/": (200, self.HTML, shell)}))

    def test_non_english_site_is_not_graded(self):
        page = b'<html lang="de"><body><h1>Kameras</h1><p>' + b"Wir entwickeln vernetzte Kameras. " * 20 + b"</p></body></html>"
        result = self.scan({"https://maker.example/": (200, self.HTML, page)})
        self.assert_not_graded(result)
        self.assertIn('lang="de"', result.summary)

    def test_blocked_security_txt_is_unknown_not_missing(self):
        page = b"<html><body><h1>Cameras</h1><p>" + b"We design connected cameras. " * 20 + b"</p></body></html>"
        result = self.scan({"https://maker.example/": (200, self.HTML, page),
                            "https://maker.example/.well-known/security.txt": (429, {}, b"")})
        self.assertTrue(result.conclusive)
        self.assertEqual(result.finding("security_txt").status, "unknown")
        self.assertEqual(result.finding("reporting_channel").status, "unknown")
        self.assertNotIn("security_txt", result.gaps())
        self.assertIn("vdp", result.gaps())
        self.assertIn("security.txt could not be checked", result.summary)


class ScannerTests(unittest.TestCase):
    def setUp(self):
        self.fetcher = demo.fetcher(NOW)
        self.scanner = Scanner(fetcher=self.fetcher, now=NOW)

    def test_good_site(self):
        result = self.scanner.scan("good-devices.example")
        self.assertGreaterEqual(result.score, 95, result.gaps())
        self.assertEqual(result.grade, "A")
        for finding_id in ("security_txt", "vdp", "ack_timeline", "status_updates", "support_end_date",
                           "advisories", "sbom", "declarations"):
            self.assertEqual(result.finding(finding_id).status, "pass", finding_id)
        self.assertEqual(sum(f.max_points for f in result.findings), 100)
        self.assertIn("safe_harbor", [f.id for f in result.findings])

    def test_partial_site(self):
        result = self.scanner.scan("partial-devices.example")
        self.assertEqual(result.finding("security_txt_expiry").status, "fail")
        self.assertEqual(result.finding("vdp").status, "pass")
        self.assertEqual(result.finding("ack_timeline").status, "fail")
        self.assertEqual(result.finding("support_period").status, "pass")
        self.assertEqual(result.finding("support_end_date").status, "fail")
        self.assertNotIn("https://partial-devices.example/private/security", self.fetcher.requested)

    def test_empty_site_and_soft_404(self):
        result = self.scanner.scan("nothing-devices.example")
        self.assertEqual(result.score, 0)
        self.assertEqual(result.grade, "F")
        self.assertIsNone(result.security_txt)
        self.assertEqual(result.pages_checked, ["https://nothing-devices.example/"])

    def test_report_dict_has_gaps(self):
        data = self.scanner.scan("partial-devices.example").to_dict()
        self.assertIn("ack_timeline", data["gaps"])

    def test_normalize_domain(self):
        self.assertEqual(normalize_domain("https://Example.COM/path?q=1"), "example.com")
        self.assertEqual(normalize_domain("www.example.co.uk"), "www.example.co.uk")
        for bad in ("", "not a domain", "http://localhost", "1.2.3"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                normalize_domain(bad)


class ClassifierTests(unittest.TestCase):
    TODAY = date(2026, 12, 3)

    def cls(self, **product):
        product.setdefault("markets", ["EU", "UK", "AU"])
        return classify(product, today=self.TODAY)

    def test_classes(self):
        self.assertEqual(self.cls(name="R1", description="Wi-Fi 7 router for homes")["eu_cra"]["cra_class"],
                         "important_class_i")
        self.assertEqual(self.cls(name="FW", description="Next-gen firewall appliance")["eu_cra"]["cra_class"],
                         "important_class_ii")
        self.assertEqual(self.cls(name="G", description="Smart meter gateway")["eu_cra"]["cra_class"], "critical")
        self.assertEqual(self.cls(name="Kettle", description="Wi-Fi kettle")["eu_cra"]["cra_class"], "default")

    def test_user_selected_category_wins(self):
        result = self.cls(name="Kettle", description="Wi-Fi kettle", categories=["vpn"])
        self.assertEqual(result["eu_cra"]["cra_class"], "important_class_i")
        self.assertEqual(result["eu_cra"]["matched_categories"][0]["matched"], "selected")

    def test_out_of_scope_cases(self):
        self.assertFalse(self.cls(name="S", description="CRM", saas_only=True)["eu_cra"]["in_scope"])
        self.assertFalse(self.cls(name="X", description="router", markets=["US"])["eu_cra"]["in_scope"])
        self.assertFalse(self.cls(name="M", description="infusion pump", sectors=["medical_device"])["eu_cra"]["in_scope"])
        self.assertFalse(self.cls(name="B", description="router", consumer=False)["uk_psti"]["in_scope"])
        self.assertFalse(self.cls(name="App", description="mobile app", kind="software")["uk_psti"]["in_scope"])

    def test_uncertain_exceptions_are_flagged_not_dropped(self):
        self.assertIsNone(self.cls(name="L", description="Laptop computer")["uk_psti"]["in_scope"])
        self.assertIsNone(self.cls(name="P", description="Android smartphone")["au_smart_devices"]["in_scope"])

    def test_dates_and_summary(self):
        result = self.cls(name="Cam", description="Indoor security camera", radio=True)
        self.assertIn("Article 14", result["summary"])
        dates = {d["date"]: d["days_left"] for d in result["eu_cra"]["dates"]}
        self.assertEqual(dates["2027-12-11"], (date(2027, 12, 11) - self.TODAY).days)
        self.assertTrue(any("2022/30" in r["law"] for r in result["related"]))


if __name__ == "__main__":
    unittest.main()
