import itertools
import unittest
from math import comb

from motor_combinatorio import (
    ParametrosFechamento, parametros_modalidade, desdobrar_completo,
    fechar_reduzido, verificar_cobertura, verificar_matriz,
)


class CombinatorioTest(unittest.TestCase):
    def test_desdobramento_completo_exato(self):
        p = ParametrosFechamento(tuple(range(1, 6)), 3, 3, 3)
        r = desdobrar_completo(p, 10)
        self.assertEqual(len(r["jogos"]), 10)
        self.assertEqual(r["jogos"], tuple(itertools.combinations(p.universo, 3)))
        self.assertEqual(r["cobertura"]["cobertos"], 10)
        self.assertTrue(r["otimo_comprovado"])
        self.assertEqual(p.limite_inferior, 10)

    def test_reduzido_cobertura_independente(self):
        p = ParametrosFechamento(tuple(range(1, 6)), 3, 3, 2)
        r = fechar_reduzido(p)
        self.assertTrue(r["cobertura"]["completo"])
        self.assertLess(len(r["jogos"]), p.candidatos)
        self.assertEqual(r, fechar_reduzido(p))
        self.assertEqual(r["cobertura"], verificar_cobertura(p, r["jogos"]))
        for c in itertools.combinations(p.universo, p.condicao):
            self.assertGreaterEqual(max(len(set(c) & set(j)) for j in r["jogos"]), p.acertos)

    def test_multiplicidade_distinta_e_cobertura_parcial(self):
        p = ParametrosFechamento(tuple(range(1, 5)), 2, 2, 1, 2)
        r = fechar_reduzido(p, 6)
        self.assertTrue(r["cobertura"]["completo"])
        self.assertGreaterEqual(r["cobertura"]["minimo_jogos_com_meta"], 2)
        for c in itertools.combinations(p.universo, p.condicao):
            self.assertGreaterEqual(sum(len(set(c) & set(j)) >= 1 for j in r["jogos"]), 2)
        parcial = fechar_reduzido(p, 1)
        self.assertFalse(parcial["cobertura"]["completo"])
        self.assertEqual(parcial["cobertura"]["cobertos"], 0)

    def test_cenario_descoberto_e_ausencia_de_garantia(self):
        p = ParametrosFechamento((1,2,3,4), 2, 2, 2)
        r = verificar_matriz(p, [(1,2)])
        c = r["cobertura"]
        self.assertEqual(c["cobertos"], 1)
        self.assertEqual(c["descobertos"], 5)
        self.assertEqual(c["pior_melhor_acerto"], 0)
        self.assertFalse(c["completo"])
        self.assertFalse(r["otimo_comprovado"])
        self.assertIn((3,4), c["exemplos_descobertos"])
        self.assertEqual(sum(c["distribuicao_melhor_acerto"].values()), 6)
        vazio = verificar_cobertura(p, [])
        self.assertEqual(vazio["cobertos"], 0)
        self.assertEqual(vazio["pior_melhor_acerto"], 0)

    def test_cobertura_nao_confunde_bilhetes_duplicados(self):
        p = ParametrosFechamento((1,2,3), 2, 2, 1)
        for jogos in [[(1,2),(2,1)], [(1,1)], [(1,4)], [(1,)], [(1,True)]]:
            with self.subTest(jogos=jogos), self.assertRaises(ValueError):
                verificar_cobertura(p, jogos)

    def test_parametros_modalidade_e_limites(self):
        for args in [
            ("supersete", range(1, 9), 7, 7, 4),
            ("maismilionaria", range(1, 9), 6, 6, 4),
            ("megasena", range(1, 9), 5, 6, 4),
            ("megasena", [1,2,3,4,5,61], 6, 6, 4),
            ("megasena", range(1, 9), 6, 7, 4),
            ("quina", [1,2,3,4,4,5], 5, 5, 4),
            ("quina", range(1, 9), 5, 3, 4),
        ]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                parametros_modalidade(*args)
        p = parametros_modalidade("lotofacil", range(1, 26), 15, 15, 14)
        self.assertEqual(p.candidatos, comb(25,15))
        for f in (desdobrar_completo, fechar_reduzido):
            with self.assertRaises(ValueError):
                f(p)
        with self.assertRaises(ValueError):
            verificar_cobertura(p, [tuple(range(1,16))])
        p2 = ParametrosFechamento(range(1,6), 3, 3, 2)
        with self.assertRaises(ValueError):
            desdobrar_completo(p2, 9)

    def test_lotofacil_18_dezenas_cobertura_exata(self):
        p = parametros_modalidade("lotofacil", range(1,19), 15, 15, 14)
        self.assertEqual(p.candidatos, 816)
        self.assertEqual(p.limite_inferior, 18)
        r = fechar_reduzido(p, 1000)
        self.assertTrue(r["cobertura"]["completo"])
        self.assertEqual(r["cobertura"]["total_cenarios"], 816)
        self.assertLess(len(r["jogos"]), 816)
        self.assertGreaterEqual(len(r["jogos"]), p.limite_inferior)
        # Verificação por conjuntos Python, independente das máscaras.
        for c in itertools.combinations(p.universo, p.condicao):
            self.assertGreaterEqual(max(len(set(c) & set(j)) for j in r["jogos"]), 14)

    def test_condicao_menor_que_sorteio_amostra_exata(self):
        # Cobertura de subconjuntos c implica cobertura de qualquer superset.
        p = ParametrosFechamento(range(1,7), 3, 2, 2)
        r = fechar_reduzido(p)
        self.assertTrue(r["cobertura"]["completo"])
        for c in itertools.combinations(p.universo, 3):
            self.assertGreaterEqual(max(len(set(c) & set(j)) for j in r["jogos"]), 2)
