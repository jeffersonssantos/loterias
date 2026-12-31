import itertools
import math
import random
import unittest
from collections import Counter
from dataclasses import replace
from datetime import date, timedelta
from unittest.mock import patch

from motor_backtest import Registro, parametros_backtest
from motor_laboratorio import (distribuicao_exata, probabilidade_matriz, diagnostico_temporal,
                              laboratorio_estrategias, LimiteExato, _holm)


def registro(c, s=1, numeros=None):
    rng = random.Random(c*10+s)
    return Registro(c, s, (date(2025,1,1)+timedelta(days=c)).strftime("%d/%m/%Y"),
                    tuple(numeros or sorted(rng.sample(range(1,51),6))), "api")


class LaboratorioTest(unittest.TestCase):
    def test_exato_com_sobreposicao_contra_enumeracao_integral(self):
        for jogos in [((1,2,3),(2,3,4)), ((1,2,3),(4,5,6)), ((1,2,3),)]:
            dist,total,_ = distribuicao_exata(8,3,jogos)
            brute = Counter(max(len(set(s)&set(j)) for j in jogos) for s in itertools.combinations(range(1,9),3))
            self.assertEqual(total,math.comb(8,3))
            self.assertEqual(dist,{i:brute[i] for i in range(4)})

    def test_mega_sena_exata_fracao_e_dupla(self):
        r = probabilidade_matriz("megasena",[list(range(1,7))],6)
        self.assertEqual((r["numerador"],r["denominador"]),(1,math.comb(60,6)))
        self.assertEqual(r["metodo"],"exato")
        self.assertAlmostEqual(sum(r["distribuicao"].values()),1)
        d = probabilidade_matriz("duplasena",[list(range(1,7))],6)
        self.assertAlmostEqual(d["probabilidade_concurso_independente"],
                               d["probabilidade"]*(2-d["probabilidade"]))

    def test_fallback_limites_e_reproducao(self):
        a=[list(range(1,7)),list(range(7,13))]
        with patch("motor_laboratorio.MAX_CENARIOS_EXATOS",1):
            with self.assertRaises(LimiteExato):
                probabilidade_matriz("megasena",a,4,"exato")
            r=probabilidade_matriz("megasena",a,4,"auto",1000,123)
            self.assertEqual(r,probabilidade_matriz("megasena",a,4,"auto",1000,123))
        self.assertEqual(r["metodo"],"simulado")
        self.assertIsNotNone(r["ic95"])
        self.assertIsNotNone(r["motivo"])
        with self.assertRaises(ValueError):
            probabilidade_matriz("megasena",[a[0],a[0]],4)

    def test_diagnostico_lacunas_dupla_e_holm(self):
        p=parametros_backtest("duplasena",1,8,1,6,1,4)
        rs=[registro(c,s,numeros=range(1,7)) for c in (1,2,4,5,6,7,8) for s in (1,2)]
        r=diagnostico_temporal(p,rs,3,99,42)
        self.assertEqual(r,diagnostico_temporal(p,rs,3,99,42))
        self.assertEqual(r["pares"],10)
        self.assertEqual(r["media"],6)
        self.assertAlmostEqual(r["esperado"],36/50)
        self.assertIsNone(r["janelas"][0]["uniformidade"])
        self.assertTrue(all(.01 <= t["p"] <= t["p_holm"] <= 1 for t in r["testes"].values()))
        self.assertEqual(_holm({"a":.01,"b":.04,"c":.03}),{"a":.03,"c":.06,"b":.06})

    def test_diagnostico_sem_pares(self):
        p=parametros_backtest("duplasena",1,5,1,6,1,4)
        r=diagnostico_temporal(p,[registro(1,1),registro(1,2),registro(3,1)],3,99)
        self.assertEqual(r["pares"],0)
        self.assertEqual(r["testes"],{})

    def test_selecao_antes_do_teste_e_intervalo(self):
        p=parametros_backtest("duplasena",6,70,5,6,2,4)
        rs=[registro(c,s) for c in range(1,71) for s in (1,2)]
        r=laboratorio_estrategias(p,rs,35)
        self.assertEqual(r,laboratorio_estrategias(p,rs,35))
        rs2=[replace(x,numeros=tuple(range(1,7))) if x.concurso>35 else x for x in rs]
        r2=laboratorio_estrategias(p,rs2,35)
        self.assertEqual(r["escolhido"],r2["escolhido"])
        self.assertEqual(r["validacao"],r2["validacao"])
        self.assertEqual(r["validacao"]["concursos_avaliados"],30)
        self.assertEqual(r["teste"]["concursos_avaliados"],35)
        self.assertIsNotNone(r["ic95_exploratorio"])
        self.assertTrue(all(d["treino_fim"]<d["concurso"] for d in r["teste"]["avaliacoes"]))
        with self.assertRaises(ValueError):
            laboratorio_estrategias(p,rs,70)


if __name__ == "__main__":
    unittest.main()
