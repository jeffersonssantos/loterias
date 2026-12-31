"""Busca limitada e redução com verificação exata de cobertura."""
from itertools import combinations
import random

from motor_combinatorio import (_validar_jogos, _validar_limite, _limitar_cenarios,
    _mascara, _bits_cobertura, _indices_bits, _resultado, verificar_cobertura,
    MAX_CANDIDATOS, MAX_JOGOS, MAX_AVALIACOES_GREEDY)

MAX_CANDIDATOS_EXATOS = 64
MAX_CENARIOS_EXATOS = 1200
MAX_NOS_EXATOS = 100_000


def _preparar(p, jogos):
    pos = {n:i for i,n in enumerate(p.universo)}
    cenarios = [_mascara(c,pos) for c in combinations(p.universo,p.condicao)]
    return [_bits_cobertura(_mascara(j,pos),cenarios,p.acertos) for j in jogos]


def _niveis(bits, selecionados, multiplicidade):
    niveis = [0]*multiplicidade
    for i in selecionados:
        b = bits[i]
        for k in range(multiplicidade-1,0,-1):
            niveis[k] |= niveis[k-1]&b
        niveis[0] |= b
    return niveis


def _podar(bits, ordem, alvo, m, total):
    """Preserva todos os cenários-alvo, inclusive numa matriz parcial."""
    contagens = [0]*total
    for i in ordem:
        for j in _indices_bits(bits[i]&alvo):
            contagens[j] += 1
    criticos = sum(1<<j for j in _indices_bits(alvo) if contagens[j]==m)
    redundantes = sum(not(bits[i]&criticos) for i in ordem)
    mantidos = []
    for i in ordem:
        if bits[i]&criticos:
            mantidos.append(i)
        else:
            for j in _indices_bits(bits[i]&alvo):
                contagens[j] -= 1
                if contagens[j]==m:
                    criticos |= 1<<j
    return sorted(mantidos),redundantes


def _greedy(bits, ordem, alvo, m, limite, orcamento):
    niveis=[0]*m
    ativos=list(ordem)
    selecionados=[]
    avaliacoes=0
    while ativos and len(selecionados)<limite and niveis[-1]!=alvo:
        pendentes=alvo^niveis[-1]
        if avaliacoes+len(ativos)>orcamento:
            break
        avaliacoes+=len(ativos)
        melhor=max(ativos,key=lambda i:(bits[i]&pendentes).bit_count())
        b=bits[melhor]&alvo
        if not b&pendentes:
            break
        ativos.remove(melhor)
        selecionados.append(melhor)
        for k in range(m-1,0,-1):
            niveis[k] |= niveis[k-1]&b
        niveis[0] |= b
    return selecionados,niveis[-1],avaliacoes


class _LimiteBusca(Exception):
    pass


