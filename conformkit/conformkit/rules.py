"""Regulatory knowledge base used by every other module.

Everything here is a summary written for product logic, not legal text.
Each entry names its source so a human can check it. Dates were checked
against public sources in December 2026; re-verify before relying on them.
"""

from __future__ import annotations

from datetime import date

DISCLAIMER = (
    "Generated draft for review. Not legal advice and not a certificate of "
    "conformity. Check every statement against the regulation text and your "
    "product before you publish or sign it."
)

# --------------------------------------------------------------------------
# Deadlines that create demand. Sorted by date.
# --------------------------------------------------------------------------
DEADLINES = [
    {
        "id": "uk_psti",
        "jurisdiction": "UK",
        "date": date(2024, 4, 29),
        "law": "Product Security and Telecommunications Infrastructure Act 2022 and "
               "the PSTI (Security Requirements for Relevant Connectable Products) "
               "Regulations 2023 (SI 2023/1007)",
        "summary": "Consumer connectable products sold in the UK: no universal default "
                   "passwords, a published way to report security issues, a published "
                   "minimum security update period, and a statement of compliance that "
                   "accompanies the product.",
    },
    {
        "id": "eu_red_da",
        "jurisdiction": "EU",
        "date": date(2025, 8, 1),
        "law": "Radio Equipment Directive Delegated Regulation (EU) 2022/30",
        "summary": "Internet-connected radio equipment must meet Art. 3(3)(d)(e)(f) "
                   "cybersecurity requirements (harmonised standards EN 18031-1/-2/-3).",
    },
    {
        "id": "au_sdr",
        "jurisdiction": "AU",
        "date": date(2026, 3, 4),
        "law": "Cyber Security (Security Standards for Smart Devices) Rules 2025 "
               "under the Cyber Security Act 2024",
        "summary": "Consumer smart devices manufactured from 4 March 2026: no universal "
                   "default passwords, a published way to report security issues, a "
                   "published support period with an end date, and a statement of "
                   "compliance supplied with the product.",
    },
    {
        "id": "eu_cra_nb",
        "jurisdiction": "EU",
        "date": date(2026, 6, 11),
        "law": "Cyber Resilience Act (EU) 2024/2847, Chapter IV",
        "summary": "Provisions on notification of conformity assessment bodies apply.",
    },
    {
        "id": "eu_cra_art14",
        "jurisdiction": "EU",
        "date": date(2026, 9, 11),
        "law": "Cyber Resilience Act (EU) 2024/2847, Article 14",
        "summary": "Manufacturers must report actively exploited vulnerabilities and "
                   "severe incidents through ENISA's Single Reporting Platform: early "
                   "warning in 24h, notification in 72h, final report 14 days after a "
                   "fix (vulnerabilities) or one month after the notification "
                   "(incidents). Applies to products already on the market too.",
    },
    {
        "id": "eu_data_act_art3",
        "jurisdiction": "EU",
        "date": date(2026, 9, 12),
        "law": "Data Act (EU) 2023/2854, Article 3(1)",
        "summary": "Connected products placed on the market from this date must make "
                   "product and related-service data accessible to the user by design.",
    },
    {
        "id": "eu_cra_full",
        "jurisdiction": "EU",
        "date": date(2027, 12, 11),
        "law": "Cyber Resilience Act (EU) 2024/2847, full application",
        "summary": "Essential requirements (Annex I), vulnerability handling, SBOM, "
                   "technical documentation (Annex VII), conformity assessment, EU "
                   "declaration of conformity, CE marking, support period of at least "
                   "five years.",
    },
]

PENALTIES = {
    "EU": "CRA: up to EUR 15 million or 2.5% of worldwide annual turnover for breaches "
          "of the essential requirements and Articles 13-14 (Art. 64).",
    "UK": "PSTI: up to GBP 10 million or 4% of qualifying worldwide revenue, plus daily "
          "penalties for continuing breaches; compliance, stop and recall notices.",
    "AU": "Compliance, stop and recall notices by the Department of Home Affairs; "
          "civil penalties for failing to comply with a notice.",
}

