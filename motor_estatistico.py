"""Matemática para sorteios uniformes, independentes e sem reposição."""

import math


def _inteiros(*valores):
    if any(type(v) is not int for v in valores):
        raise ValueError("Os parâmetros devem ser inteiros.")


def probabilidade_hipergeometrica(N, K, n, k):
    """Probabilidade de exatamente k interseções (população N, grupos K e n)."""
    _inteiros(N, K, n, k)
    if N <= 0 or not 0 <= K <= N or not 0 <= n <= N:
        raise ValueError("Parâmetros da distribuição hipergeométrica inválidos.")
    if not max(0, n + K - N) <= k <= min(n, K):
        return 0.0
    return math.comb(K, k) * math.comb(N - K, n - k) / math.comb(N, n)


def probabilidade_coocorrencia(N, K):
    """Probabilidade teórica de um par específico aparecer no mesmo sorteio."""
    _inteiros(N, K)
    if N < 2 or not 0 <= K <= N:
        raise ValueError("População ou tamanho de sorteio inválido.")
    return K * (K - 1) / (N * (N - 1))


def cauda_qui_quadrado(x, graus):
    """Cauda da distribuição qui-quadrado para graus de liberdade inteiros.

    Usa a recorrência da gama incompleta regularizada: bases Q(1,z) e
    Q(1/2,z). Os termos são calculados em log para evitar overflow.
    """
    _inteiros(graus)
    if graus < 1 or not math.isfinite(x) or x < 0:
        raise ValueError("Parâmetros da distribuição qui-quadrado inválidos.")
    if x == 0:
        return 1.0
    z = x / 2
    if z == 0:  # subnormal
        return 1.0
    if graus % 2:
        a = 0.5
        q = math.erfc(math.sqrt(z))
    else:
        a = 1.0
        q = math.exp(-z)
    alvo = graus / 2
    while a < alvo:
        q += math.exp(a * math.log(z) - z - math.lgamma(a + 1))
        a += 1
    return min(1.0, max(0.0, q))


def teste_uniformidade_sem_reposicao(contagens, total_sorteios, K):
    """Quadrática marginal calibrada pela covariância sem reposição.

    Sob H0, os indicadores de uma dezena têm covariância negativa dentro
    do sorteio. A estatística de Pearson ingênua é escalada pelo fator
    (N-1)/(N-K); a quadrática corrigida converge a qui-quadrado(N-1)
    para sorteios iid. O p-valor é assintótico, não um teste exato.
    """
    contagens = tuple(contagens)
    N = len(contagens)
    _inteiros(total_sorteios, K, *contagens)
    if N < 2 or not 0 < K < N or total_sorteios < 0:
        raise ValueError("Parâmetros inválidos para o teste de uniformidade.")
    if any(not 0 <= c <= total_sorteios for c in contagens) or sum(contagens) != total_sorteios * K:
        raise ValueError("Contagens incompatíveis com sorteios sem reposição.")
    if total_sorteios == 0:
        return None
    esperado = total_sorteios * K / N
    fator = (N - 1) / (N - K)
    contribuicoes = [(c - esperado) ** 2 / esperado * fator for c in contagens]
    corrigido = math.fsum(contribuicoes)
    # Critério conservador para não apresentar p-valor com amostras pequenas.
    suficiente = min(esperado, total_sorteios - esperado) >= 5
    return {
        "qui_quadrado": corrigido,
        "graus_liberdade": N - 1,
        "p_valor": cauda_qui_quadrado(corrigido, N - 1) if suficiente else None,
        "esperado_por_numero": esperado,
        "fator_correcao": fator,
        "contribuicoes": contribuicoes,
        "total_sorteios": total_sorteios,
    }


def normalizar_pesos(valores, peso_minimo=0.1):
    """Transformação do gerador estatístico, com piso para todas as dezenas."""
    if not valores:
        return []
    vmin, vmax = min(valores), max(valores)
    if vmax == vmin:
        return [1.0 for _ in valores]
    return [peso_minimo + (1 - peso_minimo) * (v - vmin) / (vmax - vmin) for v in valores]


def pesos_estrategia(pool, frequencia, atraso, estrategia):
    """Mesma regra de ponderação no gerador ao vivo e no backtest temporal."""
    if estrategia == "aleatorio":
        return [1.0] * len(pool)
    if estrategia not in ("quentes", "atrasados", "equilibrado"):
        raise ValueError("Estratégia desconhecida.")
    peso_freq = normalizar_pesos([frequencia.get(n, 0) for n in pool])
    peso_atraso = normalizar_pesos([atraso.get(n, 0) for n in pool])
    if estrategia == "quentes":
        return peso_freq
    if estrategia == "atrasados":
        return peso_atraso
    return [(a + b) / 2 for a, b in zip(peso_freq, peso_atraso)]


def amostra_ponderada_sem_reposicao(populacao, pesos, k, rng):
    """Algoritmo de chaves Efraimidis-Spirakis, com RNG explicitamente recebido."""
    chaves = [(rng.random() ** (1.0 / max(peso, 1e-9)), item)
              for item, peso in zip(populacao, pesos)]
    chaves.sort(key=lambda par: par[0], reverse=True)
    return [item for _, item in chaves[:k]]
