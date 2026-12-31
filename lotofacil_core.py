# lotofacil_core.py
import pandas as pd
from collections import Counter
from itertools import combinations

FILE_PATH = "Lotofácil_combinaçoes.xlsx"


def carregar_dados(caminho: str = FILE_PATH):
    return pd.read_excel(caminho, sheet_name=None)


def iterar_sorteios(dados):
    """
    Gera (concurso, data, lista_de_15_bolas) para cada linha válida
    em todas as planilhas.
    """
    for sheet_name, df in dados.items():
        col_bolas = [f"Bola{i}" for i in range(1, 16)]
        col_bolas = [c for c in col_bolas if c in df.columns]
        if not col_bolas:
            continue

        for _, row in df.iterrows():
            try:
                bolas = [int(row[c]) for c in col_bolas]
            except (ValueError, TypeError):
                continue
            if len(bolas) != 15:
                continue

            concurso_raw = row.get("Concurso", None)

            # normaliza concurso (1.0 -> "1")
            if pd.isna(concurso_raw):
                concurso = ""
            else:
                try:
                    concurso = str(int(float(concurso_raw)))
                except Exception:
                    concurso = str(concurso_raw).strip()

            data_sorteio = row.get("Data Sorteio", row.get("Data", ""))

            # ⚠️ ESTE yield PRECISA ESTAR AQUI DENTRO
            yield concurso, data_sorteio, bolas


# ========= CONFERÊNCIA DE JOGOS =========

def comparar_acertos(numeros_escolhidos, sorteados):
    return len(set(numeros_escolhidos).intersection(sorteados))


def buscar_acertos(dados, numeros_escolhidos):
    """
    Retorna dict: {11: [resultados], 12: [...], ..., 15: [...]}
    Cada resultado: {concurso, data, bolas, acertos}
    """
    resultados = {15: [], 14: [], 13: [], 12: [], 11: []}

    for concurso, data_sorteio, bolas in iterar_sorteios(dados):
        acertos = comparar_acertos(numeros_escolhidos, bolas)
        if acertos >= 11:
            resultados[acertos].append({
                "concurso": concurso,
                "data": data_sorteio,
                "bolas": sorted(bolas),
                "acertos": acertos,
            })
    return resultados


# ========= ANÁLISES ESTATÍSTICAS =========

def analise_frequencia_numeros(dados):
    cont = Counter()
    for _, _, bolas in iterar_sorteios(dados):
        cont.update(bolas)
    return cont


def analise_sequencias(dados):
    """
    Analisa a MAIOR sequência consecutiva de cada concurso.
    Retorna:
      - dist: Counter {tamanho_maior_seq -> qtd_concursos}
      - draws: total de concursos
      - with_run3: concursos com sequência >=3
    """
    dist = Counter()
    draws = 0
    with_run3 = 0

    for _, _, bolas in iterar_sorteios(dados):
        draws += 1
        b = sorted(bolas)
        max_run = 1
        current = 1
        for i in range(1, len(b)):
            if b[i] == b[i - 1] + 1:
                current += 1
                if current > max_run:
                    max_run = current
            else:
                current = 1
        dist[max_run] += 1
        if max_run >= 3:
            with_run3 += 1

    return {"dist": dist, "draws": draws, "with_run3": with_run3}


def analise_dias_semana(dados):
    """
    Conta quantos concursos ocorreram em cada dia da semana.
    Usa Data Sorteio (dd/mm/aaaa).
    """
    dias = Counter()
    mapa = {
        0: "Segunda-feira",
        1: "Terça-feira",
        2: "Quarta-feira",
        3: "Quinta-feira",
        4: "Sexta-feira",
        5: "Sábado",
        6: "Domingo",
    }

    for _, data_sorteio, _ in iterar_sorteios(dados):
        dt = pd.to_datetime(str(data_sorteio), dayfirst=True, errors="coerce")
        if pd.isna(dt):
            continue
        dias[mapa[dt.weekday()]] += 1

    return dias


def analise_combinacoes_repetidas(dados):
    """
    Verifica:
      - combinações de 15 números (conjunto completo) repetidas entre concursos
      - grupos de concursos que compartilham uma MESMA combinação de 14 números

    Retorna:
      {
        "repetidas15": [
           {"numeros": [...15...],
            "concursos": [{"concurso": .., "data": ..}, ...]},
           ...
        ],
        "repetidas14": [
           {"numeros": [...14...],
            "concursos": [{"concurso": .., "data": ..}, ...]},
           ...
        ]
      }
    """
    # Montar lista de sorteios, removendo sorteios duplicados na origem
    draws = []
    vistos_draw = set()  # chave única: (concurso, data, bolas)

    for concurso, data, bolas in iterar_sorteios(dados):
        bolas_sorted = tuple(sorted(bolas))
        key = (str(concurso), str(data), bolas_sorted)
        if key in vistos_draw:
            continue
        vistos_draw.add(key)

        draws.append({
            "concurso": str(concurso),
            "data": data,
            "bolas": bolas_sorted
        })

    # 1) combinações 15/15 repetidas
    mapa15 = {}
    for d in draws:
        mapa15.setdefault(d["bolas"], []).append(d)

    repetidas15 = []
    for numeros, lista in mapa15.items():
        # dedup por (concurso, data)
        vistos = set()
        unicos = []
        for x in lista:
            k = (x["concurso"], str(x["data"]))
            if k not in vistos:
                vistos.add(k)
                unicos.append(x)

        if len(unicos) > 1:
            repetidas15.append({
                "numeros": list(numeros),
                "concursos": [{"concurso": x["concurso"], "data": x["data"]} for x in unicos],
            })

    # 2) combinações de 14 números repetidas
    subset_map = {}
    for d in draws:
        bolas = d["bolas"]
        for subset in combinations(bolas, 14):
            subset_map.setdefault(subset, []).append(d)

    repetidas14 = []
    for numeros14, lista in subset_map.items():
        vistos = set()
        unicos = []
        for x in lista:
            k = (x["concurso"], str(x["data"]))
            if k not in vistos:
                vistos.add(k)
                unicos.append(x)

        if len(unicos) > 1:
            repetidas14.append({
                "numeros": list(numeros14),
                "concursos": [{"concurso": x["concurso"], "data": x["data"]} for x in unicos],
            })

    return {"repetidas15": repetidas15, "repetidas14": repetidas14}
