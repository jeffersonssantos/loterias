"""Catálogo declarativo compartilhado pelo painel e pela navegação."""
from motor_combinatorio import MODALIDADES_FECHAMENTO
from motor_filtros import MODALIDADES_FILTROS
from motor_backtest import MODALIDADES_BACKTEST
from motor_matrizes import MODALIDADES_MATRIZES

VERSAO = "1.3.0"

# endpoint, título, descrição, requer histórico
GRUPOS = (
    ("Jogos e matrizes", (
        ("conferir", "Conferir jogo", "Confira os acertos no histórico local.", True),
        ("gerador", "Gerador de jogos", "Geração aleatória com restrições opcionais.", True),
        ("gerador_estatistico", "Gerador estatístico", "Amostragem ponderada para comparação experimental.", True),
        ("editor_filtros", "Editor de filtros", "Configure e reutilize regras de seleção.", False),
        ("fechamento", "Fechamentos combinatórios", "Verifique cobertura, otimize e reduza matrizes.", False),
        ("otimizacao_orcamento_web", "Otimização por limite", "Maximize cobertura com limite de bilhetes.", False),
        ("matrizes", "Matrizes salvas", "Organize, importe e exporte suas matrizes.", False),
        ("custos", "Custos e premiações", "Calcule cenários com valores informados.", False),
    )),
    ("Validação estatística", (
        ("backtest", "Avaliação de jogo fixo", "Compare acertos históricos à referência teórica.", True),
        ("backtest_temporal", "Backtest temporal", "Avalie estratégias fora da janela de treino.", True),
        ("monte_carlo", "Monte Carlo", "Simule a cobertura de matrizes fixas.", False),
        ("monte_carlo_temporal", "Monte Carlo temporal", "Teste estratégias sob histórias simuladas.", True),
        ("probabilidade_matriz_web", "Probabilidade de matrizes", "Calcule cobertura exata ou simulada.", False),
        ("diagnostico_temporal_web", "Diagnóstico temporal", "Teste sobreposição consecutiva e janelas móveis.", True),
        ("laboratorio_estrategias_web", "Laboratório de estratégias", "Separe seleção e avaliação cronológica.", True),
        ("experimentos_web", "Experimentos salvos", "Consulte e exporte auditorias preservadas.", False),
        ("qui_quadrado", "Qui-quadrado", "Avalie a uniformidade marginal.", True),
    )),
    ("Histórico e padrões", (
        ("frequencia", "Frequência", "Distribuição histórica das dezenas.", True),
        ("atraso", "Atraso", "Intervalos desde a última ocorrência.", True),
        ("correlacao", "Coocorrência de pares", "Compare pares observados e esperados.", True),
        ("repeticao_consecutiva", "Repetição consecutiva", "Compare concursos adjacentes.", True),
        ("sequencias", "Sequências", "Comprimento das sequências numéricas.", True),
        ("par_impar", "Pares e ímpares", "Distribuição da paridade.", True),
        ("faixas", "Faixas numéricas", "Distribuição por intervalos.", True),
        ("somas", "Somas", "Distribuição da soma das dezenas.", True),
        ("padroes", "Padrões do volante", "Primos, compostos, moldura, centro e quadrantes.", True),
    )),
    ("Dados", (
        ("buscar_concurso", "Consultar concurso", "Veja um resultado armazenado.", True),
        ("atualizar_api", "Buscar pela API da Caixa", "Atualize o histórico local.", False),
        ("atualizar_api_todas", "Atualizar todas", "Sincronize as modalidades.", False),
    )),
)

def catalogo(modalidade):
    if modalidade is None:
        return []
    grupos = []
    for grupo, itens in GRUPOS:
        links = []
        for endpoint, titulo, descricao, historico in itens:
            if modalidade == "supersete" and endpoint not in {
                "conferir","frequencia","atraso","buscar_concurso","atualizar_api","atualizar_api_todas"}:
                continue
            if endpoint == "editor_filtros" and modalidade not in MODALIDADES_FILTROS:
                continue
            if endpoint in ("fechamento","custos","otimizacao_orcamento_web") and modalidade not in MODALIDADES_FECHAMENTO:
                continue
            if endpoint == "matrizes" and modalidade not in MODALIDADES_MATRIZES:
                continue
            if endpoint in ("monte_carlo","monte_carlo_temporal","backtest_temporal","probabilidade_matriz_web","diagnostico_temporal_web","laboratorio_estrategias_web","experimentos_web") and modalidade not in MODALIDADES_BACKTEST:
                continue
            if endpoint == "backtest" and modalidade == "maismilionaria":
                continue
            if modalidade == "supersete" and endpoint in ("frequencia","atraso"):
                titulo += " por coluna"
                descricao = "Distribuição por posição, preservando a ordem das colunas."
            links.append({"endpoint": endpoint, "titulo": titulo, "descricao": descricao, "historico": historico})
        if links:
            grupos.append({"nome":grupo, "itens":links})
    return grupos
