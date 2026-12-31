import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import loterias_core as core
from app_web import app, _CACHE


class WebLaboratorioTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        db=patch.object(core,"DB_PATH",str(Path(self.tmp.name)/"web.db"))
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

    def test_probabilidade_sem_historico_e_csrf(self):
        self.assertIn("Probabilidade de matrizes",self.client.get("/menu").get_data(as_text=True))
        form={"matriz":"1 2 3 4 5 6","meta":"6"}
        self.assertEqual(self.client.post("/probabilidade-matriz",data=form).status_code,400)
        form["_csrf"]=self.token
        r=self.client.post("/probabilidade-matriz",data=form)
        self.assertIn("Probabilidade exata",r.get_data(as_text=True))
        r=self.client.post("/probabilidade-matriz",data={**form,"acao":"exportar"})
        self.assertEqual(r.json["numerador"],1)
        self.assertEqual(r.headers["Cache-Control"],"no-store")

    def test_diagnostico_e_laboratorio_exportam(self):
        for c in range(1,15):
            core._gravar_concurso_api("megasena",{"concurso":str(c),"data":f"{c:02}/01/2026","bolas":list(range(c,c+6))},c)
        form={"_csrf":self.token,"inicio":"3","fim":"14","janela":"3","replicas":"99"}
        self.assertEqual(self.client.get("/diagnostico-temporal").status_code,200)
        self.assertIn("Sobreposição consecutiva",self.client.post("/diagnostico-temporal",data=form).get_data(as_text=True))
        self.assertEqual(self.client.post("/diagnostico-temporal",data={**form,"acao":"exportar"}).json["pares"],11)
        self.assertEqual(self.client.get("/laboratorio-estrategias").status_code,200)
        form.update(inicio="4",corte="8",dezenas="6",jogos="2",meta="4")
        self.assertIn("Seleção:",self.client.post("/laboratorio-estrategias",data=form).get_data(as_text=True))
        r=self.client.post("/laboratorio-estrategias",data={**form,"acao":"exportar"})
        self.assertEqual(r.json["teste"]["concursos_avaliados"],6)

    def test_supersete_nao_disponivel(self):
        self.client.get("/set/supersete")
        for rota in ("probabilidade-matriz","diagnostico-temporal","laboratorio-estrategias"):
            self.assertIn("Não disponível",self.client.get("/"+rota).get_data(as_text=True))
