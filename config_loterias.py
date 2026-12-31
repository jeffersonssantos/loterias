# config_loterias.py
"""
Configuração central de todas as modalidades de loteria suportadas.

Para adicionar uma nova loteria (desde que ela siga o formato "escolha N
números de 1 a M, prêmio conforme a faixa de acertos"), basta adicionar uma
nova entrada neste dicionário — nenhum outro arquivo precisa ser alterado.

IMPORTANTE: nem toda loteria da Caixa cabe no formato simples "escolha N
números de 1 a M". Duas categorias adicionais também são suportadas aqui,
com campos próprios (documentados abaixo): a Dupla-Sena (dois sorteios por
concurso) e a +Milionária (números + trevos). A Super Sete (colunas de
dígitos independentes) tem um modelo tão diferente que ganhou funções e
páginas próprias em vez de reaproveitar as análises genéricas — veja
"SUPER SETE" em loterias_core.py. Loteca (resultados de jogos de futebol)
e Loteria Federal (número de bilhete) continuam de fora.

Campos:
  nome                 -> nome de exibição
  arquivo              -> caminho do Excel com o histórico de sorteios
  qtd_dezenas_sorteio  -> quantas dezenas SÃO SORTEADAS oficialmente
                          (usado para ler as colunas Bola1..BolaN do Excel)
  aposta_min           -> mínimo de números que o jogador pode marcar
  aposta_max           -> máximo de números que o jogador pode marcar
                          (algumas loterias têm aposta fixa: min == max)
  faixas_premio        -> lista das quantidades de acerto que premiam
                          (ex.: [11,12,13,14,15] na Lotofácil).
                          Não precisa ser um intervalo contínuo — a
                          Lotomania, por exemplo, premia também quem
                          acerta ZERO números: [0,15,16,17,18,19,20].
                          Ausente em modalidades com premiação cruzada
                          (+Milionária) ou por coluna (Super Sete), que
                          usam lógica própria.
  min_numero           -> menor número possível no volante (quase sempre 1;
                          a Lotomania é a exceção, pois vai de 00 a 99)
  max_numero           -> maior número possível no volante
  colunas_bolas        -> nomes das colunas no Excel com as dezenas sorteadas
  colunas_volante      -> quantas colunas o cartão de aposta impresso tem
                          (usado apenas na análise de "Quadrantes"). Baseado
                          no layout comercial padrão de cada modalidade —
                          se o seu volante físico for diferente, ajuste
                          este número livremente, é só um agrupamento
                          visual para a análise, não afeta nenhum cálculo
                          de premiação.
  grupos_sorteio       -> (só Dupla-Sena) lista de (rótulo, colunas) — cada
                          item vira um sorteio independente por linha do
                          Excel. Deixa uma modalidade com múltiplos
                          sorteios por concurso funcionar com TODO o resto
                          do sistema automaticamente (cada sorteio é
                          tratado como um evento independente).
  colunas_trevos       -> (só +Milionária) nomes das colunas no Excel com
                          os números extras (trevos). Guardados à parte;
                          as análises genéricas (frequência, atraso etc.)
                          continuam olhando só para os 6 números principais.
  trevo_min_numero,
  trevo_max_numero,
  trevo_aposta_min,
  trevo_aposta_max     -> (só +Milionária) faixa e regras de aposta da
                          segunda urna (os trevos).
"""

