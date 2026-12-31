import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import loterias_core as core
from repositorio_filtros import listar_perfis, obter_perfil, salvar_perfil, excluir_perfil


class PerfisTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = patch.object(core, "DB_PATH", str(Path(tmp.name)/"perfis.db"))
        p.start()
        self.addCleanup(p.stop)
        core.inicializar_banco()
        core._gravar_concurso_api("megasena", {"concurso":"1","data":"01/01/2026","bolas":[1,2,3,4,5,6]}, 1)

    def test_crud_escopo_idempotencia_e_preservacao(self):
        regras = {"tipo":"fixas","numeros":[2,1]}
        i = salvar_perfil("megasena","Teste",regras)
        self.assertEqual(listar_perfis("megasena"), [{"id":i,"nome":"Teste"}])
        self.assertEqual(obter_perfil("megasena",i)["filtro"].definicao["numeros"],[1,2])
        with self.assertRaises(ValueError):
            salvar_perfil("megasena", "teste", regras)
        with self.assertRaises(ValueError):
            obter_perfil("lotofacil",i)
        with self.assertRaises(ValueError):
            excluir_perfil("lotofacil",i)
        with self.assertRaises(ValueError):
            salvar_perfil("lotofacil","Novo",regras,i)
        with self.assertRaises(ValueError):
            obter_perfil("megasena",2**100)
        self.assertEqual(salvar_perfil("megasena","Atualizado",regras,i),i)
        core.inicializar_banco()
        self.assertEqual(obter_perfil("megasena",i)["nome"],"Atualizado")
        excluir_perfil("megasena",i)
        self.assertEqual(listar_perfis("megasena"),[])
        self.assertEqual(len(list(core.iterar_sorteios("megasena"))),1)


if __name__ == "__main__":
    unittest.main()
