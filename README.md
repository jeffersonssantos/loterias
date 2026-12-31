# Loterias — versão 1.3.0

Aplicação Flask para conferência e análise histórica das modalidades da Caixa.
Os novos resultados vêm exclusivamente da API pública da Caixa e são
persistidos localmente em SQLite. As estatísticas são descritivas; não há
promessa de previsão ou vantagem de aposta.

## Instalação (Windows / PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe app_web.py
```

Abra http://127.0.0.1:5000. O servidor de desenvolvimento é destinado **somente
ao uso local**. Não exponha à internet.

## Banco de dados

- `data/loterias.db`: banco de trabalho, ignorado pelo Git. Contém os resultados,
  a origem, as falhas de sincronização e registros em quarentena.
- `loterias.db` na raiz: base histórica versionada, usada como fonte de
  inicialização somente quando não existe banco de trabalho. A criação utiliza
  backup SQLite e não altera o original. Em Windows, use uma pasta local em
  volume NTFS, que permite a publicação atômica da cópia.
- `LOTERIAS_DB_PATH`: caminho alternativo (opcional). Quando aponta para outro
  arquivo, ele é utilizado diretamente; não se faz uma cópia da base histórica.
- `data/backups/`: cópias realizadas antes de migrar um esquema antigo.

A migração preserva registros inválidos ou conflitantes em
`sorteios_quarentena`. Os registros antigos da Super Sete cuja ordem das
colunas não pode ser verificada são isolados para recuperação pela API.
Resultados válidos anteriores são preservados, marcados com sua origem real
e progressivamente confirmados pela Caixa; não são tratados como confirmados
sem consulta. Dados divergentes são corrigidos pela API, preservando a
versão anterior em quarentena.

Se já houver um banco de teste mais atualizado, encerre o servidor e as
sincronizações antes de copiá-lo para `data/loterias.db` (antes da primeira
inicialização, ou faça backup do banco de trabalho existente antes de
substituí-lo). Nunca sobrescreva um banco sem verificar seu conteúdo.
Para voltar ao caminho padrão, remova a variável `LOTERIAS_DB_PATH` do terminal:

```powershell
Remove-Item Env:LOTERIAS_DB_PATH -ErrorAction SilentlyContinue
```

## Sincronização

Consulte o estado local das nove modalidades sem acessar a internet:

```powershell
.\.venv\Scripts\python.exe sincronizar.py todas --status
```

Atualize um lote de uma modalidade ou de todas elas:

```powershell
.\.venv\Scripts\python.exe sincronizar.py megasena --limite 50 --lotes 1
.\.venv\Scripts\python.exe sincronizar.py todas --limite 50 --lotes 1
```

Para recuperar todas as lacunas e confirmar os resultados históricos:

```powershell
.\.venv\Scripts\python.exe sincronizar.py todas --completo --limite 50 --intervalo 0.5
```

O modo completo prioriza lacunas e depois confirma o histórico. Cada concurso
é gravado em uma transação própria; na Dupla-Sena, os dois sorteios são
gravados juntos. O terminal mostra o progresso por lote. É possível interromper
com Ctrl+C e retomar executando o mesmo comando. A aplicação web consulta
somente o banco para as análises; seu botão de atualização executa um lote.
Para operações demoradas, use o terminal.

- O limite controla concursos processados por lote (1 a 200); o último
  concurso disponível é consultado no início de cada lote.
- O intervalo reduz a frequência das requisições (padrão: 0,5 segundo).
  Há tentativas limitadas com backoff no cliente HTTP.
- Falhas são registradas e podem ser recuperadas em novas execuções. Um lote
  pausa após três falhas consecutivas. Se não houver progresso, ou a consulta
  inicial falhar, a modalidade é pausada; as demais continuam.
- A coluna `lacunas` indica concursos ausentes até o último número conhecido
  na API; `a confirmar` indica concursos completos ainda sem confirmação pela
  API. O último número conhecido pode estar desatualizado se o serviço falhar.
- A sincronização retorna 0 quando o histórico solicitado está completo, 1
  quando restam pendências ou falhas e 130 quando interrompida. O modo
  `--status` retorna 0 quando a consulta local é bem-sucedida.

## Motor de fechamentos combinatórios

Selecione Lotofácil, Mega-Sena, Quina ou Dupla-Sena e abra **Fechamentos**
no menu. Esta ferramenta funciona inclusive sem histórico local; não usa a
API para gerar ou validar matrizes.

- **Dimensionar:** calcula o número de combinações e cenários, o limite
  inferior matemático de bilhetes e a probabilidade da condição em um
  modelo uniforme.
- **Desdobrar completo:** enumera todas as combinações do tamanho escolhido.
  Se exceder o limite, não gera uma matriz truncada.
- **Gerar reduzido:** busca uma cobertura múltipla com greedy determinístico,
  retira bilhetes redundantes quando há cobertura integral e verifica todos
  os cenários de maneira independente. Não promete o tamanho mínimo global.
- **Verificar matriz:** recebe bilhetes distintos, um por linha, e devolve
  cobertura exata, cenários descobertos, distribuição dos melhores acertos
  e menor multiplicidade da meta. Bilhetes inválidos ou duplicados são rejeitados.

Defina um universo U de dezenas, tamanho k do bilhete, condição c, meta g
e multiplicidade m. A cobertura é integral se, para C(v,c) cenários de c
dezenas do universo (v = |U|), houver pelo menos m bilhetes distintos com
interseção de pelo menos g dezenas em **cada** cenário. Por monotonicidade,
isso é suficiente quando ao menos c dezenas do resultado estiverem no
universo escolhido. Na Dupla-Sena, a condição vale por sorteio. Cobertura
parcial não é garantia de acerto, e nenhuma cobertura equivale a garantia
de prêmio, probabilidade de lucro ou recomendação de apostas.

O limite inferior de contagem considera o máximo de cenários que um único
bilhete pode cobrir. Só é possível declarar tamanho mínimo comprovado se
uma matriz integral atingir essa cota inferior. Limites de execução local:
1.000 bilhetes, 20.000 candidatos, 20.000 cenários, 6 milhões de
interseções por verificação/busca e 6 milhões de avaliações greedy. Os
limites são rejeitados ou sinalizados como busca parcial; não se confunde
uma estimativa com cobertura exata. As matrizes podem ser copiadas do campo
de texto ou salvas no gerenciador de matrizes; perfis de filtros também podem ser salvos.

## Editor de filtros (fase 6)

No menu **Filtros**, crie, diagnostique, salve, abra, edite ou exclua
perfis de uma modalidade. Os perfis ficam na tabela SQLite
`perfis_filtros`, criada de forma aditiva e idempotente na inicialização.
Não há dependências adicionais ou necessidade de Excel.

O editor visual e o modo JSON suportam grupos E (AND), OU (OR), NÃO
(NOT, exatamente um filho) e 19 tipos de condição: pares, ímpares,
soma, primos, Fibonacci, moldura, centro, linha, coluna, quadrante,
grupo personalizado, dezenas fixas, dezenas excluídas, repetidas de
uma referência, múltiplos, maior sequência consecutiva, menor salto,
maior salto e amplitude. Os intervalos são inclusivos; os saltos são
diferenças entre dezenas consecutivas da lista ordenada. Zero é par,
Fibonacci e múltiplo, mas não primo. A grade usa o layout analítico
configurado, que pode diferir do volante oficial.

Para repetições, use uma lista manual ou carregue um concurso existente
no SQLite (último por padrão; selecione o sorteio na Dupla-Sena). O
perfil guarda as dezenas da referência, e não uma consulta dinâmica,
para que o filtro seja reproduzível. Exemplo de definição:

```json
{
  "op": "AND",
  "regras": [
    {"tipo": "pares", "minimo": 2, "maximo": 4},
    {"op": "OR", "regras": [
      {"tipo": "fixas", "numeros": [1, 2]},
      {"tipo": "grupo", "numeros": [3, 4, 5], "minimo": 1, "maximo": 2}
    ]}
  ]
}
```

- **Diagnosticar:** utiliza limites matemáticos e, se necessário e dentro
  dos limites, enumeração exata (até 30 mil combinações e 300 mil
  avaliações de regras). Sem prova, informa indeterminado; não declara
  impossível nem inventa uma estimativa.
- **Geradores:** escolha o perfil no gerador aleatório ou estatístico.
  Todas as regras existentes continuam valendo em conjunto com o perfil.
  A busca tem limite de tentativas; um perfil viável pode ser raro demais
  para completar a quantidade solicitada.
- **Fechamento reduzido:** o perfil restringe candidatos, mas nunca remove
  cenários do universo. Os limites de execução consideram o universo
  original. A cobertura é recalculada exatamente.
- **Filtrar matriz:** selecione um perfil, cole ou gere uma matriz e
  clique em Filtrar matriz. São mostrados os bilhetes/cenários antes e
  depois, a perda em pontos percentuais e os motivos de exclusão.
  A matriz original não é alterada. Dimensionar, desdobrar completo e
  verificar matriz continuam independentes do filtro.

Os limites por perfil são 32 regras, 64 nós, cinco níveis e 100
perfis por modalidade. Os POSTs continuam protegidos por CSRF, e
as consultas e alterações são parametrizadas e restritas à modalidade.

Filtros de dezenas principais funcionam em oito modalidades; Super Sete
necessita lógica por coluna. Trevos, Time do Coração e Mês da Sorte não
são filtrados nesta fase. Fechamentos seguem disponíveis somente nas
quatro modalidades já contempladas. Filtros não aumentam a probabilidade
teórica de um bilhete nem garantem prêmio.

## Revisão matemática

A matemática sem acesso ao banco foi separada em
`motor_estatistico.py`; o motor combinatório está em
`motor_combinatorio.py`. O projeto continua sem dependências de cálculo
externas. O teste marginal usa a estatística de Pearson multiplicada por
(N-1)/(N-K), compensando a covariância negativa de uma amostra uniforme
sem reposição de K dezenas dentre N. O p-valor usa a cauda qui-quadrado
assintótica com N-1 graus de liberdade; é omitido se as contagens esperadas
de ocorrências ou não ocorrências forem menores que 5. O indicador de pares
é a razão entre a coocorrência observada e K(K-1)/(N(N-1)).
A repetição consecutiva não atravessa lacunas e compara o mesmo sorteio
da Dupla-Sena em concursos adjacentes. A avaliação fixa usa o mesmo
snapshot para o numerador e denominador e distingue sorteios de concursos.
Excluir combinações já sorteadas é uma escolha opcional, desativada por
padrão porque não melhora a probabilidade teórica.

## Backtest temporal de estratégias (fase 7)

Na modalidade selecionada, abra **Backtest temporal**. A avaliação de
jogo fixo anterior continua disponível separadamente. O motor temporal
(`motor_backtest.py`) não consulta banco nem rede durante a simulação:
`repositorio_backtest.py` materializa uma única consulta SQLite delimitada
ao treino inicial e ao intervalo de teste.

### Metodologia walk-forward

Para avaliar um concurso de número C com uma janela W, o motor utiliza
somente os concursos de C-W a C-1. Calcula as frequências e os atrasos
dentro dessa janela e aplica exatamente a transformação de pesos e
a amostragem sem reposição compartilhadas com o gerador estatístico
(`motor_estatistico.py`). Os bilhetes são gerados antes de serem comparados
ao resultado do concurso C. Na Dupla-Sena, ambos os sorteios anteriores
entram no treino; os bilhetes do concurso-alvo são os mesmos para os dois
sorteios e nenhum resultado desse concurso entra no treino.

- Por padrão, utiliza exclusivamente concursos completos confirmados pela
  API. É possível optar por incluir histórico ainda não confirmado; o relatório
  informa quantos concursos não confirmados foram efetivamente utilizados.
- Não atravessa lacunas na janela de treino. Concursos sem resultado-alvo,
  incompletos ou sem W concursos anteriores consecutivos elegíveis são
  descartados e contabilizados. Datas inconsistentes ou dados inválidos
  provocam erro explícito.
- Compara bilhetes distintos de mesmo tamanho e em igual quantidade por
  método: aleatório sem filtro, quentes, atrasados e equilibrado. Com um
  perfil opcional, há também aleatório com perfil, e as três estratégias
  ponderadas respeitam o mesmo perfil. Os jogos podem coincidir entre métodos.
- Regras de repetidas são reinterpretadas temporalmente: as dezenas salvas
  são substituídas pelas do concurso imediatamente anterior (escolha o
  1º ou 2º sorteio na Dupla-Sena). As outras condições permanecem fixas.
  Nenhuma alteração é feita no perfil persistido.
- Caso um método não consiga gerar todos os jogos dentro de 120 tentativas,
  o concurso é excluído de todos os métodos, para não comparar amostras de
  tamanhos diferentes. O relatório sinaliza essa seleção e suas limitações.
  A avaliação é limitada a 250 concursos, 500 concursos de treino por janela,
  10 bilhetes por método e concurso, e 30 mil tentativas no total. Ao atingir
  o orçamento, concursos elegíveis restantes são sinalizados como não
  processados; não são inventados resultados.

### Relatório

As médias, distribuições de acertos por bilhete × sorteio e a quantidade
de sorteios com pelo menos um bilhete na meta são descritas separadamente.
A expectativa para um bilhete sob o modelo uniforme sem reposição é
calculada pela distribuição hipergeométrica. A quantidade de bilhetes
por sorteio não é usada para supor independência entre eles. Não são
calculados custos ou premiações efetivas neste backtest, nem p-valores ou intervalos de confiança
na avaliação descritiva. Para testar a hipótese uniforme use o Monte Carlo
temporal (fase 8). Diferenças observadas não demonstram
vantagem; testes sobre parâmetros escolhidos após observar o histórico
são exploratórios e podem superestimar o desempenho.

A semente é controlável e cada estratégia/concurso usa um gerador
pseudoaleatório local, sem modificar o RNG global. O relatório mostra
assinaturas SHA-256 do recorte de dados e do experimento, incluindo a
versão, parâmetros e definição do perfil. **Exportar auditoria JSON**
reexecuta a configuração e disponibiliza todos os jogos, resultados e
acertos, mais as assinaturas, sem dependência de Excel e sem gravar dados
no SQLite. Se a base ou o perfil mudar, a assinatura pode mudar.
A reprodução pode ser conferida no mesmo ambiente e versão do motor.

O backtest de dezenas principais contempla as oito modalidades de urna
única. Super Sete necessita de um modelo por coluna. Na +Milionária,
Timemania e Dia de Sorte, trevos, time e mês não são avaliados; meta
numérica não significa prêmio. A distribuição inclui zero acertos
(Lotomania), embora a meta de pelo menos N acertos seja positiva.

## Monte Carlo (fase 8)

O menu **Monte Carlo** reúne duas ferramentas, implementadas em
`motor_monte_carlo.py`, sem dependências externas novas. As oito
modalidades de urna única são contempladas apenas pelas dezenas
principais. Super Sete necessita de um modelo por coluna; trevos, time
e mês permanecem fora das simulações.

### Simulação de matrizes fixas

Cole uma matriz (um bilhete por linha, dezenas separadas por espaços).
É possível comparar uma segunda matriz com o mesmo número de bilhetes
e dezenas por bilhete. A comparação usa os mesmos sorteios uniformes
independentes, sem reposição, para as duas matrizes. Na Dupla-Sena a
unidade é um sorteio, e não o concurso de dois sorteios.

- A frequência de sorteios em que pelo menos um bilhete alcança a meta
  estima a probabilidade da união desses eventos, preservando a
  dependência entre bilhetes que compartilham dezenas.
- O intervalo binomial de Wilson de 95% expressa a incerteza amostral
  dessa estimativa, inclusive com zero sucessos ou todos os sucessos.
  Zero ocorrências simuladas não prova probabilidade zero.
- A referência hipergeométrica é exata para um único bilhete. São exibidas
  as médias, a distribuição do máximo de acertos por sorteio e, para duas
  matrizes, os eventos exclusivos, simultâneos e a diferença descritiva.
- Limites: 1.000 a 100.000 sorteios por execução, até 100 bilhetes
  distintos por matriz e cinco milhões de interseções no total.
  Não é necessário ter histórico no SQLite.

### Teste Monte Carlo temporal

Parta do menu ou do link **Simular esta configuração sob a hipótese
uniforme** no relatório do backtest. Selecione o intervalo, janela de
treino, número de bilhetes, perfil e sementes dos geradores e das
simulações. Use inicialmente 199 réplicas (mínimo 99, máximo 1.999).
Cada réplica mantém fixos os registros de treino anteriores ao período
testado, lacunas, origens e estrutura de sorteios. Todos os resultados
do período testado são substituídos por sorteios uniformes
independentes. O motor walk-forward completo é executado novamente em
cada réplica, com treino e regras de repetidas recalculados para a
história sintética. Não se reutilizam os bilhetes históricos fixos.

São testados dois contrastes pareados por método:

1. Diferença de acertos médios por bilhete × sorteio elegível.
2. Diferença na frequência de sorteios com pelo menos um bilhete
   atingindo a meta numérica.

As oportunidades estruturalmente elegíveis (alvo e janela consecutiva)
formam denominadores fixos. Se um concurso elegível for excluído por
falha de geração ou pelo orçamento do backtest, sua contribuição à
diferença é zero. Réplicas inavaliáveis são incluídas com zero, não
descartadas. A quantidade efetivamente avaliada é informada para o
histórico e para as réplicas. Sem qualquer concurso avaliado no
histórico observado, não são calculados testes.

Sem perfil, as três estratégias ponderadas são comparadas à aleatória.
Com perfil, aleatório filtrado é comparado ao aleatório sem filtro,
e as três estratégias ponderadas ao aleatório filtrado. Para cada
contraste, o motor retorna:

- Diferença observada, média, desvio-padrão e percentis 2,5%/97,5%
  da distribuição nula (faixa de referência, não IC do efeito real).
- p-valor bilateral Monte Carlo por (1 + número de diferenças absolutas
  nulas pelo menos tão extremas quanto a observada) / (1 + réplicas),
  incluindo empates. Com 199 réplicas, resolução bruta de 0,005.
- Ajuste conservador de Bonferroni para todos os seis ou oito testes
  desta execução (duas métricas por contraste).
- Intervalo de Wilson para a proporção de réplicas extremas, que
  expressa somente o erro amostral Monte Carlo da cauda bruta, e não
  um intervalo de confiança para o efeito ou para o p-valor ajustado.

A hipótese nula é o modelo uniforme independente condicional ao treino
inicial e à estrutura de disponibilidade/origem dos dados. Parâmetros,
perfil, sementes, período e contrastes deveriam ser definidos antes de
observar os resultados para interpretação confirmatória. Testes
retrospectivos ajustados ao histórico são exploratórios; Bonferroni nesta
execução não corrige a seleção de múltiplos experimentos ou filtros
depois de observar o período avaliado. Nenhum resultado certifica
capacidade de previsão nem retorno financeiro.

Há um orçamento conservador de 60 milhões de unidades de trabalho
estimadas (treino e tentativas). Se a estimativa ou o esforço observado
exceder o limite, a execução é rejeitada sem p-valores parciais. Reduza
réplicas, janela, período, quantidade de jogos ou restrições do perfil.

Ambas as ferramentas permitem exportar JSON reexecutando a configuração.
São retornadas sementes, parâmetros, versões e assinaturas SHA-256;
o relatório temporal inclui os valores nulos de cada réplica e os
contrastes observados, mas não armazena todas as histórias sintéticas.
Nenhuma delas modifica a base SQLite. Use a mesma versão, ambiente,
histórico e configuração para reproduzir a simulação.

## Otimização de fechamentos (Fase 9)

A ação **Otimizar fechamento** compara três ordens determinísticas de busca
gulosa (lexicográfica, invertida e embaralhada com semente 42). Escolhe maior
cobertura e, em empate, menos bilhetes. Remove redundâncias e tenta uma busca
combinatória exata limitada. O perfil restringe os candidatos, não os cenários.

A busca exata está limitada a 64 candidatos, 1.200 cenários e 100.000 nós.
Os limites gerais de candidatos, bilhetes, cenários e interseções continuam
válidos. Só há prova de mínimo se a cota inferior foi atingida ou se todas
as cardinalidades menores foram esgotadas. Com perfil ativo, a prova vale
somente para os candidatos aprovados. A cobertura é verificada por enumeração
independente, mesmo que a busca seja heurística.

**Eliminar redundâncias** preserva exatamente os cenários que atingiam a meta
e multiplicidade, inclusive numa matriz parcial. A distribuição de acertos
máximos e multiplicidades acima da meta pode mudar. Não são criados bilhetes
novos. Uma eventual prova de mínimo é restrita à submatriz de entrada, que
permanece disponível para comparação. Cobertura condicional não garante
ocorrência da condição, prêmio ou retorno.

## Custos e premiações por cenário (Fase 10)

Disponível para Lotofácil, Mega-Sena, Quina e Dupla-Sena, sem histórico.
Cole ou carregue uma matriz. Informe o preço positivo por subaposta simples
em reais (sem separador de milhar), e quantidade de concursos para calcular
o custo total do período.

Cada bilhete de k dezenas é decomposto em C(k,K) subapostas de K dezenas,
com K igual à quantidade sorteada. O modelo de custo pressupõe preço linear.
Subapostas repetidas contam no custo e multiplicidade, mas apenas uma vez
na união de acertos máximos. Esta união é enumerada até 100.000 subapostas;
acima disso é omitida, sem aproximação por independência.

Opcionalmente selecione um concurso completo local ou informe as dezenas
manualmente. As multiplicidades são calculadas por C(x,a) × C(k−x,K−a),
em que x é o total de dezenas em comum e a a faixa de acertos. Dupla-Sena
tem custo por concurso e apuração separada dos dois sorteios. A probabilidade
máxima por concurso usa o modelo de dois sorteios independentes.

Valores monetários por faixa são cenários informados pelo usuário: em branco
significa desconhecido, e zero é valor explícito. Apenas com todas as faixas
preenchidas o bruto e saldo são calculados. A expectativa por concurso usa
a distribuição hipergeométrica e linearidade da esperança: não representa
a frequência de ganhar algum prêmio. Relatório JSON inclui parâmetros,
contagens e, se houver resultado, a apuração por bilhete e origem do resultado.

Não se consultam preços, rateios ou premiações oficiais. O modelo não representa
conferência oficial, previsão ou promessa de retorno e é restrito a quatro
modalidades; outras exigem modelagem própria.

## Gerenciamento de matrizes (Fase 11)

O menu **Matrizes salvas** permite salvar, editar, excluir, importar e
exportar até 100 matrizes por modalidade, de até 1.000 bilhetes distintos
de tamanho uniforme. Oito modalidades armazenam apenas dezenas principais,
sem escolhas extras. Super Sete requer outro modelo por coluna.

- Geradores e fechamentos oferecem **Salvar matriz** no resultado.
- O contexto opcional de fechamento guarda universo, tamanho, condição,
  meta e multiplicidade. Ao reabrir, recalcule a cobertura; não há
  certificado persistido.
- Exportação TXT contém as dezenas, uma linha por bilhete; JSON
  versionado preserva também nome, modalidade e contexto. Importação
  UTF-8 valida versão, modalidade, tipos, duplicatas, faixa e contexto.
- Reutilize nas telas de Fechamentos, Custos e Monte Carlo conforme as
  modalidades e limites de cada motor. Monte Carlo aceita até 100
  bilhetes por matriz, permitindo carregar A e B para comparação.
- A tabela SQLite `matrizes_salvas` é criada automaticamente. Nenhum sorteio
  existente é removido ou substituído. Os jogos salvos não são apostas
  registradas.

As operações são transacionais, parametrizadas e restritas à modalidade.
Os formulários mantêm a proteção CSRF; o limite global de requisição
passa a 256 KiB, além dos limites específicos de cada ferramenta.

## Interface e consolidação (fases 12 e 13)

O painel agrupa as funcionalidades por Jogos e matrizes, Validação
estatística, Histórico e padrões e Dados. O mesmo catálogo alimenta a
navegação, respeitando as modalidades suportadas. O painel exibe concursos
completos, confirmados pela API, lacunas conhecidas e último concurso local.
Quando não há resultados, continuam acessíveis ferramentas independentes
do histórico.

### Revisão das análises

- **Dias da semana:** removida; mede principalmente o calendário de sorteios,
  não a distribuição das dezenas.
- **Combinações repetidas:** removida a pesquisa de repetições completas e
  parciais no histórico; ela consumia memória sem oferecer comparação
  teórica. Permanecem a conferência, a repetição entre concursos consecutivos,
  os filtros de repetidas e a detecção de subapostas duplicadas.
- **Quadrantes:** integrados a Padrões do volante, junto de primos,
  compostos, moldura e centro; são descrições do histórico, não previsões.
  A tabela de primos inclui os valores nem primos nem compostos.
- **Frequência:** rankings e tabela incluem dezenas com frequência zero.
- Mantidos pares, ímpares, faixas, somas, sequências, atraso, coocorrência e
  validações teóricas/temporais por sua utilidade descritiva ou para avaliar
  restrições e hipóteses explicitamente. Nenhuma delas indica vantagem
  preditiva por si só.

As URLs antigas redirecionam para o painel, repetição consecutiva ou
Padrões do volante. Não há exclusão de sorteios, perfis, matrizes ou
resultados de simulações. O banco e a sincronização Caixa não mudam.

### Arquitetura, desempenho e qualidade

- `catalogo_web.py` centraliza a disponibilidade e a descrição dos módulos.
- `templates/base.html`, `templates/painel.html` e `static/loterias.css`
  isolam a estrutura visual, com menu agrupado, tema claro/escuro, foco e
  adaptação para telas pequenas. Os gráficos HTML/CSS são locais, sem CDN,
  e expõem os valores em texto.
- As análises históricas são calculadas sob demanda; a assinatura do banco
  invalida os resultados em cache quando o histórico muda. O painel não
  executa os motores estatísticos.
- Cabeçalhos CSP, anti-iframe, nosniff e referrer-policy reforçam o uso local.
  A CSP ainda permite scripts/estilos inline porque os formulários legados
  dependem deles; não substitui revisão de XSS, autenticação ou segurança
  de um servidor exposto.
- O workflow de CI executa a suíte em Windows e Linux com Python 3.12 e
  3.14, em PRs e pushes para main. Testes usam bancos temporários e mocks,
  sem chamadas reais à Caixa. A homologação visual permanece manual.

## Segurança e configuração

- `LOTERIAS_SECRET_KEY`: opcional para uso local; configure uma chave aleatória
  estável para preservar sessões entre reinícios.
- `LOTERIAS_DB_PATH`: caminho alternativo do banco, conforme descrito acima.

Os formulários POST utilizam token CSRF. O debug está desativado e o servidor
escuta apenas em localhost. Autenticação administrativa, limitação de
requisições de usuários e configuração de produção ficam para etapas posteriores.

## Testes automatizados

```powershell
.\.venv\Scripts\python.exe -W error::ResourceWarning -m unittest discover -s tests -v
```

Os testes utilizam bancos temporários e respostas simuladas da API; não
modificam o banco de trabalho nem dependem de chamadas externas.

## Limitações conhecidas

- A cobertura depende da disponibilidade e do formato da API pública da
  Caixa, que não oferece contrato estável. Na validação realizada pelo
  mantenedor, oito modalidades responderam, mas a Super Sete retornou HTTP
  500. Não são inventados resultados nem usados provedores não verificados.
- A conferência tradicional não calcula multiplicidade de prêmios; o modelo
  separado de custos calcula subapostas nas quatro modalidades suportadas.
  Time do Coração, Mês da Sorte e geradores completos de modalidades
  especiais ainda não estão implementados.
- O qui-quadrado ajustado é assintótico e avalia apenas uniformidade marginal.
  A razão observado/esperado de pares usa a referência uniforme sem reposição.
  Ambos são exploratórios e dependem da qualidade e cobertura do histórico.
- Backtest e Monte Carlo dependem da cobertura e da qualidade do histórico
  quando avaliam estratégias temporais. O teste Monte Carlo é exploratório
  se o protocolo foi escolhido a posteriori. O modelo de custos usa valores hipotéticos; preços e
  premiações oficiais não são obtidos do serviço externo.
- Os fechamentos iniciais contemplam Lotofácil, Mega-Sena, Quina e Dupla-Sena.
  Outras modalidades exigem regras específicas de bilhete e premiação.

## Laboratório estatístico (1.1.0)

No grupo **Validação estatística**, há três experiências independentes:

- **Probabilidade de matrizes**: distribuição do maior acerto entre bilhetes
  distintos de igual tamanho. A enumeração exata projeta os sorteios na união
  dos bilhetes e pondera cada subconjunto por `C(N-U, K-s)`; para um bilhete,
  utiliza diretamente contagens hipergeométricas. Não multiplica probabilidades
  individuais como se os bilhetes fossem independentes. Limites: até 100
  bilhetes, 500 mil cenários projetados, 4 milhões de interseções. O modo
  automático recorre ao Monte Carlo existente (intervalo de Wilson de 95%)
  quando a enumeração supera o limite. Para Dupla-Sena, informa também a
  probabilidade conjunta sob a hipótese explícita de dois sorteios independentes.
- **Diagnóstico temporal**: compara a sobreposição entre sorteios consecutivos
  de mesma posição com a distribuição hipergeométrica nula. Usa Monte Carlo
  (99–1.999 réplicas; p com correção +1) para desvio da média e da distribuição,
  ajustando os dois p-valores por Holm. Sob o nulo uniforme iid, sobreposições
  adjacentes de uma cadeia têm lei independente do sorteio compartilhado.
  Lacunas e concursos incompletos não são atravessados. As janelas móveis
  (2–100 concursos, passo de meia janela) usam o qui-quadrado marginal já
  corrigido pela amostragem sem reposição; seus p-valores são exploratórios,
  não corrigidos entre janelas.
- **Laboratório de estratégias**: divide até 250 concursos em validação e
  teste cronológico. Seleciona a estratégia com maior média de acertos por
  bilhete exclusivamente na validação (empates favorecem aleatório, depois
  identificador). Congela a seleção antes do teste, mantendo treino móvel
  anterior ao alvo e igualdade de bilhetes e concursos por método. O intervalo
  bootstrap de 95% da diferença pareada no teste é exploratório, com blocos
  não sobrepostos de até cinco concursos contíguos (999 réplicas; mínimo de
  30 concursos e seis blocos). O tamanho de bloco fixo não garante capturar
  toda dependência induzida pela janela de treino.

Exportação JSON reproduzível inclui parâmetros, assinaturas e resultados;
a auditoria de estratégias contém os bilhetes e acertos de ambos os períodos.
As novas páginas não acessam a rede nem modificam o histórico. Não há novas
dependências. A análise cobre dezenas principais, não os extras de modalidades
especiais; Super Sete permanece fora desses modelos. Não rejeitar um teste não
prova aleatoriedade e resultados retrospectivos não demonstram poder preditivo.
Fixe o desenho experimental antes de observar o teste. Repetir parâmetros
até obter um resultado favorável não é comprovação estatística.

## Otimização por limite (1.2.0)

A nova página maximiza o número de cenários condicionais cobertos com até
30 bilhetes, considerando a multiplicidade. Não confunde cobertura condicional
com a probabilidade incondicional de acertos. O método combina três buscas
gulosas determinísticas (inclusive ordem embaralhada com semente), busca local
por troca de um bilhete e enumeração completa quando viável. O objetivo
primário é o número de cenários que atingem a multiplicidade; o secundário
heurístico é a soma dos níveis de cobertura. O verificador independente
enumera todos os cenários. A prova de ótimo de cobertura só é exibida quando
atinge cobertura integral/cota superior de incidências ou termina a enumeração
completa de combinações de cardinalidade fixa; não prova mínimo de bilhetes
nem capacidade preditiva. A monotonicidade permite completar até a cardinalidade
limite sem diminuir cobertura.

Limites: 3.000 candidatos antes de filtros, 30 bilhetes, multiplicidade até 5,
600.000 avaliações heurísticas, até 20.000 combinações na busca exata (também
limitada por custo estimado) e os limites do verificador combinatório.
Disponível para Lotofácil, Mega-Sena, Quina e Dupla-Sena.

## Gestão de experimentos (1.3.0)

As quatro páginas de probabilidade de matrizes, diagnóstico temporal, laboratório
de estratégias e otimização por limite permitem executar e salvar um relatório
com nome. O servidor executa o cálculo e persiste o resultado, parâmetros e
metadados numa tabela SQLite criada de forma idempotente. Não aceita um relatório
arbitrário enviado pelo formulário. O registro é imutável e possui SHA-256 do
JSON canônico; a leitura integral verifica a assinatura (integridade acidental,
não assinatura criptográfica autenticada).

A página Experimentos salvos lista e filtra por modalidade e tipo, apresenta
indicadores, detalhes dos parâmetros e download integral JSON. A exclusão exige
confirmação e CSRF. Limite de 50 relatórios e 32 MiB por modalidade, com até
4 MiB por relatório. Nenhuma mudança nos concursos, matrizes ou perfis.
Comparações entre configurações distintas não são testes estatísticos pareados;
não são produzidos rankings preditivos. A exportação de um relatório salvo não
reexecuta a análise, ao contrário do botão "Executar e salvar".