# --------------------------------------------------------------------------
# CRA Annex III (important) and Annex IV (critical) product categories.
# Each entry: id, label, list of regex patterns matched against a product
# description (lower-cased). Patterns are deliberately narrow; the user always
# confirms the result.
# --------------------------------------------------------------------------
CRA_CLASS_I = [
    ("identity_access", "Identity management / privileged access / authentication and access control readers (incl. biometric)",
     [r"identity management", r"privileged access", r"access control reader", r"biometric reader",
      r"\bauthentication (server|system|token|device)\b"]),
    ("browser", "Standalone and embedded browsers", [r"\bweb ?browser\b", r"\bembedded browser\b"]),
    ("password_manager", "Password managers", [r"password manager"]),
    ("anti_malware", "Software that searches for, removes or quarantines malicious software",
     [r"\banti-?virus\b", r"\banti-?malware\b", r"malware (scanner|removal|protection)"]),
    ("vpn", "Products with VPN function", [r"\bvpn\b", r"virtual private network"]),
    ("network_management", "Network management systems", [r"network management (system|software|platform)"]),
    ("siem", "SIEM systems", [r"\bsiem\b", r"security information and event management"]),
    ("boot_manager", "Boot managers", [r"boot ?manager", r"\bbootloader\b"]),
    ("pki", "PKI and digital certificate issuance software", [r"\bpki\b", r"public key infrastructure", r"certificate (issuance|authority) software"]),
    ("network_interface", "Physical and virtual network interfaces", [r"network interface (card|controller)", r"\bvirtual nic\b"]),
    ("operating_system", "Operating systems", [r"\boperating system\b", r"\brtos\b"]),
    ("router_modem_switch", "Routers, internet modems and switches",
     [r"\brouter\b", r"\bmodem\b", r"\b(network|ethernet|poe|managed) switch\b", r"\bmesh wi-?fi\b", r"\baccess point\b"]),
    ("secure_mcu_mpu", "Microprocessors / microcontrollers with security-related functionalities",
     [r"(microcontroller|microprocessor|mcu|mpu)s? with (hardware )?security", r"secure (microcontroller|mcu)"]),
    ("asic_fpga_security", "ASICs and FPGAs with security-related functionalities",
     [r"\b(asic|fpga)s?\b.*\bsecurity\b", r"\bsecurity\b.*\b(asic|fpga)s?\b"]),
    ("smart_home_assistant", "Smart home general purpose virtual assistants",
     [r"smart speaker", r"voice assistant", r"virtual assistant", r"smart display"]),
    ("smart_home_security", "Smart home products with security functions (locks, cameras, baby monitors, alarms)",
     [r"smart (door )?lock", r"\bdoor lock\b", r"security camera", r"\bip camera\b", r"\bcctv\b", r"baby monitor",
      r"alarm (system|panel|hub)", r"video doorbell", r"doorbell camera", r"home security"]),
    ("connected_toy", "Internet-connected toys with social interaction or location tracking",
     [r"\btoys?\b.*\b(talk|speak|camera|microphone|location|gps|chat)", r"(talking|interactive|smart) (toy|doll|robot toy)"]),
    ("wearable_health_children", "Wearables with health monitoring, or wearables for children (not medical devices)",
     [r"\bwearable\b.*\b(health|heart|sleep|fitness|spo2|children|kids)\b", r"fitness tracker", r"smart ?watch for (kids|children)",
      r"\bkids'? (smart ?watch|tracker)\b", r"health (tracker|monitoring wearable)"]),
]

CRA_CLASS_II = [
    ("hypervisor_container", "Hypervisors and container runtime systems", [r"\bhypervisor\b", r"container runtime"]),
    ("firewall_ids", "Firewalls, intrusion detection and prevention systems",
     [r"\bfirewall\b", r"intrusion (detection|prevention)", r"\bips/ids\b", r"\bids/ips\b", r"\bnids\b"]),
    ("tamper_resistant_mcu_mpu", "Tamper-resistant microprocessors and microcontrollers",
     [r"tamper[- ]resistant (microcontroller|microprocessor|mcu|mpu|chip)"]),
]

CRA_CRITICAL = [
    ("hsm_security_box", "Hardware devices with security boxes (e.g. HSMs)", [r"hardware security module", r"\bhsm\b", r"security box"]),
    ("smart_meter_gateway", "Smart meter gateways and devices for advanced security purposes", [r"smart meter gateway"]),
    ("smartcard_secure_element", "Smartcards and similar devices, including secure elements",
     [r"\bsmart ?cards?\b", r"secure element", r"\beSE\b"]),
]

CRA_EXCLUDED_SECTORS = {
    "medical_device": "Medical devices and in-vitro diagnostics (Regulations (EU) 2017/745 and 2017/746)",
    "motor_vehicle": "Motor vehicles and their systems (Regulation (EU) 2019/2144)",
    "civil_aviation": "Civil aviation products (Regulation (EU) 2018/1139)",
    "marine_equipment": "Marine equipment (Directive 2014/90/EU)",
    "national_security": "Products developed exclusively for national security or defence",
}

