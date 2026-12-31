"""Validação e serialização de matrizes de dezenas principais."""
import json
from dataclasses import asdict

from config_loterias import LOTERIAS
from motor_combinatorio import MODALIDADES_FECHAMENTO, MAX_JOGOS, parametros_modalidade

MODALIDADES_MATRIZES = frozenset(LOTERIAS)-{"supersete"}
MAX_TEXTO_MATRIZ = 160_000
VERSAO_MATRIZ = 1


def validar_matriz(modalidade,jogos):
    if modalidade not in MODALIDADES_MATRIZES:
        raise ValueError("Esta modalidade requer uma matriz por coluna.")
    cfg=LOTERIAS[modalidade]
    if not isinstance(jogos,(list,tuple)) or not 1<=len(jogos)<=MAX_JOGOS:
        raise ValueError(f"Informe de 1 a {MAX_JOGOS} bilhetes.")
    minimo,maximo=cfg.get("min_numero",1),cfg["max_numero"]
    matriz=[]
    vistos=set()
    tamanho=None
    for i,jogo in enumerate(jogos,1):
        if (not isinstance(jogo,(tuple,list)) or not cfg["aposta_min"]<=len(jogo)<=cfg["aposta_max"]
                or any(type(n) is not int or not minimo<=n<=maximo for n in jogo)
                or len(set(jogo))!=len(jogo)):
            raise ValueError(f"Bilhete {i} inválido: confira tamanho, faixa e dezenas distintas.")
        if tamanho is None:
            tamanho=len(jogo)
        if len(jogo)!=tamanho:
            raise ValueError("Todos os bilhetes da matriz devem ter o mesmo tamanho.")
        j=tuple(sorted(jogo))
        if j in vistos:
            raise ValueError(f"Bilhete {i} duplicado.")
        vistos.add(j)
        matriz.append(j)
    return tuple(matriz)


def texto_matriz(jogos):
    return "\n".join(" ".join(f"{n:02d}" for n in j) for j in jogos)


def ler_matriz(texto):
    if not isinstance(texto,str) or len(texto)>MAX_TEXTO_MATRIZ:
        raise ValueError("Texto da matriz excede o limite.")
    try:
        return [[int(n) for n in linha.split()] for linha in texto.splitlines() if linha.strip()]
    except ValueError:
        raise ValueError("Digite dezenas inteiras separadas por espaço, um bilhete por linha.") from None


def validar_contexto(modalidade,jogos,contexto):
    if contexto is None:
        return None
    if modalidade not in MODALIDADES_FECHAMENTO:
        raise ValueError("A modalidade não possui contexto de fechamento.")
    campos={"universo","dezenas_por_jogo","condicao","acertos","multiplicidade"}
    if not isinstance(contexto,dict) or set(contexto)!=campos:
        raise ValueError("Contexto de fechamento inválido.")
    if not isinstance(contexto["universo"],(list,tuple)):
        raise ValueError("Universo de fechamento inválido.")
    p=parametros_modalidade(modalidade,**contexto)
    if len(jogos[0])!=p.dezenas_por_jogo or any(not set(j)<=set(p.universo) for j in jogos):
        raise ValueError("A matriz não corresponde ao universo ou tamanho do contexto.")
    return asdict(p)


def documento_matriz(modalidade,nome,jogos,contexto=None):
    jogos=validar_matriz(modalidade,jogos)
    contexto=validar_contexto(modalidade,jogos,contexto)
    if not isinstance(nome,str) or not 1<=len(nome.strip())<=80 or any(ord(c)<32 for c in nome):
        raise ValueError("Informe um nome de 1 a 80 caracteres.")
    return {"versao":VERSAO_MATRIZ,"modalidade":modalidade,"nome":nome.strip(),
            "jogos":jogos,"contexto":contexto}


def importar_documento(modalidade,texto):
    if not isinstance(texto,str) or len(texto)>MAX_TEXTO_MATRIZ:
        raise ValueError("JSON da matriz excede o limite.")
    try:
        doc=json.loads(texto)
    except (ValueError,RecursionError):
        raise ValueError("JSON inválido ou profundo demais.") from None
    if (not isinstance(doc,dict) or set(doc)!={"versao","modalidade","nome","jogos","contexto"}
            or type(doc["versao"]) is not int or doc["versao"]!=VERSAO_MATRIZ or doc["modalidade"]!=modalidade):
        raise ValueError("Documento incompatível com a versão ou modalidade selecionada.")
    return documento_matriz(modalidade,doc["nome"],doc["jogos"],doc["contexto"])
