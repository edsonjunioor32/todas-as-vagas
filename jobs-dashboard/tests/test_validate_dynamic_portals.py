import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock


DASHBOARD = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DASHBOARD))

import dynamic_portals  # noqa: E402
import merge_dynamic_portals  # noqa: E402
import validate_dynamic_portals  # noqa: E402
from validate_dynamic_portals import SOURCES, select_sources  # noqa: E402


class DynamicSourceSelectionTests(unittest.TestCase):
    def test_selects_only_requested_sources(self):
        selected = select_sources(["wellfound", "recargapay"])
        self.assertEqual([name for name, _fetch in selected], ["wellfound", "recargapay"])

    def test_full_scan_is_explicitly_represented_by_none(self):
        self.assertEqual(select_sources(None), SOURCES)

    def test_rejects_unknown_source_names(self):
        with self.assertRaisesRegex(ValueError, "desconhecida"):
            select_sources(["nao-existe"])

    def test_rejects_empty_targeted_selection(self):
        with self.assertRaisesRegex(ValueError, "pelo menos um"):
            select_sources([])

    def test_shared_registry_has_unique_names_and_exact_merge_validation_sets(self):
        merge_names = [name for name, _fetch in merge_dynamic_portals.TARGETS]
        validation_names = [name for name, _fetch in validate_dynamic_portals.SOURCES]
        self.assertEqual(len(merge_names), len(set(merge_names)))
        self.assertEqual(len(validation_names), len(set(validation_names)))
        self.assertEqual(set(merge_names) - set(validation_names), {"ntconsult"})
        self.assertEqual(
            set(validation_names) - set(merge_names),
            {
                "ey",
                "heineken",
                "journy",
                "pwc",
                "recargapay",
                "skeelo",
                "wellfound",
                "workable_brazil",
                "benway",
                # Rippling genérico: 21 tenants validados no smoke
                # dinâmico, coletados pelo registro geral/pipeline.
                "g-mining-services", "onerpm", "perle", "quartile",
                "accommodations-plus-international", "latitudesh",
                "eurasia-group", "oneclick-code", "selfpublishingcom",
                "terradot", "hilbert", "must-university", "commandlink",
                "onfleet", "sunco-lighting", "caliza", "wingz", "argyle",
                "rallyware", "well-done-chemical", "ip-house",
                # Trakstar genérico: coleta no pipeline e validação isolada.
                "brcondos", "inevent", "allianceit", "zeitview",
                "vida-shoes", "edclub", "cheesecakelabs",
            },
        )
        self.assertEqual(
            merge_dynamic_portals.OPTIONAL_EMPTY_SOURCES,
            set(dynamic_portals.OPTIONAL_EMPTY_SOURCES),
        )
        self.assertEqual(
            validate_dynamic_portals.OPTIONAL_EMPTY_SOURCES,
            set(dynamic_portals.OPTIONAL_EMPTY_SOURCES),
        )

    def test_allow_empty_source_validates_with_zero_rows(self):
        fake_sources = (
            ("tinyboard", lambda: []),
            ("bigboard", lambda: [{
                "source": "bigboard", "native_id": "bigboard-1",
                "title": "Vaga", "url": "https://example.com/1",
            }]),
        )
        stdout = io.StringIO()
        with mock.patch.object(
            validate_dynamic_portals, "SOURCES", fake_sources
        ), mock.patch.object(
            validate_dynamic_portals,
            "VALIDATION_ALLOW_EMPTY_SOURCES",
            {"tinyboard"},
        ), redirect_stdout(stdout):
            exit_code = validate_dynamic_portals.main([])
        self.assertEqual(exit_code, 0)
        self.assertIn("[tinyboard] ok       0 vagas", stdout.getvalue())

        # Fonte obrigatória vazia continua falhando o smoke.
        stdout_fail = io.StringIO()
        with mock.patch.object(
            validate_dynamic_portals, "SOURCES", fake_sources[:1]
        ), mock.patch.object(
            validate_dynamic_portals,
            "VALIDATION_ALLOW_EMPTY_SOURCES",
            set(),
        ), redirect_stdout(stdout_fail):
            exit_code_fail = validate_dynamic_portals.main([])
        self.assertEqual(exit_code_fail, 1)
        self.assertIn("[tinyboard] FALHA", stdout_fail.getvalue())

    def test_paused_quarantined_source_skips_full_scan_but_runs_when_selected(self):
        # Quarentena (pipeline.PAUSED_SOURCES): fora da varredura
        # completa do smoke; seleção explícita executa, para revalidar
        # ao vivo antes de reativar. Sem rede: fetchers são fakes.
        calls = []

        def make_fetch(name):
            def fetch():
                calls.append(name)
                return [{
                    "source": name, "native_id": f"{name}-1",
                    "title": f"Vaga {name}",
                    "url": f"https://example.com/{name}/1",
                }]
            return fetch

        fake_sources = (
            ("infovagas", make_fetch("infovagas")),
            ("alpha", make_fetch("alpha")),
        )
        self.assertIn(
            "infovagas", validate_dynamic_portals.pipeline.PAUSED_SOURCES
        )
        stdout = io.StringIO()
        with mock.patch.object(
            validate_dynamic_portals, "SOURCES", fake_sources
        ), redirect_stdout(stdout):
            exit_code = validate_dynamic_portals.main([])
        self.assertEqual(exit_code, 0)
        self.assertEqual(calls, ["alpha"])
        self.assertIn("[infovagas] pausado/quarentena", stdout.getvalue())

        calls.clear()
        stdout_selected = io.StringIO()
        with mock.patch.object(
            validate_dynamic_portals, "SOURCES", fake_sources
        ), redirect_stdout(stdout_selected):
            exit_code = validate_dynamic_portals.main(
                ["--sources", "infovagas"]
            )
        self.assertEqual(exit_code, 0)
        self.assertEqual(calls, ["infovagas"])
        self.assertIn("[infovagas] ok", stdout_selected.getvalue())

    def test_shard_targets_partitions_disjointly_and_completely(self):
        items = tuple((f"src-{index}", lambda i=index: i) for index in range(11))
        shards = [dynamic_portals.shard_targets(items, idx, 4) for idx in range(1, 5)]
        self.assertEqual([len(shard) for shard in shards], [3, 3, 3, 2])
        flattened = [name for shard in shards for name, _ in shard]
        self.assertEqual(len(flattened), len(items))
        self.assertEqual(set(flattened), {name for name, _ in items})

    def test_parse_shard_spec_validates_bounds_and_format(self):
        self.assertEqual(dynamic_portals.parse_shard_spec("2/4"), (2, 4))
        self.assertIsNone(dynamic_portals.parse_shard_spec(None))
        for invalid in ("0/4", "5/4", "1/0", "abc", "1/2/3"):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    dynamic_portals.parse_shard_spec(invalid)

    def test_main_supports_parallel_workers_and_sharding_with_failure_isolation(self):
        def make_rows(source):
            return [
                {
                    "source": source,
                    "native_id": f"{source}-1",
                    "title": f"Vaga {source}",
                    "url": f"https://example.com/{source}/1",
                }
            ]

        fake_sources = (
            ("alpha", lambda: make_rows("alpha")),
            ("beta", lambda: (_ for _ in ()).throw(RuntimeError("timeout simulado"))),
            ("gamma", lambda: make_rows("gamma")),
            ("delta", lambda: make_rows("delta")),
        )
        stdout = io.StringIO()
        with mock.patch.object(validate_dynamic_portals, "SOURCES", fake_sources):
            with redirect_stdout(stdout):
                exit_code = validate_dynamic_portals.main(["--shard", "1/2", "--workers", "2"])
        self.assertEqual(exit_code, 0)
        output = stdout.getvalue()
        self.assertIn("[alpha] ok", output)
        self.assertIn("[gamma] ok", output)
        self.assertNotIn("[beta]", output)

        stdout_fail = io.StringIO()
        with mock.patch.object(validate_dynamic_portals, "SOURCES", fake_sources):
            with redirect_stdout(stdout_fail):
                exit_code_fail = validate_dynamic_portals.main(["--shard", "2/2", "--workers", "2"])
        self.assertEqual(exit_code_fail, 1)
        output_fail = stdout_fail.getvalue()
        self.assertIn("[beta] FALHA: timeout simulado", output_fail)
        self.assertIn("[delta] ok", output_fail)


if __name__ == "__main__":
    unittest.main()