CONFORMITY_ROUTES = {
    "default": [
        "Module A: internal control (self-assessment) by the manufacturer.",
    ],
    "important_class_i": [
        "Module A only if harmonised standards, common specifications or a European "
        "cybersecurity certification scheme (assurance level at least 'substantial') "
        "are applied in full.",
        "Otherwise Module B + C (EU-type examination) or Module H (full quality "
        "assurance) with a notified body.",
        "As of mid-2026 no CRA harmonised standard had been cited in the Official "
        "Journal, so plan for notified-body capacity early.",
    ],
    "important_class_ii": [
        "Module B + C or Module H with a notified body, or a European cybersecurity "
        "certification scheme at assurance level at least 'substantial'.",
    ],
    "critical": [
        "A European cybersecurity certification scheme where a delegated act requires "
        "one (Art. 8); otherwise the Class II routes.",
    ],
}

# --------------------------------------------------------------------------
# Annex texts summarised for document generation.
# --------------------------------------------------------------------------
ANNEX_I_PART_I = [
    ("I.1", "Designed, developed and produced to ensure an appropriate level of cybersecurity based on the risks."),
    ("I.2(a)", "Made available without known exploitable vulnerabilities."),
    ("I.2(b)", "Secure-by-default configuration, including the possibility to reset to the original state."),
    ("I.2(c)", "Vulnerabilities can be addressed through security updates, including automatic updates enabled by default with an opt-out, user notification and the option to postpone."),
    ("I.2(d)", "Protection from unauthorised access by appropriate control mechanisms (authentication, identity or access management), reporting possible unauthorised access."),
    ("I.2(e)", "Confidentiality of stored, transmitted or processed data, e.g. encryption at rest and in transit with state-of-the-art mechanisms."),
    ("I.2(f)", "Integrity of stored, transmitted or processed data, commands, programs and configuration against unauthorised manipulation; report corruptions."),
    ("I.2(g)", "Process only data that are adequate, relevant and limited to what is necessary (data minimisation)."),
    ("I.2(h)", "Protect the availability of essential and basic functions, also after an incident, including resilience against denial-of-service attacks."),
    ("I.2(i)", "Minimise the negative impact of the product itself or connected devices on the availability of services provided by other devices or networks."),
    ("I.2(j)", "Limit attack surfaces, including external interfaces."),
    ("I.2(k)", "Reduce the impact of an incident using appropriate exploitation mitigation mechanisms and techniques."),
    ("I.2(l)", "Provide security-related information by recording and monitoring relevant internal activity (access to or modification of data, services or functions), with a user opt-out."),
    ("I.2(m)", "Let users securely and easily remove all data and settings permanently, and transfer them securely where transfer is possible."),
]

ANNEX_I_PART_II = [
    ("II.1", "Identify and document vulnerabilities and components, including a machine-readable SBOM covering at least top-level dependencies."),
    ("II.2", "Address and remediate vulnerabilities without delay, including by security updates; ship security updates separately from feature updates where technically feasible."),
    ("II.3", "Apply effective and regular tests and reviews of the security of the product."),
    ("II.4", "After a fix is available, publicly disclose information about fixed vulnerabilities (description, affected products, impact, severity, remediation guidance)."),
    ("II.5", "Put in place and enforce a policy on coordinated vulnerability disclosure."),
    ("II.6", "Facilitate sharing of information about potential vulnerabilities, including a contact address for reporting them."),
    ("II.7", "Provide mechanisms to distribute updates securely so vulnerabilities are fixed or mitigated in a timely, where applicable automatic, manner."),
    ("II.8", "Disseminate security updates without delay and, unless agreed otherwise for tailor-made products, free of charge, with advisory messages for users."),
]

ANNEX_II = [
    ("1", "Name, registered trade name or trademark of the manufacturer; postal address; email or other digital contact; website."),
    ("2", "Single point of contact where vulnerabilities can be reported and received, and where the coordinated vulnerability disclosure policy can be found."),
    ("3", "Name and type of the product and any information enabling its unique identification."),
    ("4", "Intended purpose, including the security environment, essential functionalities and security properties."),
    ("5", "Known or foreseeable circumstances, in intended use or reasonably foreseeable misuse, that may lead to significant cybersecurity risks."),
    ("6", "Where applicable, the internet address of the EU declaration of conformity."),
    ("7", "Type of technical security support and the end date of the support period."),
    ("8", "Detailed instructions (or a link) on secure commissioning and use, how changes affect data security, installing security updates, secure decommissioning and data removal, turning off automatic updates, and information for integrators."),
    ("9", "If the manufacturer makes the SBOM available to users, where it can be accessed."),
]

