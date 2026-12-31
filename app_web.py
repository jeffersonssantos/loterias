from collections import Counter
import json
import logging
import os
import secrets

from flask import Flask, request, redirect, url_for, render_template, render_template_string, session, abort, jsonify
from markupsafe import escape

from config_loterias import LOTERIAS
from motor_combinatorio import (
    MODALIDADES_FECHAMENTO, MAX_JOGOS, MAX_CENARIOS, MAX_INTERSECOES,
    parametros_modalidade, desdobrar_completo, fechar_reduzido, verificar_matriz, filtrar_matriz,
)
from motor_estatistico import probabilidade_hipergeometrica
from motor_otimizacao import otimizar_fechamento, reduzir_matriz
from motor_matrizes import MODALIDADES_MATRIZES, MAX_TEXTO_MATRIZ, texto_matriz, ler_matriz, importar_documento
from repositorio_matrizes import listar_matrizes, obter_matriz, salvar_matriz, excluir_matriz
from motor_custos import MODALIDADES_CUSTOS, analisar_custos, ler_centavos, brl
from motor_filtros import (MODALIDADES_FILTROS, TIPOS, COM_NUMEROS, COM_INDICE,
                            compilar_filtro, diagnosticar, limites_grade,
                            MAX_NOS, MAX_REGRAS, MAX_PROFUNDIDADE)
from repositorio_filtros import listar_perfis, obter_perfil, salvar_perfil, excluir_perfil
from motor_backtest import (MODALIDADES_BACKTEST, parametros_backtest, executar_backtest,
                            MAX_CONCURSOS as MAX_BT_CONCURSOS, MAX_JANELA as MAX_BT_JANELA,
                            MAX_JOGOS as MAX_BT_JOGOS, MAX_TENTATIVAS as MAX_BT_TENTATIVAS)
from repositorio_backtest import carregar_registros
from motor_monte_carlo import (simular_matrizes, simular_backtest, MIN_SORTEIOS, MAX_SORTEIOS,
                                MAX_BILHETES_MATRIZ, MIN_REPLICAS, MAX_REPLICAS)
from loterias_core import (
    inicializar_banco, conectar,
    assinatura_dados,
    status_sincronizacao,
    buscar_acertos,
    computar_analises,
    atualizar_via_api_caixa,
    ultimo_concurso_no_banco,
    gerar_jogos,
    analise_backtest,
    buscar_concurso_especifico,
    gerar_jogos_estatistico,
    buscar_acertos_milionaria,
    buscar_acertos_super_sete,
)

app = Flask(__name__)
# Chave estável via variável de ambiente; uso local funciona sem configuração.
app.secret_key = os.environ.get("LOTERIAS_SECRET_KEY") or secrets.token_hex(32)
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  MAX_CONTENT_LENGTH=256 * 1024, MAX_FORM_MEMORY_SIZE=256 * 1024)
logging.basicConfig(level=logging.INFO)


def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]


app.jinja_env.globals["csrf_token"] = csrf_token


@app.before_request
def verificar_csrf():
    if request.method == "POST":
        esperado = session.get("_csrf", "")
        recebido = request.form.get("_csrf", "")
        if not esperado or not secrets.compare_digest(esperado.encode(), recebido.encode()):
            abort(400, description="Formulário inválido ou sessão expirada. Recarregue a página.")


# Garante que as tabelas do SQLite existem antes de qualquer requisição.
inicializar_banco()

# Cache global das análises já calculadas por modalidade.
# Compartilhado entre usuários de propósito: os dados são os mesmos para
# todos, então recalcular por usuário seria desperdício. A modalidade
# ESCOLHIDA por cada usuário, por sua vez, fica na session (não aqui).
_CACHE = {}  # modalidade -> {"analises": ...}

# Ícone (emoji) de cada modalidade, usado nos cards da tela inicial e do menu.
ICONE_MODALIDADE = {
    "lotofacil": "🍀",
    "megasena": "💰",
    "quina": "5️⃣",
    "lotomania": "🎯",
    "timemania": "⚽",
    "diadesorte": "📅",
    "duplasena": "🎱",
    "maismilionaria": "🌟",
    "supersete": "7️⃣",
}

# Modalidades com estrutura própria, que não seguem o modelo genérico
# "escolha N de um conjunto único" — usadas para decidir quando mostrar
# navegação/menu reduzidos e quando pular análises que não fariam sentido.
MODALIDADES_ESTRUTURA_ESPECIAL = {"maismilionaria", "supersete"}


# =================== TEMPLATE BASE / DESIGN SYSTEM ===================
# Observação: todo conteúdo dinâmico continua sendo passado como variável
# Jinja (nunca via f-string direto no HTML de fora para dentro). Peças de
# HTML mais complexas (bolinhas, tabelas) são montadas em Python pelas
# funções auxiliares abaixo, sempre escapando qualquer texto que não seja
# um número formatado internamente — nunca há injeção de texto digitado
# pelo usuário sem passar por `escape()` ou pelo autoescaping do Jinja.

BASE_HTML = """
<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{{ titulo }} · Loterias</title>
  <script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js"></script>
  <script>
    (function() {
      var salvo = localStorage.getItem('tema');
      if (salvo === 'dark') document.documentElement.setAttribute('data-theme', 'dark');
    })();
  </script>
  <style>
    :root {
      --primary: #4f46e5;
      --primary-dark: #3730a3;
      --primary-light: #eef2ff;
      --accent: #f59e0b;
      --accent-light: #fffbeb;
      --frio: #0891b2;
      --frio-light: #ecfeff;
      --success: #16a34a;
      --success-light: #f0fdf4;
      --danger: #dc2626;
      --danger-light: #fef2f2;
      --warning: #d97706;
      --warning-light: #fffbeb;
      --bg: #f1f5f9;
      --card-bg: #ffffff;
      --text: #1e293b;
      --text-muted: #64748b;
      --border: #e2e8f0;
      --radius: 12px;
      --shadow: 0 1px 3px rgba(15, 23, 42, .08), 0 1px 2px rgba(15, 23, 42, .06);
      --shadow-hover: 0 8px 20px rgba(15, 23, 42, .12), 0 2px 6px rgba(15, 23, 42, .08);
    }
    [data-theme="dark"] {
      --primary: #818cf8;
      --primary-dark: #a5b4fc;
      --primary-light: #312e81;
      --accent: #fbbf24;
      --accent-light: #451a03;
      --frio: #22d3ee;
      --frio-light: #083344;
      --success: #4ade80;
      --success-light: #052e16;
      --danger: #f87171;
      --danger-light: #450a0a;
      --warning: #fbbf24;
      --warning-light: #451a03;
      --bg: #0f172a;
      --card-bg: #1e293b;
      --text: #e2e8f0;
      --text-muted: #94a3b8;
      --border: #334155;
    }
    * { box-sizing: border-box; }
    body {
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
      background: var(--bg);
      color: var(--text);
      margin: 0;
      padding: 0;
      line-height: 1.5;
      transition: background .2s ease, color .2s ease;
    }
    a { color: var(--primary); text-decoration: none; }
    .container { max-width: 1080px; margin: 0 auto; padding: 0 20px 40px; }

    header.topo {
      background: var(--card-bg);
      border-bottom: 1px solid var(--border);
      position: sticky;
      top: 0;
      z-index: 10;
      box-shadow: var(--shadow);
    }
    .topo-inner { max-width: 1080px; margin: 0 auto; padding: 14px 20px; }
    .marca { font-size: 20px; font-weight: 800; color: var(--primary-dark); display: flex; align-items: center; gap: 8px; margin-bottom: 10px; }
    .marca a { color: inherit; }

    .nav { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
    .nav a, .nav .modalidade-chip {
      font-size: 13px;
      padding: 6px 12px;
      border-radius: 999px;
      background: var(--bg);
      color: var(--text-muted);
      border: 1px solid transparent;
      white-space: nowrap;
    }
    .nav a:hover { background: var(--primary-light); color: var(--primary-dark); }
    .nav a.ativo { background: var(--primary); color: #fff; font-weight: 600; }
    .nav .modalidade-chip { background: var(--accent-light); color: var(--warning); font-weight: 700; border: 1px solid #fde68a; }
    .nav .separador { width: 1px; height: 18px; background: var(--border); margin: 0 4px; }

    .box { background: var(--card-bg); border-radius: var(--radius); box-shadow: var(--shadow); padding: 22px; margin-top: 22px; }
    h2 { margin-top: 0; color: var(--primary-dark); }
    h3 { color: var(--text); }
    .sub { color: var(--text-muted); font-size: 14px; }

    .btn {
      display: inline-block;
      padding: 10px 18px;
      cursor: pointer;
      background: var(--primary);
      color: #fff;
      border: none;
      border-radius: 8px;
      font-size: 14px;
      font-weight: 600;
      transition: background .15s ease;
    }
    .btn:hover { background: var(--primary-dark); }
    .btn:disabled { background: #a5a5a5; cursor: wait; }
    .btn-secundario { background: var(--card-bg); color: var(--primary); border: 1px solid var(--primary); }
    .btn-secundario:hover { background: var(--primary-light); }

    input[type=text] {
      padding: 10px 12px;
      border: 1px solid var(--border);
      border-radius: 8px;
      font-size: 14px;
      transition: border-color .15s ease;
    }
    input[type=text]:focus { outline: none; border-color: var(--primary); }
    label { font-size: 14px; }
    fieldset { margin: 14px 0; padding: 14px; border: 1px solid var(--border); border-radius: var(--radius); }
    legend { padding: 0 6px; font-weight: 600; color: var(--text-muted); font-size: 13px; }

    textarea, pre { width: 100%; }
    textarea { height: 380px; border: 1px solid var(--border); border-radius: 8px; padding: 10px; font-family: monospace; }
    pre { white-space: pre-wrap; font-size: 13px; background: #f8fafc; border-radius: 8px; padding: 14px; border: 1px solid var(--border); }

    .alerta { padding: 14px 16px; border-radius: var(--radius); margin: 12px 0; font-size: 14px; }
    .alerta-erro { background: var(--danger-light); color: var(--danger); border: 1px solid #fecaca; }
    .alerta-aviso { background: var(--warning-light); color: var(--warning); border: 1px solid #fde68a; }
    .alerta-info { background: var(--primary-light); color: var(--primary-dark); border: 1px solid #c7d2fe; }
    .alerta-sucesso { background: var(--success-light); color: var(--success); border: 1px solid #bbf7d0; }

    .grafico-container { max-width: 900px; margin: 18px 0; }

    .tabela-wrap { overflow-x: auto; border: 1px solid var(--border); border-radius: var(--radius); margin: 14px 0; }
    table.tabela-dados { border-collapse: collapse; width: 100%; font-size: 14px; }
    table.tabela-dados th, table.tabela-dados td { padding: 9px 14px; text-align: right; border-bottom: 1px solid var(--border); }
    table.tabela-dados th:first-child, table.tabela-dados td:first-child { text-align: left; }
    table.tabela-dados th { background: var(--primary-light); color: var(--primary-dark); font-weight: 700; }
    table.tabela-dados tbody tr:hover { background: #f8fafc; }
    table.tabela-dados tbody tr:last-child td { border-bottom: none; }

    .bolinhas-linha { display: flex; flex-wrap: wrap; gap: 6px; margin: 6px 0; }
    .bolinha {
      display: inline-flex; align-items: center; justify-content: center;
      width: 34px; height: 34px; border-radius: 50%;
      background: var(--text-muted); color: #fff; font-weight: 700; font-size: 13px;
      box-shadow: 0 1px 2px rgba(0,0,0,.15);
    }
    .bolinha.destaque { background: var(--accent); }
    .bolinha.fria { background: var(--frio); }

    .card-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); gap: 14px; margin: 14px 0; }
    .card-clicavel {
      display: block; background: var(--card-bg); border: 1px solid var(--border); border-radius: var(--radius);
      padding: 18px; transition: box-shadow .15s ease, transform .15s ease; box-shadow: var(--shadow);
    }
    .card-clicavel:hover { box-shadow: var(--shadow-hover); transform: translateY(-2px); }
    .card-clicavel .icone { font-size: 26px; margin-bottom: 6px; }
    .card-clicavel .titulo-card { font-weight: 700; color: var(--text); margin-bottom: 3px; }
    .card-clicavel .desc-card { font-size: 13px; color: var(--text-muted); }

    .secao-titulo { font-size: 13px; text-transform: uppercase; letter-spacing: .05em; color: var(--text-muted); margin: 22px 0 8px; font-weight: 700; }

    .stat-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 12px; margin: 14px 0; }
    .stat-card { background: var(--primary-light); border-radius: var(--radius); padding: 16px; text-align: center; }
    .stat-valor { font-size: 26px; font-weight: 800; color: var(--primary-dark); }
    .stat-rotulo { font-size: 12px; color: var(--text-muted); margin-top: 4px; }

    .resultado-secao { margin: 16px 0; padding: 14px; border: 1px solid var(--border); border-radius: var(--radius); }
    .resultado-secao h3 { margin: 0 0 8px; font-size: 16px; display: flex; align-items: center; gap: 8px; }
    .badge { background: var(--primary); color: #fff; font-size: 12px; padding: 3px 10px; border-radius: 999px; font-weight: 700; }
    .badge.zero { background: var(--border); color: var(--text-muted); }
    .concurso-item { padding: 10px 0; border-top: 1px dashed var(--border); }
    .concurso-item:first-child { border-top: none; }
    .concurso-header { font-size: 13px; color: var(--text-muted); margin-bottom: 4px; }

    .grade-volante { display: inline-flex; flex-direction: column; gap: 4px; margin: 10px 0; }
    .linha-grade { display: flex; gap: 4px; }
    .celula-grade {
      width: 36px; height: 36px; display: flex; align-items: center; justify-content: center;
      border-radius: 6px; color: #fff; font-weight: 700; font-size: 12px;
    }
    .celula-grade.vazia { background: transparent; }
    .legenda-calor { display: flex; align-items: center; gap: 8px; font-size: 12px; color: var(--text-muted); margin: 8px 0 16px; }
    .barra-calor { width: 120px; height: 10px; border-radius: 999px; background: linear-gradient(to right, #3b82f6, #dc2626); }

    footer.rodape { text-align: center; color: var(--text-muted); font-size: 12px; padding: 30px 20px; }

    .btn-tema {
      background: none; border: 1px solid var(--border); border-radius: 999px;
      width: 34px; height: 34px; cursor: pointer; font-size: 15px; color: var(--text);
      display: inline-flex; align-items: center; justify-content: center;
    }
    .btn-copiar {
      background: none; border: 1px solid var(--border); color: var(--text-muted);
      font-size: 12px; padding: 4px 10px; border-radius: 999px; cursor: pointer; margin-left: 6px;
    }
    .btn-copiar:hover { background: var(--primary-light); color: var(--primary-dark); }
    .linha-jogo-topo { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }

    .historico-lista { display: flex; flex-wrap: wrap; gap: 8px; margin: 10px 0; }
    .chip-historico {
      background: var(--bg); border: 1px solid var(--border); border-radius: 999px;
      padding: 6px 12px; font-size: 12px; cursor: pointer; color: var(--text-muted);
    }
    .chip-historico:hover { background: var(--primary-light); color: var(--primary-dark); }
    .botoes-preenchimento { display: flex; gap: 8px; flex-wrap: wrap; margin: 10px 0; }
  </style>
</head>
<body>

<header class="topo">
  <div class="topo-inner">
    <div class="marca">
      <a href="{{ url_for('selecionar_modalidade') }}">🎰 Sistema de Loterias</a>
      <button class="btn-tema" onclick="alternarTema()" title="Alternar modo escuro/claro" type="button">🌓</button>
    </div>
    <div class="nav">
      <a href="{{ url_for('selecionar_modalidade') }}" class="{{ 'ativo' if request.path == url_for('selecionar_modalidade') else '' }}">Início</a>
      <a href="{{ url_for('atualizar_api_todas') }}" class="{{ 'ativo' if request.path == url_for('atualizar_api_todas') else '' }}">Atualizar Todas</a>
      {% if modalidade %}
        <span class="separador"></span>
        <span class="modalidade-chip">{{ icone }} {{ modalidade_nome }}</span>
        <a href="{{ url_for('menu') }}" class="{{ 'ativo' if request.path == url_for('menu') else '' }}">Menu</a>
        <a href="{{ url_for('conferir') }}" class="{{ 'ativo' if request.path == url_for('conferir') else '' }}">Conferir</a>
        {% if modalidade == 'supersete' %}
          <a href="{{ url_for('buscar_concurso') }}" class="{{ 'ativo' if request.path == url_for('buscar_concurso') else '' }}">Concurso</a>
          <span class="separador"></span>
          <a href="{{ url_for('frequencia') }}" class="{{ 'ativo' if request.path == url_for('frequencia') else '' }}">Frequência por Coluna</a>
          <a href="{{ url_for('atraso') }}" class="{{ 'ativo' if request.path == url_for('atraso') else '' }}">Atraso por Coluna</a>
          <a href="{{ url_for('dias_semana') }}" class="{{ 'ativo' if request.path == url_for('dias_semana') else '' }}">Dias</a>
        {% else %}
          <a href="{{ url_for('gerador') }}" class="{{ 'ativo' if request.path == url_for('gerador') else '' }}">Gerador</a>
          <a href="{{ url_for('gerador_estatistico') }}" class="{{ 'ativo' if request.path == url_for('gerador_estatistico') else '' }}">Gerador Estatístico</a>
          {% if modalidade in modalidades_filtros %}
            <a href="{{ url_for('editor_filtros') }}" class="{{ 'ativo' if request.path == url_for('editor_filtros') else '' }}">Filtros</a>
          {% endif %}
          {% if modalidade in modalidades_fechamento %}
            <a href="{{ url_for('fechamento') }}" class="{{ 'ativo' if request.path == url_for('fechamento') else '' }}">Fechamentos</a>
            <a href="{{ url_for('custos') }}" class="{{ 'ativo' if request.path == url_for('custos') else '' }}">Custos</a>
          {% endif %}
          <a href="{{ url_for('matrizes') }}" class="{{ 'ativo' if request.path == url_for('matrizes') else '' }}">Matrizes</a>
          <a href="{{ url_for('monte_carlo') }}" class="{{ 'ativo' if request.path in (url_for('monte_carlo'), url_for('monte_carlo_temporal')) else '' }}">Monte Carlo</a>
          <a href="{{ url_for('backtest_temporal') }}" class="{{ 'ativo' if request.path == url_for('backtest_temporal') else '' }}">Backtest temporal</a>
          {% if modalidade != 'maismilionaria' %}
            <a href="{{ url_for('backtest') }}" class="{{ 'ativo' if request.path == url_for('backtest') else '' }}">Backtest</a>
          {% endif %}
          <a href="{{ url_for('buscar_concurso') }}" class="{{ 'ativo' if request.path == url_for('buscar_concurso') else '' }}">Concurso</a>
          <span class="separador"></span>
          <a href="{{ url_for('frequencia') }}" class="{{ 'ativo' if request.path == url_for('frequencia') else '' }}">Frequência</a>
          <a href="{{ url_for('sequencias') }}" class="{{ 'ativo' if request.path == url_for('sequencias') else '' }}">Sequências</a>
          <a href="{{ url_for('dias_semana') }}" class="{{ 'ativo' if request.path == url_for('dias_semana') else '' }}">Dias</a>
          <a href="{{ url_for('par_impar') }}" class="{{ 'ativo' if request.path == url_for('par_impar') else '' }}">Par/Ímpar</a>
          <a href="{{ url_for('faixas') }}" class="{{ 'ativo' if request.path == url_for('faixas') else '' }}">Faixas</a>
          <a href="{{ url_for('somas') }}" class="{{ 'ativo' if request.path == url_for('somas') else '' }}">Somas</a>
          <a href="{{ url_for('atraso') }}" class="{{ 'ativo' if request.path == url_for('atraso') else '' }}">Atraso</a>
          <a href="{{ url_for('correlacao') }}" class="{{ 'ativo' if request.path == url_for('correlacao') else '' }}">Correlação</a>
          <a href="{{ url_for('quadrantes') }}" class="{{ 'ativo' if request.path == url_for('quadrantes') else '' }}">Quadrantes</a>
          <a href="{{ url_for('repetidas') }}" class="{{ 'ativo' if request.path == url_for('repetidas') else '' }}">Repetidas</a>
          <a href="{{ url_for('repeticao_consecutiva') }}" class="{{ 'ativo' if request.path == url_for('repeticao_consecutiva') else '' }}">Consecutivos</a>
          <a href="{{ url_for('qui_quadrado') }}" class="{{ 'ativo' if request.path == url_for('qui_quadrado') else '' }}">Qui-Quadrado</a>
          <a href="{{ url_for('padroes') }}" class="{{ 'ativo' if request.path == url_for('padroes') else '' }}">Padrões</a>
        {% endif %}
        <span class="separador"></span>
        <a href="{{ url_for('atualizar_api') }}" class="{{ 'ativo' if request.path == url_for('atualizar_api') else '' }}">Atualizar API</a>
      {% endif %}
    </div>
  </div>
</header>

<div class="container">
  <div class="box">
    {{ conteudo|safe }}
  </div>
  <footer class="rodape">
    Ferramenta de análise estatística e organização de jogos. Sorteios de loteria são eventos independentes —
    nenhuma análise histórica muda a probabilidade do próximo concurso.
  </footer>
</div>

<script>
  function alternarTema() {
    var atual = document.documentElement.getAttribute('data-theme');
    var novo = atual === 'dark' ? '' : 'dark';
    if (novo) {
      document.documentElement.setAttribute('data-theme', novo);
    } else {
      document.documentElement.removeAttribute('data-theme');
    }
    localStorage.setItem('tema', novo || 'light');
  }

  function copiarJogo(botao, numeros) {
    navigator.clipboard.writeText(numeros).then(function () {
      var original = botao.textContent;
      botao.textContent = '✓ Copiado!';
      setTimeout(function () { botao.textContent = original; }, 1500);
    }).catch(function () {
      var original = botao.textContent;
      botao.textContent = 'Erro ao copiar';
      setTimeout(function () { botao.textContent = original; }, 1500);
    });
  }

  function preencherNumeros(texto) {
    var campo = document.getElementById('campo-numeros');
    if (!campo) return;
    campo.value = texto;
    if (typeof atualizarContador === 'function') atualizarContador();
  }
</script>

</body>
</html>
"""


