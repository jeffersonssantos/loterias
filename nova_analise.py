import pandas as pd
from collections import Counter
import tkinter as tk
from tkinter import messagebox

# ========= CONFIGURAÇÃO =========
FILE_PATH = 'Lotofácil_combinaçoes.xlsx'  # ajuste o nome/caminho se necessário

# ========= LÓGICA DE DADOS =========

def carregar_dados(caminho):
    """Carrega TODAS as planilhas do arquivo da Lotofácil."""
    return pd.read_excel(caminho, sheet_name=None)


def iterar_sorteios(dados):
    """
    Gera (concurso, data, lista_de_15_bolas) para cada linha válida
    em todas as planilhas.
    """
    for sheet_name, df in dados.items():
        # garante que as colunas existem
        col_bolas = [f'Bola{i}' for i in range(1, 16)]
        col_bolas = [c for c in col_bolas if c in df.columns]

        if not col_bolas:
            continue

        for _, row in df.iterrows():
            try:
                bolas = [int(row[c]) for c in col_bolas]
                if len(bolas) != 15:
                    continue
            except (ValueError, TypeError):
                continue

            concurso = row.get('Concurso', None)
            data_sorteio = row.get('Data Sorteio', row.get('Data', ''))

            yield concurso, data_sorteio, bolas


def comparar_acertos(numeros_escolhidos, sorteados):
    return len(set(numeros_escolhidos).intersection(sorteados))


def buscar_acertos(dados, numeros_escolhidos):
    """
    Retorna dict: {11: [resultados], 12: [...], ..., 15: [...]}
    Cada resultado: {Concurso, Data, Sorteados, Acertos}
    """
    resultados = {15: [], 14: [], 13: [], 12: [], 11: []}

    for concurso, data_sorteio, bolas in iterar_sorteios(dados):
        acertos = comparar_acertos(numeros_escolhidos, bolas)
        if acertos >= 11:
            resultados[acertos].append({
                "Concurso": concurso,
                "Data": data_sorteio,
                "Sorteados": bolas,
                "Acertos": acertos,
            })
    return resultados


# ======= ANÁLISES ESTATÍSTICAS =======

def analise_frequencia_numeros(dados):
    """Conta quantas vezes cada número (1–25) foi sorteado."""
    cont = Counter()
    for _, _, bolas in iterar_sorteios(dados):
        cont.update(bolas)
    return cont


def analise_par_impar(dados):
    """
    Conta quantos concursos têm cada padrão de (pares, ímpares),
    e também o total de pares/ímpares sorteados.
    """
    padroes = Counter()
    total_pares = 0
    total_impares = 0
    concursos = 0

    for _, _, bolas in iterar_sorteios(dados):
        concursos += 1
        pares = sum(1 for b in bolas if b % 2 == 0)
        impares = 15 - pares
        total_pares += pares
        total_impares += impares
        padroes[(pares, impares)] += 1

    return {
        "padroes": padroes,
        "total_pares": total_pares,
        "total_impares": total_impares,
        "concursos": concursos,
    }


def analise_faixas(dados):
    """
    Conta quantas dezenas caem em cada faixa:
    1–5, 6–10, 11–15, 16–20, 21–25.
    """
    faixas = {
        "1–5": 0,
        "6–10": 0,
        "11–15": 0,
        "16–20": 0,
        "21–25": 0,
    }
    total_bolas = 0

    for _, _, bolas in iterar_sorteios(dados):
        for b in bolas:
            total_bolas += 1
            if 1 <= b <= 5:
                faixas["1–5"] += 1
            elif 6 <= b <= 10:
                faixas["6–10"] += 1
            elif 11 <= b <= 15:
                faixas["11–15"] += 1
            elif 16 <= b <= 20:
                faixas["16–20"] += 1
            elif 21 <= b <= 25:
                faixas["21–25"] += 1

    return faixas, total_bolas


def analise_somas(dados):
    """Calcula soma mínima, máxima e média dos 15 números sorteados."""
    somas = []
    for _, _, bolas in iterar_sorteios(dados):
        somas.append(sum(bolas))

    if not somas:
        return None

    soma_min = min(somas)
    soma_max = max(somas)
    soma_media = sum(somas) / len(somas)

    return {
        "min": soma_min,
        "max": soma_max,
        "media": soma_media,
        "qtd": len(somas),
    }


