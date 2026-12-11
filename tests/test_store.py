from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from signalprospect import list_store, store


def candidate(name="Alex Rivera", *, profile="", status="qualified", evidence=None, why_now=""):
    return {
        "name": name,
        "company": "Arc Works",
        "role": "Operations Director" if name else "",
        "profile_url": profile,
        "company_url": "https://arc.example/",
        "status": status,
        "fit": "Runs operations",
        "next_step": "",
        "unknowns": "Budget unknown",
        "evidence": evidence if evidence is not None else [
            {"claim": "Company names this person as Operations Director", "url": "https://arc.example/team",
             "kind": "role", "date": ""},
        ],
        "why_now": why_now,
    }


def result(*candidates):
    return {
        "hard_requirements": ["Operations leadership"],
        "preferences": [],
        "next_action": "stop",
        "reason": "",
        "candidates": list(candidates),
        "metrics": {"wall_seconds": 2.0, "web_searches": 1},
    }


class StoreTests(TestCase):
    @classmethod
    def setUpClass(cls):
        from django.db import connections

        workspace = TemporaryDirectory()
        cls.addClassCleanup(workspace.cleanup)
        cls.addClassCleanup(connections.close_all)
        store.initialize_store(Path(workspace.name, "research.sqlite3"))

    def setUp(self):
        self.run = store.create_run("Inventory planning software", "Operations leaders", 5)

    def test_fresh_store_has_research_list_and_django_tables(self):
        from django.db import connection

        tables = set(connection.introspection.table_names())
        self.assertEqual(tables, {
            "auth_group", "auth_group_permissions", "auth_permission",
            "auth_user", "auth_user_groups", "auth_user_user_permissions",
            "django_admin_log", "django_content_type", "django_migrations", "django_session",
            "public_leads_researchrun",
            "public_leads_listcompany", "public_leads_listmember", "public_leads_listproject", "public_leads_listupdate",
            "public_leads_projectrelation", "public_leads_prospectlist",
        })

    def test_refinement_requires_baseline(self):
        with self.assertRaisesRegex(ValueError, "Save the baseline"):
            store.save_stage(self.run.pk, "refinement", result())

    def test_rank_moves_only_when_supported_and_baseline_remains_frozen(self):
        alex = candidate(profile="https://www.linkedin.com/in/alex")
        jordan = candidate("Jordan Lee")
        baseline = result(alex, jordan, candidate("", evidence=[]))
        store.save_stage(self.run.pk, "baseline", baseline)
        event = {"claim": "Leads announced expansion", "url": "https://arc.example/expansion",
                 "kind": "event", "date": "2026-12-04"}
        enriched = {**jordan, "evidence": [*jordan["evidence"], event], "why_now": "New site expansion"}
        store.save_stage(self.run.pk, "refinement", result(enriched, {**alex, "status": "review", "evidence": []}))

        ranked = store.rows(self.run.pk)
        self.assertEqual([row["name"] for row in ranked], ["Jordan Lee", "Alex Rivera", ""])
        self.assertEqual([row["status"] for row in ranked], ["qualified", "qualified", "review"])
        self.assertEqual((ranked[0]["rank"], ranked[0]["baseline_rank"]), (1, 2))
        self.assertEqual(ranked[0]["change_status"], "updated")
        self.assertIn(event, ranked[0]["evidence"])
        self.assertIsNone(ranked[-1]["rank"])
        self.assertEqual(store.rows(self.run.pk, baseline=True)[0]["name"], "Alex Rivera")
        self.assertEqual(store.load_run(self.run.pk).baseline["metrics"], baseline["metrics"])

    def test_conservative_matching_and_no_qualification_without_role_evidence(self):
        shared = "https://arc.example/team"
        people = [
            candidate(profile=shared),
            candidate("Jordan Lee", profile=shared),
            candidate(profile=shared),
            candidate("Sam Drew", evidence=[]),
        ]
        store.save_stage(self.run.pk, "baseline", result(*people))
        ranked = store.rows(self.run.pk)
        self.assertEqual([row["name"] for row in ranked], ["Alex Rivera", "Jordan Lee", "Sam Drew"])
        self.assertEqual(ranked[-1]["status"], "review")

    def test_checkpoint_rolls_back_and_can_be_retried(self):
        checkpoint = result(candidate())
        original_save = type(self.run).save

        def interrupted_save(run, *args, **kwargs):
            original_save(run, *args, **kwargs)
            raise RuntimeError("write interrupted")

        with patch.object(type(self.run), "save", interrupted_save):
            with self.assertRaisesRegex(RuntimeError, "write interrupted"):
                store.save_stage(self.run.pk, "baseline", checkpoint)
        self.assertIsNone(store.load_run(self.run.pk).baseline)
        store.save_stage(self.run.pk, "baseline", checkpoint)
        store.save_stage(self.run.pk, "baseline", checkpoint)
        with self.assertRaisesRegex(ValueError, "already saved"):
            store.save_stage(self.run.pk, "baseline", result())

    def test_review_can_correct_an_assumption_without_contradictory_evidence(self):
        earlier = candidate()
        store.save_stage(self.run.pk, "baseline", result(earlier))
        revised = {
            **earlier, "role": "Director of Operations", "status": "review",
            "fit": "The profile confirms operations leadership. Purchasing authority is unverified.",
            "unknowns": "Decision authority for inventory software unknown.",
        }
        store.save_stage(self.run.pk, "refinement", result(revised))
        rows = store.rows(self.run.pk)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "review")
        self.assertEqual(rows[0]["role"], "Director of Operations")

    def test_expired_role_with_profile_cited_as_contradiction(self):
        profile = "https://arc.example/people/alex-rivera"
        earlier = candidate(profile=profile)
        store.save_stage(self.run.pk, "baseline", result(earlier))
        finding = {
            **earlier, "company": "Other Firm", "company_url": "", "role": "Consultant",
            "profile_url": "", "status": "excluded",
            "evidence": [{"claim": "Left Arc Works and joined Other Firm", "url": profile,
                          "kind": "contradiction", "date": "2026-11-28"}],
        }
        store.save_stage(self.run.pk, "refinement", result(finding))
        rows = store.rows(self.run.pk)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "excluded")
        self.assertEqual(rows[0]["company"], "Other Firm")
        self.assertEqual(rows[0]["company_url"], "")
        self.assertEqual(rows[0]["profile_url"], "")

    def test_distinct_verified_sources_can_describe_the_same_person(self):
        profile = "https://arc.example/people/alex-rivera"
        earlier = candidate(profile=profile)
        store.save_stage(self.run.pk, "baseline", result(earlier))
        alias = "https://www.linkedin.com/in/alex-rivera"
        refined = candidate(profile=alias, evidence=[
            {"claim": "Lists an operations role at Arc Works", "url": alias, "kind": "role", "date": ""},
        ])
        other = {
            **candidate(profile="https://other.example/people/alex-rivera"),
            "company": "Other Firm", "company_url": "https://other.example",
        }
        store.save_stage(self.run.pk, "refinement", result(refined, other))
        rows = store.rows(self.run.pk)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["change_status"], "updated")
        self.assertEqual(rows[0]["profile_url"], alias)
        self.assertEqual(rows[1]["change_status"], "new")

    def test_list_merges_contacts_projects_and_corroborating_sources(self):
        from signalprospect.models import ProspectList

        slot = datetime(2026, 12, 7, 1, tzinfo=UTC)
        week = timedelta(weeks=1)
        prospect_list = ProspectList.objects.create(
            name="Infrastructure", product="Monitoring", target="Construction leads", next_due=slot,
        )
        person = {
            "name": "Alex Rivera", "company": "Arc Works", "role": "Operations Director",
            "status": "qualified", "profile_url": "https://www.linkedin.com/in/alex",
            "source_url": "https://arc.example/team", "claim": "Alex is Arc's Operations Director.",
            "company_url": "https://arc.example/",
        }
        participant = {
            "name": person["name"], "company": person["company"], "role": "Site lead",
            "source_url": "https://arc.example/project", "claim": "Alex leads site operations.",
        }
        project = {
            "name": "Terminal", "location": "Riverview", "company": "Arc Works",
            "stage": "announced", "event_date": "2026-12-01",
            "source_url": "https://arc.example/project", "claim": "Arc announced the terminal.",
            "participants": [participant],
        }
        company_only = {**person, "name": "", "role": "", "profile_url": ""}
        unsupported = {**person, "name": "Jordan Reed", "profile_url": "", "source_url": ""}
        first, claimed = list_store.begin_update(prospect_list.pk, slot)
        self.assertTrue(claimed)
        update = list_store.finish_update(first, {
            "contacts": [person, company_only, unsupported], "projects": [project],
        }, slot + week, slot)
        self.assertEqual(len(update.summary["new_contacts"]), 1)
        self.assertEqual(len(update.summary["review_contacts"]), 2)

        later, claimed = list_store.begin_update(prospect_list.pk, slot + week)
        self.assertTrue(claimed)
        tender = {**project, "stage": "tender_open", "event_date": "2026-12-09",
                  "source_url": "https://arc.example/tender", "claim": "Tender opened."}
        update = list_store.finish_update(later, {
            "contacts": [
                {**person, "profile_url": "https://linkedin.com/in/alex/?tracking=1",
                 "source_url": "https://conference.example/speakers",
                 "claim": "Alex Rivera directs operations at Arc."},
                company_only,
            ],
            "coverage": {"rechecks": [{"id": 1, "status": "verified_update"}]},
            "projects": [
                {**project, "source_url": "https://news.example/terminal"},
                tender,
                {**tender, "source_url": "https://news.example/tender"},
                {**project, "stage": "planned", "event_date": "2026-12-10",
                 "source_url": "https://news.example/conflict"},
                {**project, "name": "Power Line", "stage": "operational", "participants": [
                    participant, {**participant, "name": "Jordan Reed", "claim": ""},
                ]},
            ],
        }, slot + 2 * week, slot + week)
        self.assertEqual(update.summary["new_contacts"], [])
        self.assertEqual(len(update.summary["project_progress"]), 1)
        self.assertEqual(len(update.summary["project_review"]), 1)
        self.assertEqual(len(update.summary["new_relations"]), 1)
        self.assertEqual(update.summary["coverage"]["rechecks"][0]["status"], "verified_update")
        view = list_store.list_view(prospect_list)
        self.assertEqual(len(view["contacts"]), 3)
        self.assertEqual(len(view["contacts"][0]["evidence"]), 2)
        terminal, power_line = view["projects"]
        self.assertEqual(terminal["stage"], "tender_open")
        self.assertEqual(len(terminal["evidence"]), 5)
        self.assertEqual([item["stage"] for item in terminal["history"]], ["announced", "tender_open"])
        self.assertEqual(terminal["participants"][0]["member_id"], power_line["participants"][0]["member_id"])
        self.assertEqual(view["companies"], [{
            "id": terminal["company_id"], "name": "Arc Works", "website": "https://arc.example/",
        }])
        self.assertEqual(terminal["company_id"], power_line["company_id"])
        self.assertEqual(view["contacts"][0]["employer_id"], terminal["company_id"])
        self.assertEqual([row["name"] for row in list_store.research_context(prospect_list)["projects"]], ["Terminal"])

        third, claimed = list_store.begin_update(prospect_list.pk, slot + 2 * week)
        self.assertTrue(claimed)
        list_store.finish_update(third, {
            "contacts": [{**person, "name": "Other Alex", "profile_url": "",
                          "company_url": "https://another-arc.example"}],
            "projects": [],
        }, slot + 3 * week, slot + 2 * week)
        view = list_store.list_view(prospect_list)
        self.assertEqual(len(view["companies"]), 2)
        self.assertEqual([row["company_id"] for row in view["projects"]], [None, None])
        self.assertNotEqual(view["contacts"][0]["employer_id"], view["contacts"][-1]["employer_id"])

    def test_update_claim_serializes_and_retries_after_failure_or_an_abandoned_attempt(self):
        from django.db import connections
        from signalprospect.models import ListUpdate, ProspectList

        slot = datetime(2026, 12, 7, 1, tzinfo=UTC)
        prospect_list = ProspectList.objects.create(
            name="Retry and claim", product="Monitoring", target="Construction leads", next_due=slot,
        )

        def claim():
            try:
                return list_store.begin_update(prospect_list.pk, slot)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            claims = list(pool.map(lambda _: claim(), range(2)))
        self.assertEqual(sum(should_run for _, should_run in claims), 1)
        first = next(update for update, should_run in claims if should_run)
        self.assertEqual(prospect_list.updates.count(), 1)

        def interrupt(*args, **kwargs):
            raise RuntimeError("write interrupted")

        payload = {"contacts": [{"name": "Alex Rivera"}], "projects": []}
        next_due = slot + timedelta(weeks=1)
        with patch.object(list_store, "_projects", side_effect=interrupt):
            with self.assertRaisesRegex(RuntimeError, "write interrupted"):
                list_store.finish_update(first, payload, next_due, slot)
        self.assertFalse(prospect_list.members.exists())
        list_store.fail_update(first, "write interrupted")
        self.assertEqual(prospect_list.updates.get().reason, "write interrupted")
        second, should_run = list_store.begin_update(prospect_list.pk, slot)
        self.assertTrue(should_run)
        ListUpdate.objects.filter(pk=second.pk).update(claimed_at=first.claimed_at - list_store.UPDATE_LEASE)
        third, should_run = list_store.begin_update(prospect_list.pk, slot)
        self.assertTrue(should_run)
        self.assertEqual(third.attempt, 3)
        with self.assertRaisesRegex(RuntimeError, "no longer claimed"):
            list_store.finish_update(second, payload, next_due, slot)
        with self.assertRaisesRegex(RuntimeError, "no longer claimed"):
            list_store.fail_update(second, "stale worker")
        latest = list_store.finish_update(third, payload, next_due, slot)
        self.assertEqual(latest.status, ListUpdate.Status.SUCCEEDED)
        self.assertEqual(prospect_list.members.count(), 1)
        prospect_list.refresh_from_db()
        self.assertEqual(prospect_list.next_due, next_due)
        self.assertEqual(prospect_list.last_success, slot)
        self.assertFalse(list_store.begin_update(prospect_list.pk, slot)[1])
