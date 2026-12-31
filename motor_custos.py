"""Modelo de custo e acertos de subapostas simples com valores informados."""
from collections import Counter
from decimal import Decimal
from fractions import Fraction
from itertools import combinations
from math import comb
import re

from config_loterias import LOTERIAS
from motor_combinatorio import MODALIDADES_FECHAMENTO
from motor_matrizes import validar_matriz

MODALIDADES_CUSTOS=MODALIDADES_FECHAMENTO
MAX_SUBAPOSTAS_UNIAO=100_000
MAX_CENTAVOS=100_000_000_000


def ler_centavos(texto, obrigatorio=True):
    if not isinstance(texto,str):
        raise ValueError("Informe os valores monetários em reais.")
    texto=texto.strip()
    if not texto and not obrigatorio:
        return None
    if not re.fullmatch(r"[0-9]{1,10}(?:[,.][0-9]{1,2})?",texto):
        raise ValueError("Valor monetário inválido: use até duas casas decimais, sem separador de milhar.")
    cents=int(Decimal(texto.replace(",","."))*100)
    if not 0<=cents<=MAX_CENTAVOS:
        raise ValueError("Valor monetário acima do limite.")
    return cents


def brl(centavos):
    if centavos is None:
        return "—"
    sinal="-" if centavos<0 else ""
    n=abs(centavos)
    return f"{sinal}R$ {n//100:,}".replace(",",".")+f",{n%100:02d}"


def _arredondar(x):
    # Round half away from zero, without floating point or Decimal context.
    n=abs(x.numerator)
    d=x.denominator
    return (1 if x>=0 else -1)*((2*n+d)//(2*d))


def _comb(n,k):
    return comb(n,k) if 0<=k<=n else 0


def multiplicidade_subapostas(k,K,x):
    if any(type(v) is not int for v in (k,K,x)) or not 1<=K<=k or not 0<=x<=K:
        raise ValueError("Parâmetros de multiplicidade inválidos.")
    return {a:_comb(x,a)*_comb(k-x,K-a) for a in range(K+1)}


def _validar_valores(valores,faixas,d):
    if valores is None:
        return tuple({a:None for a in faixas} for _ in range(d))
    if not isinstance(valores,(list,tuple)) or len(valores)!=d:
        raise ValueError("Informe valores por sorteio.")
    for tabela in valores:
        if not isinstance(tabela,dict) or set(tabela)!=set(faixas):
            raise ValueError("Informe as faixas configuradas para cada sorteio.")
        if any(v is not None and (type(v) is not int or not 0<=v<=MAX_CENTAVOS) for v in tabela.values()):
            raise ValueError("Valor por faixa inválido.")
    return tuple(dict(x) for x in valores)


def analisar_custos(modalidade,jogos,preco,concursos=1,premios=None,resultados=None):
    """Custo e multiplicidade contam repetições; união das máximas, não."""
    if modalidade not in MODALIDADES_CUSTOS:
        raise ValueError("Modelo de subapostas disponível apenas nas modalidades de fechamento.")
    jogos=validar_matriz(modalidade,jogos)
    if type(preco) is not int or not 1<=preco<=MAX_CENTAVOS:
        raise ValueError("Informe preço positivo por subaposta simples, em centavos.")
    if type(concursos) is not int or not 1<=concursos<=1000:
        raise ValueError("Quantidade de concursos deve estar entre 1 e 1000.")
    cfg=LOTERIAS[modalidade]
    K,N=cfg["qtd_dezenas_sorteio"],cfg["max_numero"]-cfg.get("min_numero",1)+1
    faixas=tuple(sorted(cfg["faixas_premio"]))
    d=2 if modalidade=="duplasena" else 1
    k=len(jogos[0])
    unidades_bilhete=comb(k,K)
    unidades=unidades_bilhete*len(jogos)
    custo=unidades*preco
    tabelas=_validar_valores(premios,faixas,d)
    total_combinacoes=comb(N,K)
    probabilidades={a:Fraction(_comb(K,a)*_comb(N-K,K-a),total_combinacoes) for a in range(K+1)}
    unicas=None
    if unidades<=MAX_SUBAPOSTAS_UNIAO:
        unicas=len({simples for j in jogos for simples in combinations(j,K)})
    prob_maxima=Fraction(unicas,total_combinacoes) if unicas is not None else None
    probabilidades_maxima={"por_sorteio":float(prob_maxima) if prob_maxima is not None else None,
        "por_concurso":float(1-(1-prob_maxima)**d) if prob_maxima is not None else None}
    completo=all(t[a] is not None for t in tabelas for a in faixas)
    linhas=[]
    esperado_total=Fraction(0)
    for i,t in enumerate(tabelas,1):
        linhas_s=[]
        for a in faixas:
            esperado=unidades*probabilidades[a]
            valor=esperado*t[a] if t[a] is not None else None
            if valor is not None:
                esperado_total+=valor
            linhas_s.append({"acertos":a,"probabilidade_por_subaposta":float(probabilidades[a]),
                             "quantidade_esperada":float(esperado),"premio_centavos":t[a],
                             "valor_esperado_centavos":_arredondar(valor) if valor is not None else None})
        linhas.append({"sorteio":i,"faixas":linhas_s})
    apuracao=None
    if resultados is not None:
        if not isinstance(resultados,(list,tuple)) or len(resultados)!=d:
            raise ValueError("Informe todos os sorteios do concurso.")
        apuracao=[]
        for i,(resultado,t) in enumerate(zip(resultados,tabelas),1):
            if (not isinstance(resultado,(list,tuple)) or len(resultado)!=K
                or any(type(n) is not int or not cfg.get("min_numero",1)<=n<=cfg["max_numero"] for n in resultado)
                or len(set(resultado))!=K):
                raise ValueError(f"Resultado do sorteio {i} inválido.")
            total=Counter()
            detalhes=[]
            alvo=set(resultado)
            for j in jogos:
                x=len(alvo.intersection(j))
                contagens=multiplicidade_subapostas(k,K,x)
                total.update(contagens)
                detalhes.append({"jogo":j,"acertos":x,"faixas":{a:contagens[a] for a in faixas}})
            linhas_s=[{"acertos":a,"subapostas":total[a],"premio_centavos":t[a],
                      "valor_centavos":total[a]*t[a] if t[a] is not None else None} for a in faixas]
            apuracao.append({"sorteio":i,"resultado":sorted(resultado),"faixas":linhas_s,"detalhes":detalhes})
    bruto_apurado=sum(x["valor_centavos"] for s in apuracao for x in s["faixas"]) if apuracao is not None and completo else None
    return {"modalidade":modalidade,"bilhetes":len(jogos),"dezenas":k,"unidades_por_bilhete":unidades_bilhete,
            "unidades":unidades,"unicas":unicas,"repetidas":unidades-unicas if unicas is not None else None,
            "combinacoes_possiveis":total_combinacoes,"probabilidade_maxima":probabilidades_maxima,
            "preco_centavos":preco,"concursos":concursos,"custo_centavos":custo,
            "custo_periodo_centavos":custo*concursos,"sorteios_por_concurso":d,
            "expectativas":linhas,"premios_completos":completo,
            "bruto_esperado_centavos":_arredondar(esperado_total) if completo else None,
            "saldo_esperado_centavos":_arredondar(esperado_total-custo) if completo else None,
            "apuracao":apuracao,"bruto_apurado_centavos":bruto_apurado,
            "saldo_apurado_centavos":bruto_apurado-custo if bruto_apurado is not None else None}