# ========= INTERFACE GRÁFICA (TKINTER) =========

# Carrega os dados uma vez ao iniciar
try:
    DADOS = carregar_dados(FILE_PATH)
except Exception as e:
    DADOS = None
    erro_carregar = str(e)
else:
    erro_carregar = None


def exibir_resultados_jogo():
    """Conferência: mostra concursos onde houve 11+ acertos."""
    if DADOS is None:
        messagebox.showerror("Erro", f"Não foi possível carregar o arquivo:\n{erro_carregar}")
        return

    try:
        numeros_escolhidos = list(map(int, entry_numeros.get().split()))
    except ValueError:
        messagebox.showerror("Erro", "Digite apenas números separados por espaço.")
        return

    if len(numeros_escolhidos) != 15:
        messagebox.showerror("Erro", "Você deve inserir exatamente 15 números.")
        return

    resultados = buscar_acertos(DADOS, numeros_escolhidos)

    text_resultados.delete(1.0, tk.END)
    text_resultados.insert(tk.END, "Conferência dos seus 15 números:\n")
    text_resultados.insert(tk.END, "-" * 50 + "\n")

    encontrou = False
    for acertos in range(15, 10, -1):
        jogos = resultados[acertos]
        text_resultados.insert(tk.END, f"\nAcertos: {acertos}\n")
        if jogos:
            encontrou = True
            for r in jogos:
                text_resultados.insert(
                    tk.END,
                    f"Concurso: {r['Concurso']}  Data: {r['Data']}\n"
                )
                text_resultados.insert(
                    tk.END,
                    f"Números sorteados: {r['Sorteados']}\n"
                )
                text_resultados.insert(tk.END, "-" * 40 + "\n")
        else:
            text_resultados.insert(tk.END, "Nenhum concurso com essa quantidade de acertos.\n")

    if not encontrou:
        text_resultados.insert(tk.END, "\nVocê não teve 11 ou mais acertos em nenhum concurso.\n")


def exibir_frequencia():
    """Mostra frequência total de cada número (1–25)."""
    if DADOS is None:
        messagebox.showerror("Erro", f"Não foi possível carregar o arquivo:\n{erro_carregar}")
        return

    freq = analise_frequencia_numeros(DADOS)

    text_resultados.delete(1.0, tk.END)
    text_resultados.insert(tk.END, "Frequência de cada número em TODOS os concursos:\n")
    text_resultados.insert(tk.END, "-" * 50 + "\n")

    # ordena por número
    for num in range(1, 26):
        text_resultados.insert(
            tk.END,
            f"Número {num:2d}: {freq.get(num, 0)} vezes\n"
        )

    # top quentes e frios
    text_resultados.insert(tk.END, "\nTOP 5 NÚMEROS MAIS SORTEADOS (QUENTES):\n")
    for num, q in freq.most_common(5):
        text_resultados.insert(tk.END, f"  {num:2d} → {q} vezes\n")

    text_resultados.insert(tk.END, "\nTOP 5 NÚMEROS MENOS SORTEADOS (FRIOS):\n")
    for num, q in sorted(freq.items(), key=lambda x: x[1])[:5]:
        text_resultados.insert(tk.END, f"  {num:2d} → {q} vezes\n")


def exibir_par_impar():
    """Mostra padrões de par/ímpar por concurso."""
    if DADOS is None:
        messagebox.showerror("Erro", f"Não foi possível carregar o arquivo:\n{erro_carregar}")
        return

    info = analise_par_impar(DADOS)
    padroes = info["padroes"]
    total_pares = info["total_pares"]
    total_impares = info["total_impares"]
    concursos = info["concursos"]

    text_resultados.delete(1.0, tk.END)
    text_resultados.insert(tk.END, "Padrões de pares/ímpares por concurso:\n")
    text_resultados.insert(tk.END, "-" * 50 + "\n")

    for (pares, impares), qtd in sorted(padroes.items(), key=lambda x: -x[1]):
        perc = (qtd / concursos) * 100 if concursos else 0
        text_resultados.insert(
            tk.END,
            f"{pares:2d} pares / {impares:2d} ímpares → {qtd} concursos ({perc:.2f}%)\n"
        )

    text_resultados.insert(tk.END, "\nResumo geral:\n")
    text_resultados.insert(tk.END, f"Concursos analisados: {concursos}\n")
    text_resultados.insert(tk.END, f"Total de dezenas pares sorteadas:   {total_pares}\n")
    text_resultados.insert(tk.END, f"Total de dezenas ímpares sorteadas: {total_impares}\n")