def render_pagina(titulo, conteudo_html, modalidade=None, modalidade_nome=""):
    """
    `conteudo_html` já deve ser HTML seguro (gerado por outra chamada a
    render_template_string, ou pelas funções auxiliares desta seção, que
    sempre escapam texto livre) — por isso o |safe no BASE_HTML é
    aceitável aqui.
    """
    return render_template_string(
        BASE_HTML,
        titulo=titulo,
        conteudo=conteudo_html,
        modalidade=modalidade,
        modalidade_nome=modalidade_nome,
        icone=ICONE_MODALIDADE.get(modalidade, "🎲"),
        modalidades_fechamento=MODALIDADES_FECHAMENTO,
        modalidades_filtros=MODALIDADES_FILTROS,
    )


# =================== HELPERS VISUAIS ===================
# Estas funções constroem HTML a partir de dados já calculados (números,
# contagens, textos formatados internamente). Qualquer texto que não seja
# um número formatado por nós passa por `escape()` antes de entrar no
# HTML, mesmo vindo de fontes "confiáveis" como a API — defesa em
# profundidade.

def bolinhas(numeros, destaque=None, frias=None):
    """Renderiza uma lista de números como bolinhas de loteria coloridas."""
    destaque = set(destaque or [])
    frias = set(frias or [])
    spans = []
    for n in numeros:
        classe = "bolinha"
        if n in destaque:
            classe += " destaque"
        elif n in frias:
            classe += " fria"
        spans.append(f'<span class="{classe}">{str(n).zfill(2)}</span>')
    return '<div class="bolinhas-linha">' + "".join(spans) + "</div>"


def bolinhas_com_copiar(numeros, **kwargs):
    """Igual a `bolinhas()`, mas com um botão para copiar os números para a área de transferência."""
    texto_numeros = " ".join(str(n) for n in numeros)
    texto_js = escape(json.dumps(texto_numeros))
    botao = f'<button type="button" class="btn-copiar" onclick="copiarJogo(this, {texto_js})">📋 Copiar</button>'
    return f'<div class="linha-jogo-topo">{bolinhas(numeros, **kwargs)}{botao}</div>'


def registrar_historico(numeros):
    """
    Guarda o jogo digitado na sessão (últimos 8, sem duplicar, mais
    recente primeiro), para exibir como atalhos em "Jogos recentes".
    """
    texto = " ".join(str(n) for n in sorted(numeros))
    mod = modalidade_atual()
    lista = session.get("historico_numeros_v2", [])
    registro = [mod, texto]
    lista = [x for x in lista if x != registro]
    lista.insert(0, registro)
    session["historico_numeros_v2"] = lista[:8]


def historico_html():
    """Renderiza os jogos recentes da sessão como chips clicáveis (preenchem o campo)."""
    lista = [texto for mod, texto in session.get("historico_numeros_v2", [])
             if mod == modalidade_atual()]
    if not lista:
        return ""
    chips = "".join(
        f'<button type="button" class="chip-historico" onclick="preencherNumeros({escape(json.dumps(texto))})">{escape(texto)}</button>'
        for texto in lista
    )
    return f'<div class="secao-titulo">Jogos recentes</div><div class="historico-lista">{chips}</div>'


def tabela(headers, rows):
    """Constrói uma tabela HTML estilizada a partir de cabeçalhos e linhas."""
    ths = "".join(f"<th>{escape(str(h))}</th>" for h in headers)
    trs = []
    for row in rows:
        tds = "".join(f"<td>{escape(str(c))}</td>" for c in row)
        trs.append(f"<tr>{tds}</tr>")
    corpo = "".join(trs) if trs else '<tr><td colspan="99" class="sub">Sem dados.</td></tr>'
    return f'<div class="tabela-wrap"><table class="tabela-dados"><thead><tr>{ths}</tr></thead><tbody>{corpo}</tbody></table></div>'


def alerta(texto, tipo="info"):
    """tipo: info, erro, aviso, sucesso"""
    return f'<div class="alerta alerta-{tipo}">{escape(str(texto))}</div>'


def stat_card(valor, rotulo):
    return f'<div class="stat-card"><div class="stat-valor">{escape(str(valor))}</div><div class="stat-rotulo">{escape(str(rotulo))}</div></div>'


def stat_grid(itens):
    """itens: lista de (valor, rotulo)."""
    return '<div class="stat-grid">' + "".join(stat_card(v, r) for v, r in itens) + "</div>"


def badge(texto, zero=False):
    classe = "badge zero" if zero else "badge"
    return f'<span class="{classe}">{escape(str(texto))}</span>'


def grafico_barras(canvas_id, labels, valores, titulo_grafico, cor="#4f46e5"):
    """
    Gera o HTML (canvas + script) de um gráfico de barras usando Chart.js
    (carregado via CDN no <head> do BASE_HTML). `labels` e `valores`
    devem ter o mesmo tamanho.

    Nota: os valores são serializados como JSON diretamente no HTML. Como
    vêm de números e contagens calculadas internamente (nunca de texto
    livre digitado pelo usuário), isso não é uma superfície de XSS.
    """
    labels_json = json.dumps([str(l) for l in labels], ensure_ascii=False)
    valores_json = json.dumps([float(v) for v in valores])
    titulo_json = json.dumps(titulo_grafico, ensure_ascii=False)
    return f"""
    <div class="grafico-container">
      <canvas id="{canvas_id}"></canvas>
    </div>
    <script>
      new Chart(document.getElementById('{canvas_id}'), {{
        type: 'bar',
        data: {{
          labels: {labels_json},
          datasets: [{{
            label: {titulo_json},
            data: {valores_json},
            backgroundColor: '{cor}',
            borderRadius: 4
          }}]
        }},
        options: {{
          responsive: true,
          plugins: {{ legend: {{ display: false }}, title: {{ display: true, text: {titulo_json} }} }},
          scales: {{ y: {{ beginAtZero: true }} }}
        }}
      }});
    </script>
    """


def grade_calor(freq, cfg):
    """
    Renderiza o volante da modalidade como uma grade visual, com cada
    número colorido de acordo com a frequência histórica (azul = frio,
    vermelho = quente). Usa `colunas_volante` do config para reproduzir
    o layout real do cartão impresso.
    """
    min_num = cfg.get("min_numero", 1)
    max_num = cfg["max_numero"]
    colunas = cfg.get("colunas_volante", 10)

    valores = [freq.get(n, 0) for n in range(min_num, max_num + 1)]
    minimo, maximo = (min(valores), max(valores)) if valores else (0, 0)

    def cor_para(v):
        t = 0.5 if maximo == minimo else (v - minimo) / (maximo - minimo)
        r = int(59 + t * (220 - 59))
        g = int(130 + t * (38 - 130))
        b = int(246 + t * (38 - 246))
        return f"rgb({r},{g},{b})"

    linhas_html = []
    n = min_num
    while n <= max_num:
        celulas = []
        for _ in range(colunas):
            if n > max_num:
                celulas.append('<div class="celula-grade vazia"></div>')
            else:
                v = freq.get(n, 0)
                cor = cor_para(v)
                celulas.append(f'<div class="celula-grade" style="background:{cor}" title="{v} vezes">{str(n).zfill(2)}</div>')
                n += 1
        linhas_html.append('<div class="linha-grade">' + "".join(celulas) + "</div>")

    grade = '<div class="grade-volante">' + "".join(linhas_html) + "</div>"
    legenda = (
        '<div class="legenda-calor"><span>Frio</span><div class="barra-calor"></div><span>Quente</span></div>'
    )
    return grade + legenda


# =================== FUNÇÕES AUXILIARES DE NEGÓCIO ===================

def modalidade_atual():
    return session.get("modalidade")


def garantir_modalidade():
    if modalidade_atual() not in LOTERIAS:
        return False, redirect(url_for("selecionar_modalidade"))
    return True, None


def preparar_modalidade():
    """Consulta apenas o SQLite; recalcula análises se os dados mudaram."""
    ok, resp = garantir_modalidade()
    if not ok:
        return None, None, resp

    mod = modalidade_atual()
    cfg = LOTERIAS[mod]
    assinatura = assinatura_dados(mod)
    if assinatura[1] == 0:
        _CACHE.pop(mod, None)
        return cfg, None, pagina_sem_dados(cfg)
    entrada = _CACHE.get(mod)
    if entrada is None or entrada["assinatura"] != assinatura:
        entrada = {"assinatura": assinatura, "analises": computar_analises(mod)}
        _CACHE[mod] = entrada
    return cfg, entrada["analises"], None


def pagina_erro(erro, cfg):
    conteudo = f"<h2>Erro</h2>{alerta(erro, tipo='erro')}"
    return render_pagina("Erro", conteudo, modalidade_atual(), cfg["nome"] if cfg else "")


def pagina_sem_dados(cfg):
    """
    Tela amigável para quando a modalidade foi selecionada mas ainda não
    tem nenhum sorteio salvo — não é um
    erro, é um estado inicial esperado.
    """
    conteudo = render_template_string(
        """
        <h2>Ainda não há dados para {{ nome }}</h2>
        {{ aviso|safe }}
        <p>Carregue os resultados diretamente da Caixa:</p>
        <div class="card-grid">
          <a class="card-clicavel" href="{{ url_for('atualizar_api') }}">
            <div class="icone">☁️</div>
            <div class="titulo-card">Buscar pela API da Caixa</div>
            <div class="desc-card">Sincroniza resultados e salva no banco local.</div>
          </a>
          {% if suporta_filtros %}
            <a class="card-clicavel" href="{{ url_for('editor_filtros') }}">
              <div class="icone">⚙️</div>
              <div class="titulo-card">Editor de filtros</div>
              <div class="desc-card">Crie e valide perfis sem depender do histórico.</div>
            </a>
            <a class="card-clicavel" href="{{ url_for('monte_carlo') }}">
              <div class="icone">📊</div>
              <div class="titulo-card">Monte Carlo</div>
              <div class="desc-card">Simule a cobertura probabilística de matrizes sem usar o histórico.</div>
            </a>
          {% endif %}
          {% if suporta_matrizes %}
            <a class="card-clicavel" href="{{ url_for('matrizes') }}"><div class="icone">📁</div><div class="titulo-card">Matrizes salvas</div><div class="desc-card">Salve, importe e reutilize matrizes.</div></a>
          {% endif %}
          {% if suporta_fechamento %}
            <a class="card-clicavel" href="{{ url_for('custos') }}"><div class="icone">🧮</div><div class="titulo-card">Custos e premiações</div><div class="desc-card">Modelo matemático com valores informados.</div></a>
            <a class="card-clicavel" href="{{ url_for('fechamento') }}">
              <div class="icone">🧩</div>
              <div class="titulo-card">Fechamentos combinatórios</div>
              <div class="desc-card">Geração e verificação sem depender do histórico.</div>
            </a>
          {% endif %}
        </div>
        """,
        nome=cfg["nome"],
        suporta_matrizes=modalidade_atual() in MODALIDADES_MATRIZES,
        suporta_fechamento=modalidade_atual() in MODALIDADES_FECHAMENTO,
        suporta_filtros=modalidade_atual() in MODALIDADES_FILTROS,
        aviso=alerta("Nenhum sorteio foi carregado ainda para esta modalidade.", tipo="aviso"),
    )
    return render_pagina("Sem dados", conteudo, modalidade_atual(), cfg["nome"])


def pagina_nao_disponivel(cfg, motivo):
    """
    Tela amigável para uma análise que não se aplica à estrutura desta
    modalidade (ex.: "Correlação" não faz sentido para a Super Sete, já
    que suas 7 colunas são independentes entre si).
    """
    conteudo = f"<h2>Não disponível para {escape(cfg['nome'])}</h2>{alerta(motivo, tipo='info')}"
    return render_pagina("Não disponível", conteudo, modalidade_atual(), cfg["nome"])


# =================== ROTAS ===================

_DESCRICOES_HOME = {
    "duplasena": "6 dezenas de 1 a 50 — dois sorteios por concurso",
    "maismilionaria": "6 dezenas de 1 a 50 + 2 trevos de 1 a 6",
    "supersete": "7 colunas independentes, dígitos de 0 a 9",
}


