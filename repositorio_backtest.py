"""Retrato SQLite limitado ao período necessário para o backtest."""
import json

from loterias_core import conectar
from motor_backtest import Registro, parametros_backtest
from dataclasses import asdict


def carregar_registros(p):
    """Uma única consulta materializada; nenhuma leitura durante a simulação."""
    p = parametros_backtest(**asdict(p))
    with conectar() as conn:
        rows = conn.execute("""
            SELECT concurso, numero_sorteio, data, bolas, origem
            FROM sorteios
            WHERE modalidade=? AND CAST(concurso AS INTEGER) BETWEEN ? AND ?
            ORDER BY CAST(concurso AS INTEGER), numero_sorteio
        """, (p.modalidade, max(1, p.inicio-p.janela), p.fim)).fetchall()
    registros = []
    for c, s, d, bolas, origem in rows:
        try:
            numeros = json.loads(bolas)
            if not isinstance(numeros, list):
                raise ValueError
            registros.append(Registro(int(c), s, d, tuple(numeros), origem))
        except (ValueError, TypeError) as exc:
            raise ValueError("Há um registro inválido no banco; revise a sincronização.") from exc
    return tuple(registros)
