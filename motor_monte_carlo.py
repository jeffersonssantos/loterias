"""Simulação de matrizes fixas e teste Monte Carlo de estratégias adaptativas.

O primeiro módulo estima probabilidades sob o modelo uniforme. O segundo
reexecuta o backtest em histórias nulas independentes, mantendo a estrutura
temporal, os parâmetros e o treino anterior ao início do teste.
"""
from collections import Counter
from dataclasses import asdict, replace
from hashlib import sha256
from math import sqrt
import json
import random
import statistics

from config_loterias import LOTERIAS
from motor_backtest import (MODALIDADES_BACKTEST, METODOS, executar_backtest,
                            parametros_backtest, preparar_snapshot)
from motor_estatistico import probabilidade_hipergeometrica

VERSAO = "monte-carlo-v1"
MIN_SORTEIOS = 1_000
MAX_SORTEIOS = 100_000
MAX_BILHETES_MATRIZ = 100
MAX_INTERSECOES = 5_000_000
MIN_REPLICAS = 99
MAX_REPLICAS = 1999
MAX_TRABALHO_TEMPORAL = 60_000_000
Z_95 = 1.959963984540054


def _inteiro(v, campo, baixo, alto):
    if type(v) is not int or not baixo <= v <= alto:
        raise ValueError(f"{campo}: informe inteiro entre {baixo} e {alto}.")
    return v


def _hash(obj):
    return sha256(json.dumps(obj, ensure_ascii=False, separators=(",", ":"),
                             sort_keys=True).encode("utf-8")).hexdigest()


def intervalo_wilson(sucessos, total):
    """Intervalo de Wilson bilateral de 95% para proporção binomial."""
    _inteiro(total, "Total", 1, 2**63-1)
    _inteiro(sucessos, "Sucessos", 0, total)
    p = sucessos/total
    z2 = Z_95**2
    d = 1+z2/total
    centro = (p+z2/(2*total))/d
    margem = Z_95*sqrt(p*(1-p)/total+z2/(4*total**2))/d
    return (0.0 if sucessos == 0 else max(0.0, centro-margem),
            1.0 if sucessos == total else min(1.0, centro+margem))


def _urna(modalidade):
    if modalidade not in MODALIDADES_BACKTEST:
        raise ValueError("Super Sete exige uma simulação específica por coluna.")
    cfg = LOTERIAS[modalidade]
    return cfg, tuple(range(cfg.get("min_numero",1), cfg["max_numero"]+1))


def _validar_matriz(cfg, matriz):
    if not isinstance(matriz, (list, tuple)) or not 1 <= len(matriz) <= MAX_BILHETES_MATRIZ:
        raise ValueError(f"Informe entre 1 e {MAX_BILHETES_MATRIZ} bilhetes por matriz.")
    minimo, maximo = cfg.get("min_numero", 1), cfg["max_numero"]
    jogos = []
    for j in matriz:
        if (not isinstance(j, (list, tuple))
                or not cfg["aposta_min"] <= len(j) <= cfg["aposta_max"]
                or any(type(n) is not int or not minimo <= n <= maximo for n in j)
                or len(set(j)) != len(j)):
            raise ValueError("Bilhete inválido: verifique quantidade, intervalo e dezenas distintas.")
        jogos.append(tuple(sorted(j)))
    if len({len(j) for j in jogos}) != 1:
        raise ValueError("Todos os bilhetes da matriz devem ter a mesma quantidade de dezenas.")
    if len(set(jogos)) != len(jogos):
        raise ValueError("A matriz contém bilhetes duplicados.")
    return tuple(sorted(jogos))


