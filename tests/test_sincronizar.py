import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import caixa_api
import loterias_core as core
import sincronizar


class SincronizarTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = patch.object(core, "DB_PATH", str(Path(self.tmp.name) / "cli.db"))
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def resultado(n):
        return {"concurso": str(n), "data": "01/01/2026", "bolas": [1,2,3,4,5,6]}

    def test_completo_e_retomada(self):
        with patch.object(caixa_api, "buscar_ultimo_concurso", return_value=self.resultado(5)), \
             patch.object(caixa_api, "buscar_concurso", side_effect=lambda _, n: self.resultado(n)), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(sincronizar.main(["megasena", "--limite", "2", "--intervalo", "0"]), 1)
            self.assertEqual(core.contar_sorteios("megasena"), 2)
            self.assertEqual(sincronizar.main(["megasena", "--completo", "--limite", "2", "--intervalo", "0"]), 0)
            self.assertEqual(core.contar_sorteios("megasena"), 5)

    def test_status_sem_rede(self):
        with patch.object(caixa_api, "buscar_ultimo_concurso") as consulta, contextlib.redirect_stdout(io.StringIO()) as saida:
            self.assertEqual(sincronizar.main(["todas", "--status"]), 0)
        consulta.assert_not_called()
        self.assertIn("desconhecido", saida.getvalue())

    def test_interrupcao_preserva_concursos(self):
        with patch.object(caixa_api, "buscar_ultimo_concurso", return_value=self.resultado(5)), \
             patch.object(caixa_api, "buscar_concurso", side_effect=KeyboardInterrupt), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(sincronizar.main(["megasena", "--completo", "--intervalo", "0"]), 130)
        self.assertEqual(core.contar_sorteios("megasena"), 1)
