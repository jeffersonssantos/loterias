# caixa_api.py
"""
Integração com a API pública de resultados das Loterias Caixa.

IMPORTANTE — leia antes de usar:
Este módulo consome um serviço da Caixa Econômica Federal que NÃO possui
documentação oficial estável nem contrato de API garantido. Projetos de
código aberto usam esse mesmo endereço há anos, mas os nomes de campo do
JSON de resposta já mudaram no passado sem aviso. Por isso:

  - Todo o parsing abaixo é DEFENSIVO: tenta múltiplos nomes de campo
    possíveis antes de desistir, e nunca deixa o programa quebrar
    silenciosamente — sempre levanta um erro claro (RespostaApiInvalida)
    explicando o que não bateu.
  - Se a Caixa mudar o formato do retorno, o sintoma mais provável é o
    erro "Não foi possível interpretar a resposta da API...". Se isso
    acontecer, será preciso ajustar as listas CAMPOS_* abaixo.

Este módulo não foi testado contra a API real durante o desenvolvimento,
pois o ambiente onde este código foi escrito não tem acesso à internet
externa (apenas a alguns domínios liberados). Ele foi testado com
respostas simuladas (mocks) que reproduzem o formato documentado por
projetos de terceiros que usam essa mesma API. Teste na sua máquina e
avise se algo não funcionar — provavelmente é só um nome de campo
diferente do esperado.

ATENÇÃO EXTRA para Dupla-Sena e +Milionária: os nomes de campo para o
2º sorteio (Dupla-Sena) e para os trevos (+Milionária) em
CAMPOS_DEZENAS_SEGUNDO_SORTEIO e CAMPOS_TREVOS são ESPECULATIVOS — não
encontrei uma fonte que confirmasse os nomes exatos usados pela API real
para esses dois campos específicos (diferente dos demais campos deste
arquivo, que seguem convenções documentadas por projetos de terceiros).
Se a atualização via API não trouxer o 2º sorteio ou os trevos mesmo
funcionando para o resto, é aqui que provavelmente precisa de ajuste —
veja o JSON retornado pela API (ex.: com um print de depuração) e
adicione o nome de campo correto à lista correspondente.
"""

import requests

BASE_URL = "https://servicebus2.caixa.gov.br/portaldeloterias/api"

# Nome da modalidade na URL da API da Caixa, por modalidade do nosso sistema.
SLUGS_API = {
    "lotofacil": "lotofacil",
    "megasena": "megasena",
    "quina": "quina",
    "lotomania": "lotomania",
    "timemania": "timemania",
    "diadesorte": "diadesorte",
    "duplasena": "duplasena",
    "maismilionaria": "maismilionaria",
    "supersete": "supersete",
}

# Modalidades onde a ORDEM das dezenas retornadas importa (não deve ser
# reordenada) — só a Super Sete, onde cada posição é uma coluna distinta.
MODALIDADES_ORDEM_IMPORTA = {"supersete"}

# Nomes de campo possíveis no JSON de resposta, em ordem de prioridade.
# A API oficial da Caixa e os espelhos de terceiros usam nomes diferentes.
CAMPOS_CONCURSO = ["numero", "concurso"]
CAMPOS_DATA = ["dataApuracao", "data"]
CAMPOS_DEZENAS = ["listaDezenas", "dezenas", "dezenasSorteadasOrdemSorteio"]

# Campos ADICIONAIS, só usados por modalidades com estrutura extra:
#   - Dupla-Sena: um segundo sorteio no mesmo concurso.
#   - +Milionária: os trevos (segunda urna).
# Nomes especulativos (não confirmados contra a API real — ver aviso no
# topo do arquivo). Se a importação via API falhar especificamente para
# essas duas modalidades, é provável que seja aqui que precise ajustar.
CAMPOS_DEZENAS_SEGUNDO_SORTEIO = [
    "listaDezenasSegundoSorteio", "dezenasSegundoSorteio", "listaDezenasSegundoSorteioOrdemSorteio",
]
CAMPOS_TREVOS = ["trevos", "listaTrevos", "dezenasTrevo", "trevosSorteados", "trevosSorteadosOrdemSorteio"]

