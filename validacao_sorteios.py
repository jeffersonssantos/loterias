"""Regras de integridade compartilhadas entre Excel, API e SQLite."""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from config_loterias import LOTERIAS


class SorteioInvalido(ValueError):
    """Resultado incompleto ou fora das regras da modalidade."""


def inteiro(valor, campo):
    try:
        numero = Decimal(str(valor).strip())
        if not numero.is_finite() or abs(numero) > 2**31 - 1 or numero != numero.to_integral_value():
            raise ValueError
        return int(numero)
    except (InvalidOperation, ValueError, TypeError, OverflowError):
        raise SorteioInvalido(f"{campo} deve ser um inteiro válido.") from None


def concurso_valido(valor):
    numero = inteiro(valor, "Concurso")
    if numero <= 0 or numero > 2**31 - 1:
        raise SorteioInvalido("Número de concurso inválido.")
    return str(numero)


def data_valida(valor):
    if isinstance(valor, (date, datetime)):
        # NaT do pandas também pode se comportar como datetime.
        try:
            return valor.strftime("%d/%m/%Y")
        except (ValueError, TypeError):
            raise SorteioInvalido("Data inválida.") from None
    texto = str(valor).strip()
    for formato in ("%d/%m/%Y", "%Y-%m-%d", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(texto, formato).strftime("%d/%m/%Y")
        except ValueError:
            pass
    raise SorteioInvalido("Data ausente ou inválida.")


def _dezenas(valores, quantidade, minimo, maximo, campo, ordem_importa=False):
    if not isinstance(valores, (list, tuple)) or len(valores) != quantidade:
        raise SorteioInvalido(f"{campo}: esperados {quantidade} valores.")
    numeros = [inteiro(v, campo) for v in valores]
    if any(not minimo <= n <= maximo for n in numeros):
        raise SorteioInvalido(f"{campo}: valor fora de {minimo} a {maximo}.")
    if not ordem_importa and len(set(numeros)) != len(numeros):
        raise SorteioInvalido(f"{campo}: valores repetidos.")
    return numeros if ordem_importa else sorted(numeros)


def validar_sorteio(modalidade, concurso, data, bolas, rotulo=None, extras=None):
    if modalidade not in LOTERIAS:
        raise SorteioInvalido("Modalidade desconhecida.")
    cfg = LOTERIAS[modalidade]
    concurso = concurso_valido(concurso)
    data = data_valida(data)
    bolas = _dezenas(bolas, cfg["qtd_dezenas_sorteio"], cfg.get("min_numero", 1),
                     cfg["max_numero"], "Dezenas", modalidade == "supersete")
    if modalidade == "duplasena":
        if rotulo not in ("1º Sorteio", "2º Sorteio"):
            raise SorteioInvalido("Dupla-Sena: identificação do sorteio obrigatória.")
        numero_sorteio = 1 if rotulo == "1º Sorteio" else 2
    else:
        if rotulo not in (None, ""):
            raise SorteioInvalido("Rótulo não se aplica à modalidade.")
        rotulo, numero_sorteio = None, 1
    if modalidade == "maismilionaria":
        extras = _dezenas(extras, cfg["trevo_qtd_sorteio"], cfg["trevo_min_numero"],
                          cfg["trevo_max_numero"], "Trevos")
    elif extras is not None:
        raise SorteioInvalido("Extras não se aplicam à modalidade.")
    return concurso, data, bolas, rotulo, extras, numero_sorteio
