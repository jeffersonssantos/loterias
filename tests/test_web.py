import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

import loterias_core as core


class WebTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_patch = patch.object(core, "DB_PATH", str(Path(self.tmp.name) / "web.db"))
        self.db_patch.start()
        self.addCleanup(self.db_patch.stop)
        from app_web import app, _CACHE
        _CACHE.clear()
        core.inicializar_banco()
        core._gravar_concurso_api("lotofacil", {"concurso": "1", "data": "01/01/2026", "bolas": list(range(1, 16))}, 1)
        app.config["TESTING"] = True
        self.client = app.test_client()

    def test_conferencia_csrf_e_botao(self):
        self.client.get("/set/lotofacil", follow_redirects=True)
        response = self.client.get("/conferir")
        self.assertEqual(response.status_code, 200)
        self.assertIn('name="_csrf"', response.get_data(as_text=True))
        with self.client.session_transaction() as s:
            token = s["_csrf"]
        self.assertEqual(self.client.post("/conferir", data={"numeros": "1 2 3"}).status_code, 400)
        response = self.client.post("/conferir", data={
            "_csrf": token, "numeros": " ".join(map(str, range(1, 16)))
        })
        self.assertEqual(response.status_code, 200)

        class Parser(HTMLParser):
            def __init__(self):
                super().__init__()
                self.handlers = []
            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                if tag == "button" and attrs.get("class") in ("btn-copiar", "chip-historico"):
                    self.handlers.append(attrs.get("onclick"))
        parser = Parser()
        parser.feed(response.get_data(as_text=True))
        self.assertTrue(any(h.startswith('copiarJogo(this, "') and h.endswith('")') for h in parser.handlers))
        self.assertTrue(any(h.startswith('preencherNumeros("') and h.endswith('")') for h in parser.handlers))

    def test_rotas_estatisticas(self):
        self.client.get("/set/lotofacil")
        for rota in ("/menu", "/frequencia", "/sequencias", "/par-impar",
                     "/faixas", "/somas", "/atraso", "/correlacao",
                     "/atualizar-api", "/atualizar-api-todas",
                     "/gerador", "/gerador-estatistico", "/backtest",
                     "/repeticao-consecutiva", "/qui-quadrado", "/padroes", "/concurso"):
            with self.subTest(rota=rota):
                self.assertEqual(self.client.get(rota).status_code, 200)

    def test_cache_detecta_atualizacao_externa(self):
        from app_web import _CACHE
        self.client.get("/set/lotofacil", follow_redirects=True)
        self.client.get("/frequencia")
        anterior = _CACHE["lotofacil"]["assinatura"]
        core._gravar_concurso_api("lotofacil", {"concurso": "2", "data": "02/01/2026",
                                                "bolas": list(range(2, 17))}, 2)
        self.client.get("/frequencia")
        self.assertNotEqual(_CACHE["lotofacil"]["assinatura"], anterior)
        self.assertEqual(_CACHE["lotofacil"]["assinatura"][1], 2)

    def test_modalidade_sem_dados_usa_api(self):
        self.client.get("/set/megasena")
        resposta = self.client.get("/menu").get_data(as_text=True)
        self.assertIn("Buscar pela API da Caixa", resposta)
        self.assertNotIn("Excel", resposta)
        self.assertNotIn(".xlsx", resposta)

    def test_fechamento_sem_historico_e_csrf(self):
        self.client.get("/set/megasena")
        menu = self.client.get("/menu").get_data(as_text=True)
        self.assertIn("Fechamentos combinatórios", menu)
        response = self.client.get("/fechamento")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Desdobrar completo", response.get_data(as_text=True))
        self.assertEqual(self.client.post("/fechamento", data={"acao": "reduzido"}).status_code, 400)
        self.client.get("/set/supersete")
        self.assertIn("Não disponível", self.client.get("/fechamento").get_data(as_text=True))

    def test_fechamento_gera_verifica_e_recusa_duplicatas(self):
        import re
        from html import unescape
        self.client.get("/set/megasena")
        self.client.get("/fechamento")
        with self.client.session_transaction() as sess:
            token = sess["_csrf"]
        form = {"_csrf": token, "universo": "1 2 3 4 5 6 7", "dezenas": "6",
                "condicao": "6", "acertos": "5", "multiplicidade": "1", "limite": "10"}
        r = self.client.post("/fechamento", data={**form, "acao": "reduzido"})
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn("Cobertura integral da condição especificada", html)
        self.assertIn("100.000000%", html)
        matriz = unescape(re.search(r'<textarea id="matriz"[^>]*>(.*?)</textarea>', html, re.S).group(1))
        self.assertEqual(len(matriz.splitlines()), 1)
        r = self.client.post("/fechamento", data={**form, "acao":"verificar", "matriz": matriz})
        self.assertIn("Cobertura integral", r.get_data(as_text=True))
        r = self.client.post("/fechamento", data={**form, "acao":"verificar", "matriz": matriz + "\n" + matriz})
        self.assertIn("bilhete duplicado", r.get_data(as_text=True))
        r = self.client.post("/fechamento", data={**form, "acao":"reduzido", "acertos":"6", "limite":"1"})
        self.assertIn("Cobertura parcial", r.get_data(as_text=True))
        r = self.client.post("/fechamento", data={**form, "acao":"completo"})
        self.assertIn("Todas as combinações enumeradas", r.get_data(as_text=True))

    def test_fechamento_dimensiona_problema_grande_sem_executar(self):
        self.client.get("/set/lotofacil")
        self.client.get("/fechamento")
        with self.client.session_transaction() as sess:
            token = sess["_csrf"]
        form = {"_csrf": token, "universo": " ".join(map(str, range(1,26))), "dezenas": "15",
                "condicao": "15", "acertos": "14", "multiplicidade": "1", "limite": "1000"}
        r = self.client.post("/fechamento", data={**form, "acao": "dimensionar"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("3268760", r.get_data(as_text=True))
        self.assertNotIn("Relatório de cobertura exata", r.get_data(as_text=True))
        r = self.client.post("/fechamento", data={**form, "acao": "reduzido"})
        self.assertIn("acima do limite", r.get_data(as_text=True))


    def test_editor_perfis_referencia_e_geradores(self):
        import json
        from repositorio_filtros import listar_perfis
        self.client.get("/set/lotofacil")
        r = self.client.get("/filtros")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Editor de filtros",r.get_data(as_text=True))
        with self.client.session_transaction() as sess:
            token=sess["_csrf"]
        r=self.client.get("/filtros/referencia")
        self.assertEqual(r.json["numeros"],list(range(1,16)))
        self.assertEqual(self.client.get("/filtros/referencia?concurso=999").status_code,404)
        self.assertEqual(self.client.get("/filtros/referencia?sorteio=2").status_code,400)
        form={"_csrf":token,"acao":"salvar","nome":"Perfil teste",
              "definicao":json.dumps({"tipo":"pares","minimo":0,"maximo":15})}
        self.assertEqual(self.client.post("/filtros",data={"acao":"salvar"}).status_code,400)
        r=self.client.post("/filtros",data=form)
        self.assertIn("Perfil salvo",r.get_data(as_text=True))
        pid=listar_perfis("lotofacil")[0]["id"]
        r=self.client.get(f"/filtros?perfil={pid}")
        self.assertIn("Perfil teste",r.get_data(as_text=True))
        r=self.client.post("/filtros",data={**form,"acao":"diagnosticar","k":"15",
            "definicao":json.dumps({"tipo":"pares","minimo":15,"maximo":15})})
        self.assertIn("Incompatível",r.get_data(as_text=True))
        r=self.client.post("/filtros",data={**form,"definicao":'{"tipo":"<script>erro</script>"}'})
        self.assertIn("Tipo de filtro desconhecido",r.get_data(as_text=True))
        self.assertNotIn("<script>erro</script>",r.get_data(as_text=True))
        for rota in ("/gerador","/gerador-estatistico"):
            r=self.client.post(rota,data={"_csrf":token,"perfil_id":pid,
                "quantidade_jogos":"1","numeros_por_jogo":"15","estrategia":"aleatorio"})
            self.assertIn("Candidatos rejeitados pelo perfil: 0",r.get_data(as_text=True))
            self.assertIn("Salvar matriz",r.get_data(as_text=True))
        self.client.get("/set/megasena")
        r=self.client.get(f"/filtros?perfil={pid}")
        self.assertIn("Perfil não encontrado",r.get_data(as_text=True))
        self.client.get("/set/lotofacil")
        r=self.client.post("/filtros",data={"_csrf":token,"acao":"excluir","perfil_id":pid})
        self.assertEqual(r.status_code,302)
        self.assertEqual(listar_perfis("lotofacil"),[])
        self.client.get("/set/supersete")
        self.assertIn("Não disponível",self.client.get("/filtros").get_data(as_text=True))

    def test_fechamento_filtra_e_preserva_original(self):
        from itertools import combinations
        from repositorio_filtros import salvar_perfil
        self.client.get("/set/megasena")
        self.client.get("/fechamento")
        with self.client.session_transaction() as sess:
            token=sess["_csrf"]
        pid=salvar_perfil("megasena","Fixar 1",{"tipo":"fixas","numeros":[1]})
        matriz="\n".join(" ".join(map(str,j)) for j in combinations(range(1,8),6))
        form={"_csrf":token,"acao":"filtrar","perfil_id":pid,"universo":"1 2 3 4 5 6 7",
              "dezenas":"6","condicao":"6","acertos":"6","multiplicidade":"1","limite":"7","matriz":matriz}
        r=self.client.post("/fechamento",data=form)
        html=r.get_data(as_text=True)
        self.assertEqual(r.status_code,200)
        self.assertIn("100.000000%",html)
        self.assertIn("85.714286%",html)
        self.assertIn("Matriz filtrada",html)
        self.assertIn(matriz,html)
        r=self.client.post("/fechamento",data={**form,"acao":"reduzido"})
        self.assertIn("6 aprovados e 1 excluídos",r.get_data(as_text=True))


    def test_backtest_temporal_rotas_csrf_e_exportacao(self):
        from repositorio_filtros import salvar_perfil
        for c in range(2,7):
            bolas=list(range(c,c+15))
            core._gravar_concurso_api("lotofacil",{"concurso":str(c),"data":f"{c:02d}/01/2026","bolas":bolas},c)
        self.client.get("/set/lotofacil")
        r=self.client.get("/backtest-temporal")
        self.assertEqual(r.status_code,200)
        self.assertIn("Backtest temporal",r.get_data(as_text=True))
        self.assertIn("Backtest temporal",self.client.get("/menu").get_data(as_text=True))
        with self.client.session_transaction() as sess:
            token=sess["_csrf"]
        pid=salvar_perfil("lotofacil","Perfil teste",{"tipo":"pares","minimo":0,"maximo":15})
        form={"_csrf":token,"inicio":"3","fim":"6","janela":"2","dezenas":"15",
              "jogos":"2","meta":"11","semente":"42","origem":"api","perfil_id":str(pid)}
        self.assertEqual(self.client.post("/backtest-temporal",data={"inicio":"3"}).status_code,400)
        r=self.client.post("/backtest-temporal",data={**form,"acao":"executar"})
        html=r.get_data(as_text=True)
        self.assertEqual(r.status_code,200)
        self.assertIn("Comparação dos métodos",html)
        self.assertIn("Aleatório com perfil",html)
        self.assertIn("treino 4–5",html)
        self.assertIn("Resultado da avaliação",html)
        r=self.client.post("/backtest-temporal",data={**form,"acao":"exportar"})
        self.assertTrue(r.is_json)
        self.assertIn("attachment",r.headers["Content-Disposition"])
        self.assertEqual(r.json["concursos_avaliados"],4)
        self.assertEqual(r.json["comparacoes_por_metodo"],8)
        self.assertEqual(r.json["perfil"]["nome"],"Perfil teste")
        self.assertIn(r.json["assinatura_experimento"],html)
        r=self.client.post("/backtest-temporal",data={**form,"janela":"600"})
        self.assertIn("Janela de treino",r.get_data(as_text=True))
        r=self.client.post("/backtest-temporal",data={**form,"origem":"invalida"})
        self.assertIn("Selecione uma origem válida",r.get_data(as_text=True))
        r=self.client.post("/backtest-temporal",data={**form,"janela":"6"})
        self.assertIn("Nenhum concurso elegível",r.get_data(as_text=True))
        self.client.get("/set/megasena")
        self.assertIn("Nenhum resultado disponível",self.client.get("/backtest-temporal").get_data(as_text=True))
        self.client.get("/set/supersete")
        self.assertIn("Não disponível",self.client.get("/backtest-temporal").get_data(as_text=True))


    def test_monte_carlo_matrizes_sem_historico_csrf_e_json(self):
        self.client.get("/set/megasena")
        r=self.client.get("/monte-carlo")
        self.assertEqual(r.status_code,200)
        self.assertIn("Simular matrizes",r.get_data(as_text=True))
        self.assertIn("Monte Carlo",self.client.get("/menu").get_data(as_text=True))
        with self.client.session_transaction() as sess:
            token=sess["_csrf"]
        form={"_csrf":token,"matriz_a":"1 2 3 4 5 6","matriz_b":"1 2 3 4 5 6",
              "sorteios":"1000","meta":"4","semente":"42"}
        self.assertEqual(self.client.post("/monte-carlo",data={"acao":"executar"}).status_code,400)
        r=self.client.post("/monte-carlo",data={**form,"acao":"executar"})
        html=r.get_data(as_text=True)
        self.assertIn("Probabilidade estimada da meta",html)
        self.assertIn("Wilson",html)
        self.assertIn("Diferença estimada A",html)
        r=self.client.post("/monte-carlo",data={**form,"acao":"exportar"})
        self.assertTrue(r.is_json)
        self.assertEqual(r.json["comparacao"]["diferenca_a_b"],0)
        self.assertIn(r.json["assinatura"],html)
        self.assertIn("attachment",r.headers["Content-Disposition"])
        r=self.client.post("/monte-carlo",data={**form,"matriz_a":"1 1 2 3 4 5"})
        self.assertIn("Bilhete inválido",r.get_data(as_text=True))
        self.client.get("/set/supersete")
        self.assertIn("Não disponível",self.client.get("/monte-carlo").get_data(as_text=True))

    def test_monte_carlo_temporal_csrf_link_perfil_e_json(self):
        from repositorio_filtros import salvar_perfil
        for c in range(2,7):
            core._gravar_concurso_api("lotofacil",{"concurso":str(c),"data":f"{c:02d}/01/2026","bolas":list(range(c,c+15))},c)
        self.client.get("/set/lotofacil")
        pid=salvar_perfil("lotofacil","Teste MC",{"tipo":"pares","minimo":0,"maximo":15})
        r=self.client.get(f"/monte-carlo-temporal?inicio=3&fim=6&janela=2&perfil_id={pid}")
        self.assertEqual(r.status_code,200)
        self.assertIn('id="inicio" name="inicio" type="number" min="1" max="6" value="3"',r.get_data(as_text=True))
        self.assertIn("Teste MC",r.get_data(as_text=True))
        with self.client.session_transaction() as sess:
            token=sess["_csrf"]
        form={"_csrf":token,"inicio":"3","fim":"6","janela":"2","dezenas":"15","jogos":"1","meta":"11",
              "semente":"42","origem":"api","perfil_id":str(pid),"replicas":"99","semente_mc":"19"}
        self.assertEqual(self.client.post("/monte-carlo-temporal",data={"acao":"executar"}).status_code,400)
        r=self.client.post("/monte-carlo-temporal",data={**form,"acao":"executar"})
        html=r.get_data(as_text=True)
        self.assertIn("Contrastes pareados",html)
        self.assertIn("Bonferroni",html)
        self.assertIn("Aleatório com perfil",html)
        r=self.client.post("/monte-carlo-temporal",data={**form,"acao":"exportar"})
        self.assertTrue(r.is_json)
        self.assertEqual(r.json["replicas"],99)
        self.assertEqual(r.json["nome_perfil"],"Teste MC")
        self.assertEqual(r.json["concursos_observados_avaliados"],4)
        self.assertIn(r.json["assinatura_simulacao"],html)
        self.assertIn("attachment",r.headers["Content-Disposition"])
        r=self.client.post("/monte-carlo-temporal",data={**form,"replicas":"98"})
        self.assertIn("Réplicas: informe inteiro",r.get_data(as_text=True))
        r=self.client.post("/monte-carlo-temporal",data={**form,"janela":"100"})
        self.assertIn("Nenhum concurso",r.get_data(as_text=True))
        r=self.client.post("/backtest-temporal",data={**form,"acao":"executar"})
        self.assertIn("Simular esta configuração",r.get_data(as_text=True))
        self.client.get("/set/supersete")
        self.assertIn("Não disponível",self.client.get("/monte-carlo-temporal").get_data(as_text=True))

    def test_otimizacao_e_reducao_na_interface(self):
        from itertools import combinations
        self.client.get("/set/megasena")
        self.client.get("/fechamento")
        with self.client.session_transaction() as sess:
            token=sess["_csrf"]
        form={"_csrf":token,"universo":"1 2 3 4 5 6 7","dezenas":"6",
              "condicao":"6","acertos":"5","multiplicidade":"1","limite":"7"}
        r=self.client.post("/fechamento",data={**form,"acao":"otimizar"})
        html=r.get_data(as_text=True)
        self.assertEqual(r.status_code,200)
        for esperado in ("Comparação das buscas","Prova:","100.000000%","Salvar matriz",'name="contexto"'):
            self.assertIn(esperado,html)
        matriz="\n".join(" ".join(map(str,j)) for j in combinations(range(1,8),6))
        r=self.client.post("/fechamento",data={**form,"acao":"reduzir_matriz","matriz":matriz})
        html=r.get_data(as_text=True)
        self.assertIn("Matriz reduzida",html)
        self.assertIn("Bilhetes excluídos: 6",html)
        self.assertIn(matriz,html)

    def test_matrizes_fluxo_web_e_custos(self):
        import io
        import json
        from repositorio_matrizes import listar_matrizes
        self.client.get("/set/megasena")
        menu=self.client.get("/menu").get_data(as_text=True)
        self.assertIn("Matrizes salvas",menu)
        self.assertIn("Custos e premiações",menu)
        self.assertEqual(self.client.get("/matrizes").status_code,200)
        self.assertEqual(self.client.get("/custos").status_code,200)
        with self.client.session_transaction() as sess:
            token=sess["_csrf"]
        matriz="01 02 03 04 05 06"
        ctx={"universo":[1,2,3,4,5,6,7],"dezenas_por_jogo":6,"condicao":6,"acertos":5,"multiplicidade":1}
        form={"_csrf":token,"acao":"salvar","nome":"Minha matriz","matriz":matriz,"contexto":json.dumps(ctx)}
        self.assertEqual(self.client.post("/matrizes",data={"acao":"salvar"}).status_code,400)
        self.assertEqual(self.client.post("/custos",data={"acao":"executar"}).status_code,400)
        r=self.client.post("/matrizes",data=form,follow_redirects=True)
        self.assertIn("Minha matriz",r.get_data(as_text=True))
        mid=listar_matrizes("megasena")[0]["id"]
        self.assertIn(matriz,self.client.get(f"/fechamento?matriz_id={mid}").get_data(as_text=True))
        self.assertIn("1 2 3 4 5 6 7",self.client.get(f"/fechamento?matriz_id={mid}").get_data(as_text=True))
        self.assertIn(matriz,self.client.get(f"/custos?matriz_id={mid}").get_data(as_text=True))
        self.assertIn(matriz,self.client.get(f"/monte-carlo?matriz_id={mid}&matriz_b_id={mid}").get_data(as_text=True))
        doc=self.client.get(f"/matrizes/{mid}/exportar/json")
        self.assertTrue(doc.is_json)
        self.assertEqual(doc.json["contexto"],ctx)
        self.assertNotIn("id",doc.json)
        self.assertEqual(self.client.get(f"/matrizes/{mid}/exportar/txt").get_data(as_text=True),matriz+"\n")
        r=self.client.post("/matrizes",data={"_csrf":token,"acao":"importar","nome":"Cópia",
                           "arquivo":(io.BytesIO(doc.data),"matriz.json")},follow_redirects=True)
        self.assertIn("Cópia",r.get_data(as_text=True))
        self.assertEqual(len(listar_matrizes("megasena")),2)
        core._gravar_concurso_api("megasena",{"concurso":"1","data":"01/01/2026","bolas":list(range(1,7))},1)
        custo={"_csrf":token,"acao":"executar","matriz":matriz,"preco":"6,00","concursos":"2",
               "concurso":"1","premio_1_4":"0","premio_1_5":"0","premio_1_6":"10"}
        r=self.client.post("/custos",data=custo)
        html=r.get_data(as_text=True)
        self.assertIn("Concurso local 1",html)
        self.assertIn("R$ 12,00",html)
        self.assertIn("R$ 4,00",html)
        r=self.client.post("/custos",data={**custo,"acao":"exportar"})
        self.assertTrue(r.is_json)
        self.assertEqual(r.json["saldo_apurado_centavos"],400)
        self.assertEqual(r.json["fonte_resultados"]["origens"],["api"])
        r=self.client.post("/custos",data={**custo,"concurso":"999"})
        self.assertIn("Concurso não encontrado",r.get_data(as_text=True))
        self.client.get("/set/quina")
        self.assertEqual(self.client.get(f"/matrizes/{mid}/exportar/json").status_code,404)
        self.client.get("/set/megasena")
        self.assertEqual(self.client.post("/matrizes",data={"_csrf":token,"acao":"excluir","matriz_id":mid}).status_code,302)
        self.assertEqual(len(listar_matrizes("megasena")),1)
        self.client.get("/set/supersete")
        self.assertIn("Não disponível",self.client.get("/matrizes").get_data(as_text=True))
        self.assertIn("Não disponível",self.client.get("/custos").get_data(as_text=True))

    def test_painel_catalogo_redirecionamentos_e_analises_sob_demanda(self):
        from app_web import _CACHE
        self.client.get("/set/lotofacil")
        r=self.client.get("/menu")
        html=r.get_data(as_text=True)
        self.assertEqual(r.status_code,200)
        self.assertIn("Validação estatística",html)
        self.assertIn("Concursos completos",html)
        self.assertNotIn("/dias-semana",html)
        self.assertNotIn("/repetidas",html)
        self.assertNotIn("lotofacil",_CACHE)
        self.assertEqual(self.client.get("/dias-semana").location,"/menu")
        self.assertEqual(self.client.get("/repetidas").location,"/repeticao-consecutiva")
        self.assertEqual(self.client.get("/quadrantes").location,"/padroes#quadrantes")
        r=self.client.get("/frequencia")
        self.assertIn('grafico-barras',r.get_data(as_text=True))
        self.assertNotIn("cdnjs",r.get_data(as_text=True))
        obj=_CACHE["lotofacil"]["analises"]
        self.assertEqual(set(obj.resultados),{"frequencia"})
        self.client.get("/atraso")
        self.assertEqual(set(obj.resultados),{"frequencia","atraso"})
        r=self.client.get("/padroes")
        self.assertIn('id="quadrantes"',r.get_data(as_text=True))
        self.assertIn("Nem primo nem composto",r.get_data(as_text=True))

    def test_seguranca_e_ativos_locais(self):
        r=self.client.get("/")
        self.assertEqual(r.headers["X-Content-Type-Options"],"nosniff")
        self.assertEqual(r.headers["X-Frame-Options"],"DENY")
        self.assertIn("frame-ancestors 'none'",r.headers["Content-Security-Policy"])
        self.assertEqual(r.headers["Cache-Control"],"no-store")
        self.assertIn("/static/loterias.css",r.get_data(as_text=True))
        css=self.client.get("/static/loterias.css")
        try:
            self.assertEqual(css.status_code,200)
        finally:
            css.close()

    def test_catalogo_compativel_com_todas_modalidades(self):
        from catalogo_web import catalogo
        from config_loterias import LOTERIAS
        from app_web import app
        for mod in LOTERIAS:
            with self.subTest(mod=mod):
                self.client.get(f"/set/{mod}")
                self.assertEqual(self.client.get("/menu").status_code,200)
                itens=[i for g in catalogo(mod) for i in g["itens"]]
                for i in itens:
                    self.assertIn(i["endpoint"],app.view_functions)
                self.assertEqual(len(itens),len({i["endpoint"] for i in itens}))
                if mod=="supersete":
                    self.assertNotIn("fechamento",{i["endpoint"] for i in itens})
                    self.assertNotIn("matrizes",{i["endpoint"] for i in itens})


if __name__ == "__main__":
    unittest.main()
