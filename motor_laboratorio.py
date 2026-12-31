"""Experimentos auditáveis; nenhum acesso a banco, rede ou estado global."""
from collections import Counter
from dataclasses import asdict, replace
from itertools import combinations
from math import comb
from hashlib import sha256
import json
import random

from config_loterias import LOTERIAS
from motor_backtest import executar_backtest, preparar_snapshot, parametros_backtest
from motor_estatistico import teste_uniformidade_sem_reposicao
from motor_monte_carlo import _urna, _validar_matriz, simular_matrizes

VERSAO = "laboratorio-v1"
MAX_CENARIOS_EXATOS = 500_000
MAX_INTERSECOES_EXATAS = 4_000_000


def _hash(obj):
    return sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class LimiteExato(ValueError):
    """A resposta exata exigiria trabalho acima do orçamento."""


def _comb(n, k):
    return comb(n, k) if 0 <= k <= n else 0


def distribuicao_exata(N, K, jogos):
    """Contagem inteira do maior acerto, projetando sorteios na união dos jogos.

    Os jogos devem ser conjuntos homogêneos, distintos e validados previamente.
    Cada subconjunto de tamanho s da união recebe peso C(N-U,K-s).
    """
    k = len(jogos[0])
    dist = {i: 0 for i in range(min(k, K)+1)}
    total = comb(N, K)
    if len(jogos) == 1:
        for i in dist:
            dist[i] = _comb(k, i)*_comb(N-k, K-i)
        return dist, total, len(dist)
    uniao = sorted(set().union(*map(set, jogos)))
    U = len(uniao)
    tamanhos = range(max(0, K-N+U), min(K, U)+1)
    cenarios = sum(comb(U, s) for s in tamanhos)
    if cenarios > MAX_CENARIOS_EXATOS or cenarios*len(jogos) > MAX_INTERSECOES_EXATAS:
        raise LimiteExato("Enumeração exata excede o limite; use o modo automático ou Monte Carlo.")
    pos = {n: 1 << i for i, n in enumerate(uniao)}
    ms = [sum(pos[n] for n in j) for j in jogos]
    bits = tuple(pos.values())
    for s in tamanhos:
        peso = comb(N-U, K-s)
        for subset in combinations(bits, s):
            alvo = sum(subset)
            dist[max((alvo & m).bit_count() for m in ms)] += peso
    if sum(dist.values()) != total:
        raise RuntimeError("Contagem combinatória inconsistente.")
    return dist, total, cenarios


def probabilidade_matriz(modalidade, jogos, meta, modo="auto", sorteios=10000, semente=42):
    cfg, pool = _urna(modalidade)
    matriz = _validar_matriz(cfg, jogos)
    K = cfg["qtd_dezenas_sorteio"]
    if type(meta) is not int or not 1 <= meta <= min(K, len(matriz[0])):
        raise ValueError("Meta de acertos inválida.")
    if modo not in ("auto", "exato", "simulado"):
        raise ValueError("Modo inválido.")
    if type(sorteios) is not int or not 1000 <= sorteios <= 100000 or type(semente) is not int or not 0 <= semente <= 2**32-1:
        raise ValueError("Sorteios (1.000–100.000) ou semente inválidos.")
    parametros = dict(modalidade=modalidade, matriz=matriz, meta=meta, modo=modo,
                      sorteios=sorteios, semente=semente)
    r = {"versao": VERSAO, "parametros": parametros, "assinatura": _hash(parametros)}
    motivo = None
    if modo != "simulado":
        try:
            dist, total, cenarios = distribuicao_exata(len(pool), K, matriz)
            favoraveis = sum(v for i,v in dist.items() if i >= meta)
            r.update(metodo="exato", numerador=favoraveis, denominador=total,
                     cenarios=cenarios, probabilidade=favoraveis/total,
                     distribuicao={i: v/total for i,v in dist.items()}, contagens=dist, ic95=None)
        except LimiteExato as exc:
            if modo == "exato":
                raise
            motivo = str(exc)
    if "metodo" not in r:
        mc = simular_matrizes(modalidade, matriz, sorteios=sorteios, meta=meta, semente=semente)
        a = mc["resumo"]["A"]
        r.update(metodo="simulado", numerador=a["sorteios_meta"], denominador=sorteios,
                 distribuicao={i: v/sorteios for i,v in a["dist_maximo"].items()},
                 contagens=a["dist_maximo"], probabilidade=a["probabilidade_meta"],
                 ic95=a["ic95"], motivo=motivo)
    if modalidade == "duplasena":
        p = r["probabilidade"]
        r["probabilidade_concurso_independente"] = p*(2-p)
        if r["ic95"] is not None:
            r["ic95_concurso_independente"] = [x*(2-x) for x in r["ic95"]]
    return r


def _holm(p):
    """Ajuste step-down de Holm, válido também sob dependência entre testes."""
    ajustados = {}
    anterior = 0
    for i, (nome, valor) in enumerate(sorted(p.items(), key=lambda x: x[1])):
        anterior = max(anterior, min(1.0, (len(p)-i)*valor))
        ajustados[nome] = anterior
    return ajustados


