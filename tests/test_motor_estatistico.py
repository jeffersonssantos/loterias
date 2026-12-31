import itertools
import math
import unittest
from unittest.mock import patch

import loterias_core as core
from motor_estatistico import (probabilidade_hipergeometrica, probabilidade_coocorrencia,
                               cauda_qui_quadrado, teste_uniformidade_sem_reposicao)


class EstatisticoTest(unittest.TestCase):
    def test_hipergeometrica_distribuicao_normalizada(self):
        for N, K, n in [(25, 15, 15), (60, 6, 6), (100, 20, 50), (5, 0, 0), (5, 5, 5)]:
            self.assertAlmostEqual(sum(probabilidade_hipergeometrica(N, K, n, k)
                                       for k in range(n+1)), 1.0)
        self.assertEqual(probabilidade_hipergeometrica(60,6,6,-1), 0)
        self.assertEqual(probabilidade_hipergeometrica(60,6,6,7), 0)
        self.assertAlmostEqual(probabilidade_hipergeometrica(60,6,6,6), 1/math.comb(60,6))
        with self.assertRaises(ValueError):
            probabilidade_hipergeometrica(0, 0, 0, 0)
        with self.assertRaises(ValueError):
            probabilidade_hipergeometrica(10, 11, 3, 0)

    def test_referencia_de_pares_sem_reposicao(self):
        p = probabilidade_coocorrencia(25, 15)
        self.assertAlmostEqual(p, 15*14/(25*24))
        self.assertAlmostEqual(p, probabilidade_hipergeometrica(25, 15, 2, 2))
        cfg = {"min_numero": 1, "max_numero": 4, "qtd_dezenas_sorteio": 2}
        dados = [(str(i), "", list(s)) for i,s in enumerate(itertools.combinations(range(1,5), 2),1)]
        with patch.dict(core.LOTERIAS, {"teste": cfg}), patch.object(core, "iterar_sorteios", return_value=iter(dados)):
            r = core.analise_correlacao_numeros("teste")
        self.assertTrue(all(x["lift"] == 1 for x in r["pares"]))
        self.assertTrue(all(x["esperado"] == 1 for x in r["pares"]))

    def test_qui_quadrado_corrigido_e_amostra_pequena(self):
        r = teste_uniformidade_sem_reposicao([16,4,10,10], 20, 2)
        self.assertAlmostEqual(r["fator_correcao"], 1.5)
        self.assertAlmostEqual(r["qui_quadrado"], 10.8)
        self.assertAlmostEqual(r["p_valor"], cauda_qui_quadrado(10.8, 3))
        self.assertEqual(teste_uniformidade_sem_reposicao([10]*4, 20, 2)["p_valor"], 1)
        self.assertIsNone(teste_uniformidade_sem_reposicao([1,1,0,0], 1, 2)["p_valor"])
        with self.assertRaises(ValueError):
            teste_uniformidade_sem_reposicao([5,5,5,6], 10, 2)

    def test_cauda_referencias_analiticas(self):
        for x in [0.1, 2, 10, 100, 1000]:
            self.assertAlmostEqual(cauda_qui_quadrado(x, 1), math.erfc(math.sqrt(x/2)))
            self.assertAlmostEqual(cauda_qui_quadrado(x, 2), math.exp(-x/2))
            self.assertAlmostEqual(cauda_qui_quadrado(x, 4), math.exp(-x/2)*(1+x/2))
        self.assertEqual(cauda_qui_quadrado(0, 24), 1)
        self.assertAlmostEqual(cauda_qui_quadrado(36.4150285018, 24), 0.05, places=6)

    def test_repeticao_dupla_sena_e_lacunas(self):
        dados = [
            ("1", "", [1,2,3,4,5,6], "1º Sorteio", None),
            ("1", "", [1,2,3,4,5,6], "2º Sorteio", None),
            ("2", "", [1,2,3,4,5,6], "1º Sorteio", None),
            ("2", "", [7,8,9,10,11,12], "2º Sorteio", None),
            ("4", "", [1,2,3,4,5,6], "1º Sorteio", None),
            ("4", "", [7,8,9,10,11,12], "2º Sorteio", None),
        ]
        with patch.object(core, "iterar_sorteios_completo", return_value=iter(dados)):
            r = core.analise_repeticao_consecutiva("duplasena")
        self.assertEqual(r["pares_analisados"], 2)
        self.assertEqual(r["transicoes_ignoradas"], 2)
        self.assertEqual(r["dist"], {6:1, 0:1})
        self.assertEqual(r["media"], 3)
        self.assertAlmostEqual(r["media_teorica"], 36/50)

    def test_avaliacao_jogo_fixo_dupla_sena(self):
        dados = [("1", "", [1,2,3,4,5,6]), ("1", "", [7,8,9,10,11,12])]
        with patch.object(core, "iterar_sorteios", return_value=iter(dados)):
            r = core.analise_backtest("duplasena", [1,2,3,4,5,6])
        self.assertEqual(r["total_sorteios"], 2)
        self.assertEqual(r["total_concursos"], 1)
        self.assertEqual(r["linhas"][-1]["pct_historico"], 50)
        with self.assertRaises(ValueError):
            core.analise_backtest("megasena", [1,2,3,4,5,5])

    def test_excluir_sorteados_opcional_e_desativado_por_padrao(self):
        bolas = [1,2,3,4,5,6]
        with patch.object(core.random, "sample", return_value=bolas), \
             patch.object(core, "iterar_sorteios", return_value=iter([("1", "", bolas)])) as historico:
            r = core.gerar_jogos("megasena", 1, 6, max_tentativas=1)
            self.assertEqual(len(r["jogos"]), 1)
            historico.assert_not_called()
            r = core.gerar_jogos("megasena", 1, 6, evitar_ja_sorteados=True, max_tentativas=1)
            self.assertEqual(r["jogos"], [])

    def test_modelo_de_urna_unica_rejeita_super_sete(self):
        for f in (core.analise_correlacao_numeros, core.teste_qui_quadrado_uniformidade,
                  core.analise_repeticao_consecutiva):
            with self.assertRaises(ValueError):
                f("supersete")
