"""Persist weekly list refreshes and merge supported changes atomically."""
from __future__ import annotations

import json
from datetime import date, timedelta
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from django.db import transaction
from django.utils import timezone

from .shortlist import _candidate_index, _identity_link, _url_identity, _words


UPDATE_LEASE = timedelta(minutes=10)
STAGES = (
    "unknown", "announced", "planned", "permitting", "tender_open", "tender_closed",
    "awarded", "under_construction", "commissioning", "operational", "completed",
)
EXCEPTIONAL_STAGES = {"suspended", "cancelled"}
TERMINAL_STAGES = {"operational", "completed", "cancelled"}


@transaction.atomic
def begin_update(list_id, slot):
    from .models import ListUpdate, ProspectList

    prospect_list = ProspectList.objects.select_for_update().get(pk=list_id)
    previous = prospect_list.updates.filter(scheduled_slot=slot).first()
    if slot != prospect_list.next_due:
        return previous, False
    now = timezone.now()
    running = prospect_list.updates.filter(status=ListUpdate.Status.RUNNING)
    running.filter(claimed_at__lte=now - UPDATE_LEASE).update(
        status=ListUpdate.Status.FAILED, reason="Previous update process stopped before completing."
    )
    if running.exists():
        return previous, False
    previous = prospect_list.updates.filter(scheduled_slot=slot).first()
    if previous is None:
        return prospect_list.updates.create(scheduled_slot=slot, claimed_at=now), True
    if previous.status != ListUpdate.Status.FAILED:
        return previous, False
    previous.attempt += 1
    previous.claimed_at = now
    previous.status = ListUpdate.Status.RUNNING
    previous.reason = ""
    previous.save(update_fields=["attempt", "claimed_at", "status", "reason"])
    return previous, True


def _current_claim(update):
    from .models import ListUpdate, ProspectList

    prospect_list = ProspectList.objects.select_for_update().get(pk=update.prospect_list_id)
    current = prospect_list.updates.get(pk=update.pk)
    if current.status != ListUpdate.Status.RUNNING or current.attempt != update.attempt:
        raise RuntimeError("This list update is no longer claimed by this process.")
    return prospect_list, current


@transaction.atomic
def fail_update(update, reason):
    from .models import ListUpdate

    _, current = _current_claim(update)
    current.status = ListUpdate.Status.FAILED
    current.reason = str(reason)
    current.save(update_fields=["status", "reason"])
    return current


def _clean(row, fields):
    return {field: (row.get(field) or "").strip() for field in fields.split()}


def _contact(row):
    contact = _clean(row, "name company role profile_url company_url status source_url claim")
    if contact["status"] != "qualified" or not (
        all(contact[field] for field in ("name", "company", "role", "claim"))
        and _url_identity(contact["source_url"])
    ):
        contact["status"] = "review"
    return contact


def _candidate(contact):
    return {
        **contact,
        "evidence": [
            {"kind": "role" if contact["name"] else "company",
             "url": item["source_url"], "claim": item["claim"]}
            for item in contact.get("evidence", [contact])
        ],
    }


def _contact_identity(contact):
    candidate = _candidate(contact)
    profile = _identity_link(candidate)
    if profile and contact["name"]:
        return json.dumps([_words(contact["name"]), profile], ensure_ascii=False)
    return json.dumps([
        _words(contact["name"]), _words(contact["company"]), _words(contact["role"]),
        _url_identity(contact["company_url"]), _url_identity(contact["source_url"]),
    ], ensure_ascii=False)


def _contact_match(members, contact):
    candidate = _candidate(contact)
    profile = _identity_link(candidate)
    possible = []
    linked = []
    for member in members:
        older = _candidate(member.observation)
        old_profile = _identity_link(older)
        if contact["name"] and profile and old_profile and profile != old_profile:
            source = _url_identity(contact["source_url"])
            cross_reference = source == old_profile or any(
                _url_identity(item["source_url"]) == profile for item in member.observation["evidence"]
            )
            if cross_reference and _words(older["name"]) == _words(contact["name"]):
                linked.append(member)
            if not cross_reference and urlsplit(profile).hostname == urlsplit(old_profile).hostname:
                continue
        possible.append(member)
    index = _candidate_index([_candidate(member.observation) for member in possible], candidate)
    matched = possible[index] if index is not None else None
    if matched and _identity_link(_candidate(matched.observation)) == profile:
        return matched
    if linked:
        return linked[0] if len(linked) == 1 else None
    return matched


def _same_name_company(older, row):
    return all(_words(row[key]) and _words(row[key]) == _words(older[key])
               for key in ("name", "company"))


def _append_evidence(history, observation, fields):
    key = (tuple(_words(observation[field]) for field in fields),
           _url_identity(observation["source_url"]))
    for item in history:
        previous = (tuple(_words(item[field]) for field in fields), _url_identity(item["source_url"]))
        if previous == key:
            return history
    return [*history, observation]


