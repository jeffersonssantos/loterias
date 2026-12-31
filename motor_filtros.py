"""Motor declarativo de filtros numéricos; nenhuma regra implica previsão.

Perfis são árvores JSON de grupos AND, OR e NOT (um único filho) e regras
de intervalo. A avaliação e os diagnósticos não consultam a rede.
"""
from dataclasses import dataclass
from itertools import combinations
from math import comb, isqrt

from config_loterias import LOTERIAS

MODALIDADES_FILTROS = frozenset(LOTERIAS) - {"supersete"}
MAX_NOS = 64
MAX_PROFUNDIDADE = 5
MAX_REGRAS = 32
MAX_DIAGNOSTICO = 30_000
MAX_OPERACOES_DIAGNOSTICO = 300_000

TIPOS = {
    "pares": "Pares", "impares": "Ímpares", "soma": "Soma das dezenas",
    "primos": "Primos", "fibonacci": "Fibonacci", "moldura": "Moldura",
    "centro": "Centro", "linha": "Linha da grade", "coluna": "Coluna da grade",
    "quadrante": "Quadrante da grade", "grupo": "Grupo personalizado",
    "fixas": "Dezenas obrigatórias", "excluidas": "Dezenas excluídas",
    "repetidas": "Repetições de uma referência", "multiplos": "Múltiplos",
    "sequencia": "Maior sequência consecutiva", "salto_min": "Menor salto",
    "salto_max": "Maior salto", "amplitude": "Amplitude (maior − menor)",
}
COM_NUMEROS = frozenset(("grupo", "fixas", "excluidas", "repetidas"))
COM_INDICE = frozenset(("linha", "coluna", "quadrante", "multiplos"))
METRICAS = frozenset(("soma", "sequencia", "salto_min", "salto_max", "amplitude"))


def _int(v, campo, minimo, maximo):
    if type(v) is not int or not minimo <= v <= maximo:
        raise ValueError(f"{campo}: informe inteiro entre {minimo} e {maximo}.")
    return v


def _numeros(valores, minimo, maximo):
    if not isinstance(valores, (list, tuple, range)) or len(valores) > maximo - minimo + 1:
        raise ValueError("Lista de dezenas inválida.")
    itens = tuple(_int(n, "Dezena", minimo, maximo) for n in valores)
    if len(set(itens)) != len(itens):
        raise ValueError("Dezenas repetidas não são permitidas.")
    return tuple(sorted(itens))


def limites_grade(modalidade):
    cfg = LOTERIAS[modalidade]
    minimo, maximo = cfg.get("min_numero", 1), cfg["max_numero"]
    colunas = cfg.get("colunas_volante", 10)
    return (maximo - minimo + colunas) // colunas, colunas