def simular_matrizes(modalidade, matriz_a, matriz_b=None, sorteios=10000,
                     meta=1, semente=42):
    """Probabilidade simulada por sorteio de uma matriz fixa.

    Quando B é informada, ambas são avaliadas nos MESMOS sorteios
    sintéticos independentes; nunca se supõe independência entre bilhetes.
    """
    cfg, pool = _urna(modalidade)
    K, N = cfg["qtd_dezenas_sorteio"], len(pool)
    _inteiro(sorteios, "Sorteios", MIN_SORTEIOS, MAX_SORTEIOS)
    _inteiro(semente, "Semente", 0, 2**32-1)
    a = _validar_matriz(cfg, matriz_a)
    matrizes = {"A": a}
    if matriz_b is not None:
        b = _validar_matriz(cfg, matriz_b)
        if len(b[0]) != len(a[0]) or len(b) != len(a):
            raise ValueError("Para comparar matrizes, use a mesma quantidade de bilhetes e dezenas.")
        matrizes["B"] = b
    k = len(a[0])
    _inteiro(meta, "Meta de acertos", 1, min(K,k))
    if sorteios*sum(map(len,matrizes.values())) > MAX_INTERSECOES:
        raise ValueError("Limite de interseções excedido. Reduza sorteios ou bilhetes.")
    minimo = pool[0]
    mascaras = {m: [sum(1 << (n-minimo) for n in j) for j in js] for m,js in matrizes.items()}
    rng = random.Random(semente)
    hits, maximos, metas, soma = {m:Counter() for m in matrizes}, {m:Counter() for m in matrizes}, Counter(), Counter()
    pares = Counter()
    for _ in range(sorteios):
        alvo = sum(1 << (n-minimo) for n in rng.sample(pool,K))
        eventos = {}
        for m, ms in mascaras.items():
            pontos = [(x & alvo).bit_count() for x in ms]
            hits[m].update(pontos)
            maior = max(pontos)
            maximos[m][maior] += 1
            soma[m] += sum(pontos)
            eventos[m] = maior >= meta
            metas[m] += eventos[m]
        if "B" in matrizes:
            chave = ("ambas" if eventos["A"] and eventos["B"] else
                     "somente_a" if eventos["A"] else "somente_b" if eventos["B"] else "nenhuma")
            pares[chave] += 1
    teorica = {i:probabilidade_hipergeometrica(N,K,k,i) for i in range(min(K,k)+1)}
    resumo = {}
    for m,js in matrizes.items():
        resumo[m] = {"bilhetes":len(js), "sorteios_meta":metas[m],
                     "probabilidade_meta":metas[m]/sorteios, "ic95":intervalo_wilson(metas[m],sorteios),
                     "media_acertos":soma[m]/(len(js)*sorteios),
                     "media_maximo":sum(i*q for i,q in maximos[m].items())/sorteios,
                     "dist_bilhetes":{i:hits[m][i] for i in teorica},
                     "dist_maximo":{i:maximos[m][i] for i in teorica}}
    parametros = {"modalidade":modalidade,"sorteios":sorteios,"meta":meta,"semente":semente,
                  "matrizes":matrizes}
    resultado = {"versao":VERSAO, "parametros":parametros, "assinatura":_hash({"versao":VERSAO,**parametros}),
                 "resumo":resumo,"teorica":teorica,"media_teorica":K*k/N,
                 "meta_teorica_por_bilhete":sum(prob for i,prob in teorica.items() if i>=meta)}
    if "B" in matrizes:
        resultado["comparacao"] = {**{c:pares[c] for c in ("ambas","somente_a","somente_b","nenhuma")},
                                  "diferenca_a_b":(pares["somente_a"]-pares["somente_b"])/sorteios}
    return resultado


def _quantil(ordenados, q):
    """Percentil empírico por interpolação linear."""
    pos = (len(ordenados)-1)*q
    i = int(pos)
    j = min(i+1,len(ordenados)-1)
    return ordenados[i]+(ordenados[j]-ordenados[i])*(pos-i)


