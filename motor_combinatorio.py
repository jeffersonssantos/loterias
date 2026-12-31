"""Desdobramentos e cobertura condicional exata, sem acesso a banco ou API.

Um cenário é um subconjunto de c dezenas do universo escolhido. Um jogo
cobre o cenário quando a interseção tem pelo menos g elementos. A condição
é satisfeita se TODOS os cenários forem cobertos por pelo menos m jogos
distintos. Logo, uma cobertura integral garante o limiar de acertos quando
ao menos c dezenas sorteadas pertencem ao universo; não garante prêmio,
a ocorrência dessa condição nem retorno financeiro.
"""

from collections import Counter
from dataclasses import dataclass
from itertools import combinations
from math import comb

from config_loterias import LOTERIAS

# Primeira versão: modalidades de urna simples, sem escolhas extras.
MODALIDADES_FECHAMENTO = frozenset(("lotofacil", "megasena", "quina", "duplasena"))
MAX_JOGOS = 1000
MAX_CANDIDATOS = 20_000
MAX_CENARIOS = 20_000
MAX_INTERSECOES = 6_000_000
MAX_AVALIACOES_GREEDY = 6_000_000


def _lista_numeros(valores, nome):
    numeros = tuple(valores)
    if any(type(n) is not int for n in numeros):
        raise ValueError(f"{nome}: informe somente números inteiros.")
    if len(set(numeros)) != len(numeros):
        raise ValueError(f"{nome}: não repita dezenas.")
    return tuple(sorted(numeros))


@dataclass(frozen=True)
class ParametrosFechamento:
    universo: tuple[int, ...]
    dezenas_por_jogo: int
    condicao: int
    acertos: int
    multiplicidade: int = 1

    def __post_init__(self):
        universo = _lista_numeros(self.universo, "Universo")
        object.__setattr__(self, "universo", universo)
        k, c, g, m = self.dezenas_por_jogo, self.condicao, self.acertos, self.multiplicidade
        if any(type(n) is not int for n in (k, c, g, m)):
            raise ValueError("Os parâmetros de cobertura devem ser inteiros.")
        if not 1 <= len(universo) <= 100 or not 1 <= k <= len(universo):
            raise ValueError("Quantidade de dezenas do universo ou bilhete inválida.")
        if not 1 <= c <= len(universo) or not 1 <= g <= min(c, k):
            raise ValueError("Meta de acertos deve estar entre 1 e o menor valor entre condição e dezenas por jogo.")
        if not 1 <= m <= MAX_JOGOS:
            raise ValueError(f"Multiplicidade deve estar entre 1 e {MAX_JOGOS}.")

    @property
    def candidatos(self):
        return comb(len(self.universo), self.dezenas_por_jogo)

    @property
    def cenarios(self):
        return comb(len(self.universo), self.condicao)

    @property
    def limite_inferior(self):
        """Limite de contagem, não certificação de que exista solução nesse tamanho."""
        v, k, c, g = len(self.universo), self.dezenas_por_jogo, self.condicao, self.acertos
        cobertos = sum(comb(k, j) * comb(v - k, c - j)
                       for j in range(max(g, c - (v - k)), min(c, k) + 1))
        return (self.multiplicidade * self.cenarios + cobertos - 1) // cobertos


def parametros_modalidade(modalidade, universo, dezenas_por_jogo, condicao, acertos, multiplicidade=1):
    if modalidade not in MODALIDADES_FECHAMENTO:
        raise ValueError("Fechamento de bilhetes completos ainda não disponível para esta modalidade.")
    p = ParametrosFechamento(universo, dezenas_por_jogo, condicao, acertos, multiplicidade)
    cfg = LOTERIAS[modalidade]
    if not cfg["aposta_min"] <= p.dezenas_por_jogo <= cfg["aposta_max"]:
        raise ValueError(f"Bilhete deve ter de {cfg['aposta_min']} a {cfg['aposta_max']} dezenas.")
    if any(not cfg.get("min_numero", 1) <= n <= cfg["max_numero"] for n in p.universo):
        raise ValueError("Universo contém dezenas fora da faixa da modalidade.")
    if p.condicao > cfg["qtd_dezenas_sorteio"]:
        raise ValueError("A condição excede a quantidade de dezenas sorteadas.")
    return p