def _buscar_exato(bits, alvo, m, menor, maior, total):
    """Enumera cardinalidades crescentes, com podas matematicamente válidas."""
    n=len(bits)
    if n>MAX_CANDIDATOS_EXATOS or total>MAX_CENARIOS_EXATOS or m>n:
        return {"solucao":None,"esgotou":False,"nos":0,"motivo":"fora dos limites da busca exata"}
    if menor>maior:
        return {"solucao":None,"esgotou":True,"nos":0,"motivo":"cota inferior"}
    ordem=sorted(range(n),key=lambda i:(-(bits[i]&alvo).bit_count(),i))
    cob=[bits[i]&alvo for i in ordem]
    sufixo=[0]*(n+1)
    cap=[0]*(n+1)
    for i in range(n-1,-1,-1):
        sufixo[i]=sufixo[i+1]|cob[i]
        cap[i]=max(cap[i+1],cob[i].bit_count())
    nos=0
    def visitar(pos, resto, niveis, caminho):
        nonlocal nos
        nos+=1
        if nos>MAX_NOS_EXATOS:
            raise _LimiteBusca
        if niveis[-1]==alvo:
            return list(caminho)
        if resto==0 or n-pos<resto or (alvo^niveis[-1])&~sufixo[pos]:
            return None
        if m>resto and niveis[m-resto-1]!=alvo:
            return None
        deficit=sum((alvo^nivel).bit_count() for nivel in niveis)
        if deficit>resto*cap[pos]:
            return None
        for i in range(pos,n-resto+1):
            b=cob[i]
            if not b&(alvo^niveis[-1]):
                continue
            novos=niveis.copy()
            for k in range(m-1,0,-1):
                novos[k] |= novos[k-1]&b
            novos[0] |= b
            achado=visitar(i+1,resto-1,novos,caminho+[ordem[i]])
            if achado is not None:
                return achado
        return None
    try:
        for tamanho in range(menor,min(maior,n)+1):
            achado=visitar(0,tamanho,[0]*m,[])
            if achado is not None:
                return {"solucao":sorted(achado),"esgotou":True,"nos":nos,
                        "motivo":"cardinalidades menores esgotadas"}
    except _LimiteBusca:
        return {"solucao":None,"esgotou":False,"nos":MAX_NOS_EXATOS,"motivo":"limite de nós atingido"}
    return {"solucao":None,"esgotou":True,"nos":nos,"motivo":"cardinalidades pesquisadas esgotadas"}


def _ordens(n):
    ordem=list(range(n))
    misturada=ordem.copy()
    random.Random(42).shuffle(misturada)
    return [("Lexicográfica",ordem),("Invertida",list(reversed(ordem))),("Embaralhada (semente 42)",misturada)]


