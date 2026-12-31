import pandas as pd
import datetime
from collections import Counter

# Função para carregar os dados do Excel
def carregar_dados(file_path):
    data = pd.read_excel(file_path, sheet_name=None)
    return data

# Função para analisar padrões em sorteios de um dia específico da semana
def analisar_padroes(dados, dia_da_semana):
    numeros_por_dia = []
    
    # Filtrar os sorteios que ocorreram no dia especificado (exemplo: segunda-feira)
    for sheet_name, sheet_data in dados.items():
        for index, row in sheet_data.iterrows():
            try:
                # Verificar se a data é válida e não é um valor NaN
                if pd.isna(row['Data Sorteio']):
                    continue  # Ignorar se a data for NaN ou vazia
                
                # Tentar converter a data do sorteio para datetime
                data_sorteio = datetime.datetime.strptime(str(row['Data Sorteio']), '%d/%m/%Y')
            except Exception as e:
                # Se ocorrer erro na conversão, imprimir a linha que causou o erro
                print(f"Erro ao converter data: {row['Data Sorteio']} - {e}")
                continue  # Ignorar esta linha e seguir para a próxima

            # Verificar se o sorteio ocorreu no dia da semana desejado
            if data_sorteio.weekday() == dia_da_semana:
                sorteados = [row[f'Bola{i}'] for i in range(1, 16)]
                numeros_por_dia.extend(sorteados)
    
    # Contar a frequência dos números sorteados nos sorteios desse dia da semana
    frequencia_numeros = Counter(numeros_por_dia)
    return frequencia_numeros

# Função para exibir os resultados da análise de padrões
def exibir_padroes():
    try:
        # Carregar os dados do Excel
        file_path = 'Lotofácil_combinaçoes.xlsx'  # Caminho para o arquivo Excel
        dados = carregar_dados(file_path)

        # Analisar padrões para segunda-feira (dia_da_semana = 0 para segunda-feira)
        frequencia = analisar_padroes(dados, 0)
        
        # Limpar a área de resultados
        text_resultados.delete(1.0, tk.END)
        
        # Exibir os números mais sorteados nas segundas-feiras
        text_resultados.insert(tk.END, "Padrões encontrados nos sorteios de segunda-feira:\n")
        for numero, contagem in frequencia.most_common():
            text_resultados.insert(tk.END, f"Número {numero} apareceu {contagem} vezes\n")
        
    except Exception as e:
        messagebox.showerror("Erro", f"Ocorreu um erro: {str(e)}")

# Interface Gráfica (Tkinter)
import tkinter as tk
from tkinter import messagebox

# Criando a janela principal
root = tk.Tk()
root.title("Analisador de Padrões Lotofácil")

# Botão para analisar padrões
botao_analisar_padroes = tk.Button(root, text="Analisar Padrões Segunda-feira", command=exibir_padroes)
botao_analisar_padroes.pack(pady=20)

# Área de resultados
text_resultados = tk.Text(root, height=15, width=60)
text_resultados.pack(pady=10)

# Iniciar a interface gráfica
root.mainloop()