def _company(prospect_list, name, website=""):
    normalized = _words(name)
    if not normalized:
        return None
    link = _url_identity(website)
    companies = prospect_list.companies
    if link:
        known = companies.filter(identity=f"url:{link}").first()
        if known:
            return known
    matches = [company for company in companies.all() if _words(company.name) == normalized]
    if link:
        if len(matches) == 1 and not matches[0].website:
            known = matches[0]
            known.identity = f"url:{link}"
            known.website = website
            known.save(update_fields=["identity", "website"])
            return known
        if matches:
            for member in prospect_list.members.filter(employer__in=matches):
                if not member.observation["company_url"]:
                    member.employer = None
                    member.save(update_fields=["employer"])
            prospect_list.projects.filter(company__in=matches).update(company=None)
        return companies.create(identity=f"url:{link}", name=name, website=website)
    if len(matches) == 1:
        return matches[0]
    if not matches:
        return companies.create(identity=f"name:{normalized}", name=name)
    return None


def _members(prospect_list, observations, summary):
    members = list(prospect_list.members.order_by("pk"))
    for raw in observations:
        if raw.get("company_url"):
            _company(prospect_list, raw.get("company") or "", raw["company_url"])
    for raw in observations:
        contact = _contact(raw)
        if not (contact["name"] or contact["company"]):
            continue
        member = _contact_match(members, contact)
        if member is None:
            identity = _contact_identity(contact)
            member = next((item for item in members if item.identity == identity), None)
        if member is not None:
            old = member.observation
            updated = dict(old)
            updated["evidence"] = _append_evidence(
                old["evidence"], contact,
                ("name", "company", "role", "claim", "status", "profile_url", "company_url"),
            )
            can_promote = not any(
                item.pk != member.pk and _same_name_company(item.observation, contact)
                for item in members
            )
            if contact["status"] == "qualified" and (
                old["status"] == "qualified" or (can_promote and _contact_match([member], contact))
            ):
                updated.update({key: value for key, value in contact.items() if value})
                if _words(updated["company"]) != _words(old["company"]):
                    updated["company_url"] = contact["company_url"]
            employer = _company(prospect_list, updated["company"], updated["company_url"])
            if updated != old or member.employer_id != (employer.pk if employer else None):
                member.observation = updated
                member.employer = employer
                member.save(update_fields=["observation", "employer"])
                if old["status"] == "review" and updated["status"] == "qualified":
                    summary["new_contacts"].append(_member_view(member))
            continue

        if any(_same_name_company(item.observation, contact) for item in members):
            contact["status"] = "review"
        member = prospect_list.members.create(
            identity=identity, observation={**contact, "evidence": [contact]},
            employer=_company(prospect_list, contact["company"], contact["company_url"]),
        )
        members.append(member)
        key = "new_contacts" if contact["status"] == "qualified" else "review_contacts"
        summary[key].append(_member_view(member))
    return members


def _member_view(member):
    return {**member.observation, "id": member.pk, "employer_id": member.employer_id}


def _project_observation(raw, today):
    project = _clean(raw, "name location company stage event_date source_url claim")
    if not (
        project["name"] and (project["location"] or project["company"])
        and _url_identity(project["source_url"]) and project["claim"]
    ):
        return None
    try:
        event_date = date.fromisoformat(project["event_date"])
    except ValueError:
        event_date = None
    if not event_date or event_date > today:
        project["stage"] = "unknown"
        project["event_date"] = ""
    else:
        project["event_date"] = event_date.isoformat()
    if project["stage"] not in STAGES and project["stage"] not in EXCEPTIONAL_STAGES:
        project["stage"] = "unknown"
    return project


def _project_match(projects, row):
    matches = []
    for project in projects:
        older = project.observation
        if _words(older["name"]) != _words(row["name"]):
            continue
        shared = [key for key in ("location", "company") if older[key] and row[key]]
        if shared and all(_words(older[key]) == _words(row[key]) for key in shared):
            matches.append(project)
    return matches


def _progress(older, row):
    new_stage = row["stage"]
    old_stage = older["stage"]
    if (new_stage in {"unknown", old_stage} or not row["event_date"]
            or row["event_date"] <= older["event_date"] or old_stage == "cancelled"):
        return False
    if new_stage in EXCEPTIONAL_STAGES:
        return True
    previous_rank = max(
        (STAGES.index(event["stage"]) for event in older["history"] if event["stage"] in STAGES),
        default=0,
    )
    return STAGES.index(new_stage) >= previous_rank


def _conflicts(older, row):
    if (row["stage"] in {"unknown", older["stage"]} or not row["event_date"]
            or row["event_date"] < older["event_date"]):
        return False
    return not any(
        event["stage"] == row["stage"]
        and (event["event_date"] == row["event_date"] or _words(event["claim"]) == _words(row["claim"]))
        for event in older["history"]
    )


def _project_view(project):
    return {
        **project.observation,
        "id": project.pk,
        "company_id": project.company_id,
        "participants": [{
            "member_id": relation.member_id,
            "name": relation.member.observation["name"],
            "company": relation.member.observation["company"],
            "role": relation.role,
            "source_url": relation.source_url,
            "claim": relation.claim,
        } for relation in project.relations.select_related("member").order_by("pk")],
    }