def _resumir_nulo(observado, nulos, denominador, familia):
    """Estatística inteira para comparar empates sem erro de arredondamento."""
    ordenados = sorted(nulos)
    n = len(nulos)
    extremos = sum(abs(x)>=abs(observado) for x in nulos)
    p = (extremos+1)/(n+1)
    return {"observado":observado/denominador,
            "media_nula":statistics.mean(nulos)/denominador,
            "desvio_nulo":statistics.stdev(nulos)/denominador,
            "percentis95":(_quantil(ordenados,.025)/denominador,_quantil(ordenados,.975)/denominador),
            "extremos":extremos,"p_bruto":p,"p_bonferroni":min(1.0,p*familia),
            "ic95_cauda_mc":intervalo_wilson(extremos,n),
            "valores_nulos":[x/denominador for x in nulos]}


def _contrastes(filtro):
    if filtro is None:
        return tuple((m,"aleatorio") for m in ("quentes","atrasados","equilibrado"))
    return (("aleatorio_filtrado","aleatorio"),)+tuple(
        (m,"aleatorio_filtrado") for m in ("quentes","atrasados","equilibrado"))


def _totais(resultado):
    """Soma inteira de interseções em todos os bilhetes × sorteios avaliados."""
    return {m:sum(int(k)*v for k,v in r["dist"].items()) for m,r in resultado["metodos"].items()}


def _historia_nula(p, registros, pool, K, semente, replica):
    # A história anterior ao primeiro alvo permanece fixa. TODOS os registros
    # do período de teste (mesmo os que depois não serão elegíveis) são
    # ressorteados, para que dados reais futuros não ingressem no treino.
    seed = int(sha256(f"{VERSAO}|temporal|{semente}|{p.modalidade}|{replica}".encode()).hexdigest(),16)
    rng = random.Random(seed)
    return tuple(r if r.concurso<p.inicio else replace(r,numeros=tuple(sorted(rng.sample(pool,K))))
                 for r in registros)