ANNEX_V = [
    "Name and type and any additional information enabling the unique identification of the product.",
    "Name and address of the manufacturer or its authorised representative.",
    "A statement that the EU declaration of conformity is issued under the sole responsibility of the manufacturer.",
    "Object of the declaration (identification of the product allowing traceability; may include a photo).",
    "A statement that the object of the declaration is in conformity with the relevant Union harmonisation legislation.",
    "References to harmonised standards, common specifications or cybersecurity certifications used.",
    "Where applicable, the notified body (name, number), the procedure performed and the certificate issued.",
    "Additional information; signed for and on behalf of; place and date of issue; name, function, signature.",
]

ANNEX_VII = [
    ("1", "General description: intended purpose; software versions affecting compliance; for hardware, photos or illustrations of external features, marking and internal layout; the Annex II user information."),
    ("2", "Design, development, production and vulnerability handling: system architecture; vulnerability handling processes including the SBOM, the CVD policy, evidence of a reporting contact address and the secure update distribution solution; production and monitoring processes and their validation."),
    ("3", "Cybersecurity risk assessment (Art. 13) and how each Annex I Part I requirement applies."),
    ("4", "Information taken into account to determine the support period (Art. 13(8))."),
    ("5", "Harmonised standards, common specifications or certification schemes applied (fully or in part) and, where not applied, the solutions adopted."),
    ("6", "Reports of tests carried out to verify conformity with Annex I Parts I and II."),
    ("7", "A copy of the EU declaration of conformity."),
    ("8", "Where applicable, the SBOM, on reasoned request of a market surveillance authority."),
]

PSTI_SOC_FIELDS = [
    "Product type and batch to which the statement relates",
    "Name and address of the manufacturer (and of any importer where relevant)",
    "Declaration that the statement has been prepared by or on behalf of the manufacturer",
    "Declaration that, in the opinion of the manufacturer, it has complied with the applicable security requirements",
    "The defined support period (minimum length of time for which security updates will be provided)",
    "Signature, name and function of the signatory; place and date of issue",
]

# --------------------------------------------------------------------------
# Legal references attached to scan findings.
# --------------------------------------------------------------------------
LEGAL_REFS = {
    "reporting_contact": [
        "UK PSTI Regulations 2023, Sch. 1: published point of contact for reporting security issues",
        "AU Smart Device Rules 2025: published means to report security issues",
        "EU CRA Art. 13(17) single point of contact; Annex I Part II(5)-(6); Annex II(2)",
    ],
    "ack_timeline": [
        "UK PSTI Regulations 2023, Sch. 1: information on when the reporter will receive an acknowledgement and status updates",
        "EU CRA Annex I Part II(5): coordinated vulnerability disclosure policy",
    ],
    "support_period": [
        "UK PSTI Regulations 2023, Sch. 1: published minimum security update period",
        "AU Smart Device Rules 2025: published support period with an end date",
        "EU CRA Art. 13(8) (at least five years) and Art. 13(19): end date (month and year) clear at the time of purchase; Annex II(7)",
    ],
    "security_txt": [
        "RFC 9116 (security.txt) - machine-readable contact that ENISA's 2026 technical advisory consultation promotes",
        "Supports EU CRA Annex I Part II(6) and UK PSTI Sch. 1 reporting-contact duties",
    ],
    "advisories": [
        "EU CRA Annex I Part II(4): public disclosure of fixed vulnerabilities",
        "EU CRA Art. 14(8): inform impacted users, where appropriate in a machine-readable format (e.g. CSAF)",
    ],
    "sbom": [
        "EU CRA Annex I Part II(1): machine-readable SBOM (at least top-level dependencies)",
        "EU CRA Annex II(9): tell users where the SBOM is, if you share it",
    ],
    "declarations": [
        "UK PSTI: statement of compliance must accompany the product",
        "AU Smart Device Rules: statement of compliance supplied with the product",
        "EU CRA Art. 13(20) and Annex V/VI: EU declaration of conformity (full or simplified)",
    ],
}


def days_until(target: date, today: date | None = None) -> int:
    today = today or date.today()
    return (target - today).days


def deadline(deadline_id: str) -> dict:
    for item in DEADLINES:
        if item["id"] == deadline_id:
            return item
    raise KeyError(deadline_id)