def _conjunto(tipo, numeros, indice, universo, minimo, linhas, colunas):
    if tipo in COM_NUMEROS:
        return frozenset(numeros)
    if tipo == "pares":
        return frozenset(n for n in universo if n % 2 == 0)
    if tipo == "impares":
        return frozenset(n for n in universo if n % 2)
    if tipo == "primos":
        return frozenset(n for n in universo if n >= 2 and all(n % d for d in range(2, isqrt(n) + 1)))
    if tipo == "fibonacci":
        fib = set()
        a, b = 0, 1
        while a <= max(universo):
            fib.add(a)
            a, b = b, a+b
        return frozenset(fib.intersection(universo))
    if tipo == "multiplos":
        return frozenset(n for n in universo if n % indice == 0)
    if tipo == "moldura":
        return frozenset(n for n in universo if (n-minimo)//colunas in (0, linhas-1)
                         or (n-minimo)%colunas in (0, colunas-1))
    if tipo == "centro":
        return frozenset(universo) - _conjunto("moldura", (), None, universo, minimo, linhas, colunas)
    if tipo == "linha":
        return frozenset(n for n in universo if (n-minimo)//colunas + 1 == indice)
    if tipo == "coluna":
        return frozenset(n for n in universo if (n-minimo)%colunas + 1 == indice)
    if tipo == "quadrante":
        return frozenset(n for n in universo
                         if 1 + 2 * (2*((n-minimo)//colunas) >= linhas)
                         + (2*((n-minimo)%colunas) >= colunas) == indice)
    raise ValueError("Tipo de filtro desconhecido.")


@dataclass(frozen=True)
class Regra:
    tipo: str
    minimo: int
    maximo: int
    conjunto: frozenset | None
    caminho: str

    def valor(self, jogo, conjunto_jogo):
        if self.conjunto is not None:
            return len(self.conjunto & conjunto_jogo)
        if self.tipo == "soma":
            return sum(jogo)
        if self.tipo == "amplitude":
            return jogo[-1] - jogo[0]
        if self.tipo in ("salto_min", "salto_max"):
            saltos = [b-a for a, b in zip(jogo, jogo[1:])]
            return (min(saltos) if self.tipo == "salto_min" else max(saltos)) if saltos else 0
        maior = atual = 1
        for a, b in zip(jogo, jogo[1:]):
            atual = atual + 1 if b-a == 1 else 1
            maior = max(maior, atual)
        return maior

    def aceita(self, jogo, conjunto_jogo):
        return self.minimo <= self.valor(jogo, conjunto_jogo) <= self.maximo

    def falhas(self, jogo, conjunto_jogo):
        if self.aceita(jogo, conjunto_jogo):
            return []
        return [f"{self.caminho} · {TIPOS[self.tipo]} ({self.minimo}–{self.maximo})"]

    def limites(self, universo, k):
        if self.conjunto is not None:
            q = len(self.conjunto.intersection(universo))
            return max(0, k-(len(universo)-q)), min(k, q)
        if self.tipo == "soma":
            return sum(universo[:k]), sum(universo[-k:])
        if self.tipo == "sequencia":
            return 1, k
        if k == 1:
            return 0, 0
        return 1, universo[-1]-universo[0]

    def estado(self, universo, k):
        baixo, alto = self.limites(universo, k)
        if alto < self.minimo or baixo > self.maximo:
            return False
        if self.minimo <= baixo and alto <= self.maximo:
            return True
        return None


@dataclass(frozen=True)
class Grupo:
    op: str
    filhos: tuple
    caminho: str

    def aceita(self, jogo, conjunto_jogo):
        if self.op == "AND":
            return all(f.aceita(jogo, conjunto_jogo) for f in self.filhos)
        if self.op == "OR":
            return any(f.aceita(jogo, conjunto_jogo) for f in self.filhos)
        return not self.filhos[0].aceita(jogo, conjunto_jogo)

    def falhas(self, jogo, conjunto_jogo):
        if self.aceita(jogo, conjunto_jogo):
            return []
        if self.op == "NOT":
            return [f"{self.caminho} · condição NOT violada"]
        return [msg for filho in self.filhos for msg in filho.falhas(jogo, conjunto_jogo)]

    def _regras_and(self):
        for f in self.filhos:
            if isinstance(f, Regra):
                yield f
            elif f.op == "AND":
                yield from f._regras_and()

    def estado(self, universo, k):
        estados = [f.estado(universo, k) for f in self.filhos]
        if self.op == "NOT":
            return None if estados[0] is None else not estados[0]
        if self.op == "OR":
            return True if True in estados else False if all(e is False for e in estados) else None
        if False in estados:
            return False
        # Intersectar intervalos somente em conjunções efetivas, nunca atravessar OR/NOT.
        intervalos, fixas, excluidas = {}, set(), set()
        for r in self._regras_and():
            chave = ("contagem", r.conjunto) if r.conjunto is not None else (r.tipo, None)
            baixo, alto = intervalos.get(chave, r.limites(universo, k))
            baixo, alto = max(baixo, r.minimo), min(alto, r.maximo)
            if baixo > alto:
                return False
            intervalos[chave] = baixo, alto
            if r.conjunto is not None:
                if r.minimo == len(r.conjunto):
                    fixas.update(r.conjunto)
                if r.maximo == 0:
                    excluidas.update(r.conjunto)
        if (fixas & excluidas or not fixas.issubset(universo) or len(fixas) > k
                or len(set(universo) - excluidas) < k):
            return False
        return True if all(e is True for e in estados) else None


@dataclass(frozen=True)
class Filtro:
    modalidade: str
    definicao: dict
    raiz: Regra | Grupo
    regras: int
    minimo: int
    maximo: int
    aposta_min: int
    aposta_max: int

    def _jogo(self, jogo):
        jogo = _numeros(jogo, self.minimo, self.maximo)
        if not self.aposta_min <= len(jogo) <= self.aposta_max:
            raise ValueError("Quantidade de dezenas incompatível com a modalidade.")
        return jogo

    def __call__(self, jogo):
        jogo = self._jogo(jogo)
        return self.raiz.aceita(jogo, frozenset(jogo))

    def explicar(self, jogo):
        jogo = self._jogo(jogo)
        return self.raiz.falhas(jogo, frozenset(jogo))


def compilar_filtro(modalidade, definicao):
    """Valida estritamente a árvore, limites e tipos; nunca executa texto como código."""
    if modalidade not in MODALIDADES_FILTROS:
        raise ValueError("Esta modalidade ainda não possui filtros numéricos de urna simples.")
    cfg = LOTERIAS[modalidade]
    minimo, maximo = cfg.get("min_numero", 1), cfg["max_numero"]
    universo = tuple(range(minimo, maximo+1))
    linhas, colunas = limites_grade(modalidade)
    cont = {"nos": 0, "regras": 0}

    def construir(no, profundidade, caminho):
        cont["nos"] += 1
        if cont["nos"] > MAX_NOS or profundidade > MAX_PROFUNDIDADE:
            raise ValueError("Árvore de filtros excede os limites de tamanho ou profundidade.")
        if not isinstance(no, dict):
            raise ValueError("Cada filtro deve ser uma regra ou um grupo.")
        if "op" in no:
            op, filhos = no["op"], no.get("regras")
            if (set(no) != {"op", "regras"} or op not in ("AND", "OR", "NOT")
                    or not isinstance(filhos, list) or not filhos or len(filhos) > MAX_NOS
                    or op == "NOT" and len(filhos) != 1):
                raise ValueError("Grupo inválido: AND/OR precisam de filhos; NOT, exatamente um.")
            pares = [construir(f, profundidade+1, f"{caminho}.{i+1}") for i, f in enumerate(filhos)]
            return {"op": op, "regras": [a for a, _ in pares]}, Grupo(op, tuple(b for _, b in pares), caminho)
        tipo = no.get("tipo")
        if not isinstance(tipo, str) or tipo not in TIPOS:
            raise ValueError("Tipo de filtro desconhecido.")
        cont["regras"] += 1
        if cont["regras"] > MAX_REGRAS:
            raise ValueError("Quantidade de regras excede o limite.")
        campos = {"tipo"} if tipo in ("fixas", "excluidas") else {"tipo", "minimo", "maximo"}
        normal = {"tipo": tipo}
        nums, indice = (), None
        if tipo in COM_NUMEROS:
            campos.add("numeros")
            nums = _numeros(no.get("numeros"), minimo, maximo)
            if not nums:
                raise ValueError("Informe ao menos uma dezena para o grupo.")
            normal["numeros"] = list(nums)
        if tipo in COM_INDICE:
            campos.add("indice")
            teto = {"linha": linhas, "coluna": colunas, "quadrante": 4, "multiplos": max(2,maximo)}[tipo]
            indice = _int(no.get("indice"), "Índice", 2 if tipo == "multiplos" else 1, teto)
            normal["indice"] = indice
        if set(no) != campos:
            raise ValueError(f"Campos inválidos para o filtro {TIPOS[tipo]}.")
        if tipo == "fixas":
            baixo = alto = len(nums)
        elif tipo == "excluidas":
            baixo = alto = 0
        else:
            teto = (sum(universo[-cfg["aposta_max"]:]) if tipo == "soma" else
                    maximo-minimo if tipo in ("salto_min", "salto_max", "amplitude") else cfg["aposta_max"])
            baixo = _int(no.get("minimo"), "Mínimo", 0, teto)
            alto = _int(no.get("maximo"), "Máximo", 0, teto)
            if baixo > alto:
                raise ValueError("Mínimo maior que máximo.")
            normal.update(minimo=baixo, maximo=alto)
        conjunto = None if tipo in METRICAS else _conjunto(tipo, nums, indice, universo, minimo, linhas, colunas)
        return normal, Regra(tipo, baixo, alto, conjunto, caminho)

    normal, raiz = construir(definicao, 1, "1")
    return Filtro(modalidade, normal, raiz, cont["regras"], minimo, maximo,
                  cfg["aposta_min"], cfg["aposta_max"])


def diagnosticar(filtro, k, universo=None):
    """Prova incompatibilidade por limites ou enumeração; fora disso, indeterminado."""
    _int(k, "Dezenas por jogo", filtro.aposta_min, filtro.aposta_max)
    if universo is None:
        universo = range(filtro.minimo, filtro.maximo+1)
    universo = _numeros(universo, filtro.minimo, filtro.maximo)
    if len(universo) < k:
        raise ValueError("Universo tem menos dezenas que o bilhete.")
    total = comb(len(universo), k)
    estado = filtro.raiz.estado(universo, k)
    if estado is not None:
        aprovados, metodo = total if estado else 0, "limites lógicos"
    elif total <= MAX_DIAGNOSTICO and total * filtro.regras <= MAX_OPERACOES_DIAGNOSTICO:
        aprovados = sum(filtro.raiz.aceita(j, frozenset(j)) for j in combinations(universo, k))
        metodo = "enumeração exata"
    else:
        aprovados, metodo = None, "limite de enumeração"
    return {"total": total, "aprovados": aprovados, "metodo": metodo,
            "situacao": "indeterminado" if aprovados is None else "compativel" if aprovados else "incompativel"}
