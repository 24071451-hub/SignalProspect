from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from signalprospect import store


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

    def test_fresh_store_has_only_research_and_django_tables(self):
        from django.db import connection

        tables = set(connection.introspection.table_names())
        self.assertEqual(tables, {
            "auth_group", "auth_group_permissions", "auth_permission",
            "auth_user", "auth_user_groups", "auth_user_user_permissions",
            "django_admin_log", "django_content_type", "django_migrations", "django_session",
            "public_leads_researchrun",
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