@app.route("/")
def selecionar_modalidade():
    cards = []
    for chave, cfg in LOTERIAS.items():
        icone = ICONE_MODALIDADE.get(chave, "🎲")
        desc = _DESCRICOES_HOME.get(
            chave,
            f"{cfg['qtd_dezenas_sorteio']} dezenas de {cfg.get('min_numero', 1)} a {cfg['max_numero']}",
        )
        cards.append(f"""
          <a class="card-clicavel" href="{url_for('set_modalidade', modalidade=chave)}">
            <div class="icone">{icone}</div>
            <div class="titulo-card">{escape(cfg['nome'])}</div>
            <div class="desc-card">{escape(desc)}</div>
          </a>
        """)

    conteudo = f"""
      <h2>Escolha a modalidade</h2>
      <p class="sub">Confira jogos, veja análises estatísticas, gere jogos e simule estratégias.</p>
      <div class="card-grid">{''.join(cards)}</div>
      <p style="margin-top:20px;">
        <a class="btn btn-secundario" href="{url_for('atualizar_api_todas')}">☁️ Atualizar todas as modalidades via API da Caixa</a>
      </p>
    """
    return render_pagina("Selecionar Modalidade", conteudo)


@app.route("/set/<modalidade>")
def set_modalidade(modalidade):
    if modalidade not in LOTERIAS:
        return pagina_erro(f"Modalidade inválida: {modalidade}", None)

    # A sessão é sempre atualizada para a modalidade escolhida, MESMO que
    # ainda não haja dados carregados para ela. Isso é essencial: se a
    # sessão só fosse atualizada quando havia dados, o sistema continuaria
    # "preso" na modalidade anterior, fazendo ações futuras (como
    # "Atualizar via API") mexerem na modalidade errada sem o usuário notar.
    session["modalidade"] = modalidade
    return redirect(url_for("menu"))


@app.route("/menu")
def menu():
    cfg, _analises, resp = preparar_modalidade()
    if resp:
        return resp

    def card(endpoint, icone, titulo, desc):
        return f"""
          <a class="card-clicavel" href="{url_for(endpoint)}">
            <div class="icone">{icone}</div>
            <div class="titulo-card">{escape(titulo)}</div>
            <div class="desc-card">{escape(desc)}</div>
          </a>
        """

    mod = modalidade_atual()

    if mod == "supersete":
        # A Super Sete tem 7 colunas independentes — a maior parte das
        # análises genéricas não se aplica (ver comentário em
        # loterias_core.py, seção "SUPER SETE"). Menu reduzido.
        ferramentas = "".join([
            card("conferir", "🎫", "Conferir Jogo", "Veja quantos concursos seu jogo teria acertado, coluna a coluna."),
            card("buscar_concurso", "🔍", "Buscar Concurso", "Veja os dígitos sorteados em um concurso específico."),
        ])
        numeros = "".join([
            card("frequencia", "🔥", "Frequência por Coluna", "Dígito mais e menos sorteado em cada uma das 7 colunas."),
            card("atraso", "⏳", "Atraso por Coluna", "Há quanto tempo cada dígito não sai, coluna a coluna."),
        ])
        concursos = card("dias_semana", "📅", "Dias da Semana", "Concursos por dia da semana.")
        sistema = card("atualizar_api", "☁️", "Atualizar via API", "Busca concursos novos na Caixa.")

        conteudo = f"""
          <h2>{escape(cfg['nome'])}</h2>
          {alerta(
              "A Super Sete tem uma estrutura bem diferente das outras loterias (7 colunas "
              "independentes de 0 a 9, em vez de um conjunto único de números) — por isso o menu "
              "aqui é mais enxuto: só o que faz sentido estatístico para essa estrutura.",
              tipo="info",
          )}
          <div class="secao-titulo">Ferramentas</div>
          <div class="card-grid">{ferramentas}</div>
          <div class="secao-titulo">Análises por coluna</div>
          <div class="card-grid">{numeros}</div>
          <div class="secao-titulo">Análises de concursos</div>
          <div class="card-grid">{concursos}</div>
          <div class="secao-titulo">Sistema</div>
          <div class="card-grid">{sistema}</div>
          <p style="margin-top:20px;"><a href="{url_for('selecionar_modalidade')}">← Trocar modalidade</a></p>
        """
        return render_pagina("Menu", conteudo, mod, cfg["nome"])

    ferramentas_itens = [
        card("conferir", "🎫", "Conferir Jogo", "Veja quantas vezes seu jogo teria acertado."),
        card("gerador", "🎲", "Gerador de Jogos", "Gere jogos aleatórios com filtros."),
        card("gerador_estatistico", "🧠", "Gerador Estatístico", "Sorteio ponderado por padrões históricos."),
    ]
    if mod in MODALIDADES_FILTROS:
        ferramentas_itens.append(card("editor_filtros", "⚙️", "Editor de filtros", "Perfis reutilizáveis, grupos lógicos e diagnóstico."))
    if mod in MODALIDADES_MATRIZES:
        ferramentas_itens.append(card("matrizes", "📁", "Matrizes salvas", "Importe, salve e reutilize seus jogos."))
    if mod in MODALIDADES_CUSTOS:
        ferramentas_itens.append(card("custos", "🧮", "Custos e premiações", "Dimensionamento e apuração por cenário informado."))
    if mod in MODALIDADES_FECHAMENTO:
        ferramentas_itens.append(card("fechamento", "🧩", "Fechamentos", "Desdobramentos e cobertura combinatória exata."))
    if mod != "maismilionaria":
        ferramentas_itens.append(card("backtest", "📈", "Avaliação de jogo fixo", "Compare seu jogo com a probabilidade teórica."))
    if mod in MODALIDADES_BACKTEST:
        ferramentas_itens.append(card("backtest_temporal", "📊", "Backtest temporal", "Compare estratégias fora da janela de treinamento."))
        ferramentas_itens.append(card("monte_carlo", "🎲", "Monte Carlo", "Probabilidades de matrizes e testes de estratégias sob sorteios uniformes."))
    ferramentas_itens.append(card("buscar_concurso", "🔍", "Buscar Concurso", "Veja as dezenas de um concurso específico."))
    ferramentas = "".join(ferramentas_itens)

    numeros = "".join([
        card("frequencia", "🔥", "Frequência", "Números mais e menos sorteados."
             + (" (+ trevos)" if mod == "maismilionaria" else "")),
        card("atraso", "⏳", "Atraso", "Há quanto tempo cada número não sai."),
        card("correlacao", "🔗", "Correlação", "Pares de números que mais saem juntos."),
        card("quadrantes", "🗺️", "Quadrantes", "Distribuição pelo volante impresso."),
        card("qui_quadrado", "🧮", "Qui-Quadrado", "Teste estatístico formal de uniformidade."),
        card("padroes", "🔢", "Padrões", "Primos/compostos e moldura/centro."),
    ])
    concursos = "".join([
        card("sequencias", "📶", "Sequências", "Maiores sequências consecutivas."),
        card("dias_semana", "📅", "Dias da Semana", "Concursos por dia da semana."),
        card("par_impar", "⚖️", "Par / Ímpar", "Padrões de pares e ímpares."),
        card("faixas", "📊", "Faixas", "Distribuição por faixas numéricas."),
        card("somas", "➕", "Somas", "Estatísticas da soma das dezenas."),
        card("repetidas", "🔁", "Combinações Repetidas", "Combinações que já se repetiram."),
        card("repeticao_consecutiva", "🔂", "Repetição Consecutiva", "Números que repetem do concurso anterior."),
    ])
    sistema = card("atualizar_api", "☁️", "Atualizar via API", "Busca concursos novos na Caixa.")

    aviso_estrutura = ""
    if mod == "duplasena":
        aviso_estrutura = alerta(
            "A Dupla-Sena tem dois sorteios por concurso — todas as análises abaixo tratam cada "
            "sorteio (1º e 2º) como um evento independente, o que é estatisticamente correto.",
            tipo="info",
        )
    elif mod == "maismilionaria":
        aviso_estrutura = alerta(
            "As análises abaixo consideram só os 6 números principais. A frequência dos trevos "
            "aparece na própria página de Frequência. O Backtesting ainda não está disponível para "
            "esta modalidade, por causa da premiação cruzada (números + trevos).",
            tipo="info",
        )

    conteudo = f"""
      <h2>{escape(cfg['nome'])}</h2>
      {aviso_estrutura}
      <div class="secao-titulo">Ferramentas</div>
      <div class="card-grid">{ferramentas}</div>
      <div class="secao-titulo">Análises de números</div>
      <div class="card-grid">{numeros}</div>
      <div class="secao-titulo">Análises de concursos</div>
      <div class="card-grid">{concursos}</div>
      <div class="secao-titulo">Sistema</div>
      <div class="card-grid">{sistema}</div>
      <p style="margin-top:20px;"><a href="{url_for('selecionar_modalidade')}">← Trocar modalidade</a></p>
    """
    return render_pagina("Menu", conteudo, mod, cfg["nome"])


_NOMES_FAIXA_MILIONARIA = {
    1: "6 números + 2 trevos (prêmio principal)",
    2: "6 números + 0 ou 1 trevo",
    3: "5 números + 2 trevos",
    4: "5 números + 0 ou 1 trevo",
    5: "4 números + 2 trevos",
    6: "4 números + 0 ou 1 trevo",
    7: "3 números + 2 trevos",
    8: "3 números + 1 trevo",
    9: "2 números + 2 trevos",
    10: "2 números + 1 trevo",
}


def _conferir_milionaria(cfg):
    """
    Conferência de jogo da +Milionária: precisa de números E trevos,
    já que a premiação combina os acertos das duas urnas (10 faixas
    oficiais) — ver `buscar_acertos_milionaria` em loterias_core.py.
    """
    resultado_html = ""
    numeros_digitados = ""
    trevos_digitados = ""

    if request.method == "POST":
        numeros_digitados = request.form.get("numeros", "").strip()
        trevos_digitados = request.form.get("trevos", "").strip()
        erro_msg = None
        try:
            numeros = list(map(int, numeros_digitados.split()))
            trevos = list(map(int, trevos_digitados.split()))
        except ValueError:
            numeros, trevos = [], []
            erro_msg = "Digite apenas números separados por espaço, nos dois campos."

        if not erro_msg and numeros:
            if len(numeros) != len(set(numeros)):
                erro_msg = "Números repetidos nas dezenas principais."
            elif any(n < cfg["min_numero"] or n > cfg["max_numero"] for n in numeros):
                erro_msg = f"As dezenas principais devem estar entre {cfg['min_numero']} e {cfg['max_numero']}."
            elif not (cfg["aposta_min"] <= len(numeros) <= cfg["aposta_max"]):
                erro_msg = f"Digite entre {cfg['aposta_min']} e {cfg['aposta_max']} dezenas principais (digitou {len(numeros)})."

        if not erro_msg and trevos:
            if len(trevos) != len(set(trevos)):
                erro_msg = "Trevos repetidos."
            elif any(t < cfg["trevo_min_numero"] or t > cfg["trevo_max_numero"] for t in trevos):
                erro_msg = f"Os trevos devem estar entre {cfg['trevo_min_numero']} e {cfg['trevo_max_numero']}."
            elif not (cfg["trevo_aposta_min"] <= len(trevos) <= cfg["trevo_aposta_max"]):
                erro_msg = f"Digite entre {cfg['trevo_aposta_min']} e {cfg['trevo_aposta_max']} trevos (digitou {len(trevos)})."

        if erro_msg:
            resultado_html = alerta(erro_msg, tipo="erro")
        elif numeros and trevos:
            registrar_historico(numeros)
            r = buscar_acertos_milionaria(modalidade_atual(), numeros, trevos)
            partes = [
                f'<h3 style="margin-top:0;">Seu jogo</h3>'
                f'{bolinhas_com_copiar(sorted(numeros))}'
                f'<p class="sub">Trevos:</p>{bolinhas(sorted(trevos))}'
            ]
            algum_resultado = False
            for faixa in range(1, 11):
                jogos = r[faixa]
                qtd = len(jogos)
                if qtd:
                    algum_resultado = True
                plural = "s" if qtd != 1 else ""
                partes.append(
                    f'<div class="resultado-secao"><h3>Faixa {faixa}: {escape(_NOMES_FAIXA_MILIONARIA[faixa])} '
                    f'{badge(f"{qtd} concurso{plural}", zero=(qtd==0))}</h3>'
                )
                if jogos:
                    for j in jogos:
                        partes.append(
                            f'<div class="concurso-item">'
                            f'<div class="concurso-header">Concurso {escape(j["concurso"])} — {escape(j["data"])}</div>'
                            f'{bolinhas(j["bolas"], destaque=set(numeros))}'
                            f'<p class="sub">Trevos:</p>{bolinhas(j["trevos"], destaque=set(trevos))}'
                            f'</div>'
                        )
                partes.append('</div>')
            if not algum_resultado:
                partes.append(alerta("Nenhum resultado dentro do critério.", tipo="aviso"))
            resultado_html = "".join(partes)

    conteudo = render_template_string(
        """
        <h2>Conferir Jogo</h2>
        <p class="sub">
          Dezenas principais: entre <b>{{ aposta_min }}</b> e <b>{{ aposta_max }}</b>
          (números de {{ min_numero }} a {{ max_numero }}).
          Trevos: entre <b>{{ trevo_min }}</b> e <b>{{ trevo_max }}</b>
          (números de {{ trevo_num_min }} a {{ trevo_num_max }}).
        </p>
        <form method="post">
          <input type="hidden" name="_csrf" value="{{ csrf_token() }}">
          <label>Dezenas principais:<br>
            <input type="text" name="numeros" size="50" value="{{ numeros_digitados }}" placeholder="ex.: 1 2 3 4 5 6">
          </label><br><br>
          <label>Trevos:<br>
            <input type="text" name="trevos" size="20" value="{{ trevos_digitados }}" placeholder="ex.: 1 2">
          </label><br><br>
          <button class="btn" type="submit">Conferir</button>
        </form>
        {{ historico|safe }}
        {{ resultado_html|safe }}
        """,
        numeros_digitados=numeros_digitados,
        trevos_digitados=trevos_digitados,
        resultado_html=resultado_html,
        aposta_min=cfg["aposta_min"],
        aposta_max=cfg["aposta_max"],
        min_numero=cfg["min_numero"],
        max_numero=cfg["max_numero"],
        trevo_min=cfg["trevo_aposta_min"],
        trevo_max=cfg["trevo_aposta_max"],
        trevo_num_min=cfg["trevo_min_numero"],
        trevo_num_max=cfg["trevo_max_numero"],
        historico=historico_html(),
    )
    return render_pagina("Conferir", conteudo, modalidade_atual(), cfg["nome"])


def _conferir_super_sete(cfg):
    """
    Conferência de jogo da Super Sete: 7 campos independentes, um por
    coluna, cada um aceitando de 1 a 3 dígitos (0-9). Uma coluna conta
    como acertada se o dígito sorteado nela estiver entre os escolhidos
    para aquela coluna especificamente.
    """
    n_colunas = cfg["qtd_dezenas_sorteio"]
    d_min = cfg["digitos_por_coluna_min"]
    d_max = cfg["digitos_por_coluna_max"]

    resultado_html = ""
    valores_colunas = ["" for _ in range(n_colunas)]

    if request.method == "POST":
        valores_colunas = [request.form.get(f"coluna{i+1}", "").strip() for i in range(n_colunas)]
        erro_msg = None
        digitos_por_coluna = []

        try:
            for texto in valores_colunas:
                digitos = list(map(int, texto.split()))
                if len(digitos) != len(set(digitos)):
                    erro_msg = "Não repita dígitos na mesma coluna."
                    break
                digitos_por_coluna.append(set(digitos))
        except ValueError:
            digitos_por_coluna = []
            erro_msg = "Digite apenas dígitos separados por espaço em cada coluna."

        if not erro_msg:
            for i, digitos in enumerate(digitos_por_coluna):
                if not (d_min <= len(digitos) <= d_max):
                    erro_msg = f"Coluna {i+1}: escolha entre {d_min} e {d_max} dígitos (escolheu {len(digitos)})."
                    break
                if any(d < 0 or d > 9 for d in digitos):
                    erro_msg = f"Coluna {i+1}: dígitos devem estar entre 0 e 9."
                    break

        if not erro_msg:
            total = sum(map(len, digitos_por_coluna))
            minimo, maximo = (1, 2) if total <= 14 else (2, 3)
            if any(not minimo <= len(d) <= maximo for d in digitos_por_coluna):
                erro_msg = "Distribuição inválida: até 14 dígitos, marque 1 a 2 por coluna; de 15 a 21, marque 2 a 3."

        if erro_msg:
            resultado_html = alerta(erro_msg, tipo="erro")
        elif digitos_por_coluna:
            r = buscar_acertos_super_sete(modalidade_atual(), digitos_por_coluna)
            resumo_jogo = " · ".join(
                f"Col.{i+1}: {' '.join(str(d) for d in sorted(digitos))}"
                for i, digitos in enumerate(digitos_por_coluna)
            )
            partes = [f'<h3 style="margin-top:0;">Seu jogo</h3><p class="sub">{escape(resumo_jogo)}</p>']
            algum_resultado = False
            for colunas_acertadas in sorted(cfg["faixas_premio"], reverse=True):
                jogos = r[colunas_acertadas]
                qtd = len(jogos)
                if qtd:
                    algum_resultado = True
                plural = "s" if qtd != 1 else ""
                partes.append(
                    f'<div class="resultado-secao"><h3>{colunas_acertadas} colunas acertadas '
                    f'{badge(f"{qtd} concurso{plural}", zero=(qtd==0))}</h3>'
                )
                for j in jogos:
                    digitos_txt = " ".join(str(d) for d in j["digitos"])
                    partes.append(
                        f'<div class="concurso-item">'
                        f'<div class="concurso-header">Concurso {escape(j["concurso"])} — {escape(j["data"])}</div>'
                        f'<p class="sub">{escape(digitos_txt)}</p>'
                        f'</div>'
                    )
                partes.append('</div>')
            if not algum_resultado:
                partes.append(alerta("Nenhum resultado dentro do critério (mínimo premiado: 3 colunas).", tipo="aviso"))
            resultado_html = "".join(partes)

    campos_colunas = "".join(
        f'<label>Coluna {i+1}:<br>'
        f'<input type="text" name="coluna{i+1}" size="10" value="{escape(valores_colunas[i])}" placeholder="ex.: 5"></label> '
        for i in range(n_colunas)
    )

    conteudo = render_template_string(
        """
        <h2>Conferir Jogo</h2>
        <p class="sub">
          Escolha de {{ d_min }} a {{ d_max }} dígitos (0-9) para CADA uma das 7 colunas —
          não é um conjunto único de números, cada coluna é independente.
        </p>
        <form method="post">
          <input type="hidden" name="_csrf" value="{{ csrf_token() }}">
          {{ campos|safe }}
          <br><br>
          <button class="btn" type="submit">Conferir</button>
        </form>
        {{ resultado_html|safe }}
        """,
        campos=campos_colunas,
        d_min=d_min,
        d_max=d_max,
        resultado_html=resultado_html,
    )
    return render_pagina("Conferir", conteudo, modalidade_atual(), cfg["nome"])