def _limitar_cenarios(p, quantidade):
    if p.cenarios > MAX_CENARIOS or p.cenarios * quantidade > MAX_INTERSECOES:
        raise ValueError(
            f"Problema excede o limite local ({p.cenarios} cenários × {quantidade} jogos/candidatos). "
            "Reduza o universo, a quantidade de dezenas da condição ou a matriz. "
            "Não será apresentada cobertura por amostragem como se fosse exata."
        )


def _validar_jogos(p, jogos):
    matriz = []
    vistos = set()
    universo = set(p.universo)
    for i, jogo in enumerate(jogos, 1):
        if i > MAX_JOGOS:
            raise ValueError(f"A matriz admite no máximo {MAX_JOGOS} jogos.")
        jogo = _lista_numeros(jogo, f"Jogo {i}")
        if len(jogo) != p.dezenas_por_jogo or not set(jogo) <= universo:
            raise ValueError(f"Jogo {i}: tamanho incorreto ou dezenas fora do universo.")
        if jogo in vistos:
            raise ValueError(f"Jogo {i}: bilhete duplicado na matriz.")
        vistos.add(jogo)
        matriz.append(jogo)
    return tuple(matriz)


def _mascara(numeros, posicoes):
    return sum(1 << posicoes[n] for n in numeros)


def verificar_cobertura(p, jogos):
    """Verificador independente: enumera todos os cenários, sem heurística."""
    jogos = _validar_jogos(p, jogos)
    _limitar_cenarios(p, len(jogos))
    posicoes = {n: i for i, n in enumerate(p.universo)}
    mascaras = [_mascara(jogo, posicoes) for jogo in jogos]
    cobertos, pior_acerto, menor_multiplicidade = 0, p.condicao, len(jogos)
    exemplos = []
    histograma = {}
    for cenario in combinations(p.universo, p.condicao):
        cm = _mascara(cenario, posicoes)
        contagem, melhor = 0, 0
        for jm in mascaras:
            pontos = (cm & jm).bit_count()
            melhor = max(melhor, pontos)
            contagem += pontos >= p.acertos
        pior_acerto = min(pior_acerto, melhor)
        menor_multiplicidade = min(menor_multiplicidade, contagem)
        histograma[melhor] = histograma.get(melhor, 0) + 1
        if contagem >= p.multiplicidade:
            cobertos += 1
        elif len(exemplos) < 5:
            exemplos.append(cenario)
    return {
        "total_cenarios": p.cenarios, "cobertos": cobertos,
        "descobertos": p.cenarios - cobertos,
        "percentual": 100 * cobertos / p.cenarios,
        "completo": cobertos == p.cenarios,
        "pior_melhor_acerto": pior_acerto,
        "minimo_jogos_com_meta": menor_multiplicidade,
        "distribuicao_melhor_acerto": dict(sorted(histograma.items())),
        "exemplos_descobertos": exemplos,
    }


def _resultado(p, jogos, metodo, motivo):
    cobertura = verificar_cobertura(p, jogos)
    return {"jogos": tuple(jogos), "metodo": metodo, "motivo": motivo,
            "cobertura": cobertura, "limite_inferior": p.limite_inferior,
            "otimo_comprovado": cobertura["completo"] and len(jogos) == p.limite_inferior}


def _validar_limite(limite):
    if type(limite) is not int or not 1 <= limite <= MAX_JOGOS:
        raise ValueError(f"Limite de jogos deve estar entre 1 e {MAX_JOGOS}.")


def desdobrar_completo(p, limite=MAX_JOGOS):
    """Enumera todas as combinações ou rejeita o pedido; nunca trunca."""
    _validar_limite(limite)
    if p.candidatos > limite:
        raise ValueError(f"Desdobramento completo exige {p.candidatos} jogos, acima do limite de {limite}.")
    _limitar_cenarios(p, p.candidatos)
    jogos = list(combinations(p.universo, p.dezenas_por_jogo))
    return _resultado(p, jogos, "desdobramento", "Todas as combinações enumeradas.")


def verificar_matriz(p, jogos):
    """Analisa matriz externa sem modificar ou completar os bilhetes."""
    jogos = _validar_jogos(p, jogos)
    return _resultado(p, jogos, "verificacao", "Matriz fornecida pelo usuário.")


