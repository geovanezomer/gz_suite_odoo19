# -*- coding: utf-8 -*-
"""Obra 2811 (F5.3, OPS-3): desliga as rotinas de modelos sem uso na produção.

Conferido pelo MCP (só leitura) em 28/11/2026, nas cinco unidades: nenhum `gz.clinica.ponto.movimento`
e nenhum `gz.clinica.resgate`, e o programa de indicações desligado em todas (`gz_referral_ativo`).
As duas rotinas diárias ("expirar pontos vencidos" e "expirar vouchers vencidos") consultavam tabelas
vazias. Nenhuma das duas avisa o associado.

O registro é `noupdate`, por isso a migração: o XML já nasce desligado para base nova. Nada se apaga;
reativar é marcar "Ativo" em Ações Agendadas (junto com ligar o programa). Só desliga a rotina se o
modelo continuar SEM registro (se alguém começou a usar entre a conferência e a instalação, fica
ligada e o log diz por quê). Idempotente; loga o que fez.
"""
import logging

_logger = logging.getLogger(__name__)

#: xmlid da rotina → tabela do modelo que ela varre
ROTINAS = {
    "cron_gz_expirar_pontos": "gz_clinica_ponto_movimento",
    "cron_gz_expirar_vouchers": "gz_clinica_resgate",
}


def desligar(cr):
    """Desliga cada rotina ativa cujo modelo não tem registro; devolve os xmlids desligados."""
    desligadas = []
    for nome, tabela in ROTINAS.items():
        cr.execute("SELECT res_id FROM ir_model_data WHERE module = 'gz_clinica' AND name = %s "
                   "AND model = 'ir.cron'", (nome,))
        linha = cr.fetchone()
        if not linha:
            continue
        cr.execute("SELECT 1 FROM %s LIMIT 1" % tabela)
        if cr.fetchone():
            _logger.info("gz_clinica (obra 2811, F5.3): %s continua ligada — %s tem registro.",
                         nome, tabela)
            continue
        cr.execute("SELECT id FROM ir_cron WHERE id = %s AND active", linha)
        if not cr.fetchone():
            continue
        cr.execute("UPDATE ir_cron SET active = FALSE WHERE id = %s", linha)
        desligadas.append(nome)
        _logger.info("gz_clinica (obra 2811, F5.3): rotina %s desligada (%s sem registro).",
                     nome, tabela)
    return desligadas


def migrate(cr, version):
    if not version:
        return
    desligar(cr)
