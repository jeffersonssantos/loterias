import json
from contextlib import closing
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import caixa_api
import loterias_core as core
from validacao_sorteios import SorteioInvalido, validar_sorteio


class IntegridadeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = str(Path(self.tmp.name) / "teste.db")
        self.addCleanup(patch.stopall)
        patch.object(core, "DB_PATH", self.db).start()

    def gravar(self, modalidade, numero, bolas, extras=None, bolas_2=None, data="01/01/2026"):
        core.inicializar_banco()
        return core._gravar_concurso_api(modalidade, {
            "concurso": str(numero), "data": data, "bolas": bolas,
            "extras": extras, "bolas_2": bolas_2
        }, numero)

    def test_validacao_rejeita_dados_invalidos(self):
        for concurso, data, bolas in [
            ("", "01/01/2026", [1, 2, 3, 4, 5, 6]),
            (1, "31/02/2026", [1, 2, 3, 4, 5, 6]),
            (1.5, "01/01/2026", [1, 2, 3, 4, 5, 6]),
            (1, "01/01/2026", [1, 2]),
            (1, "01/01/2026", [1, 1, 2, 3, 4, 5]),
            (1, "01/01/2026", [1, 2, 3, 4, 5, 99]),
            (1, "01/01/2026", [1, 2, 3, 4, 5, 6.5]),
        ]:
            with self.subTest(concurso=concurso, data=data, bolas=bolas):
                with self.assertRaises(SorteioInvalido):
                    validar_sorteio("megasena", concurso, data, bolas)

    def test_supersete_preserva_ordem_e_repeticao(self):
        bolas = [9, 0, 7, 1, 6, 2, 2]
        self.gravar("supersete", 1, bolas)
        self.assertEqual(core.buscar_concurso_especifico("supersete", 1)[0]["bolas"], bolas)

    def test_dupla_identidade_e_correcao(self):
        bolas = [1, 2, 3, 4, 5, 6]
        self.assertEqual(self.gravar("duplasena", 1, bolas, bolas_2=bolas), "inserido")
        self.assertEqual(self.gravar("duplasena", 1, bolas, bolas_2=bolas), "existente")
        self.assertEqual(self.gravar("duplasena", 1, [1, 2, 3, 4, 5, 7],
                                     bolas_2=bolas, data="02/01/2026"), "atualizado")
        r = core.buscar_concurso_especifico("duplasena", 1)
        self.assertEqual(len(r), 2)
        self.assertEqual(r[0]["bolas"][-1], 7)
        self.assertEqual(r[1]["bolas"], bolas)

    def test_milionaria_requer_trevos_e_corrige(self):
        bolas = [1, 2, 3, 4, 5, 6]
        with self.assertRaises(SorteioInvalido):
            self.gravar("maismilionaria", 1, bolas)
        self.gravar("maismilionaria", 1, bolas, extras=[1, 2])
        self.gravar("maismilionaria", 1, bolas, extras=[3, 4])
        self.assertEqual(core.buscar_concurso_especifico("maismilionaria", 1)[0]["extras"], [3, 4])

    def test_api_normaliza_e_rejeita_contratos_incompletos(self):
        retorno = {"numero": 1, "dataApuracao": "01/01/2026", "listaDezenas": [9, 0, 7, 1, 6, 2, 2]}
        self.assertEqual(caixa_api._normalizar_resposta(retorno, "supersete")["bolas"], retorno["listaDezenas"])
        for invalid in [None, [], {"numero": 1, "dataApuracao": "01/01/2026", "listaDezenas": [1, 2]}]:
            with self.assertRaises(caixa_api.RespostaApiInvalida):
                caixa_api._normalizar_resposta(invalid, "megasena")
        incompleto = {"numero": 1, "dataApuracao": "01/01/2026", "listaDezenas": [1, 2, 3, 4, 5, 6]}
        for mod in ["maismilionaria", "duplasena"]:
            with self.assertRaises(caixa_api.RespostaApiInvalida):
                caixa_api._normalizar_resposta(incompleto, mod)

    def test_lacunas_recuperadas_apos_falha(self):
        def resultado(n):
            return {"concurso": str(n), "data": "01/01/2026", "bolas": [1, 2, 3, 4, 5, 6]}
        falhou = set()
        def buscar(_, n):
            if n == 4 and n not in falhou:
                falhou.add(n)
                raise caixa_api.ErroConexaoApi("falha simulada")
            return resultado(n)
        with patch.object(caixa_api, "buscar_ultimo_concurso", return_value=resultado(6)), patch.object(caixa_api, "buscar_concurso", side_effect=buscar):
            a = core.atualizar_via_api_caixa("megasena", 3, intervalo=0)
            self.assertEqual(a["pendentes"], 4)
            self.assertTrue(a["erros"])
            for _ in range(4):
                r = core.atualizar_via_api_caixa("megasena", 3, intervalo=0)
                if r["historico_completo"]:
                    break
            self.assertTrue(r["historico_completo"])
            self.assertEqual(core.contar_sorteios("megasena"), 6)

    def test_dupla_incompleta_nao_grava_parcial(self):
        resultado = {"concurso": "1", "data": "01/01/2026", "bolas": [1, 2, 3, 4, 5, 6]}
        with patch.object(caixa_api, "buscar_ultimo_concurso", return_value=resultado):
            resumo = core.atualizar_via_api_caixa("duplasena", 1, intervalo=0)
        self.assertEqual(resumo["pendentes"], 1)
        self.assertEqual(core.contar_sorteios("duplasena"), 0)

    def test_migracao_backup_quarentena_e_idempotencia(self):
        with closing(sqlite3.connect(self.db)) as c, c:
            c.execute("""CREATE TABLE sorteios(id INTEGER PRIMARY KEY, modalidade TEXT,
                       concurso TEXT, data TEXT, bolas TEXT, rotulo TEXT, extras TEXT,
                       UNIQUE(modalidade, concurso, data, bolas))""")
            c.executemany("INSERT INTO sorteios VALUES (?,?,?,?,?,?,?)", [
                (1, "megasena", "1", "01/01/2026", json.dumps([1,2,3,4,5,6]), None, None),
                (2, "megasena", "", "data não informada", json.dumps([1,2,3,4,5,6]), None, None),
                (3, "supersete", "1", "01/01/2026", json.dumps([0,1,2,3,4,5,6]), None, None),
                (4, "megasena", "2", "01/01/2026", json.dumps([1,2,3,4,5,6]), None, None),
                (5, "megasena", "2", "01/01/2026", json.dumps([1,2,3,4,5,7]), None, None),
            ])
        core.inicializar_banco()
        core.inicializar_banco()
        self.assertEqual(core.contar_sorteios("megasena"), 1)
        self.assertEqual(core.contar_sorteios("supersete"), 0)
        with core.conectar() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM sorteios_quarentena").fetchone()[0], 4)
            self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        backups = list((Path(self.tmp.name) / "backups").glob("*.db"))
        self.assertEqual(len(backups), 1)
        with closing(sqlite3.connect(backups[0])) as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM sorteios").fetchone()[0], 5)

    def test_preserva_historico_e_confirma_com_api(self):
        core.inicializar_banco()
        bolas = [1, 2, 3, 4, 5, 6]
        with core.conectar() as c:
            for n, origem in [(1, "legado"), (2, "excel")]:
                d = validar_sorteio("megasena", n, "01/01/2026", bolas)
                core._gravar_validado(c, "megasena", d, origem)
        self.assertEqual(core.status_sincronizacao("megasena")["a_confirmar"], 2)
        self.assertIsNone(core.status_sincronizacao("megasena")["pendentes"])
        def resultado(n, b=bolas):
            return {"concurso": str(n), "data": "01/01/2026", "bolas": b}
        with patch.object(caixa_api, "buscar_ultimo_concurso", return_value=resultado(3)), \
             patch.object(caixa_api, "buscar_concurso", side_effect=lambda _, n: resultado(n, bolas if n == 1 else [1,2,3,4,5,7])):
            r = core.atualizar_via_api_caixa("megasena", 3, intervalo=0)
        self.assertTrue(r["historico_completo"])
        self.assertEqual(r["confirmados_agora"], 1)
        self.assertEqual(r["atualizados"], 1)
        self.assertEqual(r["novos_inseridos"], 1)
        self.assertEqual(core.status_sincronizacao("megasena")["confirmados"], 3)
        self.assertEqual(core.buscar_concurso_especifico("megasena", 2)[0]["bolas"][-1], 7)
        with core.conectar() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM sorteios_quarentena").fetchone()[0], 1)
        with patch.object(caixa_api, "buscar_ultimo_concurso", side_effect=caixa_api.ErroConexaoApi("500")):
            self.assertFalse(core.atualizar_via_api_caixa("megasena", intervalo=0)["sucesso"])
        self.assertEqual(core.status_sincronizacao("megasena")["ultimo_api"], 3)
        self.assertEqual(core.status_sincronizacao("megasena")["erro_ultimo"], "500")

    def test_falhas_consecutivas_pausam_lote_e_preservam_dados(self):
        resultado = {"concurso": "10", "data": "01/01/2026", "bolas": [1,2,3,4,5,6]}
        with patch.object(caixa_api, "buscar_ultimo_concurso", return_value=resultado), \
             patch.object(caixa_api, "buscar_concurso", side_effect=caixa_api.ErroConexaoApi("500")) as busca:
            r = core.atualizar_via_api_caixa("megasena", 10, intervalo=0)
        self.assertEqual(busca.call_count, 3)
        self.assertTrue(r["interrompido"])
        self.assertEqual(core.contar_sorteios("megasena"), 1)
        self.assertEqual(r["pendentes"], 9)

    def test_base_historica_copiada_sem_sobrescrever(self):
        self.gravar("megasena", 1, [1,2,3,4,5,6])
        seed = Path(self.db)
        original = seed.read_bytes()
        destino = Path(self.tmp.name) / "data" / "loterias.db"
        with patch.object(core, "DEFAULT_DB_PATH", destino), patch.object(core, "LEGACY_DB_PATH", seed), \
             patch.object(core, "DB_PATH", str(destino)):
            core.inicializar_banco()
            self.assertEqual(core.contar_sorteios("megasena"), 1)
            self.gravar("megasena", 2, [1,2,3,4,5,7])
            core.inicializar_banco()
            self.assertEqual(core.contar_sorteios("megasena"), 2)
        self.assertEqual(seed.read_bytes(), original)
        outro = Path(self.tmp.name) / "personalizado.db"
        with patch.object(core, "DEFAULT_DB_PATH", destino), patch.object(core, "LEGACY_DB_PATH", seed), \
             patch.object(core, "DB_PATH", str(outro)):
            core.inicializar_banco()
            self.assertEqual(core.contar_sorteios("megasena"), 0)

    def test_datas_sem_dependencias_externas(self):
        self.assertEqual(core.parse_data("31/12/2026").weekday(), 3)
        self.assertEqual(core.parse_data("2026-12-31").day, 31)
        self.assertIsNone(core.parse_data("31/02/2026"))


if __name__ == "__main__":
    unittest.main()
