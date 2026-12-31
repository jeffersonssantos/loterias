import unittest
from itertools import combinations
from unittest.mock import patch

import loterias_core as core
from motor_filtros import compilar_filtro, diagnosticar, limites_grade
from motor_combinatorio import parametros_modalidade, filtrar_matriz, fechar_reduzido


def regra(tipo, minimo=0, maximo=6, **extras):
    return dict(tipo=tipo, minimo=minimo, maximo=maximo, **extras)


def grupo(op, *regras):
    return {"op": op, "regras": list(regras)}


class FiltrosTest(unittest.TestCase):
    def test_logica_e_explicacao(self):
        f = compilar_filtro("megasena", grupo("AND",
            {"tipo": "fixas", "numeros": [1]},
            grupo("OR", regra("pares", 3, 3), regra("soma", 30, 30)),
            grupo("NOT", {"tipo": "fixas", "numeros": [60]})))
        self.assertTrue(f([1, 2, 3, 4, 5, 6]))
        self.assertTrue(f([1, 2, 3, 5, 7, 12]))
        self.assertFalse(f([1, 2, 3, 4, 5, 60]))
        self.assertEqual(len(f.explicar([1, 2, 3, 4, 5, 60])), 1)
        self.assertIn("NOT", f.explicar([1, 2, 3, 4, 5, 60])[0])
        self.assertEqual(f.explicar([1, 2, 3, 4, 5, 6]), [])

    def test_regras_numericas_e_grupos(self):
        jogo = [1, 2, 3, 4, 8, 12]
        for tipo, valor, extras in [
            ("pares", 4, {}), ("impares", 2, {}), ("soma", 30, {}),
            ("primos", 2, {}), ("fibonacci", 4, {}), ("sequencia", 4, {}),
            ("salto_min", 1, {}), ("salto_max", 4, {}), ("amplitude", 11, {}),
            ("multiplos", 2, {"indice": 3}),
            ("grupo", 2, {"numeros": [1, 8, 60]}),
            ("repetidas", 3, {"numeros": [1, 2, 3, 40, 50, 60]}),
            ("linha", 4, {"indice": 1}), ("coluna", 2, {"indice": 2}),
            ("quadrante", 4, {"indice": 1}),
            ("moldura", 5, {}), ("centro", 1, {}),
        ]:
            with self.subTest(tipo=tipo):
                self.assertTrue(compilar_filtro("megasena", regra(tipo, valor, valor, **extras))(jogo))
                self.assertFalse(compilar_filtro("megasena", regra(tipo, valor+1, valor+1, **extras))(jogo))
        self.assertEqual(limites_grade("lotofacil"), (5, 5))
        self.assertTrue(compilar_filtro("lotomania", {"tipo": "fixas", "numeros": [0]})(list(range(50))))
        self.assertTrue(compilar_filtro("lotomania", regra("fibonacci", 9, 9))(list(range(50))))

    def test_validacao_estrita(self):
        invalidas = [
            {}, {"tipo": "desconhecido"}, regra("pares", 1, 0),
            regra("pares", True, 2), regra("pares", 0, 99),
            regra("linha", indice=999), regra("multiplos", indice=1),
            {"tipo": "fixas", "numeros": [1, 1]}, {"tipo": "excluidas", "numeros": [0]},
            {"tipo": "fixas", "numeros":[]}, regra("pares", outro=1),
            grupo("NOT", regra("pares"), regra("impares")), grupo("AND"),
            grupo("OR", *(regra("pares") for _ in range(33))),
        ]
        fundo = regra("pares")
        for _ in range(5):
            fundo = grupo("AND", fundo)
        invalidas.append(fundo)
        for definicao in invalidas:
            with self.subTest(definicao=definicao), self.assertRaises(ValueError):
                compilar_filtro("megasena", definicao)
        with self.assertRaises(ValueError):
            compilar_filtro("supersete", regra("pares"))
        f = compilar_filtro("megasena", regra("pares"))
        for jogo in ([1,2], [1,2,3,4,5,5], [0,1,2,3,4,5]):
            with self.assertRaises(ValueError):
                f(jogo)

    def test_diagnostico_provas_e_enum(self):
        pool = list(range(1,8))
        f = compilar_filtro("megasena", {"tipo":"fixas","numeros":[1]})
        self.assertEqual(diagnosticar(f, 6, pool), {"total":7,"aprovados":6,"metodo":"enumeração exata","situacao":"compativel"})
        f = compilar_filtro("megasena", grupo("AND", regra("pares", 0, 1), regra("pares", 3, 4)))
        self.assertEqual(diagnosticar(f, 6)["situacao"], "incompativel")
        f = compilar_filtro("megasena", grupo("AND", {"tipo":"fixas","numeros":[1]}, {"tipo":"excluidas","numeros":[1]}))
        self.assertEqual(diagnosticar(f, 6)["aprovados"], 0)
        f = compilar_filtro("megasena", grupo("OR", regra("pares", 0, 0), regra("pares", 1, 6)))
        self.assertEqual(diagnosticar(f, 6, pool)["aprovados"], 7)
        f = compilar_filtro("megasena", grupo("NOT", regra("pares", 0, 6)))
        self.assertEqual(diagnosticar(f, 6)["aprovados"], 0)
        f = compilar_filtro("megasena", regra("pares", 3, 3))
        self.assertEqual(diagnosticar(f, 6)["situacao"], "indeterminado")
        self.assertIsNone(diagnosticar(f, 6)["aprovados"])

    def test_geradores_respeitam_filtro_e_limite(self):
        f = compilar_filtro("megasena", {"tipo":"fixas","numeros":[1]})
        candidatos = [[2,3,4,5,6,7], [1,2,3,4,5,6], [1,2,3,4,5,7]]
        for gerador, alvo, kwargs in [
            (core.gerar_jogos, "loterias_core.random.sample", {}),
            (core.gerar_jogos_estatistico, "loterias_core._amostra_ponderada_sem_reposicao", {"estrategia":"aleatorio"}),
        ]:
            with self.subTest(gerador=gerador.__name__), patch(alvo, side_effect=candidatos):
                r = gerador("megasena", 3, 6, max_tentativas=3, filtro=f, **kwargs)
                self.assertEqual(len(r["jogos"]), 2)
                self.assertTrue(all(f(j["numeros"]) for j in r["jogos"]))
                self.assertEqual(r["rejeitados_perfil"], 1)
                self.assertIsNotNone(r["aviso"])

    def test_cobertura_mantem_cenarios_mesmo_sem_bilhetes(self):
        p = parametros_modalidade("megasena", range(1,8), 6, 6, 6)
        original = list(combinations(range(1,8),6))
        f = compilar_filtro("megasena", {"tipo":"fixas","numeros":[1]})
        r = filtrar_matriz(p, original, f)
        self.assertEqual(r["cobertura_antes"]["cobertos"], 7)
        self.assertEqual(r["cobertura"]["cobertos"], 6)
        self.assertEqual(r["cobertura"]["total_cenarios"], 7)
        self.assertFalse(r["cobertura"]["completo"])
        self.assertEqual(len(original), 7)
        self.assertEqual(r["bilhetes_excluidos"], 1)
        self.assertEqual(sum(r["motivos_exclusao"].values()), 1)
        reduzido = fechar_reduzido(p, 7, filtro=f)
        self.assertEqual(reduzido["candidatos_aprovados"], 6)
        self.assertEqual(reduzido["cobertura"]["cobertos"], 6)
        f = compilar_filtro("megasena", {"tipo":"fixas","numeros":[60]})
        r = filtrar_matriz(p, original, f)
        self.assertEqual(r["jogos"], ())
        self.assertEqual(r["cobertura"]["percentual"], 0)
        self.assertFalse(r["cobertura"]["completo"])
        self.assertEqual(fechar_reduzido(p, 7, filtro=f)["cobertura"]["cobertos"], 0)


if __name__ == "__main__":
    unittest.main()
