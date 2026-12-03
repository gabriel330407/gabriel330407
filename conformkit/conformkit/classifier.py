"""Which rules apply to a product, and in which CRA class it falls.

The classifier is deliberately conservative: it explains every match so the
user can confirm or correct it in the UI. It never decides on its own that a
product is out of scope when the answer is uncertain.
"""

from __future__ import annotations

import re
from datetime import date

from .rules import (CONFORMITY_ROUTES, CRA_CLASS_I, CRA_CLASS_II, CRA_CRITICAL, CRA_EXCLUDED_SECTORS,
                    DISCLAIMER, days_until, deadline)

UK_EXCEPTED_HINTS = {
    "ev_charger": (r"\b(ev|electric vehicle) charg(er|ing point|e point)\b", "Electric vehicle charge points (covered by other UK regulations)"),
    "smart_meter": (r"\bsmart meter\b", "Smart meters installed by licensed suppliers"),
    "medical": (r"\bmedical device\b|\bin[- ]vitro diagnostic\b", "Medical devices"),
    "computer": (r"\b(desktop|laptop|notebook) (computer|pc)?\b|\btablet\b", "Desktops, laptops and tablets without cellular connectivity (tablets for children under 14 stay in scope)"),
}
AU_EXCLUDED_HINTS = {
    "computer": (r"\b(desktop|laptop|notebook)\b|\btablet\b|\bsmart ?phone\b|\bmobile phone\b", "Desktop computers, laptops, tablets and smartphones are excluded"),
    "medical": (r"\bmedical device\b|\btherapeutic good", "Therapeutic goods are regulated separately"),
}


def _match(categories: list, text: str) -> list[dict]:
    hits = []
    for cat_id, label, patterns in categories:
        for pattern in patterns:
            m = re.search(pattern, text, re.I)
            if m:
                hits.append({"id": cat_id, "label": label, "matched": m.group(0)})
                break
    return hits