def diagnostico_temporal(p, registros, janela=30, replicas=999, semente=42):
    p = parametros_backtest(**asdict(p))
    if type(janela) is not int or not 2 <= janela <= 100:
        raise ValueError("Janela descritiva: informe entre 2 e 100 concursos.")
    if type(replicas) is not int or not 99 <= replicas <= 1999:
        raise ValueError("Réplicas: informe entre 99 e 1999.")
    if type(semente) is not int or not 0 <= semente <= 2**32-1:
        raise ValueError("Semente inválida.")
    dados, _, assinatura = preparar_snapshot(p, registros)
    cfg = LOTERIAS[p.modalidade]
    pool = range(cfg.get("min_numero", 1), cfg["max_numero"]+1)
    N, K = len(pool), cfg["qtd_dezenas_sorteio"]
    # Mesmo número de sorteio em concursos adjacentes; jamais cruza lacunas.
    ids = [c for c in range(p.inicio, p.fim+1) if c in dados]
    obs = [len(set(a.numeros)&set(b.numeros)) for c in ids
           if c > p.inicio and c-1 in dados for a,b in zip(dados[c-1], dados[c])]
    n = len(obs)
    pesos = [_comb(K,i)*_comb(N-K,K-i) for i in range(K+1)]
    den = comb(N,K)
    probs = [v/den for v in pesos]
    esperado = K*K/N
    hist = Counter(obs)
    testes = {}
    if n:
        # Sob H0 uniforme iid, as interseções de arestas adjacentes de uma
        # cadeia são iid: condicionando no sorteio compartilhado, a lei
        # hipergeométrica não depende de quais dezenas ele contém.
        def estat(xs):
            h = Counter(xs)
            return {"media": abs(sum(xs)*N-n*K*K),
                    "distribuicao": sum((h[i]-n*q)**2/(n*q) for i,q in enumerate(probs) if q)}
        observado = estat(obs)
        rng = random.Random(semente)
        extremos = Counter()
        for _ in range(replicas):
            sim = estat(rng.choices(range(K+1), weights=pesos, k=n))
            extremos.update(k for k in observado if sim[k] >= observado[k]-1e-12)
        pv = {k: (1+extremos[k])/(replicas+1) for k in observado}
        ajustes = _holm(pv)
        testes = {k: {"estatistica": observado[k], "p": pv[k], "p_holm": ajustes[k]} for k in pv}
    janelas = []
    # Janelas móveis com passo de aproximadamente meia janela; somente completas.
    for inicio in range(p.inicio, p.fim-janela+2, max(1, janela//2)):
        fim = inicio+janela-1
        cs = [c for c in range(inicio, fim+1) if c in dados]
        if len(cs) != janela:
            janelas.append(dict(inicio=inicio, fim=fim, completos=len(cs), uniformidade=None))
            continue
        freq = Counter(x for c in cs for r in dados[c] for x in r.numeros)
        total = sum(len(dados[c]) for c in cs)
        uni = teste_uniformidade_sem_reposicao([freq[x] for x in pool], total, K)
        janelas.append(dict(inicio=inicio, fim=fim, completos=len(cs), uniformidade=uni))
    parametros = {"backtest": asdict(p), "janela": janela, "replicas": replicas, "semente": semente}
    return dict(versao=VERSAO, parametros=parametros, assinatura_dados=assinatura,
                assinatura=_hash([VERSAO,parametros,assinatura]), concursos=len(ids), pares=n,
                media=sum(obs)/n if n else None, esperado=esperado, testes=testes,
                distribuicao=[dict(acertos=i, observado=hist[i], esperado=n*q) for i,q in enumerate(probs)],
                janelas=janelas)


def _intervalo_blocos(detalhes, metodo, semente, replicas=999):
    """Bootstrap exploratório de blocos não sobrepostos dentro de sequências contíguas."""
    blocos = []
    atual = []
    anterior = None
    for d in detalhes:
        c = d["concurso"]
        if atual and (c != anterior+1 or len(atual) == 5):
            blocos.append(atual)
            atual = []
        atual.append(d["metodos"][metodo]["media"]-d["metodos"]["aleatorio"]["media"])
        anterior = c
    if atual:
        blocos.append(atual)
    if len(detalhes) < 30 or len(blocos) < 6:
        return None
    # Blocos finais curtos são reamostrados com seu denominador real.
    resumo = [(sum(b),len(b)) for b in blocos]
    rng = random.Random(semente)
    valores = []
    for _ in range(replicas):
        amostra = rng.choices(resumo,k=len(resumo))
        valores.append(sum(x for x,n in amostra)/sum(n for x,n in amostra))
    valores.sort()
    return [valores[int(.025*(replicas-1))], valores[int(.975*(replicas-1))]]


def laboratorio_estrategias(p, registros, corte, filtro=None):
    """Seleciona na validação e congela a escolha antes de avaliar o teste."""
    p = parametros_backtest(**asdict(p))
    if type(corte) is not int or not p.inicio <= corte < p.fim:
        raise ValueError("O corte deve separar dois períodos cronológicos não vazios.")
    registros = tuple(registros)
    validacao = executar_backtest(replace(p, fim=corte), registros, filtro)
    if not validacao["concursos_avaliados"] or validacao["descartes"]["limite_execucao"]:
        raise ValueError("Validação sem concursos suficientes ou orçamento excedido.")
    # Critério fixo: média de acertos por bilhete; empate favorece referência,
    # depois identificador em ordem alfabética. Nenhum resultado do teste é usado.
    escolhido = min(validacao["metodos"], key=lambda m: (-validacao["metodos"][m]["media"], m != "aleatorio", m))
    teste = executar_backtest(replace(p,inicio=corte+1), registros, filtro)
    if not teste["concursos_avaliados"] or teste["descartes"]["limite_execucao"]:
        raise ValueError("Teste sem concursos suficientes ou orçamento excedido.")
    interval = _intervalo_blocos(teste["avaliacoes"], escolhido, p.semente)
    return dict(versao=VERSAO, corte=corte, criterio="media_acertos_por_bilhete",
                escolhido=escolhido, validacao=validacao, teste=teste,
                ic95_exploratorio=interval, bloco_concursos=5, replicas_bootstrap=999,
                perfil=filtro.definicao if filtro else None,
                assinatura=_hash([VERSAO,corte,validacao["assinatura_experimento"],teste["assinatura_experimento"]]))
