import itertools
import random
import unittest
from dataclasses import replace
from unittest.mock import patch

from config_loterias import LOTERIAS
from motor_backtest import Registro, executar_backtest, parametros_backtest
from motor_filtros import compilar_filtro
from motor_monte_carlo import (intervalo_wilson, simular_matrizes, simular_backtest,
                               _resumir_nulo, _historia_nula)


def historico(mod="megasena", n=9):
    cfg = LOTERIAS[mod]
    rng = random.Random(31)
    pool = range(cfg.get("min_numero",1),cfg["max_numero"]+1)
    return tuple(Registro(c,s,f"{c:02d}/01/2026",
                          tuple(sorted(rng.sample(pool,cfg["qtd_dezenas_sorteio"]))),"api")
                 for c in range(1,n+1) for s in range(1,3 if mod=="duplasena" else 2))


def params(mod="megasena", **kwargs):
    d=dict(modalidade=mod,inicio=4,fim=7,janela=2,dezenas=LOTERIAS[mod]["aposta_min"],
           jogos=2,meta=3,semente=42,somente_api=True,sorteio_referencia=1)
    d.update(kwargs)
    return parametros_backtest(**d)


class MatrizesTest(unittest.TestCase):
    def test_wilson_extremos_e_referencia(self):
        self.assertEqual(intervalo_wilson(0,100)[0],0.0)
        self.assertGreater(intervalo_wilson(0,100)[1],0.0)
        self.assertEqual(intervalo_wilson(100,100)[1],1.0)
        a,b=intervalo_wilson(50,100)
        self.assertAlmostEqual(a,.4038315,places=6)
        self.assertAlmostEqual(b,.5961685,places=6)
        for s,n in ((-1,1),(2,1),(0,0),(True,10)):
            with self.assertRaises(ValueError):
                intervalo_wilson(s,n)

    def test_comparacao_contra_enumeracao_exata(self):
        cfg=dict(min_numero=1,max_numero=5,aposta_min=2,aposta_max=2,qtd_dezenas_sorteio=2)
        a=[[1,2],[1,3]]
        b=[[2,3],[4,5]]
        todos=list(itertools.combinations(range(1,6),2))
        with patch.dict(LOTERIAS,{"megasena":cfg}),patch("motor_monte_carlo.random.Random") as rng:
            rng.return_value.sample.side_effect=itertools.cycle(todos)
            r=simular_matrizes("megasena",a,b,sorteios=1000,meta=1)
        a_ok=[any(set(j)&set(s) for j in a) for s in todos]
        b_ok=[any(set(j)&set(s) for j in b) for s in todos]
        self.assertEqual(r["resumo"]["A"]["sorteios_meta"],100*sum(a_ok))
        self.assertEqual(r["resumo"]["B"]["sorteios_meta"],100*sum(b_ok))
        self.assertEqual(r["comparacao"]["ambas"],100*sum(x and y for x,y in zip(a_ok,b_ok)))
        self.assertEqual(r["comparacao"]["somente_a"],100*sum(x and not y for x,y in zip(a_ok,b_ok)))
        self.assertAlmostEqual(r["meta_teorica_por_bilhete"],.7)
        self.assertAlmostEqual(r["resumo"]["A"]["media_acertos"],.8)
        self.assertEqual(sum(r["resumo"]["A"]["dist_bilhetes"].values()),2000)
        self.assertEqual(sum(r["resumo"]["A"]["dist_maximo"].values()),1000)

    def test_reproducao_identicas_e_raridade(self):
        a=[list(range(1,7)),list(range(2,8))]
        estado=random.getstate()
        r=simular_matrizes("megasena",a,a,sorteios=1000,meta=4,semente=3)
        self.assertEqual(r,simular_matrizes("megasena",list(reversed(a)),a,1000,4,3))
        self.assertEqual(random.getstate(),estado)
        self.assertEqual(r["comparacao"]["diferenca_a_b"],0)
        self.assertEqual(r["comparacao"]["somente_a"],0)
        self.assertEqual(r["comparacao"]["somente_b"],0)
        raro=simular_matrizes("megasena",[a[0]],sorteios=1000,meta=6,semente=3)
        self.assertEqual(raro["resumo"]["A"]["sorteios_meta"],0)
        self.assertGreater(raro["resumo"]["A"]["ic95"][1],0)
        self.assertGreater(raro["meta_teorica_por_bilhete"],0)
        self.assertNotEqual(r["assinatura"],simular_matrizes("megasena",a,a,1000,4,4)["assinatura"])

    def test_matrizes_e_limites_invalidos(self):
        a=[[1,2,3,4,5,6]]
        for mod,aa,b,rep,meta,seed in [
            ("supersete",a,None,1000,3,1),("megasena",[],None,1000,3,1),
            ("megasena",a+a,None,1000,3,1),("megasena",[[1,1,2,3,4,5]],None,1000,3,1),
            ("megasena",[[0,1,2,3,4,5]],None,1000,3,1),("megasena",a+[[1,2,3,4,5,6,7]],None,1000,3,1),
            ("megasena",a,[[1,2,3,4,5,6,7]],1000,3,1),
            ("megasena",a,a+[[2,3,4,5,6,7]],1000,3,1),
            ("megasena",a,None,999,3,1),("megasena",a,None,1000,0,1),("megasena",a,None,1000,3,-1)
        ]:
            with self.subTest(mod=mod,aa=aa,b=b,rep=rep,meta=meta,seed=seed),self.assertRaises(ValueError):
                simular_matrizes(mod,aa,b,rep,meta,seed)
        with patch("motor_monte_carlo.MAX_INTERSECOES",999),self.assertRaises(ValueError):
            simular_matrizes("megasena",a,None,1000,3)