def classify(product: dict, today: date | None = None) -> dict:
    """product keys: name, description, kind (hardware|software|component), connects (bool),
    markets (list of EU/UK/AU/...), consumer (bool), radio (bool), sectors (list of
    CRA_EXCLUDED_SECTORS keys), open_source_noncommercial (bool), saas_only (bool),
    categories (optional list of category ids chosen by the user)."""
    today = today or date.today()
    text = " ".join(str(product.get(k, "")) for k in ("name", "description")).lower()
    kind = product.get("kind", "hardware")
    connects = bool(product.get("connects", True))
    markets = {m.upper() for m in product.get("markets", ["EU", "UK", "AU"])}
    consumer = bool(product.get("consumer", True))
    radio = bool(product.get("radio", False))
    chosen = set(product.get("categories") or [])

    result: dict = {"product": product.get("name", "Unnamed product"), "disclaimer": DISCLAIMER}

    # ---------------- EU Cyber Resilience Act ----------------
    cra: dict = {"applies_in": "EU" in markets}
    excluded = [CRA_EXCLUDED_SECTORS[s] for s in product.get("sectors", []) if s in CRA_EXCLUDED_SECTORS]
    if "EU" not in markets:
        cra.update(in_scope=False, reason="Not placed on the EU market.")
    elif product.get("saas_only"):
        cra.update(in_scope=False, reason="Pure SaaS is outside the CRA unless it is the remote data processing "
                                          "solution of a product. Check that case before relying on this.")
    elif product.get("open_source_noncommercial"):
        cra.update(in_scope=False, reason="Free and open-source software supplied outside a commercial activity "
                                          "is outside the CRA; open-source stewards have lighter duties (Art. 24).")
    elif excluded:
        cra.update(in_scope=False, reason="Covered by sector legislation instead: " + "; ".join(excluded))
    elif not connects and kind == "hardware":
        cra.update(in_scope=False, reason="No direct or indirect data connection to a device or network was "
                                          "declared. Re-check: most products with any interface are in scope.")
    else:
        cra.update(in_scope=True, reason="Product with digital elements made available on the EU market.")

    if cra.get("in_scope"):
        all_cats = CRA_CRITICAL + CRA_CLASS_II + CRA_CLASS_I
        if chosen:
            def selected(categories):
                return [{"id": c, "label": l, "matched": "selected"} for c, l, _ in categories if c in chosen]
            hits_critical, hits_ii, hits_i = selected(CRA_CRITICAL), selected(CRA_CLASS_II), selected(CRA_CLASS_I)
        else:
            hits_critical = _match(CRA_CRITICAL, text)
            hits_ii = _match(CRA_CLASS_II, text)
            hits_i = _match(CRA_CLASS_I, text)
        if hits_critical:
            cls, matched = "critical", hits_critical
        elif hits_ii:
            cls, matched = "important_class_ii", hits_ii
        elif hits_i:
            cls, matched = "important_class_i", hits_i
        else:
            cls, matched = "default", []
        routes = list(CONFORMITY_ROUTES[cls])
        if cls in ("important_class_i", "important_class_ii") and product.get("open_source_public_docs"):
            routes.append("Free and open-source products in Annex III with public technical documentation may "
                          "use Module A (Art. 32(5)).")
        art14 = deadline("eu_cra_art14")
        full = deadline("eu_cra_full")
        cra.update(
            cra_class=cls,
            matched_categories=matched,
            category_options=[{"id": c, "label": l} for c, l, _ in all_cats],
            conformity_routes=routes,
            support_period="At least five years unless the product is expected to be used for less (Art. 13(8)); "
                           "state the end month and year at the time of purchase (Art. 13(19)).",
            obligations_now=[
                "Report actively exploited vulnerabilities and severe incidents through ENISA's Single Reporting "
                "Platform: 24-hour early warning, 72-hour notification, final report (Art. 14).",
                "Inform affected users about the vulnerability or incident and the mitigations (Art. 14(8)).",
            ],
            obligations_by_2027=[
                "Meet the essential cybersecurity requirements (Annex I Part I) based on a documented risk assessment.",
                "Run vulnerability handling for the support period (Annex I Part II), including an SBOM and a CVD policy.",
                "Compile technical documentation (Annex VII) and keep it 10 years or for the support period.",
                "Complete the conformity assessment, sign the EU declaration of conformity and affix CE marking.",
                "Ship user information and instructions (Annex II), including the support end date.",
            ],
            dates=[
                {"what": art14["law"], "date": art14["date"].isoformat(), "days_left": days_until(art14["date"], today)},
                {"what": full["law"], "date": full["date"].isoformat(), "days_left": days_until(full["date"], today)},
            ],
        )

    # ---------------- UK PSTI ----------------
    uk: dict = {"applies_in": "UK" in markets}
    if "UK" not in markets:
        uk.update(in_scope=False, reason="Not sold in the UK.")
    elif kind == "software" and not radio:
        uk.update(in_scope=False, reason="PSTI covers connectable hardware products sold to consumers; "
                                         "standalone software is not a relevant connectable product.")
    elif not consumer:
        uk.update(in_scope=False, reason="PSTI covers products made available to consumers. Business-only "
                                         "products are outside it, but check whether consumers can buy them.")
    elif not connects:
        uk.update(in_scope=False, reason="Not internet- or network-connectable.")
    else:
        excepted = [label for pattern, label in UK_EXCEPTED_HINTS.values() if re.search(pattern, text, re.I)]
        uk.update(
            in_scope=None if excepted else True,
            reason=("Possible exception - confirm against Schedule 3: " + "; ".join(excepted)) if excepted
            else "Consumer connectable product made available in the UK.",
            requirements=[
                "No universal default passwords; passwords unique per device or set by the user.",
                "Publish at least one point of contact for reporting security issues, and say when reporters "
                "get an acknowledgement and status updates.",
                "Publish the minimum security update period (end date) before sale and do not shorten it.",
                "Supply a statement of compliance with the product.",
            ],
            in_force_since=deadline("uk_psti")["date"].isoformat(),
        )

    # ---------------- Australia ----------------
    au: dict = {"applies_in": "AU" in markets}
    if "AU" not in markets:
        au.update(in_scope=False, reason="Not sold in Australia.")
    elif kind == "software" and not radio:
        au.update(in_scope=False, reason="The Smart Device Rules cover consumer smart devices (hardware).")
    elif not consumer or not connects:
        au.update(in_scope=False, reason="The Rules cover connectable devices for personal, domestic or household use.")
    else:
        excluded_au = [label for pattern, label in AU_EXCLUDED_HINTS.values() if re.search(pattern, text, re.I)]
        au.update(
            in_scope=None if excluded_au else True,
            reason=("Possible exclusion: " + "; ".join(excluded_au)) if excluded_au
            else "Consumer smart device; applies to devices manufactured from 4 March 2026.",
            requirements=[
                "No universal default passwords.",
                "Publish how to report security issues.",
                "Publish the support period with an end date.",
                "Supply a statement of compliance with the product.",
            ],
            in_force_since=deadline("au_sdr")["date"].isoformat(),
        )

    # ---------------- Related EU rules ----------------
    related = []
    if "EU" in markets and radio and kind != "software":
        related.append({
            "law": deadline("eu_red_da")["law"],
            "since": deadline("eu_red_da")["date"].isoformat(),
            "note": "Internet-connected radio equipment, or radio equipment processing personal data or money, "
                    "must meet Art. 3(3)(d)(e)(f); EN 18031 standards. Expected to give way to the CRA from "
                    "11 Dec 2027 - verify the repeal act.",
        })
    if "EU" in markets and connects and kind != "software":
        related.append({
            "law": deadline("eu_data_act_art3")["law"],
            "since": deadline("eu_data_act_art3")["date"].isoformat(),
            "note": "Connected products placed on the market from 12 Sept 2026 must let users access the data "
                    "they generate, by design and by default.",
        })

    result.update(eu_cra=cra, uk_psti=uk, au_smart_devices=au, related=related)
    result["summary"] = _summary(result)
    return result


def _summary(result: dict) -> str:
    parts = []
    cra = result["eu_cra"]
    if cra.get("in_scope"):
        label = {"default": "default category (self-assessment)", "important_class_i": "important, Class I",
                 "important_class_ii": "important, Class II", "critical": "critical"}[cra["cra_class"]]
        parts.append(f"EU CRA applies ({label}); Article 14 reporting is already in force")
    if result["uk_psti"].get("in_scope"):
        parts.append("UK PSTI applies now")
    elif result["uk_psti"].get("in_scope") is None:
        parts.append("UK PSTI probably applies (check the exception)")
    if result["au_smart_devices"].get("in_scope"):
        parts.append("Australia's Smart Device Rules apply")
    elif result["au_smart_devices"].get("in_scope") is None:
        parts.append("Australia's Smart Device Rules may apply (check the exclusion)")
    return "; ".join(parts) + "." if parts else "None of the covered regimes appears to apply."