def otimizar_fechamento(p, limite=MAX_JOGOS, filtro=None):
    _validar_limite(limite)
    if p.candidatos>MAX_CANDIDATOS:
        raise ValueError(f"Universo gera {p.candidatos} candidatos, acima do limite de {MAX_CANDIDATOS}.")
    _limitar_cenarios(p,p.candidatos)
    candidatos=tuple(j for j in combinations(p.universo,p.dezenas_por_jogo) if filtro is None or filtro(j))
    bits=_preparar(p,candidatos)
    alvo=(1<<p.cenarios)-1
    m=p.multiplicidade
    comparacao=[]
    melhor=[]
    cobertura=0
    for idx,(nome,ordem) in enumerate(_ordens(len(bits))):
        orcamento=MAX_AVALIACOES_GREEDY if idx==0 else max(1,MAX_AVALIACOES_GREEDY//3)
        selecionados,cobertos,t=_greedy(bits,ordem,alvo,m,limite,orcamento)
        if cobertos:
            selecionados,_=_podar(bits,selecionados,cobertos,m,p.cenarios)
        comparacao.append({"metodo":nome,"bilhetes":len(selecionados),"cobertos":cobertos.bit_count(),"avaliacoes":t})
        if idx==0 or (cobertos.bit_count(),-len(selecionados))>(cobertura.bit_count(),-len(melhor)):
            melhor,cobertura=selecionados,cobertos
    prova=None
    impossivel=False
    busca={"nos":0,"motivo":"não executada"}
    if cobertura==alvo and len(melhor)==p.limite_inferior:
        prova="Cota inferior matemática atingida."
    elif p.limite_inferior>limite:
        impossivel=True
        busca["motivo"]="limite de bilhetes menor que a cota inferior"
    elif cobertura!=alvo and (len(bits)<m or _niveis(bits,range(len(bits)),m)[-1]!=alvo):
        impossivel=True
        busca["motivo"]="nem todos os candidatos disponíveis juntos atingem a cobertura integral"
    else:
        maior=len(melhor)-1 if cobertura==alvo else min(limite,len(bits))
        busca=_buscar_exato(bits,alvo,m,p.limite_inferior,maior,p.cenarios)
        if busca["solucao"] is not None:
            melhor=busca["solucao"]
            cobertura=alvo
            comparacao.append({"metodo":"Busca exata","bilhetes":len(melhor),"cobertos":p.cenarios,"avaliacoes":busca["nos"]})
            prova="Busca exata comprovou que nenhuma cardinalidade menor atende à condição."
        elif busca["esgotou"]:
            if cobertura==alvo:
                prova="Busca exata esgotou todas as cardinalidades menores."
            else:
                impossivel=True
    r=_resultado(p,[candidatos[i] for i in melhor],"otimizacao",
                 "Melhor solução encontrada nas buscas; verificação exaustiva da cobertura.")
    if r["cobertura"]["cobertos"]!=cobertura.bit_count():
        raise RuntimeError("Divergência entre busca e verificador independente.")
    r.update(comparacao_algoritmos=comparacao,prova=prova,
             otimo_comprovado=bool(prova and r["cobertura"]["completo"]),
             escopo_prova="candidatos aprovados pelo perfil" if filtro else "todos os candidatos do universo",
             busca_nos=busca["nos"],busca_motivo=busca["motivo"],
             inviavel_no_limite=impossivel,candidatos_aprovados=len(bits),
             candidatos_excluidos=p.candidatos-len(bits))
    return r


def reduzir_matriz(p, jogos):
    """Retira bilhetes sem perder nenhum cenário que já atingia a meta."""
    original=_validar_jogos(p,jogos)
    if not original:
        raise ValueError("Informe pelo menos um bilhete.")
    antes=verificar_cobertura(p,original)
    bits=_preparar(p,original)
    m=p.multiplicidade
    alvo=_niveis(bits,range(len(bits)),m)[-1]
    if not alvo:
        raise ValueError("Nenhum cenário atinge a meta e multiplicidade para preservar; revise os parâmetros.")
    melhor=list(range(len(bits)))
    comparacao=[]
    redundantes=0
    ordens=_ordens(len(bits))+[("Menor contribuição",sorted(range(len(bits)),key=lambda i:((bits[i]&alvo).bit_count(),i)))]
    for nome,ordem in ordens:
        mantidos,q=_podar(bits,ordem,alvo,m,p.cenarios)
        redundantes=q
        comparacao.append({"metodo":nome,"bilhetes":len(mantidos),"cobertos":alvo.bit_count(),"avaliacoes":None})
        if len(mantidos)<len(melhor):
            melhor=mantidos
    cap=max((b&alvo).bit_count() for b in bits)
    cota=(m*alvo.bit_count()+cap-1)//cap
    busca={"nos":0,"motivo":"cota inferior atingida"}
    prova=None
    if len(melhor)==cota:
        prova="Cota inferior de cobertura da submatriz atingida."
    else:
        busca=_buscar_exato(bits,alvo,m,cota,len(melhor)-1,p.cenarios)
        if busca["solucao"] is not None:
            melhor=busca["solucao"]
            comparacao.append({"metodo":"Busca exata","bilhetes":len(melhor),"cobertos":alvo.bit_count(),"avaliacoes":busca["nos"]})
            prova="Busca exata comprovou uma submatriz mínima."
        elif busca["esgotou"]:
            prova="Busca exata esgotou todas as submatrizes menores."
    if _niveis(bits,melhor,m)[-1]!=alvo:
        raise RuntimeError("A redução alterou cenários originalmente cobertos.")
    r=_resultado(p,[original[i] for i in melhor],"reducao_matriz",
                 "Todos os cenários originalmente cobertos foram preservados; somente bilhetes originais foram usados.")
    if r["cobertura"]["cobertos"]!=antes["cobertos"]:
        raise RuntimeError("Divergência na verificação independente de cobertura.")
    r.update(cobertura_antes=antes,bilhetes_antes=len(original),
             bilhetes_excluidos=len(original)-len(melhor),redundantes_iniciais=redundantes,
             comparacao_algoritmos=comparacao,prova=prova,otimo_comprovado=False,
             submatriz_otima_comprovada=bool(prova),escopo_prova="somente bilhetes da matriz de entrada",
             busca_nos=busca["nos"],busca_motivo=busca["motivo"],limite_inferior_submatriz=cota)
    return r
