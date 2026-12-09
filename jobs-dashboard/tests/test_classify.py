# -*- coding: utf-8 -*-
"""Testes unitários de classificação bilíngue de área e senioridade (classify.py)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parents[1]
if str(DASHBOARD) not in sys.path:
    sys.path.insert(0, str(DASHBOARD))

import classify  # noqa: E402


class ClassifyNormalizationTests(unittest.TestCase):
    def test_norm_strips_accents_lowercases_and_handles_none(self):
        self.assertEqual(classify._norm("Estágio em Inteligência Artificial"), "estagio em inteligencia artificial")
        self.assertEqual(classify._norm("SÊNIOR / Liderança"), "senior / lideranca")
        self.assertEqual(classify._norm(None), "")


class ClassifySeniorityTests(unittest.TestCase):
    def test_structured_levels_cover_english_and_portuguese_including_assistente(self):
        cases = (
            (["Internship"], "Estágio"),
            (["Estágio"], "Estágio"),
            (["Trainee"], "Trainee/Aprendiz"),
            (["Aprendiz"], "Trainee/Aprendiz"),
            (["Entry Level"], "Júnior/Assistente"),
            (["Assistente"], "Júnior/Assistente"),
            (["Assistant"], "Júnior/Assistente"),
            (["Assistent"], "Júnior/Assistente"),
            (["Mid Level"], "Pleno"),
            (["Pleno"], "Pleno"),
            (["Senior Level"], "Sênior/Especialista"),
            (["Sênior"], "Sênior/Especialista"),
            (["Management"], "Liderança"),
            (["Gerencial e Executivos"], "Liderança"),
        )
        for levels, expected in cases:
            with self.subTest(levels=levels):
                self.assertEqual(classify.seniority({"title": "Cargo Genérico", "levels": levels}), expected)

    def test_does_not_misclassify_interno_or_international_as_internship(self):
        for title in (
            "Auditor Interno",
            "Analista de Controles Internos",
            "International Account Executive",
            "Comunicação Interna",
        ):
            with self.subTest(title=title):
                self.assertEqual(classify.seniority({"title": title}), "Não informado")

    def test_still_classifies_real_internships_correctly(self):
        for title in (
            "Estágio em Engenharia de Dados",
            "Estagiário de TI",
            "Software Engineering Intern",
            "Data Internship",
            "Stage en Développement",
        ):
            with self.subTest(title=title):
                self.assertEqual(classify.seniority({"title": title}), "Estágio")

    def test_does_not_misclassify_overhead_as_leadership(self):
        self.assertEqual(classify.seniority({"title": "Analista de Overhead"}), "Não informado")
        self.assertEqual(classify.seniority({"title": "Head of Engineering"}), "Liderança")
        self.assertEqual(classify.seniority({"title": "Head de Produto"}), "Liderança")

    def test_higher_seniority_wins_when_multiple_tokens_appear(self):
        self.assertEqual(classify.seniority({"title": "Tech Lead Sênior"}), "Liderança")
        self.assertEqual(classify.seniority({"title": "Desenvolvedor Pleno / Sênior"}), "Sênior/Especialista")
        self.assertEqual(classify.seniority({"title": "Analista Júnior / Pleno"}), "Pleno")
        self.assertEqual(classify.seniority({"title": "Analista Jr"}), "Júnior/Assistente")


class ClassifyAreaTests(unittest.TestCase):
    def test_structured_category_map_takes_precedence(self):
        self.assertEqual(
            classify.area({"title": "Qualquer Cargo", "categories": ["Data Science"]}),
            "Dados, BI e IA",
        )
        self.assertEqual(
            classify.area({"title": "Qualquer Cargo", "categories": ["Software Development"]}),
            "TI e Desenvolvimento",
        )

    def test_classifies_all_fourteen_areas_by_title(self):
        cases = (
            ("Cientista de Dados", "Dados, BI e IA"),
            ("Analista de Customer Success", "Suporte, Atendimento e CS"),
            ("Desenvolvedor Backend Python", "TI e Desenvolvimento"),
            ("Product Manager", "Produto e Projetos"),
            ("UX/UI Designer", "Design"),
            ("Analista de Marketing e SEO", "Marketing e Comunicação"),
            ("Account Executive B2B Sales", "Comercial e Vendas"),
            ("Analista Financeiro e Controladoria", "Financeiro e Contábil"),
            ("Analista de Operações e Logística", "Operações e Logística"),
            ("Analista de Recursos Humanos e Talent", "RH e Pessoas"),
            ("Advogado Jurídico LGPD", "Jurídico e Compliance"),
            ("Engenheiro Mecânico Industrial", "Engenharia e Indústria"),
            ("Enfermeiro Clínica Saúde", "Saúde"),
            ("Professor de Pedagogia e Ensino", "Educação"),
        )
        for title, expected in cases:
            with self.subTest(title=title):
                self.assertEqual(classify.area({"title": title}), expected)

    def test_description_truncates_at_600_chars_and_requires_minimum_score_three(self):
        # 2 matches in description = score 2 (< 3) -> Outros
        self.assertEqual(
            classify.area({"title": "Especialista", "description": "python react"}),
            "Outros",
        )
        # 3 matches within first 600 chars = score 3 -> TI e Desenvolvimento
        self.assertEqual(
            classify.area({"title": "Especialista", "description": "python react backend"}),
            "TI e Desenvolvimento",
        )
        # Matches beyond 600 chars are ignored
        late_desc = ("a" * 620) + " python react backend devops"
        self.assertEqual(
            classify.area({"title": "Especialista", "description": late_desc}),
            "Outros",
        )

    def test_classify_mutates_and_returns_item(self):
        item = {"title": "Engenheiro de Dados Sênior"}
        returned = classify.classify(item)
        self.assertIs(returned, item)
        self.assertEqual(item["area"], "Dados, BI e IA")
        self.assertEqual(item["seniority"], "Sênior/Especialista")


if __name__ == "__main__":
    unittest.main()