@app.route("/conferir", methods=["GET", "POST"])
def conferir():
    cfg, analises, resp = preparar_modalidade()
    if resp:
        return resp

    mod = modalidade_atual()
    if mod == "maismilionaria":
        return _conferir_milionaria(cfg)
    if mod == "supersete":
        return _conferir_super_sete(cfg)

    resultado_html = ""
    numeros_digitados = ""

    if request.method == "POST":
        numeros_digitados = request.form.get("numeros", "").strip()
        erro_msg = None
        try:
            numeros = list(map(int, numeros_digitados.split()))
        except ValueError:
            numeros = []
            erro_msg = "Digite apenas números separados por espaço."

        aposta_min = cfg["aposta_min"]
        aposta_max = cfg["aposta_max"]
        min_numero = cfg.get("min_numero", 1)
        max_numero = cfg["max_numero"]

        if numeros and len(numeros) != len(set(numeros)):
            erro_msg = "Você digitou números repetidos. Cada número só pode aparecer uma vez."
        elif numeros and any(n < min_numero or n > max_numero for n in numeros):
            erro_msg = f"Os números devem estar entre {min_numero} e {max_numero}."
        elif numeros and not (aposta_min <= len(numeros) <= aposta_max):
            if aposta_min == aposta_max:
                erro_msg = f"Nesta modalidade você deve digitar exatamente {aposta_min} números (digitou {len(numeros)})."
            else:
                erro_msg = f"Você deve digitar entre {aposta_min} e {aposta_max} números (digitou {len(numeros)})."

        if erro_msg:
            resultado_html = alerta(erro_msg, tipo="erro")
        elif numeros:
            registrar_historico(numeros)
            r = buscar_acertos(modalidade_atual(), numeros)
            acertos_ordem = sorted(r.keys(), reverse=True)

            partes = [f'<h3 style="margin-top:0;">Resultado para</h3>{bolinhas_com_copiar(sorted(numeros))}']
            algum_resultado = False
            for acertos in acertos_ordem:
                jogos = r[acertos]
                qtd = len(jogos)
                if qtd:
                    algum_resultado = True
                plural = "s" if qtd != 1 else ""
                partes.append(f'<div class="resultado-secao"><h3>Acertos: {acertos} {badge(f"{qtd} concurso{plural}", zero=(qtd==0))}</h3>')
                if jogos:
                    for j in jogos:
                        rotulo_sufixo = f' <span class="sub">({escape(j["rotulo"])})</span>' if j.get("rotulo") else ""
                        partes.append(
                            f'<div class="concurso-item">'
                            f'<div class="concurso-header">Concurso {escape(j["concurso"])} — {escape(j["data"])}{rotulo_sufixo}</div>'
                            f'{bolinhas(j["bolas"], destaque=set(numeros))}'
                            f'</div>'
                        )
                else:
                    partes.append('<p class="sub">Nenhum concurso com essa quantidade de acertos.</p>')
                partes.append('</div>')

            if not algum_resultado:
                partes.append(alerta("Nenhum resultado dentro do critério.", tipo="aviso"))
            resultado_html = "".join(partes)

    freq = analises["frequencia"]
    n_preencher = cfg["aposta_min"]
    quentes_txt = " ".join(str(n) for n, _ in freq.most_common(n_preencher))
    frios_txt = " ".join(str(n) for n, _ in sorted(freq.items(), key=lambda x: x[1])[:n_preencher])

    conteudo = render_template_string(
        """
        <h2>Conferir Jogo</h2>
        <p class="sub">
          Digite seus números separados por espaço.
          {% if aposta_min == aposta_max %}
            Nesta modalidade a aposta é fixa: exatamente <b>{{ aposta_min }}</b> números.
          {% else %}
            Você pode apostar de <b>{{ aposta_min }}</b> a <b>{{ aposta_max }}</b> números.
          {% endif %}
          (números de {{ min_numero }} a {{ max_numero }}).
        </p>
        <form method="post">
          <input type="hidden" name="_csrf" value="{{ csrf_token() }}">
          <input
            type="text"
            id="campo-numeros"
            name="numeros"
            size="60"
            value="{{ numeros_digitados }}"
            placeholder="ex.: 1 2 3 4 5 ..."
            oninput="atualizarContador()"
          >
          <button class="btn" type="submit">Conferir</button>
          <p class="sub" id="contador-numeros">0 números digitados</p>
        </form>
        <div class="botoes-preenchimento">
          <button type="button" class="btn btn-secundario" onclick="preencherNumeros('{{ quentes_txt }}')">🔥 Preencher com os quentes</button>
          <button type="button" class="btn btn-secundario" onclick="preencherNumeros('{{ frios_txt }}')">❄️ Preencher com os frios</button>
        </div>
        {{ historico|safe }}
        {{ resultado_html|safe }}

        <script>
          function atualizarContador() {
            var campo = document.getElementById('campo-numeros');
            var partes = campo.value.trim().split(/\\s+/).filter(function (p) { return p.length > 0; });
            var contador = document.getElementById('contador-numeros');
            var qtd = campo.value.trim() === '' ? 0 : partes.length;
            contador.textContent = qtd + ' número' + (qtd === 1 ? '' : 's') + ' digitado' + (qtd === 1 ? '' : 's');
          }
          document.addEventListener('DOMContentLoaded', atualizarContador);
        </script>
        """,
        numeros_digitados=numeros_digitados,
        resultado_html=resultado_html,
        aposta_min=cfg["aposta_min"],
        aposta_max=cfg["aposta_max"],
        min_numero=cfg.get("min_numero", 1),
        max_numero=cfg["max_numero"],
        quentes_txt=quentes_txt,
        frios_txt=frios_txt,
        historico=historico_html(),
    )
    return render_pagina("Conferir", conteudo, modalidade_atual(), cfg["nome"])


@app.route("/frequencia")
def frequencia():
    cfg, analises, resp = preparar_modalidade()
    if resp:
        return resp

    mod = modalidade_atual()

    if mod == "supersete":
        contadores = analises["frequencia_por_coluna"]
        secoes = []
        for i, contador in enumerate(contadores):
            ordenado = sorted(contador.items())
            grafico = grafico_barras(
                f"grafico-freq-col{i}",
                [str(d) for d, _ in ordenado], [q for _, q in ordenado],
                f"Coluna {i+1}", cor="#4f46e5",
            )
            mais_comum = contador.most_common(1)
            destaque_txt = f"Dígito mais sorteado: {mais_comum[0][0]} ({mais_comum[0][1]}x)" if mais_comum else ""
            secoes.append(f"""
              <div class="resultado-secao">
                <h3>Coluna {i+1}</h3>
                <p class="sub">{escape(destaque_txt)}</p>
                {grafico}
              </div>
            """)
        conteudo = f"""
          <h2>Frequência por Coluna – {escape(cfg['nome'])}</h2>
          <p class="sub">Cada coluna é independente — a frequência de um dígito na coluna 1 não tem relação com a coluna 2.</p>
          {''.join(secoes)}
        """
        return render_pagina("Frequência", conteudo, mod, cfg["nome"])

    freq = analises["frequencia"]
    quentes = freq.most_common(10)
    frios = sorted(freq.items(), key=lambda x: x[1])[:10]

    grade_html = grade_calor(freq, cfg)

    numeros_range = list(range(cfg.get("min_numero", 1), cfg["max_numero"] + 1))
    valores_range = [freq.get(n, 0) for n in numeros_range]
    grafico = grafico_barras("grafico-frequencia", numeros_range, valores_range, "Frequência por número")

    quentes_html = bolinhas([n for n, _ in quentes], destaque=set(n for n, _ in quentes))
    frios_html = bolinhas([n for n, _ in frios], frias=set(n for n, _ in frios))

    tabela_html = tabela(
        ["Número", "Vezes sorteado"],
        [(str(n).zfill(2), q) for n, q in sorted(freq.items())],
    )

    trevos_html = ""
    if mod == "maismilionaria":
        freq_trevos, total_trevos = analises["frequencia_trevos"]
        if total_trevos:
            ordenado_trevos = sorted(freq_trevos.items())
            grafico_trevos = grafico_barras(
                "grafico-trevos",
                [str(t) for t, _ in ordenado_trevos], [q for _, q in ordenado_trevos],
                "Frequência dos trevos", cor="#84cc16",
            )
            trevos_html = f"""
              <div class="secao-titulo">Frequência dos Trevos</div>
              <p class="sub">Baseado em {total_trevos} concursos.</p>
              {grafico_trevos}
            """

    conteudo = f"""
      <h2>Frequência – {escape(cfg['nome'])}</h2>
      <p class="sub">O volante colorido pela frequência histórica de cada número (mapa de calor).</p>
      {grade_html}
      <div class="secao-titulo">Top 10 mais sorteados (quentes)</div>
      {quentes_html}
      <div class="secao-titulo">Top 10 menos sorteados (frios)</div>
      {frios_html}
      {grafico}
      <div class="secao-titulo">Tabela completa</div>
      {tabela_html}
      {trevos_html}
    """
    return render_pagina("Frequência", conteudo, mod, cfg["nome"])


@app.route("/sequencias")
def sequencias():
    cfg, analises, resp = preparar_modalidade()
    if resp:
        return resp

    if modalidade_atual() == "supersete":
        return pagina_nao_disponivel(cfg, 'Esta análise não se aplica à Super Sete, que tem 7 colunas independentes em vez de um conjunto único de números.')

    info = analises["sequencias"]
    dist, draws = info["dist"], info["draws"]
    tamanhos = sorted(dist.keys())

    grafico = grafico_barras(
        "grafico-sequencias",
        [f"Seq. {t}" for t in tamanhos],
        [dist[t] for t in tamanhos],
        "Concursos por tamanho da maior sequência",
        cor="#8b5cf6",
    )
    tabela_html = tabela(
        ["Maior sequência", "Concursos", "% dos concursos"],
        [(t, dist[t], f"{(dist[t] / draws * 100 if draws else 0):.2f}%") for t in tamanhos],
    )

    conteudo = f"""
      <h2>Sequências Consecutivas – {escape(cfg['nome'])}</h2>
      {grafico}
      {tabela_html}
    """
    return render_pagina("Sequências", conteudo, modalidade_atual(), cfg["nome"])


@app.route("/dias-semana")
def dias_semana():
    cfg, analises, resp = preparar_modalidade()
    if resp:
        return resp

    dias = analises["dias_semana"]
    total = sum(dias.values())

    grafico = grafico_barras(
        "grafico-dias", list(dias.keys()), list(dias.values()),
        "Concursos por dia da semana", cor="#10b981",
    )
    tabela_html = tabela(
        ["Dia da semana", "Concursos", "% do total"],
        [(dia, qtd, f"{(qtd/total*100 if total else 0):.2f}%") for dia, qtd in dias.items()],
    )

    conteudo = f"""
      <h2>Dias da Semana – {escape(cfg['nome'])}</h2>
      {grafico}
      {tabela_html}
    """
    return render_pagina("Dias da Semana", conteudo, modalidade_atual(), cfg["nome"])


@app.route("/par-impar")
def par_impar():
    cfg, analises, resp = preparar_modalidade()
    if resp:
        return resp

    if modalidade_atual() == "supersete":
        return pagina_nao_disponivel(cfg, 'Esta análise não se aplica à Super Sete, que tem 7 colunas independentes em vez de um conjunto único de números.')

    info = analises["par_impar"]
    padroes = info["padroes"]
    concursos = info["concursos"]
    padroes_ordenados = sorted(padroes.items(), key=lambda x: -x[1])

    top_padroes = padroes_ordenados[:10]
    grafico = grafico_barras(
        "grafico-par-impar",
        [f"{p}p/{i}i" for (p, i), _ in top_padroes],
        [qtd for _, qtd in top_padroes],
        "Padrões pares/ímpares mais comuns",
        cor="#f59e0b",
    )

    stats_html = stat_grid([
        (concursos, "Concursos analisados"),
        (info["total_pares"], "Total de pares sorteados"),
        (info["total_impares"], "Total de ímpares sorteados"),
    ])

    tabela_html = tabela(
        ["Pares", "Ímpares", "Concursos", "% do total"],
        [(p, i, qtd, f"{(qtd/concursos*100 if concursos else 0):.2f}%") for (p, i), qtd in padroes_ordenados],
    )

    conteudo = f"""
      <h2>Par / Ímpar – {escape(cfg['nome'])}</h2>
      {stats_html}
      {grafico}
      {tabela_html}
    """
    return render_pagina("Par/Ímpar", conteudo, modalidade_atual(), cfg["nome"])


@app.route("/faixas")
def faixas():
    cfg, analises, resp = preparar_modalidade()
    if resp:
        return resp

    if modalidade_atual() == "supersete":
        return pagina_nao_disponivel(cfg, 'Esta análise não se aplica à Super Sete, que tem 7 colunas independentes em vez de um conjunto único de números.')

    faixas_dict, total_bolas = analises["faixas"]

    grafico = grafico_barras(
        "grafico-faixas", list(faixas_dict.keys()), list(faixas_dict.values()),
        "Dezenas sorteadas por faixa", cor="#ef4444",
    )
    tabela_html = tabela(
        ["Faixa", "Dezenas sorteadas", "% do total"],
        [(faixa, qtd, f"{(qtd/total_bolas*100 if total_bolas else 0):.2f}%") for faixa, qtd in faixas_dict.items()],
    )

    conteudo = f"""
      <h2>Distribuição por Faixas – {escape(cfg['nome'])}</h2>
      {grafico}
      {tabela_html}
      <p class="sub">Total de dezenas analisadas: {total_bolas}</p>
    """
    return render_pagina("Faixas", conteudo, modalidade_atual(), cfg["nome"])


@app.route("/somas")
def somas():
    cfg, analises, resp = preparar_modalidade()
    if resp:
        return resp

    if modalidade_atual() == "supersete":
        return pagina_nao_disponivel(cfg, 'Esta análise não se aplica à Super Sete, que tem 7 colunas independentes em vez de um conjunto único de números.')

    info = analises["somas"]
    if info is None:
        conteudo = f"<h2>Somas – {escape(cfg['nome'])}</h2>" + alerta("Não foi possível calcular as somas (nenhum sorteio válido encontrado).", tipo="aviso")
    else:
        stats_html = stat_grid([
            (info["qtd"], "Concursos analisados"),
            (info["min"], "Soma mínima"),
            (info["max"], "Soma máxima"),
            (f"{info['media']:.2f}", "Soma média"),
        ])
        conteudo = f"""
          <h2>Soma das Dezenas – {escape(cfg['nome'])}</h2>
          {stats_html}
        """
    return render_pagina("Somas", conteudo, modalidade_atual(), cfg["nome"])


