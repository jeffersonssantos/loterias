"""Registros imutáveis de experimentos executados pelo próprio servidor."""
from datetime import datetime, timezone
from hashlib import sha256
import json

from loterias_core import conectar
from motor_backtest import MODALIDADES_BACKTEST

TIPOS = {"probabilidade":"Probabilidade de matrizes", "diagnostico":"Diagnóstico temporal",
         "estrategias":"Laboratório de estratégias", "orcamento":"Otimização por limite"}
MAX_EXPERIMENTOS = 50
MAX_BYTES = 4*1024*1024
MAX_TOTAL_BYTES = 32*1024*1024


def _id(i):
    if type(i) is not int or not 1 <= i < 2**63:
        raise ValueError("Identificador de experimento inválido.")
    return i


def _modalidade(mod):
    if mod not in MODALIDADES_BACKTEST:
        raise ValueError("Modalidade não disponível.")


def _serializar(r):
    return json.dumps(r, ensure_ascii=False, sort_keys=True, separators=(",",":"),allow_nan=False)


def resumo(tipo,r):
    if tipo=="probabilidade":
        return {"indicador":"Probabilidade por sorteio","valor":r["probabilidade"],
                "unidade":"proporção","metodo":r["metodo"]}
    if tipo=="diagnostico":
        return {"indicador":"Sobreposição média","valor":r["media"],"unidade":"dezenas",
                "pares":r["pares"]}
    if tipo=="estrategias":
        return {"indicador":"Diferença para aleatório no teste",
                "valor":r["teste"]["metodos"][r["escolhido"]]["delta_aleatorio"],
                "unidade":"acertos/bilhete","escolhido":r["escolhido"]}
    if tipo=="orcamento":
        return {"indicador":"Cobertura condicional","valor":r["cobertura"]["percentual"],
                "unidade":"%","bilhetes":len(r["jogos"])}
    raise ValueError("Tipo de experimento inválido.")


def salvar_experimento(mod,tipo,nome,resultado):
    _modalidade(mod)
    nome=nome.strip()
    if not 1 <= len(nome) <= 80:
        raise ValueError("Nome do experimento: informe de 1 a 80 caracteres.")
    if not isinstance(resultado,dict) or not resultado.get("versao"):
        raise ValueError("Resultado inválido.")
    sintese=_serializar(resumo(tipo,resultado))
    dados=_serializar(resultado)
    tamanho=len(dados.encode("utf-8"))
    if tamanho>MAX_BYTES:
        raise ValueError("Relatório excede 4 MiB; reduza o recorte.")
    assinatura=sha256(dados.encode("utf-8")).hexdigest()
    with conectar() as conn:
        conn.execute("BEGIN IMMEDIATE")
        n,total=conn.execute("SELECT COUNT(*),COALESCE(SUM(tamanho),0) FROM experimentos WHERE modalidade=?",(mod,)).fetchone()
        if n>=MAX_EXPERIMENTOS or total+tamanho>MAX_TOTAL_BYTES:
            raise ValueError("Limite de armazenamento: 50 experimentos ou 32 MiB por modalidade.")
        cur=conn.execute("""INSERT INTO experimentos(modalidade,tipo,nome,criado_em,assinatura,resumo,resultado,tamanho)
                             VALUES (?,?,?,?,?,?,?,?)""",
                         (mod,tipo,nome,datetime.now(timezone.utc).isoformat(),assinatura,sintese,dados,tamanho))
        return cur.lastrowid


def listar_experimentos(mod):
    _modalidade(mod)
    with conectar() as conn:
        rows=conn.execute("""SELECT id,tipo,nome,criado_em,assinatura,resumo,tamanho FROM experimentos
                              WHERE modalidade=? ORDER BY id DESC""",(mod,)).fetchall()
    return [dict(id=i,tipo=t,nome=n,criado_em=d,assinatura=h,resumo=json.loads(s),tamanho=z)
            for i,t,n,d,h,s,z in rows]


def obter_experimento(mod,i):
    _modalidade(mod)
    with conectar() as conn:
        row=conn.execute("""SELECT tipo,nome,criado_em,assinatura,resumo,resultado,tamanho FROM experimentos
                             WHERE modalidade=? AND id=?""",(mod,_id(i))).fetchone()
    if not row:
        raise ValueError("Experimento não encontrado nesta modalidade.")
    t,n,d,h,s,r,z=row
    if sha256(r.encode("utf-8")).hexdigest()!=h:
        raise ValueError("Integridade do relatório comprometida.")
    return dict(id=i,modalidade=mod,tipo=t,nome=n,criado_em=d,assinatura=h,
                resumo=json.loads(s),resultado=json.loads(r),tamanho=z)


def excluir_experimento(mod,i):
    _modalidade(mod)
    with conectar() as conn:
        if conn.execute("DELETE FROM experimentos WHERE modalidade=? AND id=?",(mod,_id(i))).rowcount!=1:
            raise ValueError("Experimento não encontrado nesta modalidade.")