def simular_backtest(p, registros, filtro=None, replicas=199, semente=12345):
    """Teste sob H0 de sorteios uniformes independentes, condicional ao prefixo.

    O replay executa o MESMO backtest em cada história sintética. A estatística
    é a diferença pareada de acertos por oportunidade estrutural, contando
    zero nos concursos excluídos por geração/orçamento. Assim cada réplica
    tem denominador fixo; réplicas sem geração não são descartadas.
    """
    p = parametros_backtest(**asdict(p))
    cfg,pool = _urna(p.modalidade)
    K,N = cfg["qtd_dezenas_sorteio"],len(pool)
    _inteiro(replicas,"Réplicas",MIN_REPLICAS,MAX_REPLICAS)
    _inteiro(semente,"Semente Monte Carlo",0,2**32-1)
    registros = tuple(registros)
    dados,_,assinatura = preparar_snapshot(p,registros)
    registros = tuple(sorted((r for r in registros if max(1,p.inicio-p.janela)<=r.concurso<=p.fim),
                              key=lambda r:(r.concurso,r.sorteio)))
    oportunidades = sum(c in dados and c-p.janela>=1 and all(i in dados for i in range(c-p.janela,c))
                        for c in range(p.inicio,p.fim+1))
    if oportunidades == 0:
        raise ValueError("Nenhum concurso com alvo e janela consecutiva elegíveis; revise o histórico.")
    if filtro is not None and filtro.modalidade != p.modalidade:
        raise ValueError("Perfil não pertence à modalidade.")
    pares = _contrastes(filtro)
    nmetodos = 5 if filtro is not None else 4
    draws = 2 if p.modalidade=="duplasena" else 1
    denominador = oportunidades*draws*p.jogos
    # Orçamento conservador para leitura/treino e custo mínimo de gerar jogos.
    # O custo adicional das tentativas reais é acumulado separadamente.
    custo_base = len(registros)*K+oportunidades*p.janela*draws*K
    custo_tentativa = N+(2*filtro.regras+p.dezenas if filtro is not None else 0)
    if (replicas+1)*(custo_base+oportunidades*nmetodos*p.jogos*custo_tentativa)>MAX_TRABALHO_TEMPORAL:
        raise ValueError("Orçamento Monte Carlo excedido. Reduza réplicas, período, janela ou quantidade de jogos.")
    observado = executar_backtest(p,registros,filtro)
    if not observado["concursos_avaliados"]:
        raise ValueError("O backtest observado não gerou bilhetes suficientes em nenhum concurso.")
    custo = (replicas+1)*custo_base+observado["tentativas"]*custo_tentativa
    if custo>MAX_TRABALHO_TEMPORAL:
        raise ValueError("Orçamento Monte Carlo excedido na geração; use um perfil menos restritivo.")
    obs_totais = _totais(observado)
    nulos = {par:[] for par in pares}
    nulos_meta = {par:[] for par in pares}
    denominador_meta = oportunidades*draws
    avaliados = []
    tentativas = observado["tentativas"]
    sorteios_por_replica = sum(r.concurso>=p.inicio for r in registros)
    for i in range(replicas):
        sim = executar_backtest(p,_historia_nula(p,registros,pool,K,semente,i),filtro)
        custo += sim["tentativas"]*custo_tentativa
        if custo>MAX_TRABALHO_TEMPORAL:
            # Não retornar p-valor de uma seleção/quantidade parcial de réplicas.
            raise ValueError("Orçamento Monte Carlo excedido durante as réplicas; nenhum p-valor parcial foi calculado.")
        tentativas += sim["tentativas"]
        avaliados.append(sim["concursos_avaliados"])
        totais = _totais(sim)
        for a,b in pares:
            nulos[a,b].append(totais[a]-totais[b])
            nulos_meta[a,b].append(sim["metodos"][a]["sorteios_meta"]-sim["metodos"][b]["sorteios_meta"])
    contrastes, contrastes_meta = [], []
    # A família inclui AMBAS as métricas, para controlar a multiplicidade.
    familia = 2*len(pares)
    for a,b in pares:
        identificacao = dict(metodo=a,referencia=b,nome=METODOS[a],nome_referencia=METODOS[b])
        v = _resumir_nulo(obs_totais[a]-obs_totais[b],nulos[a,b],denominador,familia)
        v.update(identificacao)
        contrastes.append(v)
        obs_meta = observado["metodos"][a]["sorteios_meta"]-observado["metodos"][b]["sorteios_meta"]
        v = _resumir_nulo(obs_meta,nulos_meta[a,b],denominador_meta,familia)
        v.update(identificacao)
        contrastes_meta.append(v)
    return {"versao":VERSAO,"versao_backtest":observado["versao"],"parametros_backtest":asdict(p),
            "perfil":filtro.definicao if filtro is not None else None,"replicas":replicas,"semente_mc":semente,
            "assinatura_dados":assinatura,"assinatura_backtest":observado["assinatura_experimento"],
            "assinatura_simulacao":_hash({"versao":VERSAO,"backtest":observado["assinatura_experimento"],
                                         "replicas":replicas,"semente_mc":semente}),
            "oportunidades":oportunidades,"denominador":denominador,
            "denominador_meta":denominador_meta,"familia_testes":familia,
            "concursos_observados_avaliados":observado["concursos_avaliados"],
            "descartes_observados":observado["descartes"],"qualidade":observado["qualidade"],
            "concursos_legados_utilizados":observado["concursos_legados_utilizados"],
            "sorteios_sinteticos":replicas*sorteios_por_replica,
            "tentativas":tentativas,"resolucao_p":1/(replicas+1),"contrastes":contrastes,
            "contrastes_meta":contrastes_meta,
            "replicas_avaliados":avaliados,"replicas_sem_avaliacao":sum(q==0 for q in avaliados),
            "media_concursos_nulos":statistics.mean(avaliados),
            "min_concursos_nulos":min(avaliados),"max_concursos_nulos":max(avaliados)}
