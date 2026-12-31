"""Persistência dos perfis no banco local; independente do Flask."""
import json
import sqlite3
from datetime import datetime, timezone

from loterias_core import conectar
from motor_filtros import compilar_filtro, MODALIDADES_FILTROS

MAX_PERFIS = 100


def listar_perfis(modalidade):
    if modalidade not in MODALIDADES_FILTROS:
        return []
    with conectar() as conn:
        return [{"id": i, "nome": n} for i,n in conn.execute(
            "SELECT id, nome FROM perfis_filtros WHERE modalidade=? ORDER BY nome, id", (modalidade,))]


def _id(perfil_id):
    if type(perfil_id) is not int or not 1 <= perfil_id < 2**63:
        raise ValueError("Identificador de perfil inválido.")
    return perfil_id


def obter_perfil(modalidade, perfil_id):
    with conectar() as conn:
        row = conn.execute("SELECT nome, definicao FROM perfis_filtros WHERE modalidade=? AND id=?",
                           (modalidade, _id(perfil_id))).fetchone()
    if row is None:
        raise ValueError("Perfil não encontrado para esta modalidade.")
    nome, definicao = row
    return {"id": perfil_id, "nome": nome, "filtro": compilar_filtro(modalidade, json.loads(definicao))}


def salvar_perfil(modalidade, nome, definicao, perfil_id=None):
    nome = nome.strip()
    if not nome or len(nome) > 80 or any(ord(c) < 32 for c in nome):
        raise ValueError("Informe um nome de perfil de 1 a 80 caracteres.")
    filtro = compilar_filtro(modalidade, definicao)
    dados = json.dumps(filtro.definicao, ensure_ascii=False, separators=(",", ":"))
    agora = datetime.now(timezone.utc).isoformat()
    try:
        with conectar() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if perfil_id is None:
                total = conn.execute("SELECT COUNT(*) FROM perfis_filtros WHERE modalidade=?", (modalidade,)).fetchone()[0]
                if total >= MAX_PERFIS:
                    raise ValueError("Limite de perfis desta modalidade atingido.")
                cur = conn.execute(
                    "INSERT INTO perfis_filtros(modalidade,nome,definicao,atualizado_em) VALUES (?,?,?,?)",
                    (modalidade, nome, dados, agora))
                return cur.lastrowid
            cur = conn.execute("UPDATE perfis_filtros SET nome=?, definicao=?, atualizado_em=? WHERE id=? AND modalidade=?",
                               (nome, dados, agora, _id(perfil_id), modalidade))
            if cur.rowcount != 1:
                raise ValueError("Perfil não encontrado para esta modalidade.")
            return perfil_id
    except sqlite3.IntegrityError as exc:
        raise ValueError("Já existe um perfil com esse nome nesta modalidade.") from exc


def excluir_perfil(modalidade, perfil_id):
    with conectar() as conn:
        cur = conn.execute("DELETE FROM perfis_filtros WHERE modalidade=? AND id=?", (modalidade, _id(perfil_id)))
        if cur.rowcount != 1:
            raise ValueError("Perfil não encontrado para esta modalidade.")