def exibir_faixas():
    """Mostra distribuição das dezenas por faixas (1–5, 6–10...)."""
    if DADOS is None:
        messagebox.showerror("Erro", f"Não foi possível carregar o arquivo:\n{erro_carregar}")
        return

    faixas, total_bolas = analise_faixas(DADOS)

    text_resultados.delete(1.0, tk.END)
    text_resultados.insert(tk.END, "Distribuição das dezenas por FAIXAS numéricas:\n")
    text_resultados.insert(tk.END, "-" * 50 + "\n")

    for faixa, qtd in faixas.items():
        perc = (qtd / total_bolas) * 100 if total_bolas else 0
        text_resultados.insert(
            tk.END,
            f"Faixa {faixa}: {qtd} dezenas ({perc:.2f}%)\n"
        )

    text_resultados.insert(tk.END, f"\nTotal de dezenas analisadas: {total_bolas}\n")


def exibir_somas():
    """Mostra estatísticas da soma dos 15 números de cada concurso."""
    if DADOS is None:
        messagebox.showerror("Erro", f"Não foi possível carregar o arquivo:\n{erro_carregar}")
        return

    info = analise_somas(DADOS)
    if info is None:
        text_resultados.delete(1.0, tk.END)
        text_resultados.insert(tk.END, "Não foi possível calcular as somas.\n")
        return

    text_resultados.delete(1.0, tk.END)
    text_resultados.insert(tk.END, "Soma dos 15 números em cada concurso:\n")
    text_resultados.insert(tk.END, "-" * 50 + "\n")
    text_resultados.insert(tk.END, f"Concursos analisados: {info['qtd']}\n")
    text_resultados.insert(tk.END, f"Soma mínima: {info['min']}\n")
    text_resultados.insert(tk.END, f"Soma máxima: {info['max']}\n")
    text_resultados.insert(tk.END, f"Soma média aproximada: {info['media']:.2f}\n")


# ========= MONTAGEM DA JANELA =========

root = tk.Tk()
root.title("Analisador de Lotofácil")

# Linha 1 – instruções + entrada
frame_top = tk.Frame(root)
frame_top.pack(pady=10)

label_instrucoes = tk.Label(frame_top, text="Insira os 15 números (separados por espaço):")
label_instrucoes.pack(side=tk.LEFT)

entry_numeros = tk.Entry(frame_top, width=40)
entry_numeros.pack(side=tk.LEFT, padx=10)

# Linha 2 – botões principais
frame_botoes = tk.Frame(root)
frame_botoes.pack(pady=10)

btn_conferir = tk.Button(frame_botoes, text="Conferir Jogo", command=exibir_resultados_jogo)
btn_conferir.grid(row=0, column=0, padx=5, pady=5)

btn_freq = tk.Button(frame_botoes, text="Frequência dos Números", command=exibir_frequencia)
btn_freq.grid(row=0, column=1, padx=5, pady=5)

btn_par_impar = tk.Button(frame_botoes, text="Padrões Par/Ímpar", command=exibir_par_impar)
btn_par_impar.grid(row=0, column=2, padx=5, pady=5)

btn_faixas = tk.Button(frame_botoes, text="Distribuição por Faixas", command=exibir_faixas)
btn_faixas.grid(row=1, column=0, padx=5, pady=5)

btn_somas = tk.Button(frame_botoes, text="Soma dos 15 Números", command=exibir_somas)
btn_somas.grid(row=1, column=1, padx=5, pady=5)

# Área de resultados
text_resultados = tk.Text(root, height=25, width=90)
text_resultados.pack(pady=10)

if erro_carregar:
    text_resultados.insert(tk.END, "ATENÇÃO:\n")
    text_resultados.insert(tk.END, f"Não foi possível carregar o arquivo '{FILE_PATH}'.\n")
    text_resultados.insert(tk.END, f"Erro: {erro_carregar}\n")
    text_resultados.insert(tk.END, "\nVerifique o caminho, o nome do arquivo e tente novamente.\n")

root.mainloop()