import itertools
import unittest
from unittest.mock import patch

from motor_combinatorio import ParametrosFechamento
from motor_otimizacao import otimizar_fechamento, reduzir_matriz, _buscar_exato


def cobertos(p, jogos):
    return {c for c in itertools.combinations(p.universo, p.condicao)
            if sum(len(set(c).intersection(j)) >= p.acertos for j in jogos) >= p.multiplicidade}


def minimo(p, candidatos, alvo):
    for n in range(len(candidatos)+1):
        for js in itertools.combinations(candidatos, n):
            if cobertos(p, js) >= alvo:
                return n
    return None


class OtimizacaoTest(unittest.TestCase):
    def test_otimo_comparado_com_enumeracao_independente(self):
        for k,c,g,m in [(2,2,1,1),(2,2,2,1),(2,2,1,2),(3,2,2,1),(3,3,2,2),(3,3,3,1)]:
            with self.subTest(k=k,c=c,g=g,m=m):
                p=ParametrosFechamento(tuple(range(1,6)),k,c,g,m)
                candidatos=list(itertools.combinations(p.universo,k))
                alvo=set(itertools.combinations(p.universo,c))
                esperado=minimo(p,candidatos,alvo)
                r=otimizar_fechamento(p,10)
                self.assertEqual(r["cobertura"]["cobertos"],len(cobertos(p,r["jogos"])))
                self.assertEqual(r["cobertura"]["completo"],esperado is not None)
                if esperado is not None:
                    self.assertTrue(r["otimo_comprovado"])
                    self.assertEqual(len(r["jogos"]),esperado)
                self.assertEqual(r,otimizar_fechamento(p,10))

    def test_filtro_e_limite_inviaveis(self):
        p=ParametrosFechamento((1,2,3,4,5),2,2,2)
        r=otimizar_fechamento(p,5)
        self.assertTrue(r["inviavel_no_limite"])
        self.assertFalse(r["otimo_comprovado"])
        r=otimizar_fechamento(p,10,lambda j: 1 in j)
        self.assertTrue(r["inviavel_no_limite"])
        self.assertEqual(r["candidatos_aprovados"],4)
        self.assertEqual(r["cobertura"]["cobertos"],4)
        self.assertIn("perfil",r["escopo_prova"])

    def test_busca_exata_distingue_interrupcao(self):
        bits=[0b000111,0b011001,0b101010,0b110100]
        r=_buscar_exato(bits,0b111111,1,2,4,6)
        self.assertTrue(r["esgotou"])
        self.assertEqual(len(r["solucao"]),3)
        with patch("motor_otimizacao.MAX_NOS_EXATOS",0):
            r=_buscar_exato(bits,0b111111,1,2,4,6)
        self.assertFalse(r["esgotou"])
        self.assertIsNone(r["solucao"])

    def test_reducao_preserva_cenarios_parciais_e_prova_escopo(self):
        p=ParametrosFechamento(tuple(range(1,7)),2,2,1)
        matriz=[(1,2),(1,3),(2,3)]
        alvo=cobertos(p,matriz)
        self.assertLess(len(alvo),p.cenarios)
        r=reduzir_matriz(p,matriz)
        self.assertEqual(cobertos(p,r["jogos"]),alvo)
        self.assertTrue(set(r["jogos"])<=set(matriz))
        self.assertEqual(r["bilhetes_excluidos"],1)
        self.assertEqual(r["redundantes_iniciais"],3)
        self.assertTrue(r["submatriz_otima_comprovada"])
        self.assertFalse(r["otimo_comprovado"])

    def test_reducao_multiplicidade_e_validacao(self):
        p=ParametrosFechamento(tuple(range(1,7)),2,2,1,2)
        matriz=[(1,2),(1,3),(2,3),(1,4),(2,4),(3,4)]
        alvo=cobertos(p,matriz)
        r=reduzir_matriz(p,matriz)
        self.assertEqual(cobertos(p,r["jogos"]),alvo)
        self.assertEqual(len(r["jogos"]),minimo(p,matriz,alvo))
        with self.assertRaises(ValueError):
            reduzir_matriz(p,[(1,2)])
        with self.assertRaises(ValueError):
            reduzir_matriz(p,[(1,2),(2,1)])