class TemporalMonteCarloTest(unittest.TestCase):
    def test_estatistica_p_mais_um_empates_e_bonferroni(self):
        v=_resumir_nulo(2,[0,2,-2,1],2,3)
        self.assertEqual(v["extremos"],2)
        self.assertAlmostEqual(v["p_bruto"],.6)
        self.assertEqual(v["p_bonferroni"],1)
        self.assertEqual(v["observado"],1)
        v=_resumir_nulo(11,[0]*99,1,3)
        self.assertEqual(v["p_bruto"],.01)
        self.assertEqual(v["p_bonferroni"],.03)
        self.assertGreater(v["ic95_cauda_mc"][1],0)

    def test_replay_integral_e_seed_independente(self):
        p=params()
        dados=historico()
        estado=random.getstate()
        a=simular_backtest(p,dados,replicas=99,semente=9)
        b=simular_backtest(p,reversed(dados),replicas=99,semente=9)
        self.assertEqual(a,b)
        self.assertEqual(random.getstate(),estado)
        self.assertEqual(a["oportunidades"],4)
        self.assertEqual(a["denominador"],8)
        self.assertEqual(a["concursos_observados_avaliados"],4)
        self.assertEqual(a["sorteios_sinteticos"],396)
        self.assertEqual(len(a["contrastes"]),3)
        self.assertEqual(len(a["contrastes_meta"]),3)
        self.assertEqual(a["familia_testes"],6)
        obs=executar_backtest(p,dados)
        for x in a["contrastes"]:
            esperado=obs["metodos"][x["metodo"]]["media"]-obs["metodos"][x["referencia"]]["media"]
            self.assertAlmostEqual(x["observado"],esperado)
            self.assertEqual(len(x["valores_nulos"]),99)
            self.assertGreaterEqual(x["p_bruto"],.01)
            self.assertAlmostEqual(x["p_bonferroni"],min(1,x["p_bruto"]*6))
        for x in a["contrastes_meta"]:
            self.assertEqual(len(x["valores_nulos"]),99)
            esperado=(obs["metodos"][x["metodo"]]["sorteios_meta"]-obs["metodos"][x["referencia"]]["sorteios_meta"])/4
            self.assertAlmostEqual(x["observado"],esperado)
            self.assertAlmostEqual(x["p_bonferroni"],min(1,x["p_bruto"]*6))
        b=simular_backtest(p,dados,replicas=99,semente=10)
        self.assertNotEqual(a["assinatura_simulacao"],b["assinatura_simulacao"])
        self.assertEqual(a["assinatura_backtest"],b["assinatura_backtest"])

    def test_historias_preservam_prefixo_lacunas_e_dupla_recalcula(self):
        p=params("duplasena",inicio=3,fim=6,janela=2,sorteio_referencia=2,jogos=1)
        dados=tuple(r for r in historico("duplasena",6) if (r.concurso,r.sorteio)!=(5,2))
        sintetico=_historia_nula(p,dados,tuple(range(1,51)),6,17,0)
        self.assertEqual([r for r in dados if r.concurso<3],[r for r in sintetico if r.concurso<3])
        self.assertEqual([(r.concurso,r.sorteio,r.data,r.origem) for r in dados],
                         [(r.concurso,r.sorteio,r.data,r.origem) for r in sintetico])
        self.assertNotEqual(dados,sintetico)
        filtro=compilar_filtro("duplasena",{"tipo":"repetidas","minimo":1,"maximo":6,"numeros":[40,41,42,43,44,45]})
        chamadas=[]
        def observar(pp,rr,ff):
            chamadas.append(tuple(rr))
            return executar_backtest(pp,rr,ff)
        with patch("motor_monte_carlo.executar_backtest",side_effect=observar):
            r=simular_backtest(p,dados,filtro,replicas=99,semente=17)
        self.assertEqual(len(chamadas),100)
        self.assertEqual(chamadas[0],tuple(dados))
        self.assertEqual(chamadas[1],sintetico)
        self.assertNotEqual(chamadas[1],chamadas[2])
        self.assertEqual(r["oportunidades"],2)
        self.assertEqual(r["denominador"],4)
        self.assertEqual(len(r["contrastes"]),4)
        self.assertEqual(len(r["contrastes_meta"]),4)
        self.assertEqual(r["familia_testes"],8)
        self.assertEqual(r["contrastes"][0]["referencia"],"aleatorio")
        self.assertTrue(all(x["referencia"]=="aleatorio_filtrado" for x in r["contrastes"][1:]))
        self.assertEqual(filtro.definicao["numeros"],[40,41,42,43,44,45])

    def test_replicas_sem_avaliacao_inclusas_com_zero(self):
        p=params()
        dados=historico()
        observado=executar_backtest(p,dados)
        from copy import deepcopy
        vazio=deepcopy(observado)
        vazio["concursos_avaliados"]=0
        for x in vazio["metodos"].values():
            x["dist"]={k:0 for k in x["dist"]}
            x["sorteios_meta"]=0
        with patch("motor_monte_carlo.executar_backtest",side_effect=[observado]+[vazio]*99):
            r=simular_backtest(p,dados,replicas=99)
        self.assertEqual(r["replicas_sem_avaliacao"],99)
        self.assertTrue(all(x["valores_nulos"]==[0.0]*99 for x in r["contrastes"]))
        for x in r["contrastes"]+r["contrastes_meta"]:
            self.assertEqual(x["valores_nulos"],[0.0]*99)
            self.assertEqual(x["p_bruto"],1.0 if x["observado"]==0 else .01)

    def test_limites_e_interrupcao_sem_p_parcial(self):
        p=params()
        dados=historico()
        with self.assertRaises(ValueError):
            simular_backtest(p,dados,replicas=98)
        with self.assertRaises(ValueError):
            simular_backtest(p,(),replicas=99)
        with patch("motor_monte_carlo.MAX_TRABALHO_TEMPORAL",1),self.assertRaisesRegex(ValueError,"Orçamento"):
            simular_backtest(p,dados,replicas=99)
        obs=executar_backtest(p,dados)
        caro={**obs,"tentativas":60_000_000}
        with patch("motor_monte_carlo.executar_backtest",side_effect=[obs,caro]),self.assertRaisesRegex(ValueError,"nenhum p-valor parcial"):
            simular_backtest(p,dados,replicas=99)
        filtro=compilar_filtro("megasena",{"tipo":"fixas","numeros":list(range(1,8))})
        with self.assertRaisesRegex(ValueError,"não gerou bilhetes suficientes"):
            simular_backtest(p,dados,filtro,replicas=99)


if __name__=="__main__":
    unittest.main()
