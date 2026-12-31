"""CRUD local de matrizes, sem dependência do Flask."""
import json
import sqlite3
from datetime import datetime,timezone

from loterias_core import conectar
from motor_matrizes import MODALIDADES_MATRIZES,documento_matriz

MAX_MATRIZES=100


def _id(i):
    if type(i) is not int or not 1<=i<2**63:
        raise ValueError("Identificador de matriz inválido.")
    return i


def listar_matrizes(modalidade):
    if modalidade not in MODALIDADES_MATRIZES:
        return []
    with conectar() as conn:
        return [{"id":i,"nome":nome,"quantidade":q,"dezenas":k,"atualizado_em":d}
                for i,nome,q,k,d in conn.execute(
                    """SELECT id,nome,quantidade,dezenas,atualizado_em FROM matrizes_salvas
                       WHERE modalidade=? ORDER BY nome,id""",(modalidade,))]


def obter_matriz(modalidade,matriz_id):
    with conectar() as conn:
        row=conn.execute("SELECT nome,jogos,contexto FROM matrizes_salvas WHERE modalidade=? AND id=?",
                         (modalidade,_id(matriz_id))).fetchone()
    if row is None:
        raise ValueError("Matriz não encontrada para esta modalidade.")
    nome,jogos,contexto=row
    doc=documento_matriz(modalidade,nome,json.loads(jogos),json.loads(contexto) if contexto else None)
    return {**doc,"id":matriz_id}


def salvar_matriz(modalidade,nome,jogos,contexto=None,matriz_id=None):
    doc=documento_matriz(modalidade,nome,jogos,contexto)
    jogos=doc["jogos"]
    dados=json.dumps(jogos,separators=(",",":"))
    ctx=json.dumps(doc["contexto"],separators=(",",":")) if doc["contexto"] is not None else None
    agora=datetime.now(timezone.utc).isoformat()
    try:
        with conectar() as conn:
            conn.execute("BEGIN IMMEDIATE")
            args=(doc["nome"],dados,ctx,len(jogos),len(jogos[0]),agora)
            if matriz_id is None:
                n=conn.execute("SELECT COUNT(*) FROM matrizes_salvas WHERE modalidade=?",(modalidade,)).fetchone()[0]
                if n>=MAX_MATRIZES:
                    raise ValueError("Limite de matrizes desta modalidade atingido.")
                cur=conn.execute("""INSERT INTO matrizes_salvas(modalidade,nome,jogos,contexto,quantidade,dezenas,atualizado_em)
                                    VALUES (?,?,?,?,?,?,?)""",(modalidade,*args))
                return cur.lastrowid
            cur=conn.execute("""UPDATE matrizes_salvas SET nome=?,jogos=?,contexto=?,quantidade=?,dezenas=?,atualizado_em=?
                                WHERE modalidade=? AND id=?""",(*args,modalidade,_id(matriz_id)))
            if cur.rowcount!=1:
                raise ValueError("Matriz não encontrada para esta modalidade.")
            return matriz_id
    except sqlite3.IntegrityError as exc:
        raise ValueError("Já existe uma matriz com esse nome nesta modalidade.") from exc


def excluir_matriz(modalidade,matriz_id):
    with conectar() as conn:
        cur=conn.execute("DELETE FROM matrizes_salvas WHERE modalidade=? AND id=?",(modalidade,_id(matriz_id)))
        if cur.rowcount!=1:
            raise ValueError("Matriz não encontrada para esta modalidade.")
