import itertools
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import loterias_core as core
from motor_combinatorio import ParametrosFechamento, verificar_cobertura
from motor_orcamento import otimizar_orcamento
from motor_laboratorio import probabilidade_matriz
from repositorio_experimentos import (salvar_experimento, listar_experimentos,
                                      obter_experimento, excluir_experimento)


class OrcamentoTest(unittest.TestCase):
    def test_otimo_comparado_com_forca_bruta(self):
        for m in (1,2):
            p=ParametrosFechamento(tuple(range(1,7)),3,3,2,m)
            r=otimizar_orcamento(p,2)
            universo=set(itertools.combinations(p.universo,3))
            melhor=max(sum(sum(len(set(j)&set(c))>=2 for j in sol)>=m for c in universo)
                       for sol in itertools.combinations(sorted(universo),2))
            self.assertEqual(r["cobertura"]["cobertos"],melhor)
            self.assertTrue(r["otimo_cobertura"])
            self.assertEqual(r["cobertura"],verificar_cobertura(p,r["jogos"]))
            self.assertGreaterEqual(r["teto_cobertos"],melhor)

    def test_heuristica_reproduzivel_e_nao_piora(self):
        p=ParametrosFechamento(tuple(range(1,9)),3,3,3,1)
        with patch("motor_orcamento.MAX_EXATAS",0):
            a=otimizar_orcamento(p,4,123)
            b=otimizar_orcamento(p,4,123)
        self.assertEqual(a,b)
        self.assertEqual(len(a["jogos"]),4)
        self.assertGreaterEqual(a["cobertura"]["cobertos"],a["comparacao"][0]["cobertos"])
        self.assertEqual(a["cobertura"],verificar_cobertura(p,a["jogos"]))

    def test_filtro_e_limites(self):
        p=ParametrosFechamento(tuple(range(1,7)),3,3,2)
        r=otimizar_orcamento(p,4,filtro=lambda j:1 in j)
        self.assertTrue(all(1 in j for j in r["jogos"]))
        with self.assertRaises(ValueError):
            otimizar_orcamento(p,4,filtro=lambda j:False)
        with self.assertRaises(ValueError):
            otimizar_orcamento(p,31)
        with self.assertRaises(ValueError):
            otimizar_orcamento(ParametrosFechamento(tuple(range(20)),6,6,4),5)


class ExperimentosTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db=patch.object(core,"DB_PATH",str(Path(tmp.name)/"exp.db"))
        db.start()
        self.addCleanup(db.stop)
        core.inicializar_banco()
        self.r=probabilidade_matriz("megasena",[[1,2,3,4,5,6]],6)

    def test_imutabilidade_migracao_e_escopo(self):
        i=salvar_experimento("megasena","probabilidade","Teste",self.r)
        antes=obter_experimento("megasena",i)
        core.inicializar_banco()
        self.r["probabilidade"]=0
        self.assertEqual(antes,obter_experimento("megasena",i))
        self.assertEqual(len(listar_experimentos("megasena")),1)
        self.assertEqual(listar_experimentos("quina"),[])
        with self.assertRaises(ValueError):
            obter_experimento("quina",i)
        with self.assertRaises(ValueError):
            excluir_experimento("quina",i)
        excluir_experimento("megasena",i)
        self.assertEqual(listar_experimentos("megasena"),[])

    def test_limites_e_integridade(self):
        with patch("repositorio_experimentos.MAX_BYTES",1):
            with self.assertRaises(ValueError):
                salvar_experimento("megasena","probabilidade","Teste",self.r)
        i=salvar_experimento("megasena","probabilidade","Teste",self.r)
        with patch("repositorio_experimentos.MAX_EXPERIMENTOS",1):
            with self.assertRaises(ValueError):
                salvar_experimento("megasena","probabilidade","Outro",self.r)
        with core.conectar() as conn:
            conn.execute("UPDATE experimentos SET resultado='{}' WHERE id=?",(i,))
        with self.assertRaises(ValueError):
            obter_experimento("megasena",i)