@app.route("/atraso")
def atraso():
    cfg, analises, resp = preparar_modalidade()
    if resp:
        return resp

    mod = modalidade_atual()

    if mod == "supersete":
        atrasos_colunas = analises["atraso_por_coluna"]
        secoes = []
        for i, atrasos_col in enumerate(atrasos_colunas):
            ordenado = sorted(atrasos_col.items(), key=lambda x: -x[1])
            grafico = grafico_barras(
                f"grafico-atraso-col{i}",
                [str(d) for d, _ in ordenado], [q for _, q in ordenado],
                f"Coluna {i+1}", cor="#6366f1",
            )
            secoes.append(f'<div class="resultado-secao"><h3>Coluna {i+1}</h3>{grafico}</div>')
        conteudo = f"""
          <h2>Atraso por Coluna – {escape(cfg['nome'])}</h2>
          <p class="sub">Há quantos concursos cada dígito não sai, coluna a coluna.</p>
          {''.join(secoes)}
        """
        return render_pagina("Atraso", conteudo, mod, cfg["nome"])

    atrasos = analises["atraso"]
    ordenado = sorted(atrasos.items(), key=lambda x: -x[1])
    top15 = ordenado[:15]

    grafico = grafico_barras(
        "grafico-atraso",
        [str(n) for n, _ in top15], [q for _, q in top15],
        "Top 15 números mais atrasados", cor="#6366f1",
    )
    tabela_html = tabela(
        ["Número", "Concursos sem sair"],
        [(str(n).zfill(2), qtd) for n, qtd in ordenado],
    )

    conteudo = f"""
      <h2>Números Atrasados – {escape(cfg['nome'])}</h2>
      <p class="sub">Do mais atrasado ao mais recente.</p>
      {grafico}
      {tabela_html}
    """
    return render_pagina("Atraso", conteudo, mod, cfg["nome"])


@app.route("/correlacao")
def correlacao():
    cfg, analises, resp = preparar_modalidade()
    if resp:
        return resp

    if modalidade_atual() == "supersete":
        return pagina_nao_disponivel(cfg, 'Esta análise não se aplica à Super Sete, que tem 7 colunas independentes em vez de um conjunto único de números.')

    info = analises["correlacao"]
    pares = info["pares"]
    total = info["total_concursos"]

    aviso_html = alerta(
        "Cada sorteio é independente dos anteriores. Esta análise é exploratória — "
        "não indica nenhuma tendência real do próximo sorteio. Com muitos pares "
        "possíveis, é esperado que alguns tenham valores altos só por acaso.",
        tipo="info",
    )

    linhas_tabela = []
    for p in pares:
        par_html = bolinhas([p["a"], p["b"]])
        linhas_tabela.append((
            par_html,
            p["coocorrencias"],
            f"{p['pct_concursos']:.1f}%",
            f"{p['esperado']:.2f}",
            f"{p['lift']:.2f}",
        ))

    # A coluna com as bolinhas contém HTML, então montamos a tabela manualmente
    # (a função `tabela()` escapa todo o conteúdo, o que quebraria o HTML das bolinhas).
    linhas_html = "".join(
        f"<tr><td>{par}</td><td>{coo}</td><td>{pct}</td><td>{esperado}</td><td>{lift}</td></tr>"
        for par, coo, pct, esperado, lift in linhas_tabela
    ) or '<tr><td colspan="5" class="sub">Sem dados suficientes.</td></tr>'
    tabela_html = f"""
      <div class="tabela-wrap"><table class="tabela-dados">
        <thead><tr><th>Par</th><th>Vezes juntos</th><th>% dos sorteios</th><th>Esperado</th><th>Razão observado/esperado</th></tr></thead>
        <tbody>{linhas_html}</tbody>
      </table></div>
    """

    conteudo = f"""
      <h2>Correlação entre Números – {escape(cfg['nome'])}</h2>
      <p class="sub">Baseado em {total} sorteios.</p>
      {aviso_html}
      {tabela_html}
      <p class="sub" style="margin-top:12px;">
        A razão usa a referência uniforme sem reposição: K(K−1)/[N(N−1)]. O valor 1,0 significa igualdade com a frequência teórica; valores extremos podem ocorrer por acaso.
      </p>
    """
    return render_pagina("Correlação", conteudo, modalidade_atual(), cfg["nome"])


@app.route("/quadrantes")
def quadrantes():
    cfg, analises, resp = preparar_modalidade()
    if resp:
        return resp

    if modalidade_atual() == "supersete":
        return pagina_nao_disponivel(cfg, 'Esta análise não se aplica à Super Sete, que tem 7 colunas independentes em vez de um conjunto único de números.')

    contagem, total_bolas, tamanho_quadrante = analises["quadrantes"]
    colunas_volante = cfg.get("colunas_volante", 10)

    nomes_exibicao = {
        "superior-esquerda": "Superior-Esquerda",
        "superior-direita": "Superior-Direita",
        "inferior-esquerda": "Inferior-Esquerda",
        "inferior-direita": "Inferior-Direita",
    }
    chaves_ordem = list(nomes_exibicao.keys())
    medias = []
    linhas_tabela = []
    for chave in chaves_ordem:
        qtd = contagem.get(chave, 0)
        n_possiveis = tamanho_quadrante.get(chave, 0)
        media = (qtd / n_possiveis) if n_possiveis else 0
        medias.append(media)
        linhas_tabela.append((nomes_exibicao[chave], n_possiveis, qtd, f"{media:.2f}"))

    grafico = grafico_barras(
        "grafico-quadrantes",
        [nomes_exibicao[c] for c in chaves_ordem], medias,
        "Média de sorteios por número, por quadrante", cor="#14b8a6",
    )
    tabela_html = tabela(
        ["Quadrante", "Núms. possíveis", "Total sorteado", "Média por número"],
        linhas_tabela,
    )

    conteudo = f"""
      <h2>Quadrantes do Volante – {escape(cfg['nome'])}</h2>
      <p class="sub">Volante disposto em linhas de {colunas_volante} números (layout comercial padrão).</p>
      {alerta("Os quadrantes quase sempre têm tamanhos diferentes. Compare pela coluna \'Média por número\' — ela é o que realmente indica se um quadrante saiu mais que o esperado pelo acaso.", tipo="info")}
      {grafico}
      {tabela_html}
      <p class="sub">Total de dezenas analisadas: {total_bolas}</p>
    """
    return render_pagina("Quadrantes", conteudo, modalidade_atual(), cfg["nome"])


@app.route("/repetidas")
def repetidas():
    cfg, analises, resp = preparar_modalidade()
    if resp:
        return resp

    if modalidade_atual() == "supersete":
        return pagina_nao_disponivel(cfg, 'Esta análise não se aplica à Super Sete, que tem 7 colunas independentes em vez de um conjunto único de números.')

    rep_full, rep_sub = analises["repetidas"]

    def resumo_numeros_mais_repetidos(grupos):
        contador = Counter()
        for grupo in grupos:
            for numero in grupo["numeros"]:
                contador[numero] += 1
        return contador

    contador_full = resumo_numeros_mais_repetidos(rep_full)
    contador_sub = resumo_numeros_mais_repetidos(rep_sub)

    def montar_grupo_html(titulo, grupos):
        partes = [f'<div class="secao-titulo">{escape(titulo)}</div>']
        if not grupos:
            partes.append('<p class="sub">Nenhuma combinação repetida encontrada.</p>')
            return "".join(partes)
        for grupo in grupos:
            partes.append('<div class="resultado-secao">')
            partes.append(bolinhas(sorted(grupo["numeros"])))
            partes.append('<div class="concurso-header" style="margin-top:8px;">Concursos e datas:</div>')
            for c in grupo["concursos"]:
                partes.append(
                    f'<div class="sub">Concurso {escape(c.get("concurso",""))} — {escape(c.get("data",""))}</div>'
                )
            partes.append('</div>')
        return "".join(partes)

    html_full = montar_grupo_html(
        f"Combinações completas repetidas ({cfg['qtd_dezenas_sorteio']}/{cfg['qtd_dezenas_sorteio']})",
        rep_full,
    )
    html_sub = montar_grupo_html(
        f"Combinações repetidas de {cfg['qtd_dezenas_sorteio'] - 1}/{cfg['qtd_dezenas_sorteio']}",
        rep_sub,
    )

    resumo_full_html = (
        bolinhas([n for n, _ in contador_full.most_common(15)])
        if contador_full else '<p class="sub">Nenhum número em combinações completas repetidas.</p>'
    )
    resumo_sub_html = (
        bolinhas([n for n, _ in contador_sub.most_common(15)])
        if contador_sub else '<p class="sub">Nenhum número em combinações parciais repetidas.</p>'
    )

    conteudo = f"""
      <h2>Combinações Repetidas – {escape(cfg['nome'])}</h2>
      {html_full}
      {html_sub}
      <div class="secao-titulo">Números mais presentes (completas)</div>
      {resumo_full_html}
      <div class="secao-titulo">Números mais presentes (parciais)</div>
      {resumo_sub_html}
    """
    return render_pagina("Repetidas", conteudo, modalidade_atual(), cfg["nome"])


@app.route("/atualizar-api", methods=["GET", "POST"])
def atualizar_api():
    """
    Busca concursos novos diretamente na API pública da Caixa para a
    modalidade atual e insere no banco. Diferente das outras rotas, esta
    NÃO exige que já existam dados — é justamente a forma de popular uma
    modalidade do zero.
    """
    ok, resp = garantir_modalidade()
    if not ok:
        return resp

    mod = modalidade_atual()
    cfg = LOTERIAS[mod]

    resultado_html = ""

    if request.method == "POST":
        try:
            resumo = atualizar_via_api_caixa(mod)
        except RuntimeError as e:
            resultado_html = alerta(f"Erro: {e}", tipo="erro")
        else:
            if not resumo["sucesso"]:
                resultado_html = alerta(f"Não foi possível consultar a API da Caixa. Detalhes: {resumo['erro_geral']}", tipo="erro")
            else:
                tipo = "sucesso" if resumo["novos_inseridos"] > 0 else "info"
                msg = (
                    f"Concurso mais recente na API: {resumo['concurso_mais_recente_api']} · "
                    f"Já tínhamos: {resumo['concurso_mais_recente_banco_antes']} · "
                    f"Novos inseridos agora: {resumo['novos_inseridos']} · "
                    f"Atualizados: {resumo['atualizados']} · Lacunas: {resumo['pendentes']} · A confirmar: {resumo['a_confirmar']}"
                )
                partes = [alerta(msg, tipo=tipo)]
                if resumo["erros"]:
                    partes.append(alerta(f"{len(resumo['erros'])} concurso(s) não puderam ser buscados.", tipo="aviso"))
                resultado_html = "".join(partes)

                if resumo["novos_inseridos"] > 0 or resumo["atualizados"] > 0:
                    _CACHE.pop(mod, None)

    ultimo_banco = ultimo_concurso_no_banco(mod)
    status = status_sincronizacao(mod)

    conteudo = render_template_string(
        """
        <h2>Atualizar via API da Caixa</h2>
        <p class="sub">Busca um lote de concursos novos, faltantes e históricos ainda não confirmados. Para recuperar todo o histórico, utilize o comando de sincronização no terminal.</p>
        {{ stats|safe }}
        <form method="post" onsubmit="prepararEnvio(this)">
          <input type="hidden" name="_csrf" value="{{ csrf_token() }}">
          <button class="btn" type="submit" id="btn-atualizar">Sincronizar um lote</button>
        </form>
        {{ resultado_html|safe }}
        <script>
          function prepararEnvio(form) {
            var btn = document.getElementById('btn-atualizar');
            btn.disabled = true;
            btn.textContent = 'Buscando na API da Caixa...';
          }
        </script>
        """,
        resultado_html=resultado_html,
        stats=stat_grid([(ultimo_banco, "Último concurso salvo"),
                         (status["ultimo_api"] if status["ultimo_api"] is not None else "—", "Último conhecido na API"),
                         (status["pendentes"] if status["pendentes"] is not None else "—", "Lacunas conhecidas"),
                         (status["a_confirmar"], "Históricos a confirmar"),
                         (status["confirmados"], "Concursos confirmados pela API")]),
    )
    return render_pagina("Atualizar via API", conteudo, mod, cfg["nome"])


@app.route("/atualizar-api-todas", methods=["GET", "POST"])
def atualizar_api_todas():
    """
    Atualiza TODAS as modalidades cadastradas via API da Caixa, de uma
    só vez. Não exige nenhuma modalidade selecionada — pode ser acessada
    direto da tela inicial.
    """
    resultado_html = ""

    if request.method == "POST":
        linhas_tabela = []
        for mod, cfg_mod in LOTERIAS.items():
            try:
                resumo = atualizar_via_api_caixa(mod)
            except RuntimeError as e:
                linhas_tabela.append((cfg_mod["nome"], "Erro", str(e)))
                continue

            if not resumo["sucesso"]:
                linhas_tabela.append((cfg_mod["nome"], "Falhou", resumo["erro_geral"]))
            else:
                detalhe = (f"concurso mais recente: {resumo['concurso_mais_recente_api']} · "
                           f"atualizados: {resumo['atualizados']} · lacunas: {resumo['pendentes']} · a confirmar: {resumo['a_confirmar']}")
                if resumo["erros"]:
                    detalhe += f" · {len(resumo['erros'])} falha(s) individual(is)"
                linhas_tabela.append((cfg_mod["nome"], resumo["novos_inseridos"], detalhe))
                if resumo["novos_inseridos"] > 0 or resumo["atualizados"] > 0:
                    _CACHE.pop(mod, None)

        resultado_html = tabela(["Modalidade", "Novos concursos", "Detalhes"], linhas_tabela)

    mod_atual = modalidade_atual()
    nome_atual = LOTERIAS[mod_atual]["nome"] if mod_atual in LOTERIAS else ""

    conteudo = render_template_string(
        """
        <h2>Atualizar TODAS as modalidades via API da Caixa</h2>
        <p class="sub">
          Busca concursos novos e lacunas nas nove modalidades, em lotes limitados.
        </p>
        <form method="post" onsubmit="prepararEnvio()">
          <input type="hidden" name="_csrf" value="{{ csrf_token() }}">
          <button class="btn" type="submit" id="btn-atualizar-todas">Atualizar todas agora</button>
        </form>
        {{ resultado_html|safe }}
        <script>
          function prepararEnvio() {
            var btn = document.getElementById('btn-atualizar-todas');
            btn.disabled = true;
            btn.textContent = 'Buscando em todas as modalidades...';
          }
        </script>
        """,
        resultado_html=resultado_html,
    )
    return render_pagina("Atualizar Todas", conteudo, mod_atual, nome_atual)


def _perfil_filtro(modalidade, perfil_id):
    if not perfil_id:
        return None
    return obter_perfil(modalidade, int(perfil_id))


def _filtro_gerador(modalidade, perfil_id, k):
    perfil = _perfil_filtro(modalidade, perfil_id)
    if perfil is None:
        return None
    filtro = perfil["filtro"]
    if diagnosticar(filtro, k)["situacao"] == "incompativel":
        raise ValueError("O perfil é incompatível com a quantidade de dezenas informada.")
    return filtro


@app.route("/filtros/referencia")
def referencia_filtros():
    """Retorna exclusivamente uma referência armazenada no SQLite local."""
    mod = modalidade_atual()
    if mod not in MODALIDADES_FILTROS:
        return jsonify(erro="Selecione uma modalidade compatível."), 400
    try:
        numero_sorteio = int(request.args.get("sorteio", "1"))
        if numero_sorteio not in ((1, 2) if mod == "duplasena" else (1,)):
            raise ValueError
        concurso = request.args.get("concurso", "").strip()
        if concurso:
            n = int(concurso)
            if not 1 <= n < 2**63:
                raise ValueError
            concurso = str(n)
    except ValueError:
        return jsonify(erro="Concurso ou número do sorteio inválido."), 400
    with conectar() as conn:
        sql = """SELECT concurso, bolas, origem FROM sorteios
                 WHERE modalidade=? AND numero_sorteio=?"""
        params = (mod, numero_sorteio)
        if concurso:
            sql += " AND concurso=?"
            params += (concurso,)
        row = conn.execute(sql + " ORDER BY CAST(concurso AS INTEGER) DESC LIMIT 1", params).fetchone()
    if row is None:
        return jsonify(erro="Resultado não encontrado no banco local."), 404
    return jsonify(concurso=row[0], sorteio=numero_sorteio, numeros=json.loads(row[1]), origem=row[2])


