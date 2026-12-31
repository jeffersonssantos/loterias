# loterias_core.py
"""
Lógica central de leitura e análise de resultados de loteria.

A partir desta versão, os dados NÃO são mais lidos diretamente do Excel a
cada análise. Em vez disso:

  1. O Excel é importado para um banco SQLite local (loterias.db) — uma
     única vez, ou sempre que o Excel for atualizado.
  2. Todas as análises consultam o SQLite, que é muito mais rápido que
     reprocessar o Excel inteiro a cada clique.

Isso também prepara o terreno para, no futuro, alimentar o banco
diretamente pela API da Caixa em vez de um Excel manual — a função
`importar_sorteio` pode ser chamada tanto pelo importador de Excel quanto
por um futuro coletor da API, sem duplicar lógica.
"""

import json
import math
import os
import random
import sqlite3
import logging
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from collections import Counter
from itertools import combinations

import pandas as pd

from config_loterias import LOTERIAS

from validacao_sorteios import SorteioInvalido, concurso_valido, validar_sorteio

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = os.environ.get("LOTERIAS_DB_PATH", str(BASE_DIR / "loterias.db"))
logger = logging.getLogger(__name__)


# =====================================================================
# BANCO DE DADOS (SQLite)
# =====================================================================

@contextmanager
def conectar():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def _criar_tabelas(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sorteios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            modalidade TEXT NOT NULL,
            concurso TEXT NOT NULL,
            numero_sorteio INTEGER NOT NULL CHECK(numero_sorteio IN (1, 2)),
            data TEXT NOT NULL,
            bolas TEXT NOT NULL,
            rotulo TEXT,
            extras TEXT,
            origem TEXT NOT NULL,
            atualizado_em TEXT NOT NULL,
            UNIQUE(modalidade, concurso, numero_sorteio)
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sorteios_modalidade ON sorteios(modalidade)")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS metadados (
            modalidade TEXT PRIMARY KEY, atualizado_em TEXT, origem_mtime REAL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sorteios_quarentena (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            modalidade TEXT NOT NULL, concurso TEXT, origem TEXT NOT NULL,
            motivo TEXT NOT NULL, registro TEXT NOT NULL,
            registrado_em TEXT NOT NULL,
            UNIQUE(modalidade, origem, motivo, registro)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS falhas_sincronizacao (
            modalidade TEXT NOT NULL, concurso INTEGER NOT NULL,
            tentativas INTEGER NOT NULL DEFAULT 1, erro TEXT NOT NULL,
            PRIMARY KEY(modalidade, concurso)
        )
    """)


def _agora():
    return datetime.now(timezone.utc).isoformat()


def _quarentena(conn, modalidade, concurso, origem, motivo, registro):
    conn.execute("""
        INSERT OR IGNORE INTO sorteios_quarentena
        (modalidade, concurso, origem, motivo, registro, registrado_em)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (str(modalidade), str(concurso), origem, str(motivo),
          json.dumps(registro, ensure_ascii=False, default=str, sort_keys=True), _agora()))


def _backup_banco():
    caminho = Path(DB_PATH).resolve()
    pasta = caminho.parent / "backups"
    pasta.mkdir(exist_ok=True)
    destino = pasta / f"{caminho.stem}-antes-integridade-{uuid4().hex}.db"
    origem = sqlite3.connect(DB_PATH)
    copia = sqlite3.connect(destino)
    try:
        origem.backup(copia)
        if copia.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("O backup do banco não passou na verificação de integridade.")
    finally:
        copia.close()
        origem.close()
    logger.info("Backup de segurança: %s", destino)
    return destino


def inicializar_banco():
    """Migra o banco antigo, preservando um backup e os registros suspeitos."""
    with conectar() as conn:
        colunas = {r[1] for r in conn.execute("PRAGMA table_info(sorteios)")}
        if not colunas or "numero_sorteio" in colunas:
            _criar_tabelas(conn)
            return
        # Reserva escrita antes do backup e da reconstrução. A cópia usa
        # outra conexão de leitura e não altera o banco original.
        conn.execute("BEGIN IMMEDIATE")
        colunas = {r[1] for r in conn.execute("PRAGMA table_info(sorteios)")}
        if "numero_sorteio" in colunas:
            return
        _backup_banco()
        conn.execute("ALTER TABLE sorteios RENAME TO sorteios_legado_migracao")
        conn.execute("DROP INDEX IF EXISTS idx_sorteios_modalidade")
        _criar_tabelas(conn)
        cursor = conn.execute("SELECT * FROM sorteios_legado_migracao")
        nomes = [d[0] for d in cursor.description]
        candidatos = {}
        conflitos = set()
        for linha in cursor:
            r = dict(zip(nomes, linha))
            mod, concurso = r["modalidade"], r["concurso"]
            try:
                if mod == "supersete":
                    raise SorteioInvalido("Ordem original das colunas não verificável; reimportar da fonte.")
                dados = validar_sorteio(mod, concurso, r["data"], json.loads(r["bolas"]),
                                         r.get("rotulo"), json.loads(r["extras"]) if r.get("extras") else None)
            except (SorteioInvalido, ValueError, TypeError) as e:
                _quarentena(conn, mod, concurso, "legado", str(e), r)
                continue
            chave = (mod, dados[0], dados[5])
            if chave in conflitos:
                _quarentena(conn, mod, concurso, "legado", "Identidade conflitante", r)
            elif chave in candidatos and candidatos[chave][0] != dados:
                anterior = candidatos.pop(chave)[1]
                for registro in (anterior, r):
                    _quarentena(conn, mod, concurso, "legado", "Identidade conflitante", registro)
                conflitos.add(chave)
            else:
                candidatos.setdefault(chave, (dados, r))
        for (mod, _, _), (dados, _) in candidatos.items():
            _gravar_validado(conn, mod, dados, "legado")
        conn.execute("DROP TABLE sorteios_legado_migracao")
        # Reprocessar as planilhas após a migração para restaurar lacunas.
        conn.execute("DELETE FROM metadados")
        total = conn.execute("SELECT COUNT(*) FROM sorteios_quarentena").fetchone()[0]
        logger.warning("Migração concluída; %s registros em quarentena.", total)


def _gravar_validado(conn, modalidade, dados, origem):
    concurso, data, bolas, rotulo, extras, numero_sorteio = dados
    valores = (data, json.dumps(bolas), rotulo,
               json.dumps(extras) if extras is not None else None)
    anterior = conn.execute("""
        SELECT data, bolas, rotulo, extras, origem FROM sorteios
        WHERE modalidade=? AND concurso=? AND numero_sorteio=?
    """, (modalidade, concurso, numero_sorteio)).fetchone()
    if anterior:
        if anterior[:4] == valores:
            # Confirma a origem mais confiável mesmo sem mudar o resultado.
            if origem == "api" and anterior[4] != "api":
                conn.execute("""UPDATE sorteios SET origem=?, atualizado_em=?
                    WHERE modalidade=? AND concurso=? AND numero_sorteio=?""",
                    (origem, _agora(), modalidade, concurso, numero_sorteio))
            return "existente"
        if anterior[4] == "api" and origem != "api":
            _quarentena(conn, modalidade, concurso, origem,
                        "Divergência com resultado da API", dados)
            return "rejeitado"
        _quarentena(conn, modalidade, concurso, anterior[4],
                    "Versão anterior substituída", anterior[:4])
    conn.execute("""
        INSERT INTO sorteios
        (modalidade, concurso, numero_sorteio, data, bolas, rotulo, extras, origem, atualizado_em)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(modalidade, concurso, numero_sorteio) DO UPDATE SET
          data=excluded.data, bolas=excluded.bolas, rotulo=excluded.rotulo,
          extras=excluded.extras, origem=excluded.origem, atualizado_em=excluded.atualizado_em
    """, (modalidade, concurso, numero_sorteio, *valores, origem, _agora()))
    return "atualizado" if anterior else "inserido"


def _metadados_modalidade(modalidade):
    with conectar() as conn:
        cur = conn.execute(
            "SELECT atualizado_em, origem_mtime FROM metadados WHERE modalidade = ?",
            (modalidade,),
        )
        row = cur.fetchone()
    if row is None:
        return None
    return {"atualizado_em": row[0], "origem_mtime": row[1]}


def _registrar_atualizacao(modalidade, origem_mtime):
    agora = pd.Timestamp.now().isoformat()
    with conectar() as conn:
        conn.execute(
            """
            INSERT INTO metadados (modalidade, atualizado_em, origem_mtime)
            VALUES (?, ?, ?)
            ON CONFLICT(modalidade) DO UPDATE SET
                atualizado_em = excluded.atualizado_em,
                origem_mtime = excluded.origem_mtime
            """,
            (modalidade, agora, origem_mtime),
        )


def contar_sorteios(modalidade):
    with conectar() as conn:
        cur = conn.execute("SELECT COUNT(*) FROM sorteios WHERE modalidade = ?", (modalidade,))
        return cur.fetchone()[0]


def caminho_excel(modalidade):
    cfg = LOTERIAS[modalidade]
    base = Path(os.environ.get("LOTERIAS_DATA_DIR", str(BASE_DIR)))
    for nome in [cfg["arquivo"], *cfg.get("arquivos_alternativos", [])]:
        caminho = base / nome
        if caminho.is_file():
            return caminho
    return base / cfg["arquivo"]


def mtime_arquivo(modalidade):
    try:
        return caminho_excel(modalidade).stat().st_mtime
    except OSError:
        return None


def excel_precisa_reimportar(modalidade):
    """
    Decide se é preciso (re)importar o Excel para o banco: quando nunca
    foi importado, ou quando o arquivo Excel foi modificado desde a
    última importação.
    """
    mtime_atual = mtime_arquivo(modalidade)
    if mtime_atual is None:
        return False, None  # arquivo não existe; nada a importar

    meta = _metadados_modalidade(modalidade)
    if meta is None or meta["origem_mtime"] != mtime_atual:
        return True, mtime_atual
    return False, mtime_atual


# =====================================================================
# PARSING DE DATA
# =====================================================================

_COLUNAS_DATA_POSSIVEIS = [
    "Data Sorteio",
    "Data do Sorteio",
    "Data",
    "Dt Sorteio",
]


def _extrair_data_bruta(row, colunas_disponiveis):
    for col in _COLUNAS_DATA_POSSIVEIS:
        if col in colunas_disponiveis:
            return row.get(col, "")
    return ""


def parse_data(valor):
    """Converte qualquer valor de data em pandas.Timestamp, ou pd.NaT."""
    if valor is None:
        return pd.NaT
    try:
        if pd.isna(valor):
            return pd.NaT
    except (TypeError, ValueError):
        pass

    texto = str(valor).strip()
    if texto.lower() in ("", "nan", "nat"):
        return pd.NaT

    return pd.to_datetime(texto, dayfirst=True, errors="coerce")


def formatar_data(valor):
    """Formata uma data para exibição (dd/mm/aaaa), ou mensagem amigável."""
    dt = parse_data(valor)
    if pd.isna(dt):
        return "data não informada"
    return dt.strftime("%d/%m/%Y")


def normalizar_concurso(valor):
    """Normaliza exclusivamente um identificador válido de concurso."""
    return concurso_valido(valor)


# =====================================================================
# IMPORTAÇÃO DO EXCEL PARA O BANCO
# =====================================================================

def _ler_sorteios_do_excel(modalidade):
    """Lê as colunas esperadas sem converter dados inválidos silenciosamente."""
    cfg = LOTERIAS[modalidade]
    grupos = cfg.get("grupos_sorteio") or [(None, cfg["colunas_bolas"])]
    colunas_extras = cfg.get("colunas_trevos", [])
    dados = pd.read_excel(caminho_excel(modalidade), sheet_name=None)
    abas_validas = 0
    for aba, df in dados.items():
        df.columns = [str(c).strip() for c in df.columns]
        colunas = set(df.columns)
        exigidas = {"Concurso", *colunas_extras, *(c for _, cols in grupos for c in cols)}
        if not exigidas.issubset(colunas) or not colunas.intersection(_COLUNAS_DATA_POSSIVEIS):
            logger.warning("Aba ignorada por estrutura incompatível: %s", aba)
            continue
        abas_validas += 1
        for indice, row in df.iterrows():
            concurso = row.get("Concurso")
            data = _extrair_data_bruta(row, colunas)
            extras = [row[c] for c in colunas_extras] if colunas_extras else None
            for rotulo, cols in grupos:
                yield aba, indice + 2, concurso, data, [row[c] for c in cols], rotulo, extras
    if not abas_validas:
        raise SorteioInvalido("Nenhuma aba possui as colunas esperadas.")


def importar_excel_para_banco(modalidade):
    """Valida, deduplica por identidade e guarda divergências em quarentena."""
    inicializar_banco()
    total = rejeitados = duplicados = 0
    candidatos = {}
    conflitos = set()
    contagens = Counter()
    mtime = mtime_arquivo(modalidade)
    with conectar() as conn:
        for aba, linha, concurso, data, bolas, rotulo, extras in _ler_sorteios_do_excel(modalidade):
            total += 1
            registro = dict(aba=aba, linha=linha, concurso=concurso, data=data,
                            bolas=bolas, rotulo=rotulo, extras=extras)
            try:
                dados = validar_sorteio(modalidade, concurso, data, bolas, rotulo, extras)
            except SorteioInvalido as e:
                rejeitados += 1
                _quarentena(conn, modalidade, concurso, "excel", str(e), registro)
                continue
            chave = (dados[0], dados[5])
            if chave in conflitos:
                rejeitados += 1
                _quarentena(conn, modalidade, concurso, "excel", "Abas conflitantes", registro)
            elif chave in candidatos:
                anterior, reg_anterior = candidatos[chave]
                if anterior == dados:
                    duplicados += 1
                else:
                    rejeitados += 2
                    candidatos.pop(chave)
                    conflitos.add(chave)
                    for reg in (reg_anterior, registro):
                        _quarentena(conn, modalidade, concurso, "excel", "Abas conflitantes", reg)
            else:
                candidatos[chave] = dados, registro
        for dados, _ in candidatos.values():
            contagens[_gravar_validado(conn, modalidade, dados, "excel")] += 1
        if mtime != mtime_arquivo(modalidade):
            raise RuntimeError("A planilha mudou durante a importação; tente novamente.")
        conn.execute("""
            INSERT INTO metadados(modalidade, atualizado_em, origem_mtime) VALUES(?, ?, ?)
            ON CONFLICT(modalidade) DO UPDATE SET
              atualizado_em=excluded.atualizado_em, origem_mtime=excluded.origem_mtime
        """, (modalidade, _agora(), mtime))
    rejeitados += contagens["rejeitado"]
    logger.info("Importação %s: %s inseridos, %s atualizados, %s rejeitados",
                modalidade, contagens["inserido"], contagens["atualizado"], rejeitados)
    return {"inseridos": contagens["inserido"], "atualizados": contagens["atualizado"],
            "ja_existentes": duplicados + contagens["existente"], "rejeitados": rejeitados,
            "total_no_excel": total}


def sincronizar_se_necessario(modalidade):
    """
    Importa o Excel para o banco somente se ele ainda não foi importado
    ou se foi modificado desde a última importação. Retorna True se uma
    (re)importação foi executada, False se o banco já estava em dia.
    """
    precisa, _ = excel_precisa_reimportar(modalidade)
    if precisa:
        importar_excel_para_banco(modalidade)
        return True
    return False


# =====================================================================
# ATUALIZAÇÃO VIA API DA CAIXA
# =====================================================================
#
# Este bloco busca concursos novos diretamente na API pública da Caixa,
# como alternativa (ou complemento) a atualizar o Excel manualmente.
# Ele reaproveita a MESMA tabela `sorteios` usada pela importação do
# Excel — não importa de onde um sorteio veio, ele é tratado da mesma
# forma por todas as análises.

def _inserir_sorteio(modalidade, concurso, data_bruta, bolas, rotulo=None, extras=None):
    dados = validar_sorteio(modalidade, concurso, data_bruta, bolas, rotulo, extras)
    inicializar_banco()
    with conectar() as conn:
        conn.execute("BEGIN IMMEDIATE")
        return _gravar_validado(conn, modalidade, dados, "api") == "inserido"


def ultimo_concurso_no_banco(modalidade):
    with conectar() as conn:
        return conn.execute("SELECT COALESCE(MAX(CAST(concurso AS INTEGER)), 0) FROM sorteios WHERE modalidade=?",
                            (modalidade,)).fetchone()[0]


def _concursos_completos(conn, modalidade):
    quantidade = 2 if modalidade == "duplasena" else 1
    return {int(r[0]) for r in conn.execute("""
        SELECT concurso FROM sorteios WHERE modalidade=? GROUP BY concurso
        HAVING COUNT(*)=?
    """, (modalidade, quantidade))}


def _gravar_concurso_api(modalidade, resultado, esperado):
    concurso = concurso_valido(resultado["concurso"])
    if concurso != str(esperado):
        raise SorteioInvalido(f"API devolveu concurso {concurso}, esperado {esperado}.")
    grupos = [validar_sorteio(modalidade, concurso, resultado["data"], resultado["bolas"],
               "1º Sorteio" if modalidade == "duplasena" else None, resultado.get("extras"))]
    if modalidade == "duplasena":
        grupos.append(validar_sorteio(modalidade, concurso, resultado["data"],
                                     resultado.get("bolas_2"), "2º Sorteio"))
    with conectar() as conn:
        conn.execute("BEGIN IMMEDIATE")
        estados = [_gravar_validado(conn, modalidade, d, "api") for d in grupos]
        conn.execute("DELETE FROM falhas_sincronizacao WHERE modalidade=? AND concurso=?",
                     (modalidade, esperado))
    return "inserido" if "inserido" in estados else "atualizado" if "atualizado" in estados else "existente"


def atualizar_via_api_caixa(modalidade, max_concursos_novos=50):
    """Busca lacunas em lotes, priorizando concursos recentes e falhas menos repetidas."""
    import caixa_api
    if not 1 <= max_concursos_novos <= 200:
        raise ValueError("O limite deve estar entre 1 e 200.")
    inicializar_banco()
    try:
        mais_recente = caixa_api.buscar_ultimo_concurso(modalidade)
        ultimo_api = int(concurso_valido(mais_recente["concurso"]))
        if ultimo_api > 100_000:
            raise SorteioInvalido("Concurso recente acima do limite de segurança da sincronização.")
    except (caixa_api.ErroConexaoApi, caixa_api.RespostaApiInvalida, SorteioInvalido) as e:
        return {"sucesso": False, "erro_geral": str(e), "novos_inseridos": 0, "erros": []}

    antes = ultimo_concurso_no_banco(modalidade)
    with conectar() as conn:
        completos = _concursos_completos(conn, modalidade)
        tentativas = dict(conn.execute(
            "SELECT concurso, tentativas FROM falhas_sincronizacao WHERE modalidade=?", (modalidade,)))
    faltantes = [n for n in range(1, ultimo_api + 1) if n not in completos]
    faltantes.sort(key=lambda n: (tentativas.get(n, 0), -n))
    # Uma falha persistente não bloqueia todo o histórico; ao mesmo tempo,
    # reserva-se uma vaga para recuperar falhas transitórias a cada lote.
    falhas = sorted((n for n in faltantes if n != ultimo_api and n in tentativas),
                    key=lambda n: (tentativas[n], -n))
    if falhas and max_concursos_novos > 2:
        faltantes.remove(falhas[0])
        faltantes.insert(0, falhas[0])
    # Sempre reconcilia o último resultado; os demais slots preenchem lacunas.
    lote = [ultimo_api] + [n for n in faltantes if n != ultimo_api][:max_concursos_novos - 1]
    # Com limite de 1 e último já presente, usa o único slot para uma lacuna.
    if max_concursos_novos == 1 and ultimo_api in completos and faltantes:
        lote = faltantes[:1]
    estados = Counter()
    erros = []
    for n in lote:
        try:
            resultado = mais_recente if n == ultimo_api else caixa_api.buscar_concurso(modalidade, n)
            estados[_gravar_concurso_api(modalidade, resultado, n)] += 1
        except (caixa_api.ErroConexaoApi, caixa_api.RespostaApiInvalida, SorteioInvalido) as e:
            erros.append(f"Concurso {n}: {e}")
            logger.warning("Falha de sincronização %s/%s: %s", modalidade, n, e)
            with conectar() as conn:
                conn.execute("""
                    INSERT INTO falhas_sincronizacao(modalidade, concurso, tentativas, erro)
                    VALUES (?, ?, 1, ?) ON CONFLICT(modalidade, concurso) DO UPDATE SET
                    tentativas=tentativas+1, erro=excluded.erro
                """, (modalidade, n, str(e)))
    with conectar() as conn:
        completos = _concursos_completos(conn, modalidade)
    pendentes = ultimo_api - sum(n <= ultimo_api for n in completos)
    return {"sucesso": True, "concurso_mais_recente_api": ultimo_api,
            "concurso_mais_recente_banco_antes": antes,
            "novos_inseridos": estados["inserido"], "atualizados": estados["atualizado"],
            "pendentes": pendentes, "erros": erros,
            "historico_completo": pendentes == 0 and not erros}


# =====================================================================
# LEITURA DOS SORTEIOS (a partir do banco)
# =====================================================================

def iterar_sorteios(modalidade):
    """Gera (concurso, data, lista_de_bolas) lendo do SQLite."""
    with conectar() as conn:
        cur = conn.execute(
            "SELECT concurso, data, bolas FROM sorteios WHERE modalidade = ? ORDER BY CAST(concurso AS INTEGER), numero_sorteio",
            (modalidade,),
        )
        for concurso, data, bolas_json in cur.fetchall():
            yield concurso, data, json.loads(bolas_json)


def iterar_sorteios_completo(modalidade):
    """
    Igual a `iterar_sorteios`, mas também traz `rotulo` e `extras` —
    usado onde isso importa (exibir "1º/2º Sorteio" na Dupla-Sena,
    conferir os trevos na +Milionária). As análises genéricas continuam
    usando `iterar_sorteios` (3 campos), que ignora esses dois.
    """
    with conectar() as conn:
        cur = conn.execute(
            "SELECT concurso, data, bolas, rotulo, extras FROM sorteios WHERE modalidade = ? ORDER BY CAST(concurso AS INTEGER), numero_sorteio",
            (modalidade,),
        )
        for concurso, data, bolas_json, rotulo, extras_json in cur.fetchall():
            extras = json.loads(extras_json) if extras_json else None
            yield concurso, data, json.loads(bolas_json), rotulo, extras


# =====================================================================
# CONFERÊNCIA DE JOGO
# =====================================================================

def buscar_acertos(modalidade, numeros_escolhidos):
    """
    Retorna {acertos: [ {concurso, data, bolas, rotulo}, ... ]} para as
    faixas de acerto que premiam nessa modalidade (ex.: 11 a 15 na
    Lotofácil; 3 a 7 na Timemania; 0, 15, 16, 17, 18, 19 e 20 na
    Lotomania; 3 a 6 tanto no 1º quanto no 2º sorteio da Dupla-Sena).

    `rotulo` vem vazio ("") nas modalidades com um único sorteio por
    concurso, e como "1º Sorteio"/"2º Sorteio" na Dupla-Sena.
    """
    cfg = LOTERIAS[modalidade]
    faixas_premio = set(cfg["faixas_premio"])

    resultados = {a: [] for a in sorted(faixas_premio)}

    for concurso, data, bolas, rotulo, _extras in iterar_sorteios_completo(modalidade):
        acertos = len(set(bolas) & set(numeros_escolhidos))
        if acertos in resultados:
            resultados[acertos].append({
                "concurso": concurso,
                "data": data,
                "bolas": bolas,
                "rotulo": rotulo or "",
            })

    return resultados


# =====================================================================
# ANÁLISES ESTATÍSTICAS
# =====================================================================

def analise_frequencia_numeros(modalidade):
    freq = Counter()
    for _, _, bolas in iterar_sorteios(modalidade):
        freq.update(bolas)
    return freq


def analise_sequencias(modalidade):
    dist = Counter()
    draws = 0

    for _, _, bolas in iterar_sorteios(modalidade):
        draws += 1
        max_run = 1
        current = 1
        for i in range(1, len(bolas)):
            if bolas[i] == bolas[i - 1] + 1:
                current += 1
                max_run = max(max_run, current)
            else:
                current = 1
        dist[max_run] += 1

    return {"dist": dist, "draws": draws}


def analise_dias_semana(modalidade):
    dias = Counter()
    mapa = {
        0: "Segunda-feira", 1: "Terça-feira", 2: "Quarta-feira",
        3: "Quinta-feira", 4: "Sexta-feira", 5: "Sábado", 6: "Domingo",
    }

    for _, data, _ in iterar_sorteios(modalidade):
        dt = parse_data(data)
        if pd.isna(dt):
            continue
        dias[mapa[dt.weekday()]] += 1

    return dias


def analise_par_impar(modalidade):
    cfg = LOTERIAS[modalidade]
    padroes = Counter()
    total_pares = 0
    total_impares = 0
    concursos = 0

    for _, _, bolas in iterar_sorteios(modalidade):
        concursos += 1
        pares = sum(1 for b in bolas if b % 2 == 0)
        impares = cfg["qtd_dezenas_sorteio"] - pares
        total_pares += pares
        total_impares += impares
        padroes[(pares, impares)] += 1

    return {
        "padroes": padroes,
        "total_pares": total_pares,
        "total_impares": total_impares,
        "concursos": concursos,
    }


def analise_faixas(modalidade):
    cfg = LOTERIAS[modalidade]
    min_num = cfg.get("min_numero", 1)
    max_num = cfg["max_numero"]
    total_numeros = max_num - min_num + 1
    tamanho_faixa = total_numeros / 5

    faixas = {}
    limites = []
    inicio = min_num
    for i in range(5):
        fim = min_num + round(tamanho_faixa * (i + 1)) - 1
        if i == 4:
            fim = max_num
        label = f"{inicio}–{fim}"
        faixas[label] = 0
        limites.append((inicio, fim, label))
        inicio = fim + 1

    total_bolas = 0
    for _, _, bolas in iterar_sorteios(modalidade):
        for b in bolas:
            total_bolas += 1
            for ini, fim, label in limites:
                if ini <= b <= fim:
                    faixas[label] += 1
                    break

    return faixas, total_bolas


def analise_somas(modalidade):
    somas = []
    for _, _, bolas in iterar_sorteios(modalidade):
        somas.append(sum(bolas))

    if not somas:
        return None

    return {
        "min": min(somas),
        "max": max(somas),
        "media": sum(somas) / len(somas),
        "qtd": len(somas),
    }


def analise_atraso_numeros(modalidade):
    cfg = LOTERIAS[modalidade]
    min_num = cfg.get("min_numero", 1)
    max_num = cfg["max_numero"]

    sorteios = list(iterar_sorteios(modalidade))

    def chave_ordenacao(item):
        concurso = item[0]
        try:
            return (0, int(concurso))
        except (TypeError, ValueError):
            return (1, concurso)

    sorteios.sort(key=chave_ordenacao)

    ultima_aparicao = {n: None for n in range(min_num, max_num + 1)}
    for idx, (_, _, bolas) in enumerate(sorteios):
        for n in bolas:
            ultima_aparicao[n] = idx

    total = len(sorteios)
    atrasos = {}
    for n in range(min_num, max_num + 1):
        if ultima_aparicao[n] is None:
            atrasos[n] = total
        else:
            atrasos[n] = total - 1 - ultima_aparicao[n]

    return atrasos


def analise_correlacao_numeros(modalidade, top_n=20):
    """
    Calcula, para cada par de números possível, quantas vezes eles
    saíram JUNTOS no mesmo concurso, e um indicador de força chamado
    "lift": o quanto essa co-ocorrência observada é maior (ou menor) do
    que seria esperado se os números saíssem de forma totalmente
    independente um do outro.

    lift = 1.0  -> a dupla aparece junto exatamente como o acaso preveria
    lift > 1.0  -> a dupla aparece junto MAIS do que o esperado pelo acaso
    lift < 1.0  -> a dupla aparece junto MENOS do que o esperado pelo acaso

    IMPORTANTE (honestidade estatística): mesmo pares com lift alto não
    indicam nenhuma tendência real do sorteio — cada concurso é
    independente dos anteriores. Com muitos pares possíveis, é esperado
    que alguns tenham lift alto só por acaso (assim como jogar uma moeda
    várias vezes vai eventualmente dar 5 caras seguidas). Esta análise é
    exploratória/descritiva, não preditiva.

    Retorna {"pares": [...], "total_concursos": N}, com "pares" contendo
    até `top_n` itens ordenados pela quantidade de co-ocorrências,
    cada um: {"a": int, "b": int, "coocorrencias": int,
              "pct_concursos": float, "lift": float}.
    """
    contagem_pares = Counter()
    contagem_individual = Counter()
    total = 0

    for _, _, bolas in iterar_sorteios(modalidade):
        total += 1
        contagem_individual.update(bolas)
        for a, b in combinations(sorted(bolas), 2):
            contagem_pares[(a, b)] += 1

    if total == 0:
        return {"pares": [], "total_concursos": 0}

    resultados = []
    for (a, b), cnt in contagem_pares.items():
        pct = cnt / total
        p_a = contagem_individual[a] / total
        p_b = contagem_individual[b] / total
        esperado = p_a * p_b
        lift = (pct / esperado) if esperado > 0 else 0.0
        resultados.append({
            "a": a,
            "b": b,
            "coocorrencias": cnt,
            "pct_concursos": pct * 100,
            "lift": lift,
        })

    resultados.sort(key=lambda x: -x["coocorrencias"])

    return {"pares": resultados[:top_n], "total_concursos": total}


def analise_quadrantes(modalidade):
    """
    Divide o volante em 4 quadrantes (superior-esquerda, superior-direita,
    inferior-esquerda, inferior-direita), como se os números estivessem
    dispostos em linhas no cartão impresso (`colunas_volante` números por
    linha), e conta quantas vezes cada quadrante teve números sorteados.

    Os quadrantes quase sempre têm tamanhos DIFERENTES (ex.: numa grade
    5x5, um quadrante pode ter 4 números possíveis e outro 9) — por isso,
    além da contagem bruta, esta função também retorna quantos números
    possíveis existem em cada quadrante, permitindo comparar de forma
    justa (contagem por número, não só o total).

    Retorna (contagem: {"superior-esquerda": N_sorteados, ...},
             total_bolas: int,
             tamanho_quadrante: {"superior-esquerda": N_numeros_possiveis, ...}).
    """
    cfg = LOTERIAS[modalidade]
    min_num = cfg.get("min_numero", 1)
    max_num = cfg["max_numero"]
    colunas = cfg.get("colunas_volante", 10)
    total_numeros = max_num - min_num + 1
    linhas = math.ceil(total_numeros / colunas)

    linha_meio = linhas / 2
    coluna_meio = colunas / 2

    def quadrante_do_numero(n):
        idx = n - min_num
        linha = idx // colunas
        coluna = idx % colunas
        metade_v = "superior" if linha < linha_meio else "inferior"
        metade_h = "esquerda" if coluna < coluna_meio else "direita"
        return f"{metade_v}-{metade_h}"

    chaves = ["superior-esquerda", "superior-direita", "inferior-esquerda", "inferior-direita"]

    tamanho_quadrante = Counter({k: 0 for k in chaves})
    for n in range(min_num, max_num + 1):
        tamanho_quadrante[quadrante_do_numero(n)] += 1

    contagem = Counter({k: 0 for k in chaves})
    total_bolas = 0
    for _, _, bolas in iterar_sorteios(modalidade):
        for b in bolas:
            contagem[quadrante_do_numero(b)] += 1
            total_bolas += 1

    return contagem, total_bolas, tamanho_quadrante


def analise_combinacoes_repetidas(modalidade):
    cfg = LOTERIAS[modalidade]
    qtd = cfg["qtd_dezenas_sorteio"]

    sorteios = []
    for concurso, data, bolas in iterar_sorteios(modalidade):
        sorteios.append({"concurso": concurso, "data": data, "bolas": tuple(bolas)})

    def _agrupar(mapa):
        repetidas = []
        for numeros, concursos in mapa.items():
            concursos_unicos = {}
            for c in concursos:
                concursos_unicos[(c["concurso"], c["data"])] = c
            lista = list(concursos_unicos.values())
            if len(lista) > 1:
                repetidas.append({"numeros": list(numeros), "concursos": lista})
        return repetidas

    mapa_full = {}
    for s in sorteios:
        mapa_full.setdefault(s["bolas"], []).append(s)
    repetidas_full = _agrupar(mapa_full)

    mapa_sub = {}
    for s in sorteios:
        for sub in combinations(s["bolas"], qtd - 1):
            mapa_sub.setdefault(sub, []).append(s)
    repetidas_sub = _agrupar(mapa_sub)

    return repetidas_full, repetidas_sub


def analise_repeticao_consecutiva(modalidade):
    """
    Compara cada concurso com o IMEDIATAMENTE ANTERIOR (em ordem
    cronológica pelo número do concurso) e conta quantos números se
    repetem de um para o outro. Muito usada por apostadores para decidir
    se repetem ou não números do jogo anterior.

    Retorna {"dist": Counter(qtd_repetidos -> qtd_pares),
             "pares_analisados": int, "media": float}.
    """
    sorteios = list(iterar_sorteios(modalidade))

    def chave_ordenacao(item):
        concurso = item[0]
        try:
            return (0, int(concurso))
        except (TypeError, ValueError):
            return (1, concurso)

    sorteios.sort(key=chave_ordenacao)

    dist = Counter()
    pares_analisados = 0
    total_repeticoes = 0

    for i in range(1, len(sorteios)):
        anterior = set(sorteios[i - 1][2])
        atual = set(sorteios[i][2])
        repetidos = len(anterior & atual)
        dist[repetidos] += 1
        pares_analisados += 1
        total_repeticoes += repetidos

    media = (total_repeticoes / pares_analisados) if pares_analisados else 0.0
    return {"dist": dist, "pares_analisados": pares_analisados, "media": media}


def _normal_cdf(x):
    """CDF da normal padrão, usando a função erro (math.erf)."""
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def teste_qui_quadrado_uniformidade(modalidade):
    """
    Teste de aderência qui-quadrado: verifica se a frequência OBSERVADA
    de cada número é estatisticamente compatível com a frequência
    ESPERADA se o sorteio fosse perfeitamente uniforme (cada número com
    a mesma chance).

    O p-valor é calculado com a aproximação de Wilson-Hilferty para a
    distribuição qui-quadrado (evita depender de bibliotecas pesadas
    como scipy só para isso; a aproximação é excelente para os graus de
    liberdade típicos aqui, ≥20).

    Interpretação: p-valor baixo (< 0.05, convenção usual) sugeriria que
    a distribuição observada foge do que se espera de um sorteio
    uniforme — o que seria evidência de viés. p-valor alto é o esperado
    e ESPERADO para uma loteria justa; não significa "número quente vai
    continuar quente", só que os dados são compatíveis com aleatoriedade.

    Retorna None se não houver concursos suficientes.
    """
    cfg = LOTERIAS[modalidade]
    min_num = cfg.get("min_numero", 1)
    max_num = cfg["max_numero"]
    total_sorteios = contar_sorteios(modalidade)
    if total_sorteios == 0:
        return None

    K = cfg["qtd_dezenas_sorteio"]
    N_numeros = max_num - min_num + 1
    esperado = total_sorteios * K / N_numeros

    freq = analise_frequencia_numeros(modalidade)

    qui_quadrado = 0.0
    detalhes = []
    for n in range(min_num, max_num + 1):
        obs = freq.get(n, 0)
        contrib = ((obs - esperado) ** 2) / esperado if esperado > 0 else 0.0
        qui_quadrado += contrib
        detalhes.append({"numero": n, "observado": obs, "esperado": esperado, "contribuicao": contrib})

    graus_liberdade = N_numeros - 1
    p_valor = None
    if graus_liberdade > 0 and qui_quadrado >= 0:
        termo = (qui_quadrado / graus_liberdade) ** (1 / 3)
        z = (termo - (1 - 2 / (9 * graus_liberdade))) / math.sqrt(2 / (9 * graus_liberdade))
        p_valor = 1 - _normal_cdf(z)
        p_valor = max(0.0, min(1.0, p_valor))

    detalhes.sort(key=lambda d: -d["contribuicao"])

    return {
        "qui_quadrado": qui_quadrado,
        "graus_liberdade": graus_liberdade,
        "p_valor": p_valor,
        "esperado_por_numero": esperado,
        "total_sorteios": total_sorteios,
        "top_desvios": detalhes[:10],
    }


def _eh_primo(n):
    if n < 2:
        return False
    if n < 4:
        return True
    if n % 2 == 0:
        return False
    i = 3
    while i * i <= n:
        if n % i == 0:
            return False
        i += 2
    return True


def analise_primos(modalidade):
    """
    Classifica cada dezena sorteada como número primo ou composto (0 e 1
    não entram em nenhuma categoria — não são primos nem compostos por
    definição matemática). Normaliza por quantos números de cada tipo
    existem no intervalo, para uma comparação justa.
    """
    cfg = LOTERIAS[modalidade]
    min_num = cfg.get("min_numero", 1)
    max_num = cfg["max_numero"]

    primos_possiveis = set(n for n in range(min_num, max_num + 1) if _eh_primo(n))
    nem_primo_nem_composto = set(n for n in range(min_num, max_num + 1) if n in (0, 1))
    compostos_possiveis = set(range(min_num, max_num + 1)) - primos_possiveis - nem_primo_nem_composto

    contagem = Counter({"primo": 0, "composto": 0, "nenhum": 0})
    total_bolas = 0
    for _, _, bolas in iterar_sorteios(modalidade):
        for b in bolas:
            total_bolas += 1
            if b in primos_possiveis:
                contagem["primo"] += 1
            elif b in nem_primo_nem_composto:
                contagem["nenhum"] += 1
            else:
                contagem["composto"] += 1

    return {
        "contagem": contagem,
        "total_bolas": total_bolas,
        "qtd_primos_possiveis": len(primos_possiveis),
        "qtd_compostos_possiveis": len(compostos_possiveis),
        "qtd_nenhum_possiveis": len(nem_primo_nem_composto),
    }


def analise_moldura_centro(modalidade):
    """
    Divide o volante (na mesma grade usada pelos Quadrantes) em duas
    regiões: "moldura" (borda do cartão) e "centro" (miolo). Conceito
    clássico entre apostadores, principalmente na Lotofácil (grade 5x5,
    com moldura de 16 números e centro de 9).
    """
    cfg = LOTERIAS[modalidade]
    min_num = cfg.get("min_numero", 1)
    max_num = cfg["max_numero"]
    colunas = cfg.get("colunas_volante", 10)
    total_numeros = max_num - min_num + 1
    linhas = math.ceil(total_numeros / colunas)

    def eh_moldura(idx):
        linha = idx // colunas
        coluna = idx % colunas
        return linha == 0 or linha == linhas - 1 or coluna == 0 or coluna == colunas - 1

    moldura_numeros = set()
    centro_numeros = set()
    for n in range(min_num, max_num + 1):
        idx = n - min_num
        if eh_moldura(idx):
            moldura_numeros.add(n)
        else:
            centro_numeros.add(n)

    contagem = Counter({"moldura": 0, "centro": 0})
    total_bolas = 0
    for _, _, bolas in iterar_sorteios(modalidade):
        for b in bolas:
            total_bolas += 1
            if b in moldura_numeros:
                contagem["moldura"] += 1
            else:
                contagem["centro"] += 1

    return {
        "contagem": contagem,
        "total_bolas": total_bolas,
        "qtd_moldura": len(moldura_numeros),
        "qtd_centro": len(centro_numeros),
    }


def buscar_concurso_especifico(modalidade, numero_concurso):
    """
    Retorna os sorteios de um concurso específico, como uma LISTA (pode
    ter mais de um item na Dupla-Sena, que tem 1º e 2º sorteio por
    concurso). Lista vazia se o concurso não for encontrado.
    Cada item: {"concurso", "data", "bolas", "rotulo", "extras"}.
    """
    with conectar() as conn:
        cur = conn.execute(
            "SELECT concurso, data, bolas, rotulo, extras FROM sorteios WHERE modalidade = ? AND concurso = ? ORDER BY numero_sorteio",
            (modalidade, str(numero_concurso)),
        )
        rows = cur.fetchall()

    return [
        {
            "concurso": concurso,
            "data": data,
            "bolas": json.loads(bolas_json),
            "rotulo": rotulo or "",
            "extras": json.loads(extras_json) if extras_json else None,
        }
        for concurso, data, bolas_json, rotulo, extras_json in rows
    ]


# =====================================================================
# +MILIONÁRIA — números + trevos (premiação cruzada)
# =====================================================================
#
# A +Milionária tem duas urnas: 6 números (1 a 50, igual à Mega-Sena) e
# 2 trevos (1 a 6). A premiação combina os acertos das duas — por isso
# não cabe no modelo simples de "faixas_premio" das outras modalidades.
# As análises genéricas (frequência, atraso, correlação, quadrantes
# etc.) continuam funcionando normalmente para os 6 números principais,
# sem nenhuma mudança de código, porque elas só enxergam a coluna
# "bolas" — os trevos ficam à parte, em "extras".

# Tabela oficial de faixas de premiação da +Milionária (10 faixas):
#   (qtd_numeros, qtd_trevos_min, qtd_trevos_max) -> faixa
_FAIXAS_MILIONARIA = [
    (6, 2, 2, 1),
    (6, 0, 1, 2),
    (5, 2, 2, 3),
    (5, 0, 1, 4),
    (4, 2, 2, 5),
    (4, 0, 1, 6),
    (3, 2, 2, 7),
    (3, 1, 1, 8),
    (2, 2, 2, 9),
    (2, 1, 1, 10),
]


def _faixa_milionaria(qtd_numeros, qtd_trevos):
    for num_alvo, trevo_min, trevo_max, faixa in _FAIXAS_MILIONARIA:
        if qtd_numeros == num_alvo and trevo_min <= qtd_trevos <= trevo_max:
            return faixa
    return None


def buscar_acertos_milionaria(modalidade, numeros_escolhidos, trevos_escolhidos):
    """
    Confere um jogo da +Milionária (números + trevos) contra todo o
    histórico. Retorna {faixa: [ {concurso, data, bolas, trevos,
    qtd_numeros, qtd_trevos}, ... ]} para as 10 faixas oficiais (1 = prêmio
    principal, 10 = menor faixa que paga).
    """
    resultados = {f: [] for f in range(1, 11)}

    for concurso, data, bolas, _rotulo, extras in iterar_sorteios_completo(modalidade):
        if extras is None:
            continue
        qtd_numeros = len(set(bolas) & set(numeros_escolhidos))
        qtd_trevos = len(set(extras) & set(trevos_escolhidos))
        faixa = _faixa_milionaria(qtd_numeros, qtd_trevos)
        if faixa is not None:
            resultados[faixa].append({
                "concurso": concurso,
                "data": data,
                "bolas": bolas,
                "trevos": extras,
                "qtd_numeros": qtd_numeros,
                "qtd_trevos": qtd_trevos,
            })

    return resultados


def analise_frequencia_trevos(modalidade):
    """Frequência de cada trevo sorteado. Retorna (Counter, total_sorteios_com_trevo)."""
    freq = Counter()
    total = 0
    with conectar() as conn:
        cur = conn.execute(
            "SELECT extras FROM sorteios WHERE modalidade = ? AND extras IS NOT NULL",
            (modalidade,),
        )
        for (extras_json,) in cur.fetchall():
            freq.update(json.loads(extras_json))
            total += 1
    return freq, total


# =====================================================================
# SUPER SETE — módulo à parte (colunas independentes)
# =====================================================================
#
# A Super Sete NÃO se encaixa no modelo "escolha N números de um
# conjunto" usado por todas as outras modalidades. Aqui, cada sorteio
# tem 7 COLUNAS independentes, cada uma com um dígito de 0 a 9 — o
# dígito da coluna 1 não tem nenhuma relação com o dígito da coluna 4.
# Por isso, as análises genéricas (que tratam "bolas" como um CONJUNTO,
# ignorando a posição) dariam resultados sem sentido estatístico aqui:
# elas misturariam as 7 colunas como se fossem uma coisa só. Esta seção
# trata cada coluna separadamente, do jeito que a Super Sete realmente
# funciona.

def analise_frequencia_por_coluna(modalidade):
    """Lista de 7 Counters (um por coluna), cada um com a frequência dos dígitos 0-9 naquela coluna."""
    cfg = LOTERIAS[modalidade]
    n_colunas = cfg["qtd_dezenas_sorteio"]
    contadores = [Counter() for _ in range(n_colunas)]
    for _, _, digitos in iterar_sorteios(modalidade):
        for i, d in enumerate(digitos):
            if i < n_colunas:
                contadores[i][d] += 1
    return contadores


def analise_atraso_por_coluna(modalidade):
    """Lista de 7 dicionários {digito: concursos_sem_sair_naquela_coluna}."""
    cfg = LOTERIAS[modalidade]
    n_colunas = cfg["qtd_dezenas_sorteio"]
    sorteios = list(iterar_sorteios(modalidade))

    def chave_ordenacao(item):
        try:
            return (0, int(item[0]))
        except (TypeError, ValueError):
            return (1, item[0])

    sorteios.sort(key=chave_ordenacao)

    ultima_aparicao = [dict() for _ in range(n_colunas)]
    for idx, (_, _, digitos) in enumerate(sorteios):
        for i, d in enumerate(digitos):
            if i < n_colunas:
                ultima_aparicao[i][d] = idx

    total = len(sorteios)
    atrasos = []
    for i in range(n_colunas):
        coluna_atraso = {}
        for d in range(10):
            if d not in ultima_aparicao[i]:
                coluna_atraso[d] = total
            else:
                coluna_atraso[d] = total - 1 - ultima_aparicao[i][d]
        atrasos.append(coluna_atraso)
    return atrasos


def buscar_acertos_super_sete(modalidade, digitos_por_coluna):
    """
    Confere um jogo da Super Sete. `digitos_por_coluna` é uma lista de 7
    conjuntos de dígitos (um conjunto por coluna — pode ter mais de um
    dígito por coluna, já que a aposta permite marcar vários). Uma
    coluna conta como "acertada" se o dígito sorteado nela estiver entre
    os dígitos escolhidos para aquela coluna.

    Retorna {colunas_acertadas: [ {concurso, data, digitos}, ... ]} para
    3 a 7 colunas acertadas (faixas oficiais de premiação).
    """
    cfg = LOTERIAS[modalidade]
    n_colunas = cfg["qtd_dezenas_sorteio"]
    faixas_premio = cfg["faixas_premio"]

    resultados = {f: [] for f in faixas_premio}

    for concurso, data, digitos in iterar_sorteios(modalidade):
        acertos = sum(
            1 for i in range(n_colunas)
            if i < len(digitos_por_coluna) and digitos[i] in digitos_por_coluna[i]
        )
        if acertos in resultados:
            resultados[acertos].append({"concurso": concurso, "data": data, "digitos": digitos})

    return resultados


# =====================================================================
# CACHE DE ANÁLISES
# =====================================================================

def computar_analises(modalidade):
    """
    Executa as análises de uma modalidade, lendo do SQLite. O conjunto
    de análises depende da estrutura da modalidade:
      - Super Sete: só as análises por coluna (as genéricas não fazem
        sentido estatístico aqui — ver comentário na seção acima).
      - +Milionária: as análises genéricas (sobre os 6 números
        principais) + a frequência dos trevos.
      - Demais: o conjunto completo de sempre.
    """
    if modalidade == "supersete":
        return {
            "frequencia_por_coluna": analise_frequencia_por_coluna(modalidade),
            "atraso_por_coluna": analise_atraso_por_coluna(modalidade),
            "dias_semana": analise_dias_semana(modalidade),
        }

    analises = {
        "frequencia": analise_frequencia_numeros(modalidade),
        "sequencias": analise_sequencias(modalidade),
        "dias_semana": analise_dias_semana(modalidade),
        "par_impar": analise_par_impar(modalidade),
        "faixas": analise_faixas(modalidade),
        "somas": analise_somas(modalidade),
        "atraso": analise_atraso_numeros(modalidade),
        "repetidas": analise_combinacoes_repetidas(modalidade),
        "correlacao": analise_correlacao_numeros(modalidade),
        "quadrantes": analise_quadrantes(modalidade),
        "repeticao_consecutiva": analise_repeticao_consecutiva(modalidade),
        "qui_quadrado": teste_qui_quadrado_uniformidade(modalidade),
        "primos": analise_primos(modalidade),
        "moldura_centro": analise_moldura_centro(modalidade),
    }

    if modalidade == "maismilionaria":
        analises["frequencia_trevos"] = analise_frequencia_trevos(modalidade)

    return analises


# =====================================================================
# GERADOR DE JOGOS COM FILTROS
# =====================================================================
#
# IMPORTANTE: nenhum filtro aqui aumenta a chance real de ganhar. Todo
# jogo de N números tem exatamente a mesma probabilidade que qualquer
# outro jogo de N números — os filtros só ajudam a escolher jogos que
# seguem certas características visuais/estatísticas (soma dentro de uma
# faixa, proporção de pares/ímpares, ainda não sorteados historicamente),
# por preferência pessoal do jogador, não por vantagem matemática.

def gerar_jogos(
    modalidade,
    quantidade_jogos,
    numeros_por_jogo,
    soma_min=None,
    soma_max=None,
    pares_min=None,
    pares_max=None,
    evitar_ja_sorteados=True,
    max_tentativas=50_000,
):
    """
    Gera `quantidade_jogos` jogos aleatórios de `numeros_por_jogo` dezenas,
    respeitando os filtros informados (todos opcionais).

    Retorna {"jogos": [...], "tentativas_usadas": int, "aviso": str|None}.
    Cada jogo em "jogos": {"numeros": [...], "soma": int, "pares": int,
    "impares": int}.

    Se os filtros forem impossíveis de satisfazer (ou raros demais) dentro
    de `max_tentativas`, retorna os jogos que conseguiu gerar até ali e
    preenche "aviso" explicando que a busca foi interrompida.
    """
    cfg = LOTERIAS[modalidade]
    min_num = cfg.get("min_numero", 1)
    max_num = cfg["max_numero"]
    pool = list(range(min_num, max_num + 1))

    ja_sorteados = set()
    if evitar_ja_sorteados and numeros_por_jogo == cfg["qtd_dezenas_sorteio"]:
        for _, _, bolas in iterar_sorteios(modalidade):
            ja_sorteados.add(tuple(sorted(bolas)))

    jogos_gerados = []
    tentativas = 0
    aviso = None

    while len(jogos_gerados) < quantidade_jogos and tentativas < max_tentativas:
        tentativas += 1
        candidato = sorted(random.sample(pool, numeros_por_jogo))

        soma = sum(candidato)
        pares = sum(1 for n in candidato if n % 2 == 0)
        impares = numeros_por_jogo - pares

        if soma_min is not None and soma < soma_min:
            continue
        if soma_max is not None and soma > soma_max:
            continue
        if pares_min is not None and pares < pares_min:
            continue
        if pares_max is not None and pares > pares_max:
            continue
        if tuple(candidato) in ja_sorteados:
            continue
        if any(j["numeros"] == candidato for j in jogos_gerados):
            continue  # evita gerar o mesmo jogo duas vezes nesta rodada

        jogos_gerados.append({
            "numeros": candidato,
            "soma": soma,
            "pares": pares,
            "impares": impares,
        })

    if len(jogos_gerados) < quantidade_jogos:
        aviso = (
            f"Só foi possível gerar {len(jogos_gerados)} de {quantidade_jogos} jogos "
            f"dentro do limite de tentativas. Os filtros escolhidos podem ser raros "
            f"demais — tente afrouxar a faixa de soma ou de pares/ímpares."
        )

    return {"jogos": jogos_gerados, "tentativas_usadas": tentativas, "aviso": aviso}


# =====================================================================
# GERADOR ESTATÍSTICO (amostragem aleatória PONDERADA)
# =====================================================================
#
# AVISO IMPORTANTE, para deixar claro antes de qualquer coisa: nada
# nesta seção prevê ou aumenta a chance real de acertar. Cada sorteio de
# loteria é um evento independente — a probabilidade de um número
# específico sair no PRÓXIMO concurso é sempre a mesma, não importa se
# ele saiu 200 vezes ou nunca saiu no histórico. "Números atrasados
# tendem a sair" é uma crença popular sem embasamento estatístico (é uma
# forma da falácia do apostador). "Números quentes continuam quentes"
# também não tem respaldo — sorteios não têm memória.
#
# O que esta função faz, de forma honesta: em vez de sortear cada número
# com a MESMA probabilidade (como no gerador comum), ela sorteia usando
# pesos derivados de estatísticas históricas — ainda é um sorteio
# aleatório de verdade (o mesmo número pode ou não ser escolhido a cada
# rodada), só que a chance de cada número entrar no jogo gerado é
# proporcional ao peso escolhido, em vez de ser sempre igual. Isso é uma
# forma de organizar jogos que "seguem uma crença ou preferência", não
# uma ferramenta de previsão.

def _normalizar_pesos(valores, peso_minimo=0.1):
    """
    Normaliza uma lista de valores numéricos para pesos no intervalo
    [peso_minimo, 1.0]. O piso (`peso_minimo`) garante que nenhum número
    fique com probabilidade zero de ser sorteado.
    """
    if not valores:
        return []
    vmin, vmax = min(valores), max(valores)
    if vmax == vmin:
        return [1.0 for _ in valores]
    return [peso_minimo + (1 - peso_minimo) * (v - vmin) / (vmax - vmin) for v in valores]


def _amostra_ponderada_sem_reposicao(populacao, pesos, k):
    """
    Sorteia `k` itens de `populacao` SEM reposição, com probabilidade de
    cada item ser escolhido proporcional ao seu peso — usando o algoritmo
    de Efraimidis-Spirakis (chave aleatória U^(1/peso), pega-se os k
    maiores). É estatisticamente equivalente a sortear item por item com
    pesos e remover o escolhido a cada rodada, mas roda em O(n log n)
    independente de k, o que é bem mais rápido.
    """
    chaves = []
    for item, peso in zip(populacao, pesos):
        peso_seguro = max(peso, 1e-9)
        u = random.random()
        chave = u ** (1.0 / peso_seguro)
        chaves.append((chave, item))
    chaves.sort(key=lambda par: par[0], reverse=True)
    return [item for _, item in chaves[:k]]


def gerar_jogos_estatistico(
    modalidade,
    quantidade_jogos,
    numeros_por_jogo,
    estrategia="equilibrado",
    soma_min=None,
    soma_max=None,
    evitar_ja_sorteados=True,
    max_tentativas=50_000,
):
    """
    Igual a `gerar_jogos`, mas em vez de sortear cada número com a mesma
    probabilidade, usa amostragem PONDERADA (ver aviso no topo do
    arquivo). `estrategia`:

      "aleatorio"   -> pesos iguais para todos (equivalente ao gerador comum)
      "quentes"     -> pesos proporcionais à frequência histórica
      "atrasados"   -> pesos proporcionais ao atraso atual
      "equilibrado" -> média dos dois pesos acima

    Retorna {"jogos": [...], "tentativas_usadas": int, "aviso": str|None,
    "estrategia": str}.
    """
    cfg = LOTERIAS[modalidade]
    min_num = cfg.get("min_numero", 1)
    max_num = cfg["max_numero"]
    pool = list(range(min_num, max_num + 1))

    if estrategia == "aleatorio":
        pesos_base = [1.0] * len(pool)
    else:
        freq = analise_frequencia_numeros(modalidade)
        atraso = analise_atraso_numeros(modalidade)
        peso_freq = _normalizar_pesos([freq.get(n, 0) for n in pool])
        peso_atraso = _normalizar_pesos([atraso.get(n, 0) for n in pool])

        if estrategia == "quentes":
            pesos_base = peso_freq
        elif estrategia == "atrasados":
            pesos_base = peso_atraso
        else:  # "equilibrado"
            pesos_base = [(a + b) / 2 for a, b in zip(peso_freq, peso_atraso)]

    ja_sorteados = set()
    if evitar_ja_sorteados and numeros_por_jogo == cfg["qtd_dezenas_sorteio"]:
        for _, _, bolas in iterar_sorteios(modalidade):
            ja_sorteados.add(tuple(sorted(bolas)))

    jogos_gerados = []
    tentativas = 0
    aviso = None

    while len(jogos_gerados) < quantidade_jogos and tentativas < max_tentativas:
        tentativas += 1
        candidato = sorted(_amostra_ponderada_sem_reposicao(pool, pesos_base, numeros_por_jogo))

        soma = sum(candidato)
        pares = sum(1 for n in candidato if n % 2 == 0)
        impares = numeros_por_jogo - pares

        if soma_min is not None and soma < soma_min:
            continue
        if soma_max is not None and soma > soma_max:
            continue
        if tuple(candidato) in ja_sorteados:
            continue
        if any(j["numeros"] == candidato for j in jogos_gerados):
            continue

        jogos_gerados.append({
            "numeros": candidato,
            "soma": soma,
            "pares": pares,
            "impares": impares,
        })

    if len(jogos_gerados) < quantidade_jogos:
        aviso = (
            f"Só foi possível gerar {len(jogos_gerados)} de {quantidade_jogos} jogos "
            f"dentro do limite de tentativas. Tente afrouxar a faixa de soma."
        )

    return {
        "jogos": jogos_gerados,
        "tentativas_usadas": tentativas,
        "aviso": aviso,
        "estrategia": estrategia,
    }


# =====================================================================
# BACKTESTING
# =====================================================================
#
# "Backtesting" aqui significa: pegar um jogo (fixo) e simular como ele
# teria se saído em TODOS os concursos já sorteados, comparando a
# frequência REAL de cada faixa de acerto com a probabilidade TEÓRICA
# calculada pela distribuição hipergeométrica — a mesma matemática que
# rege qualquer sorteio sem reposição.
#
# Isso serve para checar, de forma honesta, se o seu jogo se saiu melhor,
# pior ou dentro do esperado pelo acaso — nunca para prever o futuro.

def probabilidade_hipergeometrica(N, K, n, k):
    """
    P(X = k) para uma distribuição hipergeométrica:
      N = tamanho da população (quantos números existem no total)
      K = quantos são "sucesso" na população (quantos são sorteados)
      n = tamanho da amostra (quantos números o jogador escolheu)
      k = quantos "sucessos" queremos na amostra (quantos ele acertou)
    """
    if k < 0 or k > n or k > K or (n - k) > (N - K):
        return 0.0
    return (math.comb(K, k) * math.comb(N - K, n - k)) / math.comb(N, n)


def analise_backtest(modalidade, numeros_escolhidos):
    """
    Simula `numeros_escolhidos` contra todo o histórico de sorteios e
    compara, para cada faixa de premiação, a frequência OBSERVADA com a
    probabilidade TEÓRICA esperada pelo acaso.

    Retorna {"linhas": [...], "total_concursos": int}, onde cada linha:
      {"acertos": k, "vezes_historico": int, "pct_historico": float,
       "probabilidade_teorica": float}
    """
    cfg = LOTERIAS[modalidade]
    min_num = cfg.get("min_numero", 1)
    max_num = cfg["max_numero"]
    N = max_num - min_num + 1
    K = cfg["qtd_dezenas_sorteio"]
    n = len(numeros_escolhidos)

    resultados_historicos = buscar_acertos(modalidade, numeros_escolhidos)
    total_concursos = sum(len(v) for v in resultados_historicos.values())
    # buscar_acertos só guarda as faixas premiadas; para o backtest
    # precisamos do total de concursos analisados, não só os premiados.
    total_concursos = contar_sorteios(modalidade)

    linhas = []
    for k in sorted(cfg["faixas_premio"]):
        vezes = len(resultados_historicos.get(k, []))
        pct_historico = (vezes / total_concursos * 100) if total_concursos else 0.0
        prob_teorica = probabilidade_hipergeometrica(N, K, n, k) * 100
        linhas.append({
            "acertos": k,
            "vezes_historico": vezes,
            "pct_historico": pct_historico,
            "probabilidade_teorica": prob_teorica,
        })

    return {"linhas": linhas, "total_concursos": total_concursos}