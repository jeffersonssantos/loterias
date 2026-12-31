"""Atualização local em lotes, sem bloquear a interface web."""
import argparse
import logging
import time

from config_loterias import LOTERIAS
from loterias_core import atualizar_via_api_caixa, inicializar_banco, sincronizar_se_necessario


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("modalidade", choices=[*LOTERIAS, "todas"])
    parser.add_argument("--limite", type=int, default=50, choices=range(1, 201), metavar="1-200")
    parser.add_argument("--lotes", type=int, default=1, metavar="N")
    parser.add_argument("--somente-excel", action="store_true", help="Importa planilhas disponíveis sem chamar a API")
    args = parser.parse_args()
    if args.lotes < 1:
        parser.error("--lotes deve ser positivo.")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    inicializar_banco()
    modalidades = LOTERIAS if args.modalidade == "todas" else [args.modalidade]
    houve_pendencias = False
    for modalidade in modalidades:
        sincronizar_se_necessario(modalidade)
        if args.somente_excel:
            continue
        for lote in range(args.lotes):
            resumo = atualizar_via_api_caixa(modalidade, args.limite)
            if not resumo["sucesso"]:
                print(f"{modalidade}: {resumo['erro_geral']}")
                houve_pendencias = True
                break
            print(f"{modalidade} lote {lote + 1}: novos={resumo['novos_inseridos']}, "
                  f"atualizados={resumo['atualizados']}, pendentes={resumo['pendentes']}, "
                  f"falhas={len(resumo['erros'])}")
            if resumo["historico_completo"]:
                break
            if lote + 1 == args.lotes or not resumo["novos_inseridos"] and not resumo["atualizados"]:
                houve_pendencias = True
                break
            time.sleep(1)
    return int(houve_pendencias)


if __name__ == "__main__":
    raise SystemExit(main())