@app.route("/filtros", methods=["GET", "POST"])
def editor_filtros():
    ok, resp = garantir_modalidade()
    if not ok:
        return resp
    mod = modalidade_atual()
    cfg = LOTERIAS[mod]
    if mod not in MODALIDADES_FILTROS:
        return pagina_nao_disponivel(cfg, "A Super Sete necessita de regras próprias por coluna.")
    padrao = {"op": "AND", "regras": [{"tipo": "pares", "minimo": 0, "maximo": cfg["aposta_max"]}]}
    definicao = padrao
    perfil_id, nome, universo = "", "", ""
    k = str(cfg["aposta_min"])
    raw = json.dumps(padrao, ensure_ascii=False, indent=2)
    erro = mensagem = diagnostico = None
    try:
        if request.method == "GET":
            perfil_id = request.args.get("perfil", "")
            if perfil_id:
                perfil = _perfil_filtro(mod, perfil_id)
                nome, definicao = perfil["nome"], perfil["filtro"].definicao
                perfil_id = str(perfil["id"])
                raw = json.dumps(definicao, ensure_ascii=False, indent=2)
        else:
            acao = request.form.get("acao", "")
            perfil_id = request.form.get("perfil_id", "").strip()
            nome = request.form.get("nome", "").strip()
            raw = request.form.get("definicao", "")
            universo = request.form.get("universo", "").strip()
            k = request.form.get("k", str(cfg["aposta_min"])).strip()
            if acao == "excluir":
                excluir_perfil(mod, int(perfil_id))
                return redirect(url_for("editor_filtros"))
            if len(raw) > 18000 or len(universo) > 450:
                raise ValueError("Entrada excede os limites do editor.")
            filtro = compilar_filtro(mod, json.loads(raw))
            definicao = filtro.definicao
            raw = json.dumps(definicao, ensure_ascii=False, indent=2)
            # O diagnóstico é contextual; não se presume inviabilidade para todos os tamanhos.
            if acao == "diagnosticar":
                pool = [int(n) for n in universo.split()] if universo else None
                diagnostico = diagnosticar(filtro, int(k), pool)
            elif acao in ("salvar", "salvar_novo"):
                pid = int(perfil_id) if acao == "salvar" and perfil_id else None
                perfil_id = str(salvar_perfil(mod, nome, definicao, pid))
                mensagem = "Perfil atualizado." if pid is not None else "Perfil salvo no banco local."
            else:
                raise ValueError("Operação desconhecida.")
    except (ValueError, RecursionError) as exc:
        erro = "Definição JSON inválida ou profunda demais." if isinstance(exc, (json.JSONDecodeError, RecursionError)) else str(exc)
    linhas, colunas = limites_grade(mod)
    conteudo = render_template("filtros.html", cfg=cfg, modalidade=mod, perfis=listar_perfis(mod),
                               perfil_id=perfil_id, nome=nome, definicao=definicao,
                               raw=raw, universo=universo, k=k, erro=erro, mensagem=mensagem,
                               diagnostico=diagnostico, tipos=TIPOS, com_numeros=sorted(COM_NUMEROS),
                               com_indice=sorted(COM_INDICE), linhas=linhas, colunas=colunas,
                               max_nos=MAX_NOS, max_regras=MAX_REGRAS, max_profundidade=MAX_PROFUNDIDADE)
    return render_pagina("Editor de filtros", conteudo, mod, cfg["nome"])


def _matriz_selecionada(mod, chave="matriz_id"):
    valor = request.args.get(chave, "").strip()
    return obter_matriz(mod, int(valor)) if valor else None


@app.route("/matrizes", methods=["GET", "POST"])
def matrizes():
    ok, resp = garantir_modalidade()
    if not ok:
        return resp
    mod = modalidade_atual()
    cfg = LOTERIAS[mod]
    if mod not in MODALIDADES_MATRIZES:
        return pagina_nao_disponivel(cfg, "Super Sete exige uma matriz por coluna.")
    valores = {"matriz_id":"", "nome":"", "matriz":"", "contexto":""}
    erro = None
    try:
        if request.method == "GET":
            selecionada = _matriz_selecionada(mod)
            if selecionada:
                valores = {"matriz_id":str(selecionada["id"]), "nome":selecionada["nome"],
                           "matriz":texto_matriz(selecionada["jogos"]),
                           "contexto":json.dumps(selecionada["contexto"],ensure_ascii=False) if selecionada["contexto"] else ""}
        else:
            valores.update({k:request.form.get(k,v).strip() for k,v in valores.items()})
            acao = request.form.get("acao","")
            if acao == "excluir":
                excluir_matriz(mod,int(valores["matriz_id"]))
                return redirect(url_for("matrizes"))
            if acao == "importar":
                texto = request.form.get("importacao","").strip()
                arquivo = request.files.get("arquivo")
                if arquivo and arquivo.filename:
                    if texto:
                        raise ValueError("Escolha arquivo ou texto, não ambos.")
                    try:
                        texto = arquivo.stream.read(MAX_TEXTO_MATRIZ*4+1).decode("utf-8-sig").strip()
                    except UnicodeDecodeError:
                        raise ValueError("Use arquivo UTF-8.") from None
                if not texto or len(texto)>MAX_TEXTO_MATRIZ:
                    raise ValueError("Importação vazia ou acima do limite.")
                if texto.startswith("{"):
                    doc = importar_documento(mod,texto)
                    pid = salvar_matriz(mod,valores["nome"] or doc["nome"],doc["jogos"],doc["contexto"])
                else:
                    pid = salvar_matriz(mod,valores["nome"],ler_matriz(texto))
                return redirect(url_for("matrizes",matriz_id=pid))
            if acao not in ("salvar","salvar_novo"):
                raise ValueError("Operação desconhecida.")
            if len(valores["contexto"])>2000:
                raise ValueError("Contexto de fechamento acima do limite.")
            contexto = json.loads(valores["contexto"]) if valores["contexto"] else None
            pid = int(valores["matriz_id"]) if acao=="salvar" and valores["matriz_id"] else None
            pid = salvar_matriz(mod,valores["nome"],ler_matriz(valores["matriz"]),contexto,pid)
            return redirect(url_for("matrizes",matriz_id=pid))
    except (ValueError,RecursionError) as exc:
        erro = "JSON de contexto inválido ou profundo demais." if isinstance(exc,(json.JSONDecodeError,RecursionError)) else str(exc)
    conteudo = render_template("matrizes.html",cfg=cfg,modalidade=mod,matrizes=listar_matrizes(mod),
                               valores=valores,erro=erro,max_texto=MAX_TEXTO_MATRIZ,
                               suporta_fechamento=mod in MODALIDADES_FECHAMENTO,
                               suporta_custos=mod in MODALIDADES_CUSTOS)
    return render_pagina("Matrizes salvas",conteudo,mod,cfg["nome"])


@app.route("/matrizes/<int:matriz_id>/exportar/<formato>")
def exportar_matriz(matriz_id,formato):
    mod=modalidade_atual()
    if mod not in MODALIDADES_MATRIZES or formato not in ("json","txt"):
        abort(404)
    try:
        doc=obter_matriz(mod,matriz_id)
    except ValueError:
        abort(404)
    doc.pop("id")
    nome=f"matriz-{mod}-{matriz_id}"
    if formato=="json":
        return _download_json(doc,nome+".json")
    from flask import Response
    return Response(texto_matriz(doc["jogos"])+"\n",mimetype="text/plain",
                    headers={"Content-Disposition":f'attachment; filename="{nome}.txt"',"Cache-Control":"no-store"})


@app.route("/custos",methods=["GET","POST"])
def custos():
    ok,resp=garantir_modalidade()
    if not ok:
        return resp
    mod=modalidade_atual()
    cfg=LOTERIAS[mod]
    if mod not in MODALIDADES_CUSTOS:
        return pagina_nao_disponivel(cfg,"O modelo de subapostas está disponível para Lotofácil, Mega-Sena, Quina e Dupla-Sena.")
    d=2 if mod=="duplasena" else 1
    faixas=cfg["faixas_premio"]
    valores={"matriz":"","preco":"","concursos":"1","concurso":"","resultado_1":"","resultado_2":""}
    valores.update({f"premio_{s}_{a}":"" for s in range(1,d+1) for a in faixas})
    resultado=erro=None
    fonte_resultados=None
    try:
        if request.method=="GET":
            doc=_matriz_selecionada(mod)
            if doc:
                valores["matriz"]=texto_matriz(doc["jogos"])
        else:
            valores.update({k:request.form.get(k,v).strip() for k,v in valores.items()})
            acao=request.form.get("acao","executar")
            if acao not in ("executar","exportar"):
                raise ValueError("Operação desconhecida.")
            jogos=ler_matriz(valores["matriz"])
            tabelas=[{a:ler_centavos(valores[f"premio_{s}_{a}"],False) for a in faixas} for s in range(1,d+1)]
            campos=[valores[f"resultado_{s}"] for s in range(1,d+1)]
            resultados=None
            if valores["concurso"]:
                if any(campos):
                    raise ValueError("Escolha um concurso local ou dezenas manuais, não ambos.")
                c=int(valores["concurso"])
                if not 1<=c<=2**31-1:
                    raise ValueError("Concurso inválido.")
                with conectar() as conn:
                    rows=conn.execute("""SELECT numero_sorteio,bolas,origem FROM sorteios
                                         WHERE modalidade=? AND concurso=? ORDER BY numero_sorteio""",(mod,str(c))).fetchall()
                if [r[0] for r in rows]!=list(range(1,d+1)):
                    raise ValueError("Concurso não encontrado ou incompleto no banco local.")
                resultados=[json.loads(r[1]) for r in rows]
                fonte_resultados={"concurso":c,"origens":[r[2] for r in rows]}
            elif any(campos):
                if not all(campos):
                    raise ValueError("Informe todos os sorteios manuais.")
                resultados=[[int(n) for n in campo.split()] for campo in campos]
                fonte_resultados={"concurso":None,"origens":["manual"]*d}
            resultado=analisar_custos(mod,jogos,ler_centavos(valores["preco"]),int(valores["concursos"]),tabelas,resultados)
            resultado["fonte_resultados"]=fonte_resultados
            if acao=="exportar":
                return _download_json(resultado,f"custos-{mod}.json")
    except ValueError as exc:
        erro=str(exc)
    conteudo=render_template("custos.html",cfg=cfg,modalidade=mod,valores=valores,resultado=resultado,
                              erro=erro,faixas=faixas,sorteios=range(1,d+1),brl=brl,max_texto=MAX_TEXTO_MATRIZ,
                              matrizes=listar_matrizes(mod))
    return render_pagina("Custos e premiações",conteudo,mod,cfg["nome"])


@app.route("/fechamento", methods=["GET", "POST"])
def fechamento():
    ok, resp = garantir_modalidade()
    if not ok:
        return resp
    mod = modalidade_atual()
    cfg = LOTERIAS[mod]
    if mod not in MODALIDADES_FECHAMENTO:
        return pagina_nao_disponivel(cfg, "A primeira versão do motor contempla Lotofácil, Mega-Sena, Quina e Dupla-Sena. As demais modalidades exigem regras próprias.")

    valores = {"universo": "", "dezenas": str(cfg["aposta_min"]),
               "condicao": str(cfg["qtd_dezenas_sorteio"]),
               "acertos": str(min(cfg["faixas_premio"])),
               "multiplicidade": "1", "limite": str(MAX_JOGOS), "matriz": "", "perfil_id": ""}
    p = resultado = erro = prob_condicao = None
    aviso_matriz = None
    if request.method == "GET":
        try:
            doc = _matriz_selecionada(mod)
            if doc:
                valores["matriz"] = texto_matriz(doc["jogos"])
                contexto = doc["contexto"]
                valores["dezenas"] = str(len(doc["jogos"][0]))
                if contexto:
                    valores.update(universo=" ".join(map(str,contexto["universo"])),
                                   condicao=str(contexto["condicao"]),acertos=str(contexto["acertos"]),
                                   multiplicidade=str(contexto["multiplicidade"]))
                else:
                    valores["universo"]=" ".join(map(str,sorted({n for j in doc["jogos"] for n in j})))
                    aviso_matriz="Matriz sem contexto: universo preenchido pela união das dezenas; revise condição e meta."
        except ValueError as exc:
            erro=str(exc)
    if request.method == "POST":
        valores.update({chave: request.form.get(chave, padrao).strip()
                        for chave, padrao in valores.items()})
        try:
            if len(valores["universo"]) > 450 or len(valores["matriz"]) > 62000:
                raise ValueError("Entrada excede o tamanho permitido.")
            universo = [int(n) for n in valores["universo"].split()]
            p = parametros_modalidade(mod, universo, int(valores["dezenas"]),
                                      int(valores["condicao"]), int(valores["acertos"]),
                                      int(valores["multiplicidade"]))
            N = cfg["max_numero"] - cfg.get("min_numero", 1) + 1
            K = cfg["qtd_dezenas_sorteio"]
            prob_condicao = f"{100 * sum(probabilidade_hipergeometrica(N, K, len(p.universo), k) for k in range(p.condicao, min(K, len(p.universo)) + 1)):.6g}%"
            acao = request.form.get("acao")
            perfil = _perfil_filtro(mod, valores["perfil_id"])
            filtro = perfil["filtro"] if perfil else None
            if acao == "completo":
                resultado = desdobrar_completo(p, int(valores["limite"]))
            elif acao == "reduzido":
                resultado = fechar_reduzido(p, int(valores["limite"]), filtro=filtro)
            elif acao == "otimizar":
                resultado = otimizar_fechamento(p,int(valores["limite"]),filtro=filtro)
            elif acao in ("verificar", "filtrar", "reduzir_matriz"):
                if acao == "filtrar" and filtro is None:
                    raise ValueError("Selecione um perfil para filtrar a matriz.")
                if not valores["matriz"]:
                    raise ValueError("Informe pelo menos um bilhete para verificar.")
                jogos = [[int(n) for n in linha.split()] for linha in valores["matriz"].splitlines() if linha.strip()]
                if acao == "filtrar":
                    resultado = filtrar_matriz(p,jogos,filtro)
                elif acao == "reduzir_matriz":
                    resultado = reduzir_matriz(p,jogos)
                else:
                    resultado = verificar_matriz(p,jogos)
            elif acao != "dimensionar":
                raise ValueError("Operação de fechamento desconhecida.")
            if resultado is not None:
                if acao in ("filtrar", "reduzir_matriz"):
                    resultado["matriz_filtrada"] = "\n".join(" ".join(f"{n:02d}" for n in jogo) for jogo in resultado["jogos"])
                else:
                    valores["matriz"] = "\n".join(" ".join(f"{n:02d}" for n in jogo) for jogo in resultado["jogos"])
        except ValueError as exc:
            erro = str(exc)
    conteudo = render_template("fechamento.html", nome=cfg["nome"], valores=valores,
                               minimo=cfg.get("min_numero", 1), maximo=cfg["max_numero"],
                               aposta_min=cfg["aposta_min"], aposta_max=cfg["aposta_max"],
                               sorteadas=cfg["qtd_dezenas_sorteio"], duplasena=mod == "duplasena",
                               p=p, prob_condicao=prob_condicao, resultado=resultado, erro=erro,
                               max_jogos=MAX_JOGOS, max_cenarios=MAX_CENARIOS,
                               max_intersecoes=MAX_INTERSECOES, perfis=listar_perfis(mod),
                               matrizes=listar_matrizes(mod),aviso_matriz=aviso_matriz,
                               matriz_salvar=texto_matriz(resultado["jogos"]) if resultado and resultado["jogos"] else "",
                               contexto_salvar=p.__dict__ if p and resultado and resultado["jogos"] else None)
    return render_pagina("Fechamentos", conteudo, mod, cfg["nome"])


