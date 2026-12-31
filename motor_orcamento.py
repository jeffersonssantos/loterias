"""Maximização de cobertura condicional sob limite de bilhetes.

A busca heurística não certifica ótimo; enumeração limitada ou cobertura
integral certificam o objetivo de cobertura, não a minimização de bilhetes.
"""
from dataclasses import asdict
from itertools import combinations
from math import comb
import random

from motor_combinatorio import _limitar_cenarios, verificar_cobertura
from motor_otimizacao import _preparar, _niveis

VERSAO = "orcamento-v1"
MAX_CANDIDATOS = 3000
MAX_BILHETES = 30
MAX_MULTIPLICIDADE = 5
MAX_AVALIACOES = 600_000
MAX_EXATAS = 20_000


def otimizar_orcamento(p, limite, semente=42, filtro=None):
    if type(limite) is not int or not 1 <= limite <= MAX_BILHETES:
        raise ValueError("Limite: informe de 1 a 30 bilhetes.")
    if type(semente) is not int or not 0 <= semente <= 2**32-1:
        raise ValueError("Semente inválida.")
    if p.multiplicidade > MAX_MULTIPLICIDADE or p.multiplicidade > limite:
        raise ValueError("Multiplicidade deve ser de até 5 e não exceder o limite de bilhetes.")
    if p.candidatos > MAX_CANDIDATOS:
        raise ValueError("Limite de 3.000 candidatos; reduza o universo.")
    _limitar_cenarios(p, p.candidatos)
    candidatos = tuple(j for j in combinations(p.universo,p.dezenas_por_jogo)
                       if filtro is None or filtro(j))
    if not candidatos:
        raise ValueError("Nenhum candidato atende ao filtro.")
    bits = _preparar(p,candidatos)
    n, m, b = len(bits), p.multiplicidade, min(limite,len(bits))

    def score(niveis):
        return (niveis[-1].bit_count(), sum(x.bit_count() for x in niveis))

    def adicionar(niveis, mascara):
        return [niveis[0]|mascara] + [niveis[k]|(niveis[k-1]&mascara) for k in range(1,m)]

    def greedy(ordem):
        escolhidos = []
        disponiveis = list(ordem)
        niveis = [0]*m
        for _ in range(b):
            i = max(disponiveis,key=lambda i:score(adicionar(niveis,bits[i])))
            escolhidos.append(i)
            disponiveis.remove(i)
            niveis = adicionar(niveis,bits[i])
        return escolhidos, score(niveis)

    ordem = list(range(n))
    melhor, base = greedy(ordem)
    comparacao = [{"metodo":"Guloso inicial","cobertos":base[0]}]
    rng = random.Random(semente)
    avaliacoes = sum(n-i for i in range(b))
    melhor_score = base
    for nome in ("Guloso invertido","Guloso embaralhado"):
        if avaliacoes + sum(n-i for i in range(b)) > MAX_AVALIACOES:
            break
        ordem = list(reversed(ordem)) if nome.endswith("invertido") else ordem.copy()
        if nome.endswith("embaralhado"):
            rng.shuffle(ordem)
        sol, s = greedy(ordem)
        avaliacoes += sum(n-i for i in range(b))
        comparacao.append({"metodo":nome,"cobertos":s[0]})
        if s > melhor_score:
            melhor, melhor_score = sol, s

    # Trocas 1-por-1, ganho estrito. Não ultrapassa orçamento de avaliações.
    for _ in range(10):
        if melhor_score[0] == p.cenarios:
            break
        fora = sorted(set(range(n))-set(melhor))
        if not fora or avaliacoes + b*len(fora) > MAX_AVALIACOES:
            break
        troca, ganho = None, melhor_score
        for pos in range(b):
            parcial = _niveis(bits,melhor[:pos]+melhor[pos+1:],m)
            for i in fora:
                s = score(adicionar(parcial,bits[i]))
                avaliacoes += 1
                if s > ganho:
                    troca, ganho = (pos,i),s
        if troca is None:
            break
        melhor[troca[0]] = troca[1]
        melhor_score = ganho
    comparacao.append({"metodo":"Busca local","cobertos":melhor_score[0]})

    prova = "Cobertura integral: máximo possível de cenários." if melhor_score[0]==p.cenarios else None
    exatas = 0
    # Monotonicidade: o melhor conjunto de até b jogos pode ser completado
    # até b sem perder cobertura. Enumerar cardinalidade b basta.
    total_combinacoes = comb(n,b)
    if prova is None and total_combinacoes <= MAX_EXATAS and total_combinacoes*b*m <= 1_000_000:
        for sol in combinations(range(n),b):
            s = score(_niveis(bits,sol,m))
            exatas += 1
            if s > melhor_score:
                melhor, melhor_score = list(sol),s
        prova = "Enumeração completa das combinações no limite de bilhetes."
        comparacao.append({"metodo":"Enumeração exata","cobertos":melhor_score[0]})
    jogos = tuple(candidatos[i] for i in sorted(melhor))
    cobertura = verificar_cobertura(p,jogos)
    if cobertura["cobertos"] != melhor_score[0]:
        raise RuntimeError("Divergência entre otimizador e verificador.")
    # Cota superior válida por contagem de incidências; não é uma previsão.
    teto = min(p.cenarios, sum(sorted((x.bit_count() for x in bits),reverse=True)[:b])//m)
    if cobertura["cobertos"] == teto and prova is None:
        prova = "Cota superior de incidências atingida."
    return dict(versao=VERSAO,parametros=asdict(p),limite=limite,semente=semente,
                jogos=jogos,cobertura=cobertura,candidatos=n,comparacao=comparacao,
                avaliacoes=avaliacoes,combinacoes_exatas=exatas,
                teto_cobertos=teto,otimo_cobertura=prova is not None,prova=prova)
