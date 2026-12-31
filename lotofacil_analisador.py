# Código de leitura e análise (já existente)
import pandas as pd

# Função para carregar os dados do Excel
def carregar_dados(file_path):
    data = pd.read_excel(file_path, sheet_name=None)
    return data

# Função para comparar os números escolhidos com os sorteados
def comparar_acertos(numeros_escolhidos, sorteados):
    acertos = len(set(numeros_escolhidos).intersection(set(sorteados)))
    return acertos

# Função para buscar concursos com acertos específicos
def buscar_acertos(dados, numeros_escolhidos):
    resultados = {15: [], 14: [], 13: [], 12: [], 11: []}
    for sheet_name, sheet_data in dados.items():
        for index, row in sheet_data.iterrows():
            sorteados = [row[f'Bola{i}'] for i in range(1, 16)]
            acertos = comparar_acertos(numeros_escolhidos, sorteados)
            if acertos >= 11:
                resultados[acertos].append({
                    "Concurso": row['Concurso'],
                    "Data Sorteio": row['Data Sorteio'],
                    "Sorteados": sorteados
                })
    return resultados

# Função para exibir os resultados na interface
def exibir_resultados():
    try:
        # Obter os números inseridos pelo usuário
        numeros_escolhidos = list(map(int, entry_numeros.get().split()))
        
        if len(numeros_escolhidos) != 15:
            messagebox.showerror("Erro", "Você deve inserir exatamente 15 números.")
            return

        # Carregar os dados do Excel
        file_path = 'Lotofácil_combinaçoes.xlsx'  # Caminho para o arquivo Excel
        dados = carregar_dados(file_path)
        
        # Buscar os resultados
        resultados = buscar_acertos(dados, numeros_escolhidos)
        
        # Limpar a área de resultados
        text_resultados.delete(1.0, tk.END)
        
        # Exibir resultados para cada quantidade de acertos (15, 14, 13...)
        for acertos in range(15, 10, -1):
            text_resultados.insert(tk.END, f"\nAcertos: {acertos}\n")
            if resultados[acertos]:
                for resultado in resultados[acertos]:
                    text_resultados.insert(tk.END, f"Concurso: {resultado['Concurso']} - Data: {resultado['Data Sorteio']}\n")
                    text_resultados.insert(tk.END, f"Números Sorteados: {resultado['Sorteados']}\n")
                    text_resultados.insert(tk.END, "-"*40 + "\n")
            else:
                text_resultados.insert(tk.END, "Nenhuma combinação encontrada.\n")
    
    except ValueError:
        messagebox.showerror("Erro", "Por favor, insira apenas números válidos.")

# Código da interface gráfica
import tkinter as tk
from tkinter import messagebox

# Criando a janela principal
root = tk.Tk()
root.title("Analisador de Lotofácil")

# Instruções
label_instrucoes = tk.Label(root, text="Insira os 15 números (separados por espaço):")
label_instrucoes.pack(pady=10)

# Caixa de entrada para os números escolhidos
entry_numeros = tk.Entry(root, width=40)
entry_numeros.pack(pady=10)

# Botão para calcular os acertos
botao_calcular = tk.Button(root, text="Analisar", command=exibir_resultados)
botao_calcular.pack(pady=20)

# Área de resultados
text_resultados = tk.Text(root, height=15, width=60)
text_resultados.pack(pady=10)

# Iniciar a interface gráfica
root.mainloop()
