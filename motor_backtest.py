"""Backtest walk-forward por concurso, sem acesso ao banco ou à rede.

As regras são declaradas antes da execução. Resultados são descritivos e
não constituem um teste confirmatório de estratégias escolhidas a posteriori.
"""
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime
from hashlib import sha256
import json
import random

from config_loterias import LOTERIAS
from motor_estatistico import (amostra_ponderada_sem_reposicao, pesos_estrategia,
                               probabilidade_hipergeometrica)
from motor_filtros import compilar_filtro
from validacao_sorteios import data_valida

MODALIDADES_BACKTEST = frozenset(LOTERIAS) - {"supersete"}
MAX_CONCURSOS = 250
MAX_JANELA = 500
MAX_JOGOS = 10
MAX_TENTATIVAS = 120  # por método e concurso
MAX_TENTATIVAS_TOTAL = 30_000
MAX_NUM_CONCURSO = 2**31 - 1
VERSAO = "walk-forward-v1"
METODOS = {
    "aleatorio": "Aleatório sem filtro",
    "aleatorio_filtrado": "Aleatório com perfil",
    "quentes": "Frequência (quentes)",
    "atrasados": "Atraso",
    "equilibrado": "Equilibrado",
}


@dataclass(frozen=True)
class Parametros:
    modalidade: str
    inicio: int
    fim: int
    janela: int
    dezenas: int
    jogos: int
    meta: int
    semente: int
    somente_api: bool
    sorteio_referencia: int


@dataclass(frozen=True)
class Registro:
    concurso: int
    sorteio: int
    data: str
    numeros: tuple
    origem: str


def _inteiro(v, campo, minimo, maximo):
    if type(v) is not int or not minimo <= v <= maximo:
        raise ValueError(f"{campo}: informe inteiro entre {minimo} e {maximo}.")
    return v


def parametros_backtest(modalidade, inicio, fim, janela, dezenas, jogos, meta,
                        semente=42, somente_api=True, sorteio_referencia=1):
    if modalidade not in MODALIDADES_BACKTEST:
        raise ValueError("A modalidade necessita de um modelo por coluna.")
    cfg = LOTERIAS[modalidade]
    _inteiro(inicio, "Concurso inicial", 1, MAX_NUM_CONCURSO)
    _inteiro(fim, "Concurso final", inicio, MAX_NUM_CONCURSO)
    if fim-inicio+1 > MAX_CONCURSOS:
        raise ValueError(f"Selecione até {MAX_CONCURSOS} concursos de avaliação por execução.")
    _inteiro(janela, "Janela de treino", 1, MAX_JANELA)
    _inteiro(dezenas, "Dezenas por jogo", cfg["aposta_min"], cfg["aposta_max"])
    _inteiro(jogos, "Jogos por estratégia", 1, MAX_JOGOS)
    _inteiro(meta, "Meta de acertos", 1, min(dezenas, cfg["qtd_dezenas_sorteio"]))
    _inteiro(semente, "Semente", 0, 2**32-1)
    _inteiro(sorteio_referencia, "Sorteio de referência", 1, 2 if modalidade == "duplasena" else 1)
    if type(somente_api) is not bool:
        raise ValueError("Origem dos resultados inválida.")
    return Parametros(modalidade, inicio, fim, janela, dezenas, jogos, meta,
                      semente, somente_api, sorteio_referencia)


def _hash(obj):
    return sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode("utf-8")).hexdigest()


