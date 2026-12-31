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
        for rota in ("/menu", "/frequencia", "/sequencias", "/dias-semana", "/par-impar",
                     "/faixas", "/somas", "/atraso", "/correlacao", "/quadrantes",
                     "/repetidas", "/atualizar-api", "/atualizar-api-todas",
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


if __name__ == "__main__":
    unittest.main()
