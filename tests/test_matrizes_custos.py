import itertools
import json
import tempfile
import unittest
from collections import Counter
from math import comb
from pathlib import Path
from unittest.mock import patch

import loterias_core as core
from motor_custos import analisar_custos, ler_centavos, brl
from motor_matrizes import documento_matriz, importar_documento, validar_matriz, ler_matriz, texto_matriz
from repositorio_matrizes import listar_matrizes, obter_matriz, salvar_matriz, excluir_matriz

MATRIZ=[list(range(1,8)),list(range(2,9))]
CONTEXTO={"universo":list(range(1,9)),"dezenas_por_jogo":7,"condicao":6,"acertos":5,"multiplicidade":1}


class CustosTest(unittest.TestCase):
    def test_subapostas_repetidas_e_apuracao_enumerada(self):
        alvo=list(range(1,7))
        premios=[{4:100,5:200,6:1000}]
        r=analisar_custos("megasena",MATRIZ,600,3,premios,[alvo])
        simples=[j for bilhete in MATRIZ for j in itertools.combinations(bilhete,6)]
        contagens=Counter(len(set(j).intersection(alvo)) for j in simples)
        self.assertEqual(r["unidades"],14)
        self.assertEqual(r["unicas"],13)
        self.assertEqual(r["repetidas"],1)
        self.assertEqual(r["custo_centavos"],8400)
        self.assertEqual(r["custo_periodo_centavos"],25200)
        self.assertAlmostEqual(r["probabilidade_maxima"]["por_sorteio"],13/comb(60,6))
        self.assertEqual({a["acertos"]:a["subapostas"] for a in r["apuracao"][0]["faixas"]},
                         {a:contagens[a] for a in (4,5,6)})
        self.assertEqual(r["bruto_apurado_centavos"],sum(contagens[a]*v for a,v in premios[0].items()))
        self.assertEqual(r["saldo_apurado_centavos"],r["bruto_apurado_centavos"]-8400)
        self.assertAlmostEqual(r["expectativas"][0]["faixas"][-1]["quantidade_esperada"],14/comb(60,6))

    def test_dupla_custo_unico_e_dois_sorteios(self):
        jogo=list(range(1,7))
        p=[{3:0,4:0,5:0,6:100},{3:0,4:0,5:0,6:200}]
        r=analisar_custos("duplasena",[jogo],100,1,p,[jogo,jogo])
        self.assertEqual(r["custo_centavos"],100)
        self.assertEqual(r["bruto_apurado_centavos"],300)
        self.assertEqual(r["saldo_apurado_centavos"],200)
        prob=1/comb(50,6)
        self.assertAlmostEqual(r["probabilidade_maxima"]["por_concurso"],1-(1-prob)**2,places=13)
        with self.assertRaises(ValueError):
            analisar_custos("duplasena",[jogo],100,1,p,[jogo])

    def test_valores_desconhecidos_e_expansao_limitada(self):
        with patch("motor_custos.MAX_SUBAPOSTAS_UNIAO",1):
            r=analisar_custos("megasena",MATRIZ,100,resultados=[list(range(1,7))])
        self.assertIsNone(r["unicas"])
        self.assertIsNone(r["probabilidade_maxima"]["por_sorteio"])
        self.assertIsNone(r["bruto_esperado_centavos"])
        self.assertIsNone(r["bruto_apurado_centavos"])
        self.assertEqual(r["apuracao"][0]["faixas"][-1]["subapostas"],1)
        r=analisar_custos("megasena",MATRIZ,100,premios=[{4:0,5:0,6:0}])
        self.assertEqual(r["saldo_esperado_centavos"],-1400)
        for texto in ("6.123","nan","-1","1.234,56",""):
            with self.subTest(texto=texto),self.assertRaises(ValueError):
                ler_centavos(texto)
        self.assertEqual(ler_centavos("6,00"),600)
        self.assertIsNone(ler_centavos("",False))
        self.assertEqual(brl(-123456),"-R$ 1.234,56")

    def test_rejeita_dados_invalidos(self):
        for mod,jogos,preco in [("lotomania",MATRIZ,100),("megasena",MATRIZ,0),
                                ("megasena",[MATRIZ[0],MATRIZ[0]],100)]:
            with self.assertRaises(ValueError):
                analisar_custos(mod,jogos,preco)
        with self.assertRaises(ValueError):
            analisar_custos("megasena",MATRIZ,100,resultados=[[1,1,2,3,4,5]])


class MatrizTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p=patch.object(core,"DB_PATH",str(Path(self.tmp.name)/"teste.db"))
        p.start()
        self.addCleanup(p.stop)
        core.inicializar_banco()

    def test_crud_importacao_e_isolamento(self):
        core._gravar_concurso_api("megasena",{"concurso":"1","data":"01/01/2026","bolas":list(range(1,7))},1)
        mid=salvar_matriz("megasena","Teste",MATRIZ,CONTEXTO)
        doc=obter_matriz("megasena",mid)
        self.assertEqual(doc["contexto"]["universo"],tuple(range(1,9)))
        self.assertEqual(ler_matriz(texto_matriz(doc["jogos"])),MATRIZ)
        self.assertEqual(listar_matrizes("megasena")[0]["quantidade"],2)
        self.assertEqual(listar_matrizes("quina"),[])
        with self.assertRaises(ValueError):
            obter_matriz("quina",mid)
        with self.assertRaises(ValueError):
            excluir_matriz("quina",mid)
        with self.assertRaises(ValueError):
            salvar_matriz("megasena","Teste",MATRIZ)
        with patch("repositorio_matrizes.MAX_MATRIZES",1),self.assertRaises(ValueError):
            salvar_matriz("megasena","Outra",MATRIZ)
        self.assertEqual(salvar_matriz("megasena","Renomeada",MATRIZ,CONTEXTO,mid),mid)
        doc=obter_matriz("megasena",mid)
        doc.pop("id")
        self.assertEqual(importar_documento("megasena",json.dumps(doc)),doc)
        core.inicializar_banco()
        self.assertEqual(obter_matriz("megasena",mid)["nome"],"Renomeada")
        excluir_matriz("megasena",mid)
        self.assertEqual(listar_matrizes("megasena"),[])
        self.assertEqual(core.ultimo_concurso_no_banco("megasena"),1)

    def test_validacao_estrita(self):
        for jogos in ([MATRIZ[0],MATRIZ[0]], [MATRIZ[0],list(range(1,7))],
                      [[True,2,3,4,5,6]], [[0,1,2,3,4,5]]):
            with self.assertRaises(ValueError):
                validar_matriz("megasena",jogos)
        with self.assertRaises(ValueError):
            documento_matriz("megasena","Teste",MATRIZ,{**CONTEXTO,"universo":list(range(1,8))})
        doc=documento_matriz("megasena","Teste",MATRIZ,CONTEXTO)
        for invalido in ({**doc,"versao":True},{**doc,"campo_extra":1},{**doc,"modalidade":"quina"}):
            with self.assertRaises(ValueError):
                importar_documento("megasena",json.dumps(invalido))
        with self.assertRaises(ValueError):
            validar_matriz("supersete",MATRIZ)
