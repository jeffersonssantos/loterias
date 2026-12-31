import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import loterias_core as core
from app_web import app, _CACHE


class WebExperimentosTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db=patch.object(core,"DB_PATH",str(Path(tmp.name)/"web.db"))
        db.start()
        self.addCleanup(db.stop)
        _CACHE.clear()
        core.inicializar_banco()
        app.config["TESTING"]=True
        self.client=app.test_client()
        self.client.get("/set/megasena")
        self.client.get("/probabilidade-matriz")
        with self.client.session_transaction() as s:
            self.token=s["_csrf"]

    def test_otimizacao_salvar_exportar_e_excluir(self):
        self.assertIn("Otimização por limite",self.client.get("/menu").get_data(as_text=True))
        self.assertEqual(self.client.get("/otimizacao-orcamento").status_code,200)
        form={"universo":"1 2 3 4 5 6 7", "dezenas":"6","condicao":"6","acertos":"5",
              "limite":"2","acao":"salvar","nome_experimento":"Matriz teste"}
        self.assertEqual(self.client.post("/otimizacao-orcamento",data=form).status_code,400)
        form["_csrf"]=self.token
        r=self.client.post("/otimizacao-orcamento",data=form,follow_redirects=True)
        self.assertIn("Matriz teste",r.get_data(as_text=True))
        r=self.client.get("/experimentos/1/exportar")
        self.assertEqual(r.json["resultado"]["cobertura"]["percentual"],100.0)
        self.assertEqual(r.headers["Cache-Control"],"no-store")
        self.client.get("/set/quina")
        self.assertEqual(self.client.get("/experimentos/1/exportar").status_code,404)
        self.client.get("/set/megasena")
        form={"_csrf":self.token,"acao":"excluir","experimento_id":"1"}
        self.assertIn("Confirme",self.client.post("/experimentos",data=form).get_data(as_text=True))
        self.client.post("/experimentos",data={**form,"confirmar":"sim"})
        self.assertEqual(self.client.get("/experimentos/1/exportar").status_code,404)

    def test_tres_rotas_laboratorio_salvam(self):
        f={"_csrf":self.token,"acao":"salvar","nome_experimento":"Prob","matriz":"1 2 3 4 5 6","meta":"6"}
        self.assertEqual(self.client.post("/probabilidade-matriz",data=f).status_code,302)
        for c in range(1,15):
            core._gravar_concurso_api("megasena",{"concurso":str(c),"data":f"{c:02}/01/2026","bolas":list(range(c,c+6))},c)
        f.update(nome_experimento="Diag",inicio="3",fim="14",janela="3",replicas="99")
        self.assertEqual(self.client.post("/diagnostico-temporal",data=f).status_code,302)
        f.update(nome_experimento="Estrat",inicio="4",corte="8",dezenas="6",jogos="2",meta="4")
        self.assertEqual(self.client.post("/laboratorio-estrategias",data=f).status_code,302)
        html=self.client.get("/experimentos?tipo=estrategias").get_data(as_text=True)
        self.assertIn("Estrat",html)
        self.assertNotIn("Matriz teste",html)
        self.assertEqual(self.client.get("/experimentos/3/exportar").json["tipo"],"estrategias")