TIMEOUT_SEGUNDOS = 15


class RespostaApiInvalida(Exception):
    """Levantado quando a resposta da API não pode ser interpretada."""


class ErroConexaoApi(Exception):
    """Levantado quando não foi possível conectar à API da Caixa."""


def _primeiro_campo(dado, nomes_possiveis):
    for nome in nomes_possiveis:
        if nome in dado and dado[nome] not in (None, ""):
            return dado[nome]
    return None


def _normalizar_resposta(dado, modalidade):
    """
    Converte o JSON cru da API em {"concurso": str, "data": str, "bolas":
    [int, ...]}, com duas chaves extras OPCIONAIS quando a modalidade tem
    estrutura adicional: "bolas_2" (2º sorteio da Dupla-Sena) e "extras"
    (trevos da +Milionária) — None quando não encontrados ou não aplicáveis.
    """
    concurso = _primeiro_campo(dado, CAMPOS_CONCURSO)
    data = _primeiro_campo(dado, CAMPOS_DATA)
    dezenas_bruto = _primeiro_campo(dado, CAMPOS_DEZENAS)

    if concurso is None or data is None or dezenas_bruto is None:
        campos_encontrados = list(dado.keys())
        raise RespostaApiInvalida(
            f"Não foi possível interpretar a resposta da API para '{modalidade}'. "
            f"Campos esperados (concurso/data/dezenas) não encontrados. "
            f"Campos recebidos: {campos_encontrados}"
        )

    manter_ordem = modalidade in MODALIDADES_ORDEM_IMPORTA
    try:
        if manter_ordem:
            bolas = [int(d) for d in dezenas_bruto]
        else:
            bolas = sorted(int(d) for d in dezenas_bruto)
    except (ValueError, TypeError) as e:
        raise RespostaApiInvalida(
            f"Não foi possível converter as dezenas retornadas pela API em números: {dezenas_bruto!r} ({e})"
        )

    resultado = {
        "concurso": str(int(concurso)),
        "data": str(data),
        "bolas": bolas,
    }

    if modalidade == "duplasena":
        segundo_bruto = _primeiro_campo(dado, CAMPOS_DEZENAS_SEGUNDO_SORTEIO)
        if segundo_bruto:
            try:
                resultado["bolas_2"] = sorted(int(d) for d in segundo_bruto)
            except (ValueError, TypeError):
                resultado["bolas_2"] = None
        else:
            resultado["bolas_2"] = None

    if modalidade == "maismilionaria":
        trevos_bruto = _primeiro_campo(dado, CAMPOS_TREVOS)
        if trevos_bruto:
            try:
                resultado["extras"] = sorted(int(d) for d in trevos_bruto)
            except (ValueError, TypeError):
                resultado["extras"] = None
        else:
            resultado["extras"] = None

    return resultado


def buscar_concurso(modalidade, numero_concurso=None):
    """
    Busca um concurso específico (ou o mais recente, se numero_concurso
    for None) na API da Caixa. Retorna {"concurso", "data", "bolas"}.

    Lança ErroConexaoApi se a requisição falhar (rede, timeout, HTTP erro)
    e RespostaApiInvalida se a resposta vier em formato inesperado.
    """
    if modalidade not in SLUGS_API:
        raise ValueError(f"Modalidade '{modalidade}' não tem integração com a API da Caixa configurada.")

    slug = SLUGS_API[modalidade]
    url = f"{BASE_URL}/{slug}" if numero_concurso is None else f"{BASE_URL}/{slug}/{numero_concurso}"

    try:
        resposta = requests.get(url, timeout=TIMEOUT_SEGUNDOS)
        resposta.raise_for_status()
    except requests.exceptions.RequestException as e:
        raise ErroConexaoApi(f"Falha ao conectar à API da Caixa em {url}: {e}")

    try:
        dado = resposta.json()
    except ValueError as e:
        raise RespostaApiInvalida(f"A API não retornou um JSON válido: {e}")

    return _normalizar_resposta(dado, modalidade)


def buscar_ultimo_concurso(modalidade):
    """Busca o concurso mais recente disponível na API da Caixa."""
    return buscar_concurso(modalidade, numero_concurso=None)