import random
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import loterias_core as core
from motor_backtest import Registro, executar_backtest, parametros_backtest
from motor_filtros import compilar_filtro
from motor_estatistico import pesos_estrategia, amostra_ponderada_sem_reposicao
from repositorio_backtest import carregar_registros


def registros(n=10, modalidade="megasena"):
    """Histórico sintético determinístico, sem acesso à rede."""
    cfg = core.LOTERIAS[modalidade]
    pool = list(range(cfg.get("min_numero", 1), cfg["max_numero"]+1))
    rng = random.Random(123)
    return [
        Registro(c, s, f"{1+(c-1)%28:02d}/01/2026",
                 tuple(sorted(rng.sample(pool, cfg["qtd_dezenas_sorteio"]))), "api")
        for c in range(1,n+1) for s in range(1,3 if modalidade == "duplasena" else 2)
    ]


def parametros(mod="megasena", **kwargs):
    cfg = core.LOTERIAS[mod]
    padrao = dict(modalidade=mod,inicio=4,fim=9,janela=3,dezenas=cfg["aposta_min"],jogos=2,meta=3,
                  semente=10,somente_api=True,sorteio_referencia=1)
    padrao.update(kwargs)
    return parametros_backtest(**padrao)


class BacktestTest(unittest.TestCase):
    def test_reprodutibilidade_e_contagens_exatas(self):
        p = parametros()
        dados = registros()
        estado_rng = random.getstate()
        a = executar_backtest(p,dados)
        self.assertEqual(a,executar_backtest(p, reversed(dados)))
        self.assertEqual(random.getstate(),estado_rng)
        self.assertEqual(a["concursos_avaliados"],6)
        self.assertEqual(a["sorteios_avaliados"],6)
        self.assertEqual(a["comparacoes_por_metodo"],12)
        self.assertAlmostEqual(sum(a["teorica"].values()),1)
        self.assertAlmostEqual(a["media_teorica"],0.6)
        for m, resumo in a["metodos"].items():
            self.assertEqual(sum(resumo["dist"].values()),12)
            self.assertAlmostEqual(resumo["media"],sum(k*v for k,v in resumo["dist"].items())/12)
            self.assertEqual(resumo["jogos_meta"],sum(v for k,v in resumo["dist"].items() if k>=3))
            self.assertAlmostEqual(resumo["delta_aleatorio"],resumo["media"]-a["metodos"]["aleatorio"]["media"])
            for item in a["avaliacoes"]:
                d = item["metodos"][m]
                self.assertEqual(len(set(d["jogos"])),2)
                self.assertTrue(all(len(set(j))==6 for j in d["jogos"]))
                self.assertEqual(d["acertos"][0],tuple(len(set(j)&set(item["resultados"][0])) for j in d["jogos"]))
                self.assertEqual(item["treino_fim"],item["concurso"]-1)
        self.assertEqual(a["assinatura_dados"],executar_backtest(replace(p,semente=11),dados)["assinatura_dados"])
        self.assertNotEqual(a["assinatura_experimento"],executar_backtest(replace(p,semente=11),dados)["assinatura_experimento"])

    def test_alvo_e_futuro_nao_alteram_jogos_anteriores(self):
        p = parametros()
        dados = registros()
        alterados = [replace(r,numeros=(1,2,3,4,5,6)) if r.concurso>=6 else r for r in dados]
        a, b = executar_backtest(p,dados),executar_backtest(p,alterados)
        for x,y in zip(a["avaliacoes"],b["avaliacoes"]):
            if x["concurso"]<=6:
                for m in x["metodos"]:
                    self.assertEqual(x["metodos"][m]["jogos"],y["metodos"][m]["jogos"])
        self.assertNotEqual(a["assinatura_dados"],b["assinatura_dados"])
        so_futuro = [replace(r,numeros=(1,2,3,4,5,6)) if r.concurso>p.fim else r for r in dados]
        self.assertEqual(a,executar_backtest(p,so_futuro))
        curto = executar_backtest(replace(p,fim=6),dados)
        self.assertEqual(a["avaliacoes"][:3],curto["avaliacoes"])

    def test_dupla_sena_congela_portfolio_e_exige_dois_resultados(self):
        p=parametros("duplasena",inicio=3,fim=5,janela=2)
        dados=registros(7,"duplasena")
        a=executar_backtest(p,dados)
        self.assertEqual(a["concursos_avaliados"],3)
        self.assertEqual(a["sorteios_avaliados"],6)
        self.assertEqual(a["comparacoes_por_metodo"],12)
        alterados=[replace(r,numeros=(1,2,3,4,5,6)) if r.concurso==3 and r.sorteio==1 else r for r in dados]
        b=executar_backtest(p,alterados)
        for m,d in a["avaliacoes"][0]["metodos"].items():
            self.assertEqual(d["jogos"],b["avaliacoes"][0]["metodos"][m]["jogos"])
            self.assertEqual(len(d["acertos"]),2)
            self.assertEqual(d["acertos"][1],b["avaliacoes"][0]["metodos"][m]["acertos"][1])
        falta=[r for r in dados if (r.concurso,r.sorteio)!=(3,2)]
        r=executar_backtest(p,falta)
        self.assertEqual(r["qualidade"]["incompletos"],1)
        self.assertEqual(r["descartes"]["alvo_indisponivel"],1)
        self.assertEqual(r["descartes"]["treino_insuficiente"],2)
        self.assertEqual(r["concursos_avaliados"],0)

    def test_lacunas_e_origem_sem_imputacao(self):
        p=parametros(inicio=3,fim=8,janela=2)
        dados=[replace(r,origem="legado") if r.concurso==2 else r for r in registros() if r.concurso!=5]
        r=executar_backtest(p,dados)
        self.assertEqual(r["qualidade"]["ausentes"],1)
        self.assertEqual(r["qualidade"]["nao_confirmados"],1)
        self.assertEqual([a["concurso"] for a in r["avaliacoes"]],[8])
        self.assertEqual(r["descartes"]["treino_insuficiente"],4)
        self.assertEqual(r["descartes"]["alvo_indisponivel"],1)
        todos=executar_backtest(replace(p,somente_api=False),dados)
        self.assertEqual([a["concurso"] for a in todos["avaliacoes"]],[3,4,8])
        self.assertEqual(todos["concursos_legados_utilizados"],1)

    def test_repetidas_recalculadas_sem_referencia_futura(self):
        p=parametros("duplasena",inicio=3,fim=6,janela=2,sorteio_referencia=2,jogos=1)
        dados=registros(8,"duplasena")
        f1=compilar_filtro("duplasena",{"tipo":"repetidas","minimo":1,"maximo":6,"numeros":[1,2,3,4,5,6]})
        f2=compilar_filtro("duplasena",{"tipo":"repetidas","minimo":1,"maximo":6,"numeros":[45,46,47,48,49,50]})
        a,b=executar_backtest(p,dados,f1),executar_backtest(p,dados,f2)
        self.assertEqual(a["concursos_avaliados"],4)
        self.assertEqual(a["avaliacoes"],b["avaliacoes"])
        self.assertIn("aleatorio_filtrado",a["metodos"])
        for item in a["avaliacoes"]:
            anterior=next(r.numeros for r in dados if (r.concurso,r.sorteio)==(item["concurso"]-1,2))
            for m,x in item["metodos"].items():
                if m!="aleatorio":
                    self.assertTrue(all(set(j)&set(anterior) for j in x["jogos"]))
        self.assertEqual(f1.definicao["numeros"],[1,2,3,4,5,6])

    def test_perfil_restritivo_exclui_todos_os_metodos_igualmente(self):
        p=parametros(inicio=4,fim=5,jogos=2)
        # Sete dezenas fixas em um bilhete de seis: impossível gerar.
        f=compilar_filtro("megasena",{"tipo":"fixas","numeros":list(range(1,8))})
        r=executar_backtest(p,registros(),f)
        self.assertEqual(r["concursos_avaliados"],0)
        self.assertEqual(r["descartes"]["geracao_incompleta"],2)
        self.assertEqual(r["falhas_metodos"]["aleatorio_filtrado"],2)
        self.assertNotIn("aleatorio",r["falhas_metodos"])
        self.assertTrue(all(x["media"] is None and sum(x["dist"].values())==0 for x in r["metodos"].values()))

    def test_limite_computacional_e_validacao(self):
        p=parametros()
        with patch("motor_backtest.MAX_TENTATIVAS_TOTAL",0):
            r=executar_backtest(p,registros())
        self.assertEqual(r["descartes"]["limite_execucao"],6)
        self.assertEqual(r["tentativas"],0)
        for kw in ({"inicio":0},{"fim":600},{"janela":0},{"janela":501},{"jogos":11},{"meta":0},
                   {"meta":7},{"semente":-1},{"dezenas":5},{"somente_api":1},{"sorteio_referencia":2}):
            with self.subTest(kw=kw),self.assertRaises(ValueError):
                parametros(**kw)
        with self.assertRaises(ValueError):
            parametros_backtest("supersete",1,2,1,7,1,3)
        with self.assertRaises(ValueError):
            executar_backtest(p,registros()+[registros()[0]])
        with self.assertRaises(ValueError):
            executar_backtest(p,[replace(r,numeros=(1,1,2,3,4,5)) if r.concurso==2 else r for r in registros()])
        with self.assertRaises(ValueError):
            executar_backtest(p,registros(),compilar_filtro("quina",{"tipo":"fixas","numeros":[1]}))
        with self.assertRaisesRegex(ValueError, "fora de ordem cronológica"):
            executar_backtest(p,[replace(r,data="01/01/2025") if r.concurso==2 else r for r in registros()])

    def test_lotomania_zero_e_milionaria_so_dezenas(self):
        for mod in ("lotomania","maismilionaria"):
            p=parametros(mod,inicio=3,fim=4,janela=2,jogos=1)
            r=executar_backtest(p,registros(4,mod))
            self.assertEqual(r["concursos_avaliados"],2)
            self.assertIn(0,r["teorica"])
            self.assertAlmostEqual(sum(r["teorica"].values()),1)

    def test_mesma_ponderacao_do_gerador(self):
        pool=[1,2,3,4,5,6]
        freq={1:3,2:1,3:2}
        atraso={n:n for n in pool}
        for m in ("aleatorio","quentes","atrasados","equilibrado"):
            pesos=pesos_estrategia(pool,freq,atraso,m)
            self.assertTrue(all(0.1<=w<=1 for w in pesos))
            rng1,rng2=random.Random(8),random.Random(8)
            with patch("loterias_core.random",rng2):
                self.assertEqual(amostra_ponderada_sem_reposicao(pool,pesos,3,rng1),
                                 core._amostra_ponderada_sem_reposicao(pool,pesos,3))


class SnapshotTest(unittest.TestCase):
    def test_query_limita_periodo_e_preserva_banco(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(core,"DB_PATH",str(Path(tmp)/"teste.db")):
            core.inicializar_banco()
            for r in registros():
                core._gravar_concurso_api("megasena",{"concurso":str(r.concurso),"data":r.data,"bolas":list(r.numeros)},r.concurso)
            p=parametros(inicio=5,fim=7,janela=2)
            snapshot=carregar_registros(p)
            self.assertEqual([r.concurso for r in snapshot],[3,4,5,6,7])
            antes=list(core.iterar_sorteios("megasena"))
            a=executar_backtest(p,snapshot)
            self.assertEqual(a["concursos_avaliados"],3)
            self.assertEqual(antes,list(core.iterar_sorteios("megasena")))
            self.assertEqual(snapshot,carregar_registros(p))


if __name__=="__main__":
    unittest.main()