def preparar_snapshot(p, registros):
    """Valida e agrupa um único retrato dos dados, sem completar lacunas."""
    cfg = LOTERIAS[p.modalidade]
    minimo, maximo = cfg.get("min_numero", 1), cfg["max_numero"]
    K = cfg["qtd_dezenas_sorteio"]
    quantidade = 2 if p.modalidade == "duplasena" else 1
    primeiro = max(1, p.inicio-p.janela)
    grupos = defaultdict(dict)
    for r in registros:
        if type(r.concurso) is not int:
            raise ValueError("Identificador de concurso inválido no histórico.")
        if not primeiro <= r.concurso <= p.fim:
            continue
        try:
            ns = tuple(r.numeros)
            if (type(r.sorteio) is not int or not 1 <= r.sorteio <= quantidade
                    or r.sorteio in grupos[r.concurso] or len(ns) != K
                    or any(type(n) is not int or not minimo <= n <= maximo for n in ns)
                    or len(set(ns)) != K or not isinstance(r.origem, str) or not r.origem):
                raise ValueError
            registro = Registro(r.concurso, r.sorteio, data_valida(r.data), tuple(sorted(ns)), r.origem)
        except (ValueError, TypeError) as exc:
            raise ValueError(f"Registro inválido ou duplicado no concurso {r.concurso}; revise a sincronização.") from exc
        grupos[r.concurso][r.sorteio] = registro
    elegiveis = {}
    data_anterior = None
    qualidade = {"ausentes": 0, "incompletos": 0, "nao_confirmados": 0,
                 "completos": 0, "elegiveis": 0}
    for c in range(primeiro, p.fim+1):
        if c not in grupos:
            qualidade["ausentes"] += 1
            continue
        linhas = tuple(grupos[c][i] for i in sorted(grupos[c]))
        if len(linhas) != quantidade:
            qualidade["incompletos"] += 1
            continue
        if len({r.data for r in linhas}) != 1:
            raise ValueError(f"Datas divergentes entre os sorteios do concurso {c}.")
        data_atual = datetime.strptime(linhas[0].data, "%d/%m/%Y").date()
        if data_anterior is not None and data_atual < data_anterior:
            raise ValueError(f"Data fora de ordem cronológica no concurso {c}; revise a sincronização.")
        data_anterior = data_atual
        qualidade["completos"] += 1
        confirmado = all(r.origem == "api" for r in linhas)
        if not confirmado:
            qualidade["nao_confirmados"] += 1
        if confirmado or not p.somente_api:
            elegiveis[c] = linhas
            qualidade["elegiveis"] += 1
    # Inclui também registros parciais e não confirmados do recorte.
    assinatura = _hash([asdict(grupos[c][s]) for c in sorted(grupos) for s in sorted(grupos[c])])
    return elegiveis, qualidade, assinatura


def _estatisticas_treino(treino, pool):
    freq, ultima = Counter(), {}
    i = 0
    for concurso in treino:
        for r in concurso:
            freq.update(r.numeros)
            for n in r.numeros:
                ultima[n] = i
            i += 1
    atraso = {n: i-1-ultima[n] if n in ultima else i for n in pool}
    return freq, atraso


def _perfil_temporal(definicao, anterior):
    """Repetidas usa exclusivamente o último concurso da janela de treino.

    As dezenas armazenadas na referência estática do perfil são ignoradas
    aqui, pois poderiam pertencer ao futuro do concurso avaliado.
    """
    if "op" in definicao:
        return {"op": definicao["op"],
                "regras": [_perfil_temporal(r, anterior) for r in definicao["regras"]]}
    if definicao["tipo"] == "repetidas":
        return {**definicao, "numeros": list(anterior)}
    return dict(definicao)


def _rng(p, concurso, metodo):
    # Independente do conteúdo do snapshot, da ordem dos métodos e do RNG global.
    seed = int(sha256(f"{VERSAO}|{p.semente}|{p.modalidade}|{concurso}|{metodo}".encode()).hexdigest(), 16)
    return random.Random(seed)


def _gerar_portfolio(pool, pesos, k, quantidade, rng, filtro):
    jogos = set()
    ordenados = []
    for tentativa in range(1, MAX_TENTATIVAS+1):
        jogo = tuple(sorted(amostra_ponderada_sem_reposicao(pool, pesos, k, rng)))
        if jogo in jogos or filtro is not None and not filtro(jogo):
            continue
        jogos.add(jogo)
        ordenados.append(jogo)
        if len(ordenados) == quantidade:
            return tuple(ordenados), tentativa
    return tuple(ordenados), MAX_TENTATIVAS


def _gerar_metodos(p, concurso, treino, pool, definicao, metodos):
    """Não recebe os resultados do concurso-alvo, nem resultados posteriores."""
    freq, atraso = _estatisticas_treino(treino, pool)
    filtro = None
    if definicao is not None:
        anterior = treino[-1][p.sorteio_referencia-1].numeros
        filtro = compilar_filtro(p.modalidade, _perfil_temporal(definicao, anterior))
    portfolios, tentativas = {}, 0
    for m in metodos:
        pesos = pesos_estrategia(pool, freq, atraso, "aleatorio" if m == "aleatorio_filtrado" else m)
        jogos, t = _gerar_portfolio(pool, pesos, p.dezenas, p.jogos, _rng(p, concurso, m),
                                   None if m == "aleatorio" else filtro)
        portfolios[m] = jogos
        tentativas += t
    return portfolios, tentativas