def _bits_cobertura(mascara, cenarios, meta):
    dados = bytearray((len(cenarios) + 7) // 8)
    for i, cenario in enumerate(cenarios):
        if (mascara & cenario).bit_count() >= meta:
            dados[i // 8] |= 1 << (i % 8)
    return int.from_bytes(dados, "little")


def _indices_bits(mascara):
    while mascara:
        bit = mascara & -mascara
        yield bit.bit_length() - 1
        mascara ^= bit


def _retirar_redundantes(selecionados, coberturas, total, multiplicidade):
    """Remove bilhetes redundantes sem romper a cobertura já obtida."""
    contagens = [0] * total
    for i in selecionados:
        for j in _indices_bits(coberturas[i]):
            contagens[j] += 1
    mantidos = []
    for i in reversed(selecionados):
        if all(contagens[j] > multiplicidade for j in _indices_bits(coberturas[i])):
            for j in _indices_bits(coberturas[i]):
                contagens[j] -= 1
        else:
            mantidos.append(i)
    return list(reversed(mantidos))


def fechar_reduzido(p, limite=MAX_JOGOS, filtro=None):
    """Set multicover greedy determinístico + retirada de redundâncias.

    Seleciona o bilhete que satisfaz o maior número de cenários ainda
    insuficientemente cobertos. Não garante mínimo global; sempre verifica
    o resultado, inclusive quando o limite impede uma solução integral.
    """
    _validar_limite(limite)
    if p.candidatos > MAX_CANDIDATOS:
        raise ValueError(f"Universo gera {p.candidatos} candidatos, acima do limite de {MAX_CANDIDATOS}.")
    _limitar_cenarios(p, p.candidatos)
    candidatos = [j for j in combinations(p.universo, p.dezenas_por_jogo)
                  if filtro is None or filtro(j)]
    posicoes = {n: i for i, n in enumerate(p.universo)}
    cenarios = [_mascara(s, posicoes) for s in combinations(p.universo, p.condicao)]
    coberturas = [_bits_cobertura(_mascara(j, posicoes), cenarios, p.acertos) for j in candidatos]
    todos = (1 << p.cenarios) - 1
    # Níveis de cobertura: atingir j+1 bilhetes em cada cenário.
    niveis = [0] * p.multiplicidade
    selecionados = []
    ativos = dict(enumerate(coberturas))
    avaliacoes = 0
    motivo = "Limite de jogos atingido."
    while len(selecionados) < limite and niveis[-1] != todos:
        pendentes = todos ^ niveis[-1]
        if not ativos:
            motivo = "Nenhum candidato distinto restante."
            break
        if avaliacoes + len(ativos) > MAX_AVALIACOES_GREEDY:
            motivo = "Limite computacional de busca atingido."
            break
        avaliacoes += len(ativos)
        # dict preserva a ordem lexicográfica dos candidatos; desempate estável.
        melhor = max(ativos, key=lambda i: (ativos[i] & pendentes).bit_count())
        cobertura = ativos.pop(melhor)
        if not (cobertura & pendentes):
            motivo = "Nenhum candidato restante amplia a cobertura."
            break
        selecionados.append(melhor)
        for j in range(p.multiplicidade - 1, 0, -1):
            niveis[j] |= niveis[j - 1] & cobertura
        niveis[0] |= cobertura
    if niveis[-1] == todos:
        selecionados = _retirar_redundantes(selecionados, coberturas, p.cenarios, p.multiplicidade)
        motivo = "Cobertura integral atingida; bilhetes redundantes removidos."
    jogos = [candidatos[i] for i in selecionados]
    resultado = _resultado(p, jogos, "greedy", motivo)
    if filtro is not None:
        resultado["candidatos_aprovados"] = len(candidatos)
        resultado["candidatos_excluidos"] = p.candidatos - len(candidatos)
    return resultado


def filtrar_matriz(p, jogos, filtro):
    """Valida a matriz original e mede a cobertura antes e após excluir jogos.

    Todo o espaço de cenários original é mantido, mesmo se um filtro excluir
    todos os bilhetes. A matriz de entrada não é modificada.
    """
    original = _validar_jogos(p, jogos)
    antes = verificar_cobertura(p, original)
    aprovados, descartados = [], []
    motivos = Counter()
    for jogo in original:
        if filtro(jogo):
            aprovados.append(jogo)
        else:
            descartados.append(jogo)
            motivos.update(filtro.explicar(jogo))
    resultado = _resultado(p, aprovados, "filtragem", "Cobertura recalculada no mesmo universo e na mesma condição.")
    resultado.update(cobertura_antes=antes, bilhetes_antes=len(original),
                     bilhetes_excluidos=len(descartados), motivos_exclusao=dict(motivos.most_common()))
    return resultado
