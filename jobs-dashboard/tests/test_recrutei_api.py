"""Offline tests for the Recrutei/Digisystem JSON API collectors."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


DASHBOARD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DASHBOARD))

import pipeline  # noqa: E402
from sources import digisystem, recrutei  # noqa: E402


def item(vacancy_id, **overrides):
    data = {
        "id": vacancy_id,
        "title": f"Vaga {vacancy_id}",
        "pcd": False,
        "remote": 0,
        "show_remuneration": 0,
        "show_regime": 1,
        "regime": "CLT",
        "department": "Tecnologia",
        "company_name": "EMPRESA",
        "salary": "A combinar",
        "location": ["São Paulo", "SP", "Brasil"],
        "public_link": (
            f"https://jobs.recrutei.com.br/bm-vagas/vacancy/{vacancy_id}-vaga"
        ),
        "slug": "vaga",
        "client": None,
    }
    data.update(overrides)
    return data


def payload(items, total=None):
    return {
        "message": "Ação realizada com sucesso!",
        "data": {
            "total": len(items) if total is None else total,
            "departments": 1,
            "vacancies": [
                {"department": "Tecnologia", "total": len(items), "items": items}
            ],
        },
    }


class RecruteiApiTests(unittest.TestCase):
    def test_ungrouped_salary_and_mixed_range(self):
        for salary, expected in [
            ("R$ 4500,00", (4500, 4500, "BRL")),
            ("4.500,00 a 12000,50", (4500, 12000.5, "BRL")),
        ]:
            self.assertEqual(recrutei._salary(item(
                1, show_remuneration=1, salary=salary
            )), expected)

    def test_public_link_requires_exact_vacancy_id(self):
        base = "https://jobs.recrutei.com.br/bm-vagas/vacancy/"
        wrong = item(12, public_link=base + "123")
        self.assertEqual(recrutei._vacancy_url("bm-vagas", wrong), base + "12-vaga")
        valid = item(12, public_link=base + "12-original?ref=board")
        self.assertEqual(recrutei._vacancy_url("bm-vagas", valid), valid["public_link"])

    def test_duplicate_ids_trigger_recovery(self):
        def post(url, body, **kwargs):
            return payload([item(1), item(2 if body else "1")])

        with patch.object(recrutei, "post_json", side_effect=post), patch.object(
            recrutei, "get_json", return_value={"data": {"total": 2}}
        ):
            items = recrutei.fetch_tenant_items("bm-vagas")
        self.assertEqual({entry["id"] for entry in items}, {1, 2})

    def test_one_missing_out_of_200_is_incomplete(self):
        with patch.object(recrutei, "post_json", return_value=payload(
            [item(i) for i in range(1, 200)], total=200
        )), patch.object(recrutei, "get_json", return_value={"data": {"total": 200}}):
            with self.assertRaisesRegex(RuntimeError, "199/200"):
                recrutei.fetch_tenant_items("bm-vagas")

    def test_fetch_normalizes_api_items_and_keeps_historical_ids(self):
        items = [
            item(160116, title="VENDEDOR", location=["Poços de Caldas", "MG", "Brasil"]),
            item(
                160117,
                title="Consultor Comercial",
                remote=1,
                regime="Pessoa Jurídica",
                location=["Brasil"],
                public_link="https://evil.example/vacancy/160117",
                slug="consultor-comercial",
            ),
            item(
                160118,
                title="Analista Híbrido",
                remote=2,
                regime="CLT ou PJ",
                show_remuneration=1,
                salary="R$ 3.000,00 / 4.500,00",
                pcd=True,
            ),
            item(160119, title="Fora do Brasil", location=["Lisboa", "LX", "Portugal"]),
            item(160120, title="Sem local", location="Não informado"),
        ]

        def fake_post(url, body, **kwargs):
            if url.endswith("/bm-vagas"):
                return payload(items)
            return payload([])

        with patch.object(recrutei, "post_json", side_effect=fake_post):
            rows = recrutei.fetch()

        by_id = {row["native_id"]: row for row in rows}
        self.assertEqual(
            set(by_id),
            {"bm-vagas:160116", "bm-vagas:160117", "bm-vagas:160118", "bm-vagas:160120"},
        )
        self.assertEqual(by_id["bm-vagas:160116"]["company"], "BM Vagas")
        self.assertEqual(
            (by_id["bm-vagas:160116"]["city"], by_id["bm-vagas:160116"]["state"]),
            ("Poços de Caldas", "MG"),
        )
        self.assertEqual(by_id["bm-vagas:160116"]["work_model"], "on-site")
        self.assertEqual(by_id["bm-vagas:160117"]["work_model"], "remote")
        self.assertEqual(by_id["bm-vagas:160117"]["contract_types"], ["Pessoa Jurídica"])
        # A public_link outside the Recrutei host is rebuilt, never trusted.
        self.assertEqual(
            by_id["bm-vagas:160117"]["url"],
            "https://jobs.recrutei.com.br/bm-vagas/vacancy/160117-consultor-comercial",
        )
        self.assertEqual(by_id["bm-vagas:160118"]["work_model"], "hybrid")
        self.assertEqual(by_id["bm-vagas:160118"]["contract_types"], ["CLT", "PJ"])
        self.assertEqual(by_id["bm-vagas:160118"]["salary_min"], 3000.0)
        self.assertEqual(by_id["bm-vagas:160118"]["salary_max"], 4500.0)
        self.assertEqual(by_id["bm-vagas:160118"]["salary_currency"], "BRL")
        self.assertTrue(by_id["bm-vagas:160118"]["pcd"])
        stats = recrutei.LAST_LOCATION_STATS["bm-vagas"]
        self.assertEqual(stats["discarded_foreign_location"], 1)
        self.assertEqual(stats["unrecognized_location"], 1)
        self.assertEqual(recrutei.LAST_TENANT_FAILURES, [])

    def test_tenant_failure_is_isolated_and_recorded(self):
        def fake_post(url, body, **kwargs):
            if url.endswith("/bm-vagas"):
                raise RuntimeError("truncated")
            if url.endswith("/rehva-tech"):
                return payload([item(1)])
            return payload([])

        facets = {"data": {"total": 5, "departments": [], "cities": []}}
        with patch.object(recrutei, "post_json", side_effect=fake_post), patch.object(
            recrutei, "get_json", return_value=facets
        ):
            rows, failed, metrics = pipeline.collect(
                [("recrutei", recrutei.fetch)], persist_checkpoints=False
            )

        self.assertEqual(failed, ["recrutei"])
        self.assertEqual(metrics[0]["status"], "falha")
        self.assertEqual([row["native_id"] for row in rows], ["rehva-tech:1"])
        self.assertIn("recrutei", pipeline.sources_to_preserve(failed))
        self.assertNotIn("recrutei", pipeline.active_feed_sources_for_prune(rows, failed))
        self.assertEqual(len(recrutei.LAST_TENANT_FAILURES), 1)
        self.assertEqual(recrutei.LAST_TENANT_FAILURES[0]["tenant"], "bm-vagas")

    def test_source_fails_when_no_tenant_produces_rows(self):
        with patch.object(
            recrutei, "post_json", side_effect=RuntimeError("down")
        ), patch.object(
            recrutei, "get_json", side_effect=RuntimeError("down")
        ):
            with self.assertRaises(RuntimeError):
                recrutei.fetch()
        self.assertEqual(len(recrutei.LAST_TENANT_FAILURES), len(recrutei.PAGES))

    def test_truncated_tenant_is_recovered_by_slicing(self):
        dept_a = [item(1), item(2)]
        dept_b = [item(3)]

        def fake_post(url, body, **kwargs):
            if body == {}:
                return payload(dept_a, total=3)
            if body == {"department": "A"}:
                return payload(dept_a)
            if body == {"department": "B"}:
                return payload(dept_b)
            return payload([])

        facets = {
            "data": {
                "total": 3,
                "departments": [{"value": "A"}, {"value": "B"}],
                "cities": [],
            }
        }
        with patch.object(recrutei, "post_json", side_effect=fake_post), patch.object(
            recrutei, "get_json", return_value=facets
        ):
            items = recrutei.fetch_tenant_items("bm-vagas")

        self.assertEqual({entry["id"] for entry in items}, {1, 2, 3})
        self.assertEqual(recrutei.LAST_TENANT_STATS["bm-vagas"]["mode"], "sliced")

    def test_incomplete_slicing_never_returns_partial_tenant(self):
        def fake_post(url, body, **kwargs):
            if body == {}:
                raise RuntimeError("truncated")
            return payload([item(1)])

        facets = {
            "data": {
                "total": 100,
                "departments": [{"value": "A"}],
                "cities": [{"value": "São Paulo - SP"}],
            }
        }
        with patch.object(recrutei, "post_json", side_effect=fake_post), patch.object(
            recrutei, "get_json", return_value=facets
        ):
            with self.assertRaises(RuntimeError):
                recrutei.fetch_tenant_items("bm-vagas")

    def test_unexpected_payload_is_a_failure_not_empty(self):
        with patch.object(
            recrutei, "post_json", return_value={"data": {"vacancies": "nope"}}
        ), patch.object(
            recrutei, "get_json", return_value={"data": {"total": "nope"}}
        ):
            with self.assertRaises(RuntimeError):
                recrutei.fetch_tenant_items("bm-vagas")

    def test_repair_historical_rows_uses_api_for_both_url_formats(self):
        records = [
            {
                "job_uid": "uid-old",
                "url": "https://empregos.recrutei.com.br/vaga/bm-vagas/160116-vendedor",
            },
            {
                "job_uid": "uid-new",
                "url": "https://jobs.recrutei.com.br/bm-vagas/vacancy/160117-consultor",
            },
            {
                "job_uid": "uid-missing",
                "url": "https://empregos.recrutei.com.br/vaga/bm-vagas/999999-x",
            },
        ]
        items = [
            item(160116, location=["Poços de Caldas", "MG", "Brasil"], remote=0),
            item(160117, location=["Campinas", "SP", "Brasil"], remote=3),
        ]
        with patch.object(
            recrutei, "fetch_tenant_items", return_value=items
        ) as fetch_items:
            updates = recrutei.repair_historical_rows(records)

        fetch_items.assert_called_once_with("bm-vagas")
        self.assertEqual(updates["uid-old"]["city"], "Poços de Caldas")
        self.assertEqual(updates["uid-old"]["work_model"], "on-site")
        self.assertEqual(updates["uid-new"]["city"], "Campinas")
        self.assertEqual(updates["uid-new"]["work_model"], "hybrid")
        self.assertNotIn("uid-missing", updates)


class DigisystemApiTests(unittest.TestCase):
    def test_fetch_keeps_source_and_native_id(self):
        items = [
            item(
                171713,
                title="Analista de Sistemas RIS/PACS Sênior",
                remote=1,
                regime="Não informado",
                location=["Brasil"],
                public_link=(
                    "https://jobs.recrutei.com.br/digisystem/vacancy/"
                    "171713-analista-de-sistemas-rispacs"
                ),
            ),
            item(
                170777,
                title="Analista de Suporte N2",
                location=["São Paulo", "SP", "Brasil"],
                public_link=(
                    "https://jobs.recrutei.com.br/digisystem/vacancy/"
                    "170777-analista-de-suporte-n2"
                ),
            ),
        ]
        with patch.object(digisystem, "fetch_tenant_items", return_value=items):
            rows = digisystem.fetch()

        by_id = {row["native_id"]: row for row in rows}
        self.assertEqual(set(by_id), {"171713", "170777"})
        self.assertEqual(by_id["171713"]["source"], "digisystem")
        self.assertEqual(by_id["171713"]["company"], "Digisystem")
        self.assertEqual(by_id["171713"]["work_model"], "remote")
        self.assertEqual(by_id["171713"]["contract_types"], [])
        self.assertEqual(by_id["171713"]["levels"], ["Sênior"])
        self.assertEqual(
            by_id["171713"]["categories"], ["Tecnologia", "Digisystem"]
        )
        self.assertEqual(by_id["170777"]["city"], "São Paulo")

    def test_empty_digisystem_is_a_failure(self):
        with patch.object(digisystem, "fetch_tenant_items", return_value=[]):
            with self.assertRaises(RuntimeError):
                digisystem.fetch()


if __name__ == "__main__":
    unittest.main()