def executar_backtest(p, registros, filtro=None):
    """Avalia portfolios de igual tamanho nos mesmos concursos elegíveis.

    Cada concurso gera todos os jogos ANTES de consultar seus sorteios para
    pontuação. Na Dupla-Sena o mesmo portfolio vale para ambos. A falha
    de geração em qualquer método exclui o concurso de todos os métodos.
    """
    p = parametros_backtest(**asdict(p))
    cfg = LOTERIAS[p.modalidade]
    pool = tuple(range(cfg.get("min_numero", 1), cfg["max_numero"]+1))
    K, N = cfg["qtd_dezenas_sorteio"], len(pool)
    if filtro is not None:
        if filtro.modalidade != p.modalidade:
            raise ValueError("Perfil não pertence à modalidade.")
        definicao = compilar_filtro(p.modalidade, filtro.definicao).definicao
    else:
        definicao = None
    metodos = ["aleatorio"] + (["aleatorio_filtrado"] if filtro is not None else []) + [
        "quentes", "atrasados", "equilibrado"]
    dados, qualidade, assinatura = preparar_snapshot(p, registros)
    descartes = {"alvo_indisponivel": 0, "treino_insuficiente": 0,
                 "geracao_incompleta": 0, "limite_execucao": 0}
    falhas_metodos = Counter()
    avaliacoes, usados = [], set()
    tentativas = 0
    distribuicoes = {m: Counter() for m in metodos}
    metas = Counter()
    soma_maximos = Counter()
    for c in range(p.inicio, p.fim+1):
        if c not in dados:
            descartes["alvo_indisponivel"] += 1
            continue
        ids = range(c-p.janela, c)
        if c-p.janela < 1 or any(i not in dados for i in ids):
            descartes["treino_insuficiente"] += 1
            continue
        # Nunca inicia uma rodada que poderia exceder o orçamento.
        if tentativas + len(metodos)*MAX_TENTATIVAS > MAX_TENTATIVAS_TOTAL:
            descartes["limite_execucao"] += 1
            continue
        treino = tuple(dados[i] for i in ids)
        portfolios, t = _gerar_metodos(p, c, treino, pool, definicao, metodos)
        tentativas += t
        falhas = [m for m in metodos if len(portfolios[m]) != p.jogos]
        if falhas:
            falhas_metodos.update(falhas)
            descartes["geracao_incompleta"] += 1
            continue
        # Somente agora o alvo é utilizado para pontuação.
        alvo = dados[c]
        detalhe = {"concurso": c, "data": alvo[0].data, "treino_inicio": c-p.janela,
                   "treino_fim": c-1, "resultados": [r.numeros for r in alvo], "metodos": {}}
        for m in metodos:
            jogos = portfolios[m]
            acertos = tuple(tuple(len(set(j).intersection(r.numeros)) for j in jogos) for r in alvo)
            for pontos in acertos:
                distribuicoes[m].update(pontos)
                maior = max(pontos)
                soma_maximos[m] += maior
                metas[m] += maior >= p.meta
            detalhe["metodos"][m] = {"jogos": jogos, "acertos": acertos,
                                     "media": sum(map(sum, acertos))/(len(alvo)*p.jogos)}
        avaliacoes.append(detalhe)
        usados.update(ids)
        usados.add(c)

    n_concursos = len(avaliacoes)
    n_sorteios = n_concursos*(2 if p.modalidade == "duplasena" else 1)
    n_comparacoes = n_sorteios*p.jogos
    teorica = {a: probabilidade_hipergeometrica(N, K, p.dezenas, a)
               for a in range(min(K, p.dezenas)+1)}
    media_teorica = K*p.dezenas/N
    meta_teorica = sum(v for a,v in teorica.items() if a >= p.meta)
    resumo = {}
    for m in metodos:
        dist = distribuicoes[m]
        media = sum(a*q for a,q in dist.items())/n_comparacoes if n_comparacoes else None
        jogos_meta = sum(q for a,q in dist.items() if a >= p.meta)
        resumo[m] = {"nome": METODOS[m], "media": media,
                     "dist": {a: dist[a] for a in teorica},
                     "jogos_meta": jogos_meta, "sorteios_meta": metas[m],
                     "media_maximo": soma_maximos[m]/n_sorteios if n_sorteios else None,
                     "delta_teorico": media-media_teorica if media is not None else None}
    for r in resumo.values():
        r["delta_aleatorio"] = r["media"]-resumo["aleatorio"]["media"] if n_comparacoes else None
    legados = sum(any(r.origem != "api" for r in dados[c]) for c in usados)
    return {"versao": VERSAO, "parametros": asdict(p), "assinatura_dados": assinatura,
            "assinatura_experimento": _hash({"versao": VERSAO, "parametros": asdict(p),
                                            "dados": assinatura, "perfil": definicao}),
            "qualidade": qualidade, "descartes": descartes, "falhas_metodos": dict(falhas_metodos),
            "tentativas": tentativas, "concursos_avaliados": n_concursos,
            "sorteios_avaliados": n_sorteios, "comparacoes_por_metodo": n_comparacoes,
            "concursos_legados_utilizados": legados,
            "metodos": resumo, "teorica": teorica, "media_teorica": media_teorica,
            "meta_teorica": meta_teorica, "avaliacoes": avaliacoes}
