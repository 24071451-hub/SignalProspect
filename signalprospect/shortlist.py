"""Prepare research observations and compare ranked shortlists."""
from __future__ import annotations

from urllib.parse import urlsplit, urlunsplit


def _url_identity(url: str) -> str:
    try:
        value = urlsplit(url)
    except ValueError:
        return ""
    if value.scheme not in {"http", "https"} or not value.hostname:
        return ""
    host = value.netloc.lower()
    path = value.path.rstrip("/")
    if value.hostname.lower().endswith(".linkedin.com") or value.hostname.lower() == "linkedin.com":
        if path.startswith("/in/") or path.startswith("/company/"):
            return urlunsplit(("https", "www.linkedin.com", path.lower(), "", ""))
    return urlunsplit((value.scheme, host, path, value.query, value.fragment))


def _words(value: str) -> str:
    return " ".join(value.split()).casefold()


def _identity_link(candidate: dict) -> str:
    company = _url_identity(candidate["company_url"])
    if not candidate["name"]:
        return company
    profile = _url_identity(candidate["profile_url"])
    if profile == company or profile.startswith("https://www.linkedin.com/company/"):
        return ""
    return profile


def _evidence_urls(candidate: dict, kinds: set[str]) -> set[str]:
    return {
        _url_identity(item["url"])
        for item in candidate["evidence"]
        if item["kind"] in kinds and item["claim"].strip()
    } - {""}


def _same_candidate(left: dict, right: dict) -> bool:
    if bool(left["name"]) != bool(right["name"]):
        return False
    left_url, right_url = (_identity_link(row) for row in (left, right))
    if left_url and left_url == right_url:
        return _words(left["name"]) == _words(right["name"])
    if not left["name"] and left_url and right_url:
        return False
    if left["name"] and _words(left["name"]) == _words(right["name"]):
        link, other = (left_url, right) if left_url else (right_url, left)
        if link and link in _evidence_urls(other, {"role", "contradiction"}):
            return True

    fields = ("name", "company") if left["name"] else ("company",)
    for field in fields:
        if not _words(left[field]) or _words(left[field]) != _words(right[field]):
            return False
    if left["name"]:
        left_company, right_company = (_url_identity(row["company_url"]) for row in (left, right))
        if left_company and right_company and left_company != right_company:
            return False
        if not left["role"] or _words(left["role"]) != _words(right["role"]):
            left_claims, right_claims = (
                {
                    (_url_identity(item["url"]), _words(item["claim"]))
                    for item in row["evidence"]
                    if item["kind"] == "role" and _url_identity(item["url"]) and item["claim"].strip()
                }
                for row in (left, right)
            )
            return bool(left_claims & right_claims)
        if left_company and left_company == right_company:
            return bool(_evidence_urls(left, {"role"}) and _evidence_urls(right, {"role"}))
    kinds = {"role"} if left["name"] else {"company"}
    return bool(_evidence_urls(left, kinds) & _evidence_urls(right, kinds))


def _candidate_index(candidates: list[dict], candidate: dict) -> int | None:
    link = _identity_link(candidate)
    if link:
        for index, older in enumerate(candidates):
            if _words(older["name"]) == _words(candidate["name"]) and _identity_link(older) == link:
                return index
    matches = [index for index, older in enumerate(candidates) if _same_candidate(older, candidate)]
    return matches[0] if len(matches) == 1 else None


def _preserve_supported(old: dict, new: dict) -> dict:
    row = {**old, **{key: value for key, value in new.items() if value}}
    row["evidence"] = old["evidence"] + [item for item in new["evidence"] if item not in old["evidence"]]
    reevaluated_gap = (
        new["status"] == "review"
        and new["fit"] and new["fit"] != old["fit"]
        and new["unknowns"] and new["unknowns"] != old["unknowns"]
        and _evidence_urls(new, {"role", "company"})
    )
    contradiction = _evidence_urls(new, {"contradiction"})
    if old["status"] == "qualified" and new["status"] != "qualified" and not (contradiction or reevaluated_gap):
        for field in ("status", "fit", "next_step"):
            row[field] = old[field]
    if old["name"]:
        if not _evidence_urls(new, {"role", "contradiction"}):
            for field in ("name", "role", "company", "profile_url", "company_url"):
                row[field] = old[field]
        elif _words(row["company"]) != _words(old["company"]):
            for field in ("role", "profile_url", "company_url"):
                row[field] = new[field]
    return row


def _qualified_with_evidence(candidate: dict) -> dict:
    row = dict(candidate)
    if row["status"] == "qualified" and not (
        row["name"] and row["role"] and row["company"] and _evidence_urls(row, {"role"})
    ):
        row["status"] = "review"
    if not _evidence_urls(row, {"event"}):
        row["why_now"] = ""
    return row


def prepare(result: dict) -> dict:
    candidates: list[dict] = []
    for candidate in result["candidates"]:
        row = _qualified_with_evidence(candidate)
        index = _candidate_index(candidates, row)
        if index is None:
            candidates.append(row)
        else:
            candidates[index] = _preserve_supported(candidates[index], row)
    return {**result, "candidates": candidates}


def _ranked(candidates: list[dict]) -> list[dict]:
    order = {"qualified": 0, "review": 1, "excluded": 2}

    def priority(row):
        timed = row["status"] == "qualified" and row["why_now"] and any(
            item["kind"] == "event" and item["date"] and item["claim"].strip() and _url_identity(item["url"])
            for item in row["evidence"]
        )
        return not row["name"], order[row["status"]], not timed

    return sorted(candidates, key=priority)


def compare(baseline_result: dict | None, refinement: dict | None) -> list[dict]:
    """Return all named profiles and company observations in comparison order."""
    frozen = _ranked(baseline_result["candidates"]) if baseline_result else []
    combined = [
        {
            **row,
            "baseline_rank": rank if row["name"] else None,
            "change_status": "baseline" if refinement is None else "retained",
            "changes": [],
        }
        for rank, row in enumerate(frozen, 1)
    ]
    if refinement is not None:
        for refined in refinement["candidates"]:
            index = _candidate_index(combined, refined)
            if index is None:
                combined.append({**refined, "baseline_rank": None, "change_status": "new", "changes": []})
                continue
            old = combined[index]
            updated = _preserve_supported(old, refined)
            changes = [field for field in refined if old[field] != updated[field]]
            if changes:
                updated.update(change_status="updated", changes=changes)
            combined[index] = updated
    ordered = _ranked(combined)
    for rank, row in enumerate(ordered, 1):
        row["rank"] = rank if row["name"] else None
        if row["baseline_rank"] is not None and row["rank"] != row["baseline_rank"]:
            row["changes"].append("rank")
            row["change_status"] = "updated"
    return ordered