def _relations(project, observations, members, summary):
    for raw in observations:
        participant = _clean(raw, "name company role profile_url company_url source_url claim")
        if not (all(participant[key] for key in ("name", "role", "claim"))
                and _url_identity(participant["source_url"])):
            continue
        member = _contact_match(members, participant)
        if member is None:
            possible = [item for item in members if _same_name_company(item.observation, participant)]
            if len(possible) != 1 or participant["profile_url"]:
                continue
            member = possible[0]
            if member.employer_id is None:
                continue
        if any(_words(relation.role) == _words(participant["role"])
                for relation in project.relations.filter(member=member)):
            continue
        relation = project.relations.create(
            member=member, role=participant["role"], source_url=participant["source_url"],
            claim=participant["claim"],
        )
        summary["new_relations"].append({
            **participant, "id": relation.pk, "member_id": member.pk,
            "project_id": project.pk, "project": project.observation["name"],
        })


def _projects(prospect_list, observations, members, today, summary):
    projects = list(prospect_list.projects.order_by("pk"))
    events = [(_project_observation(raw, today), raw) for raw in observations]
    supported = [(row, raw) for row, raw in events if row]
    for row, raw in sorted(supported, key=lambda item: item[0]["event_date"]):
        monitored_id = raw.get("monitored_id")
        if monitored_id is not None:
            matches = [project for project in projects if project.pk == monitored_id]
            if not matches:
                continue
            # A monitored project's presentation identity stays consistent across rechecks.
            row["name"] = matches[0].observation["name"]
        else:
            matches = _project_match(projects, row)
        if len(matches) > 1:
            continue
        if not matches:
            identity = json.dumps([_words(row[key]) for key in ("name", "location", "company")],
                                  ensure_ascii=False)
            project = prospect_list.projects.create(
                identity=identity, observation={**row, "history": [row], "evidence": [row]},
                company=_company(prospect_list, row["company"]),
            )
            projects.append(project)
            _relations(project, raw.get("participants", []), members, summary)
            summary["new_projects"].append(_project_view(project))
            continue
        project = matches[0]
        older = project.observation
        advanced = _progress(older, row)
        evidence = _append_evidence(older["evidence"], row, ("stage", "event_date", "claim"))
        updated = dict(older)
        updated["evidence"] = evidence
        if advanced:
            updated.update({key: value for key, value in row.items() if value})
            updated["history"] = [*older["history"], row]
        elif evidence is not older["evidence"] and _conflicts(older, row):
            summary["project_review"].append({
                **row, "project_id": project.pk, "current_stage": older["stage"],
                "current_event_date": older["event_date"],
            })
        company = _company(prospect_list, updated["company"])
        if updated != older or project.company_id != (company.pk if company else None):
            project.observation = updated
            project.company = company
            project.save(update_fields=["observation", "company"])
        _relations(project, raw.get("participants", []), members, summary)
        if advanced:
            summary["project_progress"].append({
                **_project_view(project), "previous_stage": older["stage"],
                "previous_event_date": older["event_date"],
            })


@transaction.atomic
def finish_update(update, payload, next_due, as_of):
    from .models import ListUpdate

    prospect_list, current = _current_claim(update)
    if next_due <= as_of or next_due <= current.scheduled_slot:
        raise ValueError("The next due time must follow the completed update.")
    summary = {
        "new_contacts": [], "review_contacts": [], "new_projects": [],
        "project_progress": [], "project_review": [], "new_relations": [],
    }
    if "coverage" in payload:
        summary["coverage"] = payload["coverage"]
    members = _members(prospect_list, payload["contacts"], summary)
    today = as_of.astimezone(ZoneInfo(prospect_list.timezone)).date()
    _projects(prospect_list, payload["projects"], members, today, summary)
    current.summary = summary
    current.status = ListUpdate.Status.SUCCEEDED
    current.save(update_fields=["summary", "status"])
    prospect_list.next_due = next_due
    prospect_list.last_success = as_of
    prospect_list.save(update_fields=["next_due", "last_success"])
    return current


def _list_records(list_obj):
    return {
        "contacts": [_member_view(member) for member in list_obj.members.order_by("pk")],
        "projects": [_project_view(project) for project in list_obj.projects.order_by("pk")],
    }


def research_context(list_obj):
    records = _list_records(list_obj)
    records["projects"] = [
        project for project in records["projects"] if project["stage"] not in TERMINAL_STAGES
    ]
    return records


def list_view(list_obj):
    result = {"id": list_obj.pk}
    for field in ("name", "product", "target", "timezone", "weekday", "hour", "simulation"):
        result[field] = getattr(list_obj, field)
    for field in ("next_due", "last_success"):
        timestamp = getattr(list_obj, field)
        result[field] = timestamp.isoformat() if timestamp else None
    return {
        **result, **_list_records(list_obj),
        "companies": list(list_obj.companies.order_by("pk").values("id", "name", "website")),
        "updates": [{
            "id": update.pk, "scheduled_slot": update.scheduled_slot.isoformat(),
            "status": update.status, "reason": update.reason, "summary": update.summary,
        } for update in list_obj.updates.order_by("-scheduled_slot")],
    }