LOTERIAS = {
    "lotofacil": {
        "nome": "Lotofácil",
        "arquivo": "Lotofacil_combinacoes.xlsx",
        "arquivos_alternativos": ["lotofacil_combinacoes.xlsx", "Lotofácil_combinaçoes.xlsx"],
        "qtd_dezenas_sorteio": 15,
        "aposta_min": 15,
        "aposta_max": 20,
        "faixas_premio": [11, 12, 13, 14, 15],
        "min_numero": 1,
        "max_numero": 25,
        "colunas_bolas": [f"Bola{i}" for i in range(1, 16)],
        "colunas_volante": 5,  # grade 5x5 (confirmado: layout oficial do volante impresso)
    },
    "megasena": {
        "nome": "Mega-Sena",
        "arquivo": "megasena_combinaçoes.xlsx",
        "arquivos_alternativos": ["megasena_combinacoes.xlsx"],
        "qtd_dezenas_sorteio": 6,
        "aposta_min": 6,
        "aposta_max": 20,
        "faixas_premio": [4, 5, 6],
        "min_numero": 1,
        "max_numero": 60,
        "colunas_bolas": [f"Bola{i}" for i in range(1, 7)],
        "colunas_volante": 6,  # grade 6x10 (layout comercial padrão)
    },
    "quina": {
        "nome": "Quina",
        "arquivo": "quina_combinacoes.xlsx",
        "qtd_dezenas_sorteio": 5,
        "aposta_min": 5,
        "aposta_max": 15,
        "faixas_premio": [2, 3, 4, 5],
        "min_numero": 1,
        "max_numero": 80,
        "colunas_bolas": [f"Bola{i}" for i in range(1, 6)],
        "colunas_volante": 8,  # grade 8x10 (layout comercial padrão)
    },
    "lotomania": {
        "nome": "Lotomania",
        "arquivo": "lotomania_combinacoes.xlsx",
        "qtd_dezenas_sorteio": 20,
        "aposta_min": 50,
        "aposta_max": 50,  # aposta fixa: sempre 50 números
        "faixas_premio": [0, 15, 16, 17, 18, 19, 20],  # única loteria que premia 0 acertos
        "min_numero": 0,   # vai de 00 a 99
        "max_numero": 99,
        "colunas_bolas": [f"Bola{i}" for i in range(1, 21)],
        "colunas_volante": 10,  # grade 10x10 (0 a 99 — layout comercial padrão)
    },
    "timemania": {
        "nome": "Timemania",
        "arquivo": "timemania_combinacoes.xlsx",
        "qtd_dezenas_sorteio": 7,
        "aposta_min": 10,
        "aposta_max": 10,  # aposta fixa: sempre 10 números
        "faixas_premio": [3, 4, 5, 6, 7],
        "min_numero": 1,
        "max_numero": 80,
        "colunas_bolas": [f"Bola{i}" for i in range(1, 8)],
        "colunas_volante": 8,  # grade 8x10 (layout comercial padrão)
        # Observação: a Timemania também sorteia um "Time do Coração",
        # que não é um número e por isso não entra na conferência de
        # jogo nem nas análises estatísticas deste sistema.
    },
    "diadesorte": {
        "nome": "Dia de Sorte",
        "arquivo": "diadesorte_combinacoes.xlsx",
        "qtd_dezenas_sorteio": 7,
        "aposta_min": 7,
        "aposta_max": 15,
        "faixas_premio": [4, 5, 6, 7],
        "min_numero": 1,
        "max_numero": 31,
        "colunas_bolas": [f"Bola{i}" for i in range(1, 8)],
        # ATENÇÃO: diferente das demais, não tenho confirmação segura do
        # layout exato do volante impresso da Dia de Sorte (varia entre
        # materiais oficiais). Usei 7 colunas (estilo calendário) como
        # estimativa razoável — ajuste aqui se notar diferença do seu volante.
        "colunas_volante": 7,
        # Observação: também sorteia um "Mês da Sorte", que não é um
        # número e por isso não entra na conferência de jogo.
    },
    "duplasena": {
        "nome": "Dupla-Sena",
        "arquivo": "duplasena_combinacoes.xlsx",
        "qtd_dezenas_sorteio": 6,
        "aposta_min": 6,
        "aposta_max": 15,
        "faixas_premio": [3, 4, 5, 6],
        "min_numero": 1,
        "max_numero": 50,
        "colunas_bolas": [f"Bola{i}_1" for i in range(1, 7)],  # usado como fallback/validação genérica
        "colunas_volante": 6,  # grade 6x9 aprox. (layout comercial padrão, 50 números)
        # A Dupla-Sena sorteia DUAS vezes por concurso (1º e 2º sorteio),
        # cada um com 6 números de 1 a 50, cada um com sua própria faixa
        # de prêmio (3 a 6 acertos). Ao declarar os dois grupos abaixo,
        # cada linha do Excel vira DOIS sorteios independentes no banco
        # — e, a partir daí, todo o resto do sistema (frequência, atraso,
        # correlação, gerador, backtest etc.) funciona automaticamente,
        # sem precisar de nenhum código especial, porque cada sorteio
        # realmente É um evento independente, estatisticamente falando.
        "grupos_sorteio": [
            ("1º Sorteio", [f"Bola{i}_1" for i in range(1, 7)]),
            ("2º Sorteio", [f"Bola{i}_2" for i in range(1, 7)]),
        ],
    },
    "maismilionaria": {
        "nome": "+Milionária",
        "arquivo": "maismilionaria_combinacoes.xlsx",
        "qtd_dezenas_sorteio": 6,
        "aposta_min": 6,
        "aposta_max": 12,
        # Sem "faixas_premio": a premiação cruza acertos de números COM
        # acertos de trevos (10 faixas oficiais) — ver
        # `buscar_acertos_milionaria` em loterias_core.py.
        "min_numero": 1,
        "max_numero": 50,
        "colunas_bolas": [f"Bola{i}" for i in range(1, 7)],
        "colunas_volante": 6,
        # Segunda urna: os trevos (6 no total, 2 sorteados por concurso).
        "colunas_trevos": ["Trevo1", "Trevo2"],
        "trevo_min_numero": 1,
        "trevo_max_numero": 6,
        "trevo_qtd_sorteio": 2,
        "trevo_aposta_min": 2,
        "trevo_aposta_max": 6,
    },
    "supersete": {
        "nome": "Super Sete",
        "arquivo": "supersete_combinacoes.xlsx",
        # A Super Sete não usa "escolha N de um conjunto": são 7 colunas
        # INDEPENDENTES, cada uma com um dígito de 0 a 9. qtd_dezenas_sorteio
        # aqui significa "quantidade de colunas", não um pool compartilhado.
        "qtd_dezenas_sorteio": 7,
        "faixas_premio": [3, 4, 5, 6, 7],  # acerta de 3 a 7 colunas
        "min_numero": 0,
        "max_numero": 9,
        "colunas_bolas": [f"Coluna{i}" for i in range(1, 8)],
        # Aposta: 1 a 3 dígitos por coluna (não "N dezenas no total" como
        # nas demais modalidades) — por isso não usa aposta_min/aposta_max.
        "digitos_por_coluna_min": 1,
        "digitos_por_coluna_max": 3,
    },
}