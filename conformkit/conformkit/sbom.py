"""Read CycloneDX and SPDX JSON SBOMs and check them against minimum-element rules.

The CRA (Annex I Part II point 1) asks for an SBOM "in a commonly used and
machine-readable format covering at the very least the top-level
dependencies". The quality check below follows the minimum elements most
regulators point to (NTIA 2021, BSI TR-03183-2): supplier, name, version,
a unique identifier, dependency relationships, author and timestamp.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from urllib.parse import unquote

# purl type -> OSV ecosystem name
PURL_ECOSYSTEMS = {
    "npm": "npm", "pypi": "PyPI", "maven": "Maven", "golang": "Go", "cargo": "crates.io",
    "nuget": "NuGet", "gem": "RubyGems", "composer": "Packagist", "hex": "Hex", "pub": "Pub",
    "swift": "SwiftURL", "cocoapods": "CocoaPods", "conan": "ConanCenter", "hackage": "Hackage",
    "cran": "CRAN",
}
DISTRO_ECOSYSTEMS = {"debian": "Debian", "ubuntu": "Ubuntu", "alpine": "Alpine", "rocky": "Rocky Linux",
                     "almalinux": "AlmaLinux", "redhat": "Red Hat"}


@dataclass
class Component:
    name: str
    version: str = ""
    purl: str = ""
    cpe: str = ""
    supplier: str = ""
    type: str = ""
    licenses: list = field(default_factory=list)
    ref: str = ""
    hashes: list = field(default_factory=list)

    @property
    def ecosystem(self) -> str | None:
        return purl_ecosystem(self.purl)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["ecosystem"] = self.ecosystem
        return data


@dataclass
class Sbom:
    format: str
    spec_version: str
    name: str
    created: str
    authors: list
    components: list
    dependencies: dict  # ref -> list of refs
    primary: Component | None = None

    def to_dict(self) -> dict:
        return {
            "format": self.format,
            "spec_version": self.spec_version,
            "name": self.name,
            "created": self.created,
            "authors": self.authors,
            "primary": self.primary.to_dict() if self.primary else None,
            "components": [c.to_dict() for c in self.components],
            "dependency_count": sum(len(v) for v in self.dependencies.values()),
        }


def parse_purl(purl: str) -> dict:
    """Minimal purl parser: pkg:type/namespace/name@version?qualifiers#subpath."""
    if not purl or not purl.startswith("pkg:"):
        return {}
    rest = purl[4:]
    rest = rest.split("#", 1)[0]
    qualifiers = {}
    if "?" in rest:
        rest, query = rest.split("?", 1)
        for pair in query.split("&"):
            if "=" in pair:
                key, value = pair.split("=", 1)
                qualifiers[key.lower()] = unquote(value)
    version = ""
    if "@" in rest:
        rest, version = rest.rsplit("@", 1)
        version = unquote(version)
    parts = rest.split("/")
    ptype = parts[0].lower()
    name = unquote(parts[-1]) if len(parts) > 1 else ""
    namespace = "/".join(unquote(p) for p in parts[1:-1])
    return {"type": ptype, "namespace": namespace, "name": name, "version": version, "qualifiers": qualifiers}


def purl_ecosystem(purl: str) -> str | None:
    parsed = parse_purl(purl)
    if not parsed:
        return None
    if parsed["type"] in PURL_ECOSYSTEMS:
        return PURL_ECOSYSTEMS[parsed["type"]]
    if parsed["type"] in ("deb", "rpm", "apk"):
        distro = (parsed["qualifiers"].get("distro") or parsed["namespace"] or "").split("-")[0].lower()
        return DISTRO_ECOSYSTEMS.get(distro)
    return None


def _cdx_component(raw: dict) -> Component:
    supplier = raw.get("supplier") or {}
    licenses = []
    for entry in raw.get("licenses", []) or []:
        lic = entry.get("license") or {}
        value = lic.get("id") or lic.get("name") or entry.get("expression")
        if value:
            licenses.append(value)
    return Component(
        name=raw.get("name", ""),
        version=str(raw.get("version", "") or ""),
        purl=raw.get("purl", "") or "",
        cpe=raw.get("cpe", "") or "",
        supplier=(supplier.get("name") if isinstance(supplier, dict) else str(supplier)) or raw.get("publisher", "") or "",
        type=raw.get("type", ""),
        licenses=licenses,
        ref=raw.get("bom-ref", "") or "",
        hashes=[h.get("content", "") for h in raw.get("hashes", []) or []],
    )


def _walk_cdx(components: list) -> list[dict]:
    out = []
    for raw in components or []:
        out.append(raw)
        out.extend(_walk_cdx(raw.get("components", [])))
    return out


def _parse_cyclonedx(doc: dict) -> Sbom:
    meta = doc.get("metadata") or {}
    authors = [a.get("name") or a.get("email", "") for a in meta.get("authors", []) or []]
    tools = meta.get("tools")
    if isinstance(tools, dict):  # CycloneDX 1.5+
        tool_list = tools.get("components", []) + tools.get("services", [])
    else:
        tool_list = tools or []
    if not authors and tool_list:
        authors = ["tool: " + (t.get("name") or "") for t in tool_list]
    if meta.get("manufacture") or meta.get("manufacturer"):
        org = meta.get("manufacturer") or meta.get("manufacture")
        authors.append(org.get("name", ""))
    primary = _cdx_component(meta["component"]) if meta.get("component") else None
    deps = {d.get("ref", ""): list(d.get("dependsOn", []) or []) for d in doc.get("dependencies", []) or []}
    return Sbom(
        format="CycloneDX",
        spec_version=str(doc.get("specVersion", "")),
        name=primary.name if primary else doc.get("serialNumber", ""),
        created=meta.get("timestamp", ""),
        authors=[a for a in authors if a],
        components=[_cdx_component(c) for c in _walk_cdx(doc.get("components", []))],
        dependencies=deps,
        primary=primary,
    )