@app.route("/gerador", methods=["GET", "POST"])
def gerador():
    """
    Gera jogos aleatórios respeitando filtros de soma e pares/ímpares
    escolhidos pelo usuário. Deixa claro que nenhum filtro aumenta a
    chance real de ganhar — é só uma forma de restringir a aleatoriedade
    a um "estilo" de jogo que o usuário prefere.
    """
    cfg, _analises, resp = preparar_modalidade()
    if resp:
        return resp

    if modalidade_atual() == "supersete":
        return pagina_nao_disponivel(cfg, 'Esta ferramenta não se aplica à Super Sete, que tem 7 colunas independentes em vez de um conjunto único de números.')

    resultado_html = ""
    matriz_salvar = ""
    valores_form = {
        "quantidade_jogos": "3",
        "numeros_por_jogo": str(cfg["aposta_min"]),
        "soma_min": "",
        "soma_max": "",
        "pares_min": "",
        "pares_max": "",
        "evitar_repetidos": "",
        "perfil_id": "",
    }

    if request.method == "POST":
        valores_form["quantidade_jogos"] = request.form.get("quantidade_jogos", "3")
        valores_form["numeros_por_jogo"] = request.form.get("numeros_por_jogo", str(cfg["aposta_min"]))
        valores_form["soma_min"] = request.form.get("soma_min", "").strip()
        valores_form["soma_max"] = request.form.get("soma_max", "").strip()
        valores_form["pares_min"] = request.form.get("pares_min", "").strip()
        valores_form["pares_max"] = request.form.get("pares_max", "").strip()
        valores_form["evitar_repetidos"] = request.form.get("evitar_repetidos", "")
        valores_form["perfil_id"] = request.form.get("perfil_id", "")

        try:
            quantidade_jogos = int(valores_form["quantidade_jogos"])
            numeros_por_jogo = int(valores_form["numeros_por_jogo"])
            soma_min = int(valores_form["soma_min"]) if valores_form["soma_min"] else None
            soma_max = int(valores_form["soma_max"]) if valores_form["soma_max"] else None
            pares_min = int(valores_form["pares_min"]) if valores_form["pares_min"] else None
            pares_max = int(valores_form["pares_max"]) if valores_form["pares_max"] else None
            filtro = _filtro_gerador(modalidade_atual(), valores_form["perfil_id"], numeros_por_jogo)
        except ValueError as exc:
            resultado_html = alerta(f"Parâmetros inválidos: {exc}", tipo="erro")
        else:
            if not (1 <= quantidade_jogos <= 20):
                resultado_html = alerta("Escolha entre 1 e 20 jogos por vez.", tipo="erro")
            elif not (cfg["aposta_min"] <= numeros_por_jogo <= cfg["aposta_max"]):
                resultado_html = alerta(f"Números por jogo deve estar entre {cfg['aposta_min']} e {cfg['aposta_max']}.", tipo="erro")
            else:
                evitar = valores_form["evitar_repetidos"] == "on"
                resultado = gerar_jogos(
                    modalidade_atual(),
                    quantidade_jogos=quantidade_jogos,
                    numeros_por_jogo=numeros_por_jogo,
                    soma_min=soma_min,
                    soma_max=soma_max,
                    pares_min=pares_min,
                    pares_max=pares_max,
                    evitar_ja_sorteados=evitar,
                    filtro=filtro,
                )
                partes = []
                matriz_salvar = texto_matriz([j["numeros"] for j in resultado["jogos"]])
                if not resultado["jogos"]:
                    partes.append(alerta("Nenhum jogo pôde ser gerado com esses filtros.", tipo="aviso"))
                for i, j in enumerate(resultado["jogos"], start=1):
                    partes.append(
                        f'<div class="resultado-secao"><h3>Jogo {i}</h3>'
                        f'{bolinhas_com_copiar(j["numeros"])}'
                        f'<p class="sub">Soma: {j["soma"]} · Pares: {j["pares"]} · Ímpares: {j["impares"]}</p>'
                        f'</div>'
                    )
                if filtro is not None:
                    partes.append(alerta(f"Candidatos rejeitados pelo perfil: {resultado['rejeitados_perfil']}.", tipo="info"))
                if resultado["aviso"]:
                    partes.append(alerta(resultado["aviso"], tipo="aviso"))
                resultado_html = "".join(partes)

    conteudo = render_template_string(
        """
        <h2>Gerador de Jogos</h2>
        {{ aviso_filtro|safe }}
        <form method="post">
          <input type="hidden" name="_csrf" value="{{ csrf_token() }}">
          <fieldset>
            <label>Quantidade de jogos a gerar (1-20):
              <input type="text" name="quantidade_jogos" value="{{ v.quantidade_jogos }}" size="4">
            </label><br><br>
            <label>Números por jogo ({{ aposta_min }} a {{ aposta_max }}):
              <input type="text" name="numeros_por_jogo" value="{{ v.numeros_por_jogo }}" size="4">
            </label>
          </fieldset>
          <fieldset>
            <legend>Filtros opcionais (deixe em branco para ignorar)</legend>
            <label>Soma mínima: <input type="text" name="soma_min" value="{{ v.soma_min }}" size="6"></label>
            <label>Soma máxima: <input type="text" name="soma_max" value="{{ v.soma_max }}" size="6"></label><br><br>
            <label>Pares mínimo: <input type="text" name="pares_min" value="{{ v.pares_min }}" size="4"></label>
            <label>Pares máximo: <input type="text" name="pares_max" value="{{ v.pares_max }}" size="4"></label><br><br>
            <label>
              <input type="checkbox" name="evitar_repetidos" {% if v.evitar_repetidos == 'on' %}checked{% endif %}>
              Evitar combinações já sorteadas historicamente (só válido quando "números por jogo" = quantidade oficial sorteada)
            </label>
          </fieldset>
          <fieldset>
            <legend>Perfil avançado (opcional)</legend>
            <label for="perfil_id">Perfil salvo nesta modalidade:</label>
            <select id="perfil_id" name="perfil_id">
              <option value="">Sem perfil</option>
              {% for perfil in perfis %}
                <option value="{{ perfil.id }}" {% if v.perfil_id == perfil.id|string %}selected{% endif %}>{{ perfil.nome }}</option>
              {% endfor %}
            </select>
            <a href="{{ url_for('editor_filtros') }}">Editar perfis</a>
            <p class="sub">O perfil é aplicado em conjunto com os filtros acima.</p>
          </fieldset>
          <button class="btn" type="submit">Gerar jogos</button>
        </form>
        {{ resultado_html|safe }}
        """,
        aviso_filtro=alerta(
            "Nenhum filtro aumenta a chance real de ganhar — todo jogo de N números tem "
            "exatamente a mesma probabilidade que qualquer outro. Isto só ajuda a escolher "
            "jogos com o \"estilo\" que você prefere.",
            tipo="info",
        ),
        aposta_min=cfg["aposta_min"],
        aposta_max=cfg["aposta_max"],
        v=valores_form,
        perfis=listar_perfis(modalidade_atual()),
        resultado_html=resultado_html,
    )
    if matriz_salvar and modalidade_atual() in MODALIDADES_MATRIZES:
        conteudo += render_template("_salvar_matriz.html",matriz_salvar=matriz_salvar,contexto_salvar=None)
    return render_pagina("Gerador de Jogos", conteudo, modalidade_atual(), cfg["nome"])


@app.route("/gerador-estatistico", methods=["GET", "POST"])
def gerador_estatistico():
    """
    Gera jogos com amostragem PONDERADA por estatísticas históricas
    (frequência, atraso). Diferente do gerador comum, aqui os números
    não têm probabilidade igual de serem escolhidos — mas continua
    sendo um sorteio aleatório de verdade, não uma lista fixa dos "top N".

    O aviso na tela é enfático de propósito: isto não prevê nem aumenta
    a chance real de ganhar, já que cada concurso é independente dos
    anteriores.
    """
    cfg, _analises, resp = preparar_modalidade()
    if resp:
        return resp

    if modalidade_atual() == "supersete":
        return pagina_nao_disponivel(cfg, 'Esta ferramenta não se aplica à Super Sete, que tem 7 colunas independentes em vez de um conjunto único de números.')

    resultado_html = ""
    matriz_salvar = ""
    valores_form = {
        "quantidade_jogos": "3",
        "numeros_por_jogo": str(cfg["aposta_min"]),
        "estrategia": "equilibrado",
        "soma_min": "",
        "soma_max": "",
        "evitar_repetidos": "",
        "perfil_id": "",
    }

    if request.method == "POST":
        valores_form["quantidade_jogos"] = request.form.get("quantidade_jogos", "3")
        valores_form["numeros_por_jogo"] = request.form.get("numeros_por_jogo", str(cfg["aposta_min"]))
        valores_form["estrategia"] = request.form.get("estrategia", "equilibrado")
        valores_form["soma_min"] = request.form.get("soma_min", "").strip()
        valores_form["soma_max"] = request.form.get("soma_max", "").strip()
        valores_form["evitar_repetidos"] = request.form.get("evitar_repetidos", "")
        valores_form["perfil_id"] = request.form.get("perfil_id", "")

        try:
            quantidade_jogos = int(valores_form["quantidade_jogos"])
            numeros_por_jogo = int(valores_form["numeros_por_jogo"])
            soma_min = int(valores_form["soma_min"]) if valores_form["soma_min"] else None
            soma_max = int(valores_form["soma_max"]) if valores_form["soma_max"] else None
            filtro = _filtro_gerador(modalidade_atual(), valores_form["perfil_id"], numeros_por_jogo)
        except ValueError as exc:
            resultado_html = alerta(f"Parâmetros inválidos: {exc}", tipo="erro")
        else:
            estrategia = valores_form["estrategia"]
            if estrategia not in ("aleatorio", "quentes", "atrasados", "equilibrado"):
                estrategia = "equilibrado"

            if not (1 <= quantidade_jogos <= 20):
                resultado_html = alerta("Escolha entre 1 e 20 jogos por vez.", tipo="erro")
            elif not (cfg["aposta_min"] <= numeros_por_jogo <= cfg["aposta_max"]):
                resultado_html = alerta(f"Números por jogo deve estar entre {cfg['aposta_min']} e {cfg['aposta_max']}.", tipo="erro")
            else:
                evitar = valores_form["evitar_repetidos"] == "on"
                resultado = gerar_jogos_estatistico(
                    modalidade_atual(),
                    quantidade_jogos=quantidade_jogos,
                    numeros_por_jogo=numeros_por_jogo,
                    estrategia=estrategia,
                    soma_min=soma_min,
                    soma_max=soma_max,
                    evitar_ja_sorteados=evitar,
                    filtro=filtro,
                )
                partes = []
                matriz_salvar = texto_matriz([j["numeros"] for j in resultado["jogos"]])
                if not resultado["jogos"]:
                    partes.append(alerta("Nenhum jogo pôde ser gerado com esses filtros.", tipo="aviso"))
                for i, j in enumerate(resultado["jogos"], start=1):
                    partes.append(
                        f'<div class="resultado-secao"><h3>Jogo {i}</h3>'
                        f'{bolinhas_com_copiar(j["numeros"])}'
                        f'<p class="sub">Soma: {j["soma"]} · Pares: {j["pares"]} · Ímpares: {j["impares"]}</p>'
                        f'</div>'
                    )
                if filtro is not None:
                    partes.append(alerta(f"Candidatos rejeitados pelo perfil: {resultado['rejeitados_perfil']}.", tipo="info"))
                if resultado["aviso"]:
                    partes.append(alerta(resultado["aviso"], tipo="aviso"))
                resultado_html = "".join(partes)

    conteudo = render_template_string(
        """
        <h2>Gerador Estatístico</h2>
        {{ aviso_forte|safe }}
        <form method="post">
          <input type="hidden" name="_csrf" value="{{ csrf_token() }}">
          <fieldset>
            <legend>Estratégia de sorteio</legend>
            <label style="display:block; margin-bottom:8px;">
              <input type="radio" name="estrategia" value="aleatorio" {% if v.estrategia == 'aleatorio' %}checked{% endif %}>
              Aleatório puro (todos os números com a mesma chance — igual ao Gerador de Jogos comum)
            </label>
            <label style="display:block; margin-bottom:8px;">
              <input type="radio" name="estrategia" value="quentes" {% if v.estrategia == 'quentes' %}checked{% endif %}>
              🔥 Favorecer números quentes (mais frequentes no histórico)
            </label>
            <label style="display:block; margin-bottom:8px;">
              <input type="radio" name="estrategia" value="atrasados" {% if v.estrategia == 'atrasados' %}checked{% endif %}>
              ⏳ Favorecer números atrasados (há mais tempo sem sair)
            </label>
            <label style="display:block;">
              <input type="radio" name="estrategia" value="equilibrado" {% if v.estrategia == 'equilibrado' %}checked{% endif %}>
              ⚖️ Equilibrado (mistura quentes + atrasados)
            </label>
          </fieldset>
          <fieldset>
            <label>Quantidade de jogos a gerar (1-20):
              <input type="text" name="quantidade_jogos" value="{{ v.quantidade_jogos }}" size="4">
            </label><br><br>
            <label>Números por jogo ({{ aposta_min }} a {{ aposta_max }}):
              <input type="text" name="numeros_por_jogo" value="{{ v.numeros_por_jogo }}" size="4">
            </label>
          </fieldset>
          <fieldset>
            <legend>Filtros opcionais (deixe em branco para ignorar)</legend>
            <label>Soma mínima: <input type="text" name="soma_min" value="{{ v.soma_min }}" size="6"></label>
            <label>Soma máxima: <input type="text" name="soma_max" value="{{ v.soma_max }}" size="6"></label><br><br>
            <label>
              <input type="checkbox" name="evitar_repetidos" {% if v.evitar_repetidos == 'on' %}checked{% endif %}>
              Evitar combinações já sorteadas historicamente
            </label>
          </fieldset>
          <fieldset>
            <legend>Perfil avançado (opcional)</legend>
            <label for="perfil_id">Perfil salvo nesta modalidade:</label>
            <select id="perfil_id" name="perfil_id">
              <option value="">Sem perfil</option>
              {% for perfil in perfis %}
                <option value="{{ perfil.id }}" {% if v.perfil_id == perfil.id|string %}selected{% endif %}>{{ perfil.nome }}</option>
              {% endfor %}
            </select>
            <a href="{{ url_for('editor_filtros') }}">Editar perfis</a>
            <p class="sub">O perfil é aplicado em conjunto com os filtros acima.</p>
          </fieldset>
          <button class="btn" type="submit">Gerar jogos</button>
        </form>
        {{ resultado_html|safe }}
        """,
        aviso_forte=alerta(
            "⚠️ Isto NÃO prevê nem aumenta sua chance real de ganhar. Cada sorteio da loteria é um "
            "evento independente — a probabilidade de qualquer número sair no próximo concurso é sempre "
            "a mesma, não importa se ele saiu muitas vezes ou nenhuma no histórico. O que este gerador "
            "faz é sortear aleatoriamente favorecendo (sem garantir) certos números, para quem gosta de "
            "seguir esse tipo de critério por preferência pessoal — os números continuam sendo sorteados "
            "ao acaso, e o mesmo jogo nunca é garantido de se repetir.",
            tipo="aviso",
        ),
        aposta_min=cfg["aposta_min"],
        aposta_max=cfg["aposta_max"],
        v=valores_form,
        perfis=listar_perfis(modalidade_atual()),
        resultado_html=resultado_html,
    )
    if matriz_salvar and modalidade_atual() in MODALIDADES_MATRIZES:
        conteudo += render_template("_salvar_matriz.html",matriz_salvar=matriz_salvar,contexto_salvar=None)
    return render_pagina("Gerador Estatístico", conteudo, modalidade_atual(), cfg["nome"])


def _valores_backtest(cfg, ultimo, periodo=100, janela=50, jogos=3):
    fim = max(1, ultimo)
    return {"inicio": str(max(1, fim-periodo+1)), "fim": str(fim), "janela": str(janela),
            "dezenas": str(cfg["aposta_min"]), "jogos": str(jogos),
            "meta": str(min((a for a in cfg.get("faixas_premio", []) if a > 0),
                            default=cfg["qtd_dezenas_sorteio"])),
            "semente": "42", "origem": "api", "perfil_id": "", "sorteio_referencia": "1"}


def _parametros_backtest_web(mod, valores, ultimo):
    if valores["origem"] not in ("api", "todos"):
        raise ValueError("Selecione uma origem válida.")
    p = parametros_backtest(mod, int(valores["inicio"]), int(valores["fim"]),
                            int(valores["janela"]), int(valores["dezenas"]),
                            int(valores["jogos"]), int(valores["meta"]),
                            int(valores["semente"]), valores["origem"] == "api",
                            int(valores["sorteio_referencia"]))
    if p.fim > ultimo:
        raise ValueError("O intervalo termina depois do último concurso local.")
    return p


def _download_json(resultado, nome):
    resposta = jsonify(resultado)
    resposta.headers["Content-Disposition"] = f'attachment; filename="{nome}"'
    resposta.headers["Cache-Control"] = "no-store"
    return resposta


@app.route("/monte-carlo", methods=["GET", "POST"])
def monte_carlo():
    """Simula carteiras fixas sem dados históricos ou rede."""
    ok, resp = garantir_modalidade()
    if not ok:
        return resp
    mod = modalidade_atual()
    cfg = LOTERIAS[mod]
    if mod not in MODALIDADES_BACKTEST:
        return pagina_nao_disponivel(cfg, "Super Sete exige uma simulação por coluna.")
    valores = {"matriz_a":"", "matriz_b":"", "sorteios":"10000",
               "meta":_valores_backtest(cfg, 0)["meta"], "semente":"42"}
    resultado = erro = None
    if request.method=="GET":
        try:
            for chave,campo in (("matriz_id","matriz_a"),("matriz_b_id","matriz_b")):
                doc=_matriz_selecionada(mod,chave)
                if doc:
                    if len(doc["jogos"])>MAX_BILHETES_MATRIZ:
                        raise ValueError(f"Monte Carlo aceita até {MAX_BILHETES_MATRIZ} bilhetes por matriz.")
                    valores[campo]=texto_matriz(doc["jogos"])
        except ValueError as exc:
            erro=str(exc)
    if request.method == "POST":
        valores.update({k:request.form.get(k,v).strip() for k,v in valores.items()})
        try:
            acao = request.form.get("acao","executar")
            if acao not in ("executar","exportar"):
                raise ValueError("Operação desconhecida.")
            if any(len(valores[k])>18000 for k in ("matriz_a","matriz_b")):
                raise ValueError("Limite de tamanho da matriz excedido.")
            def ler(texto):
                return [[int(n) for n in linha.split()] for linha in texto.splitlines() if linha.strip()]
            a = ler(valores["matriz_a"])
            b = ler(valores["matriz_b"]) if valores["matriz_b"] else None
            resultado = simular_matrizes(mod,a,b,int(valores["sorteios"]),int(valores["meta"]),int(valores["semente"]))
            if acao == "exportar":
                return _download_json(resultado,f"monte-carlo-matrizes-{mod}.json")
        except ValueError as exc:
            erro = str(exc)
    conteudo = render_template("monte_carlo.html",cfg=cfg,modalidade=mod,valores=valores,
                               resultado=resultado,erro=erro,min_sorteios=MIN_SORTEIOS,
                               max_sorteios=MAX_SORTEIOS,max_bilhetes=MAX_BILHETES_MATRIZ,matrizes=listar_matrizes(mod))
    return render_pagina("Monte Carlo",conteudo,mod,cfg["nome"])


