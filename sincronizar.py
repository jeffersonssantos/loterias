"""Sincronização local de resultados da Caixa, com retomada pelo SQLite."""
import argparse
import logging
import math
import time
from itertools import count, islice

from config_loterias import LOTERIAS
from loterias_core import atualizar_via_api_caixa, inicializar_banco, status_sincronizacao


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("modalidade", choices=[*LOTERIAS, "todas"])
    parser.add_argument("--limite", type=int, default=50, choices=range(1, 201), metavar="1-200")
    modos = parser.add_mutually_exclusive_group()
    modos.add_argument("--lotes", type=int, metavar="N", help="Quantidade de lotes (padrão: 1)")
    modos.add_argument("--completo", action="store_true", help="Recupera e confirma todo o histórico disponível")
    modos.add_argument("--status", action="store_true", help="Exibe cobertura local sem chamar a API")
    parser.add_argument("--intervalo", type=float, default=0.5, help="Pausa em segundos entre consultas (padrão: 0,5)")
    args = parser.parse_args(argv)
    if args.lotes is not None and args.lotes < 1:
        parser.error("--lotes deve ser positivo.")
    if not math.isfinite(args.intervalo) or args.intervalo < 0:
        parser.error("--intervalo deve ser finito e não negativo.")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    inicializar_banco()
    modalidades = LOTERIAS if args.modalidade == "todas" else [args.modalidade]
    houve_pendencias = False
    try:
        for modalidade in modalidades:
            if args.status:
                s = status_sincronizacao(modalidade)
                ultimo = s["ultimo_api"] if s["ultimo_api"] is not None else "desconhecido"
                lacunas = s["pendentes"] if s["pendentes"] is not None else "desconhecidas"
                print(f"{modalidade}: último API={ultimo}, completos={s['completos']}, "
                      f"confirmados={s['confirmados']}, lacunas={lacunas}, "
                      f"a confirmar={s['a_confirmar']}, falhas={s['falhas']}", flush=True)
                if s["consultado_em"]:
                    print(f"  Última consulta: {s['consultado_em']}", flush=True)
                if s["erro_ultimo"]:
                    print(f"  Falha na última consulta: {s['erro_ultimo']}", flush=True)
                continue
            lotes = count(1) if args.completo else islice(count(1), args.lotes or 1)
            completo = False
            for lote in lotes:
                resumo = atualizar_via_api_caixa(modalidade, args.limite, intervalo=args.intervalo)
                if not resumo["sucesso"]:
                    print(f"{modalidade}: {resumo['erro_geral']}", flush=True)
                    break
                print(f"{modalidade} lote {lote}: novos={resumo['novos_inseridos']}, "
                      f"atualizados={resumo['atualizados']}, confirmados={resumo['confirmados_agora']}, "
                      f"lacunas={resumo['pendentes']}, a confirmar={resumo['a_confirmar']}, "
                      f"falhas={len(resumo['erros'])}", flush=True)
                if resumo["historico_completo"]:
                    completo = True
                    break
                if resumo["interrompido"] or not any(resumo[k] for k in
                        ("novos_inseridos", "atualizados", "confirmados_agora")):
                    print(f"{modalidade}: pausa por falhas consecutivas ou ausência de progresso; execute de novo para retomar.", flush=True)
                    break
                time.sleep(args.intervalo)
            houve_pendencias |= not completo
            time.sleep(args.intervalo)
    except KeyboardInterrupt:
        print("\nSincronização interrompida. Os concursos já gravados foram preservados; execute novamente para retomar.", flush=True)
        return 130
    return int(houve_pendencias)


if __name__ == "__main__":
    raise SystemExit(main())