def _parse_spdx(doc: dict) -> Sbom:
    creation = doc.get("creationInfo") or {}
    described = set(doc.get("documentDescribes", []) or [])
    for rel in doc.get("relationships", []) or []:
        if rel.get("relationshipType") == "DESCRIBES":
            described.add(rel.get("relatedSpdxElement"))
    components, primary = [], None
    for pkg in doc.get("packages", []) or []:
        purl = cpe = ""
        for ref in pkg.get("externalRefs", []) or []:
            if ref.get("referenceType") == "purl":
                purl = ref.get("referenceLocator", "")
            elif str(ref.get("referenceType", "")).startswith("cpe"):
                cpe = ref.get("referenceLocator", "")
        supplier = pkg.get("supplier", "") or ""
        if supplier in ("NOASSERTION", "NONE"):
            supplier = ""
        for prefix in ("Organization: ", "Person: "):
            if supplier.startswith(prefix):
                supplier = supplier[len(prefix):]
        lic = pkg.get("licenseConcluded") or pkg.get("licenseDeclared") or ""
        component = Component(
            name=pkg.get("name", ""),
            version=str(pkg.get("versionInfo", "") or ""),
            purl=purl, cpe=cpe, supplier=supplier, type=pkg.get("primaryPackagePurpose", "").lower(),
            licenses=[lic] if lic and lic not in ("NOASSERTION", "NONE") else [],
            ref=pkg.get("SPDXID", ""),
            hashes=[c.get("checksumValue", "") for c in pkg.get("checksums", []) or []],
        )
        if component.ref in described and primary is None:
            primary = component
        else:
            components.append(component)
    deps: dict[str, list[str]] = {}
    for rel in doc.get("relationships", []) or []:
        kind = rel.get("relationshipType")
        if kind in ("DEPENDS_ON", "CONTAINS"):
            deps.setdefault(rel.get("spdxElementId", ""), []).append(rel.get("relatedSpdxElement", ""))
        elif kind in ("DEPENDENCY_OF",):
            deps.setdefault(rel.get("relatedSpdxElement", ""), []).append(rel.get("spdxElementId", ""))
    return Sbom(
        format="SPDX",
        spec_version=str(doc.get("spdxVersion", "")),
        name=doc.get("name", ""),
        created=creation.get("created", ""),
        authors=[c for c in creation.get("creators", []) or []],
        components=components,
        dependencies=deps,
        primary=primary,
    )


def load(data: str | bytes | dict) -> Sbom:
    """Parse a CycloneDX (JSON) or SPDX 2.x (JSON) document."""
    if isinstance(data, (str, bytes)):
        try:
            doc = json.loads(data)
        except ValueError as exc:
            raise ValueError("SBOM must be JSON (CycloneDX or SPDX 2.x)") from exc
    else:
        doc = data
    if not isinstance(doc, dict):
        raise ValueError("SBOM must be a JSON object")
    if doc.get("bomFormat") == "CycloneDX":
        return _parse_cyclonedx(doc)
    if str(doc.get("spdxVersion", "")).startswith("SPDX-"):
        return _parse_spdx(doc)
    raise ValueError("unrecognised SBOM: expected CycloneDX JSON (bomFormat) or SPDX 2.x JSON (spdxVersion)")


def quality(sbom: Sbom) -> dict:
    """Check minimum elements. Returns a score out of 100 and the issues found."""
    issues: list[str] = []
    total = len(sbom.components) or 1
    no_version = [c.name for c in sbom.components if not c.version]
    no_id = [c.name for c in sbom.components if not (c.purl or c.cpe)]
    no_supplier = [c.name for c in sbom.components if not c.supplier]
    checks = {
        "has_components": bool(sbom.components),
        "timestamp": bool(sbom.created),
        "author": bool(sbom.authors),
        "primary_component": sbom.primary is not None,
        "dependencies": any(sbom.dependencies.values()),
        "versions": not no_version,
        "unique_ids": len(no_id) <= total * 0.1,
        "suppliers": len(no_supplier) <= total * 0.5,
    }
    if not checks["has_components"]:
        issues.append("No components listed.")
    if not checks["timestamp"]:
        issues.append("No creation timestamp.")
    if not checks["author"]:
        issues.append("No author or generating tool recorded.")
    if not checks["primary_component"]:
        issues.append("The product itself (top-level component) is not identified.")
    if not checks["dependencies"]:
        issues.append("No dependency relationships: the CRA expects at least the top-level dependencies.")
    if no_version:
        issues.append(f"{len(no_version)} component(s) without a version, e.g. {', '.join(no_version[:3])}.")
    if no_id:
        issues.append(f"{len(no_id)} component(s) without a purl or CPE, so they cannot be matched to "
                      f"vulnerability databases, e.g. {', '.join(no_id[:3])}.")
    if not checks["suppliers"]:
        issues.append(f"{len(no_supplier)} of {len(sbom.components)} component(s) have no supplier.")
    weights = {"has_components": 20, "timestamp": 5, "author": 5, "primary_component": 10, "dependencies": 20,
               "versions": 15, "unique_ids": 20, "suppliers": 5}
    score = sum(weights[k] for k, ok in checks.items() if ok)
    matchable = [c for c in sbom.components if c.ecosystem and c.version]
    return {
        "score": score,
        "checks": checks,
        "issues": issues,
        "components": len(sbom.components),
        "matchable_components": len(matchable),
    }