@app.route("/monte-carlo-temporal", methods=["GET", "POST"])
def monte_carlo_temporal():
    """Teste por reexecução integral do backtest em histórias nulas."""
    ok, resp = garantir_modalidade()
    if not ok:
        return resp
    mod = modalidade_atual()
    cfg = LOTERIAS[mod]
    if mod not in MODALIDADES_BACKTEST:
        return pagina_nao_disponivel(cfg, "Super Sete exige uma simulação por coluna.")
    ultimo = ultimo_concurso_no_banco(mod)
    valores = _valores_backtest(cfg,ultimo,periodo=50,janela=30,jogos=2)
    valores.update(replicas="199",semente_mc="12345")
    fonte = request.form if request.method=="POST" else request.args
    valores.update({k:fonte.get(k,v).strip() for k,v in valores.items()})
    resultado = erro = nome_perfil = None
    if request.method == "POST":
        try:
            acao = request.form.get("acao","executar")
            if acao not in ("executar","exportar"):
                raise ValueError("Operação desconhecida.")
            p = _parametros_backtest_web(mod,valores,ultimo)
            perfil = _perfil_filtro(mod,valores["perfil_id"])
            filtro = perfil["filtro"] if perfil else None
            nome_perfil = perfil["nome"] if perfil else None
            resultado = simular_backtest(p,carregar_registros(p),filtro,int(valores["replicas"]),int(valores["semente_mc"]))
            resultado["nome_perfil"] = nome_perfil
            if acao=="exportar":
                return _download_json(resultado,f"monte-carlo-temporal-{mod}-{p.inicio}-{p.fim}.json")
        except ValueError as exc:
            erro = str(exc)
    conteudo = render_template("monte_carlo_temporal.html",cfg=cfg,modalidade=mod,valores=valores,
                               resultado=resultado,erro=erro,nome_perfil=nome_perfil,ultimo=ultimo,
                               perfis=listar_perfis(mod),dupla=mod=="duplasena",
                               max_concursos=MAX_BT_CONCURSOS,max_janela=MAX_BT_JANELA,
                               max_jogos=MAX_BT_JOGOS,min_replicas=MIN_REPLICAS,max_replicas=MAX_REPLICAS)
    return render_pagina("Monte Carlo temporal",conteudo,mod,cfg["nome"])


@app.route("/backtest-temporal", methods=["GET", "POST"])
def backtest_temporal():
    """Backtest cronológico, sem carregar análises globais ou usar a API."""
    ok, resp = garantir_modalidade()
    if not ok:
        return resp
    mod = modalidade_atual()
    cfg = LOTERIAS[mod]
    if mod not in MODALIDADES_BACKTEST:
        return pagina_nao_disponivel(cfg, "Super Sete exige uma avaliação por coluna.")
    ultimo = ultimo_concurso_no_banco(mod)
    valores = _valores_backtest(cfg, ultimo)
    resultado = erro = nome_perfil = None
    if request.method == "POST":
        valores.update({k: request.form.get(k, v).strip() for k, v in valores.items()})
        try:
            acao = request.form.get("acao", "executar")
            if acao not in ("executar", "exportar"):
                raise ValueError("Operação desconhecida.")
            p = _parametros_backtest_web(mod, valores, ultimo)
            perfil = _perfil_filtro(mod, valores["perfil_id"])
            filtro = perfil["filtro"] if perfil else None
            nome_perfil = perfil["nome"] if perfil else None
            resultado = executar_backtest(p, carregar_registros(p), filtro)
            resultado["perfil"] = {"nome": nome_perfil, "definicao": filtro.definicao} if filtro else None
            if acao == "exportar":
                return _download_json(resultado, f"backtest-{mod}-{p.inicio}-{p.fim}.json")
        except ValueError as exc:
            erro = str(exc)
    conteudo = render_template("backtest_temporal.html", cfg=cfg, valores=valores,
                               ultimo=ultimo, perfis=listar_perfis(mod), resultado=resultado,
                               erro=erro, nome_perfil=nome_perfil, dupla=mod == "duplasena",
                               max_concursos=MAX_BT_CONCURSOS, max_janela=MAX_BT_JANELA,
                               max_jogos=MAX_BT_JOGOS, max_tentativas=MAX_BT_TENTATIVAS,
                               modalidade=mod)
    return render_pagina("Backtest temporal", conteudo, mod, cfg["nome"])


@app.route("/backtest", methods=["GET", "POST"])
def backtest():
    """
    Compara a frequência HISTÓRICA de acertos de um jogo fixo com a
    probabilidade TEÓRICA (hipergeométrica) esperada pelo acaso —
    ferramenta de checagem estatística, não de previsão.
    """
    cfg, _analises, resp = preparar_modalidade()
    if resp:
        return resp

    if modalidade_atual() in ("supersete", "maismilionaria"):
        return pagina_nao_disponivel(cfg, 'O Backtesting ainda não está disponível para esta modalidade, por causa da estrutura diferente de premiação (a matemática de probabilidade teórica usada aqui pressupõe uma única urna de números).')

    resultado_html = ""
    numeros_digitados = ""

    if request.method == "POST":
        numeros_digitados = request.form.get("numeros", "").strip()
        erro_msg = None
        try:
            numeros = list(map(int, numeros_digitados.split()))
        except ValueError:
            numeros = []
            erro_msg = "Digite apenas números separados por espaço."

        min_numero = cfg.get("min_numero", 1)
        max_numero = cfg["max_numero"]

        if numeros and len(numeros) != len(set(numeros)):
            erro_msg = "Você digitou números repetidos."
        elif numeros and any(n < min_numero or n > max_numero for n in numeros):
            erro_msg = f"Os números devem estar entre {min_numero} e {max_numero}."
        elif numeros and not (cfg["aposta_min"] <= len(numeros) <= cfg["aposta_max"]):
            erro_msg = f"Digite entre {cfg['aposta_min']} e {cfg['aposta_max']} números (digitou {len(numeros)})."

        if erro_msg:
            resultado_html = alerta(erro_msg, tipo="erro")
        elif numeros:
            registrar_historico(numeros)
            back = analise_backtest(modalidade_atual(), numeros)
            tabela_html = tabela(
                ["Acertos", "Vezes no histórico", "% do histórico", "Probabilidade teórica"],
                [
                    (
                        linha["acertos"],
                        linha["vezes_historico"],
                        f"{linha['pct_historico']:.3f}%",
                        f"{linha['probabilidade_teorica']:.4f}%",
                    )
                    for linha in back["linhas"]
                ],
            )
            resultado_html = (
                f'<h3 style="margin-top:0;">Seu jogo</h3>{bolinhas_com_copiar(sorted(numeros))}'
                + alerta(
                    f"Avaliando {back['total_sorteios']} sorteios em {back['total_concursos']} concursos. Cada sorteio é independente — "
                    "isto NÃO prevê o futuro. Serve para checar se seu jogo se saiu dentro, acima ou "
                    "abaixo do esperado pelo puro acaso.",
                    tipo="info",
                )
                + tabela_html
            )

    conteudo = render_template_string(
        """
        <h2>Avaliação de jogo fixo</h2>
        <p><a href="{{ url_for('backtest_temporal') }}">Comparar estratégias com backtest temporal</a></p>
        <p class="sub">
          Digite um jogo para comparar o desempenho histórico dele com a probabilidade
          teórica esperada pelo acaso. Não é uma ferramenta de previsão.
        </p>
        <form method="post">
          <input type="hidden" name="_csrf" value="{{ csrf_token() }}">
          <input type="text" id="campo-numeros" name="numeros" size="60" value="{{ numeros_digitados }}" placeholder="ex.: 1 2 3 4 5 ...">
          <button class="btn" type="submit">Simular</button>
        </form>
        {{ historico|safe }}
        {{ resultado_html|safe }}
        """,
        numeros_digitados=numeros_digitados,
        resultado_html=resultado_html,
        historico=historico_html(),
    )
    return render_pagina("Backtesting", conteudo, modalidade_atual(), cfg["nome"])


@app.route("/repeticao-consecutiva")
def repeticao_consecutiva():
    cfg, analises, resp = preparar_modalidade()
    if resp:
        return resp

    if modalidade_atual() == "supersete":
        return pagina_nao_disponivel(cfg, 'Esta análise não se aplica à Super Sete, que tem 7 colunas independentes em vez de um conjunto único de números.')

    info = analises["repeticao_consecutiva"]
    dist = info["dist"]
    ordenado = sorted(dist.items())

    grafico = grafico_barras(
        "grafico-repeticao",
        [str(k) for k, _ in ordenado], [v for _, v in ordenado],
        "Concursos por quantidade de repetições do anterior", cor="#ec4899",
    )
    tabela_html = tabela(
        ["Números repetidos do concurso anterior", "Quantas vezes aconteceu", "% dos pares analisados"],
        [(k, v, f"{(v/info['pares_analisados']*100 if info['pares_analisados'] else 0):.2f}%") for k, v in ordenado],
    )

    conteudo = f"""
      <h2>Repetição entre Concursos Consecutivos – {escape(cfg['nome'])}</h2>
      <p class="sub">Quantos números se repetiram entre concursos adjacentes. Na Dupla-Sena, o primeiro e o segundo sorteios são comparados separadamente com suas contrapartes no concurso anterior.</p>
      {stat_grid([(info['pares_analisados'], 'Pares de sorteios analisados'), (f"{info['media']:.2f}", 'Média observada'), (f"{info['media_teorica']:.2f}", 'Média teórica'), (info['transicoes_ignoradas'], 'Transições com lacuna ignoradas')])}
      {grafico}
      {tabela_html}
    """
    return render_pagina("Consecutivos", conteudo, modalidade_atual(), cfg["nome"])


@app.route("/qui-quadrado")
def qui_quadrado():
    cfg, analises, resp = preparar_modalidade()
    if resp:
        return resp

    if modalidade_atual() == "supersete":
        return pagina_nao_disponivel(cfg, 'Esta análise não se aplica à Super Sete, que tem 7 colunas independentes em vez de um conjunto único de números.')

    info = analises["qui_quadrado"]
    if info is None:
        conteudo = f"<h2>Teste Qui-Quadrado – {escape(cfg['nome'])}</h2>" + alerta("Dados insuficientes para o teste.", tipo="aviso")
        return render_pagina("Qui-Quadrado", conteudo, modalidade_atual(), cfg["nome"])

    p_valor = info["p_valor"]
    if p_valor is None:
        interpretacao = "A amostra ainda é pequena para apresentar o p-valor assintótico."
        tipo_alerta = "aviso"
    elif p_valor < 0.05:
        interpretacao = (
            f"p-valor = {p_valor:.4f} (menor que 0,05). Isso indicaria, pela convenção estatística usual, "
            "que a distribuição observada se desvia da uniformidade esperada. Vale lembrar que, mesmo em "
            "loterias justas, um resultado assim pode ocorrer por acaso — e com muitas modalidades sendo "
            "testadas, é esperado que alguma dê um resultado baixo de vez em quando."
        )
        tipo_alerta = "aviso"
    else:
        interpretacao = (
            f"p-valor = {p_valor:.4f} (maior ou igual a 0,05). O teste não rejeita a hipótese de uniformidade marginal. Isso não prova aleatoriedade ou ausência de viés."
        )
        tipo_alerta = "sucesso"

    tabela_html = tabela(
        ["Número", "Observado", "Esperado", "Contribuição ao qui-quadrado"],
        [
            (str(d["numero"]).zfill(2), d["observado"], f"{d['esperado']:.1f}", f"{d['contribuicao']:.2f}")
            for d in info["top_desvios"]
        ],
    )

    conteudo = f"""
      <h2>Teste Qui-Quadrado de Aderência – {escape(cfg['nome'])}</h2>
      {alerta("Estatística corrigida pela covariância de sorteios sem reposição. O p-valor é assintótico e pressupõe sorteios uniformes e independentes. Trata-se de análise exploratória; lacunas ou seleção de resultados podem distorcer a interpretação.", tipo="aviso")}
      <p class="sub">Testa se a frequência observada de cada número é compatível com um sorteio uniforme.</p>
      {stat_grid([
          (f"{info['qui_quadrado']:.2f}", "Qui-quadrado corrigido"),
          (f"{info['fator_correcao']:.4f}", "Fator de correção"),
          (info["graus_liberdade"], "Graus de liberdade"),
          (f"{p_valor:.4f}" if p_valor is not None else "—", "p-valor"),
          (f"{info['esperado_por_numero']:.1f}", "Esperado por número"),
      ])}
      {alerta(interpretacao, tipo=tipo_alerta)}
      <div class="secao-titulo">Números com maior desvio do esperado</div>
      {tabela_html}
    """
    return render_pagina("Qui-Quadrado", conteudo, modalidade_atual(), cfg["nome"])


@app.route("/padroes")
def padroes():
    cfg, analises, resp = preparar_modalidade()
    if resp:
        return resp

    if modalidade_atual() == "supersete":
        return pagina_nao_disponivel(cfg, 'Esta análise não se aplica à Super Sete, que tem 7 colunas independentes em vez de um conjunto único de números.')

    primos = analises["primos"]
    mc = analises["moldura_centro"]

    cp = primos["contagem"]
    media_primo = (cp["primo"] / primos["qtd_primos_possiveis"]) if primos["qtd_primos_possiveis"] else 0
    media_composto = (cp["composto"] / primos["qtd_compostos_possiveis"]) if primos["qtd_compostos_possiveis"] else 0
    tabela_primos = tabela(
        ["Categoria", "Núms. possíveis", "Total sorteado", "Média por número"],
        [
            ("Primo", primos["qtd_primos_possiveis"], cp["primo"], f"{media_primo:.2f}"),
            ("Composto", primos["qtd_compostos_possiveis"], cp["composto"], f"{media_composto:.2f}"),
        ],
    )
    grafico_primos = grafico_barras(
        "grafico-primos", ["Primo", "Composto"], [media_primo, media_composto],
        "Média de sorteios por número (primo vs. composto)", cor="#0ea5e9",
    )

    cm = mc["contagem"]
    media_moldura = (cm["moldura"] / mc["qtd_moldura"]) if mc["qtd_moldura"] else 0
    media_centro = (cm["centro"] / mc["qtd_centro"]) if mc["qtd_centro"] else 0
    tabela_mc = tabela(
        ["Região", "Núms. possíveis", "Total sorteado", "Média por número"],
        [
            ("Moldura (borda)", mc["qtd_moldura"], cm["moldura"], f"{media_moldura:.2f}"),
            ("Centro", mc["qtd_centro"], cm["centro"], f"{media_centro:.2f}"),
        ],
    )
    grafico_mc = grafico_barras(
        "grafico-moldura", ["Moldura", "Centro"], [media_moldura, media_centro],
        "Média de sorteios por número (moldura vs. centro)", cor="#84cc16",
    )

    conteudo = f"""
      <h2>Padrões do Volante – {escape(cfg['nome'])}</h2>

      <div class="secao-titulo">Primos vs. Compostos</div>
      <p class="sub">Comparado pela "média por número" (não pelo total bruto), já que existem quantidades diferentes de primos e compostos possíveis.</p>
      {grafico_primos}
      {tabela_primos}

      <div class="secao-titulo">Moldura vs. Centro</div>
      <p class="sub">Divide o volante em borda ("moldura") e miolo ("centro"), como fazem tradicionalmente os apostadores da Lotofácil.</p>
      {grafico_mc}
      {tabela_mc}
    """
    return render_pagina("Padrões", conteudo, modalidade_atual(), cfg["nome"])


@app.route("/concurso", methods=["GET", "POST"])
def buscar_concurso():
    cfg, _analises, resp = preparar_modalidade()
    if resp:
        return resp

    mod = modalidade_atual()
    resultado_html = ""
    numero_digitado = request.values.get("numero", "").strip()

    if numero_digitado:
        try:
            numero = int(numero_digitado)
        except ValueError:
            resultado_html = alerta("Digite apenas o número do concurso.", tipo="erro")
        else:
            sorteios = buscar_concurso_especifico(mod, numero)
            if not sorteios:
                resultado_html = alerta(f"Concurso {numero} não encontrado no banco local.", tipo="aviso")
            else:
                # Normalmente é 1 sorteio. Na Dupla-Sena, um concurso tem 2
                # (1º e 2º sorteio) — cada um vira sua própria seção aqui.
                partes = []
                for d in sorteios:
                    bolas = d["bolas"]
                    titulo_extra = f' <span class="sub">({escape(d["rotulo"])})</span>' if d.get("rotulo") else ""

                    if mod == "supersete":
                        colunas_txt = " · ".join(f"Coluna {i+1}: {v}" for i, v in enumerate(bolas))
                        corpo = f'<p class="sub">{escape(colunas_txt)}</p>'
                        extra_stats = ""
                    else:
                        soma = sum(bolas)
                        pares = sum(1 for b in bolas if b % 2 == 0)
                        corpo = bolinhas_com_copiar(bolas)
                        extra_stats = stat_grid([(soma, "Soma"), (pares, "Pares"), (len(bolas) - pares, "Ímpares")])

                    trevos_html = ""
                    if d.get("extras"):
                        trevos_html = f'<p class="sub">Trevos:</p>{bolinhas(d["extras"])}'

                    partes.append(f"""
                      <div class="resultado-secao">
                        <h3>Concurso {escape(d['concurso'])} — {escape(d['data'])}{titulo_extra}</h3>
                        {corpo}
                        {trevos_html}
                        {extra_stats}
                      </div>
                    """)
                resultado_html = "".join(partes)

    conteudo = render_template_string(
        """
        <h2>Buscar Concurso Específico</h2>
        <p class="sub">Digite o número de um concurso para ver as dezenas sorteadas nele.</p>
        <form method="get">
          <input type="text" name="numero" size="20" value="{{ numero_digitado }}" placeholder="ex.: 3100">
          <button class="btn" type="submit">Buscar</button>
        </form>
        {{ resultado_html|safe }}
        """,
        numero_digitado=numero_digitado,
        resultado_html=resultado_html,
    )
    return render_pagina("Buscar Concurso", conteudo, mod, cfg["nome"])


if __name__ == "__main__":
    app.run(host="127.0.0.1", debug=False)