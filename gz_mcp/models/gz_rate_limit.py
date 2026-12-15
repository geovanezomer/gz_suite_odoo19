# -*- coding: utf-8 -*-
"""Contador de requisições por IP, compartilhado entre workers.

**O defeito que este modelo fecha.** O limitador vivia num dict de
módulo (`bot_auth._rate_store`). O Odoo roda com vários workers, cada um
processo separado com o seu próprio dict: o VPS roda `workers = 2`, e um
teto de 30/min autorizava 60/min. Pior — o contador sumia a cada restart,
devolvendo o acesso a quem estava sendo barrado, e nada disso produzia
sintoma em lugar nenhum.

É o mesmo defeito que já apareceu duas vezes neste portfólio: o limitador
do WhatsApp (teto de 200/h com 4 workers autorizava 800) e o contador de
pedidos de código do paciente. Nos dois a correção foi a mesma —
persistir. Faltava o terceiro lugar.

**Por que janela DESLIZANTE aproximada e não exata.** Guardar um registro
por requisição daria a janela exata e uma tabela que cresce com o tráfego,
mais um `DELETE` por chamada. Aqui se guarda UMA linha por IP, com o
início da janela e a contagem: quando a janela vence, ela reinicia. É o
mesmo desenho de `gz.clinica.paciente.acesso.pedidos_janela`, que já roda
em produção nesta base.

O custo é conhecido: quem gasta o teto no fim de uma janela pode gastar
outro tanto no começo da seguinte. Para uma proteção contra abuso — que é
o propósito — isso é irrelevante; para cobrança, não seria.
"""
import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class GzMcpRateLimit(models.Model):
    _name = "gz.mcp.rate.limit"
    _description = "Contador de requisições por origem"
    _rec_name = "origem"

    origem = fields.Char(
        string="Origem", required=True, index=True,
        help="Endereço IP de quem chamou.")
    janela_inicio = fields.Datetime(
        string="Janela iniciada em", required=True)
    contagem = fields.Integer(string="Requisições na janela", default=0)
    ultimo_acesso = fields.Datetime(string="Último acesso")
    bloqueios = fields.Integer(
        string="Vezes bloqueado", default=0,
        help="Quantas requisições foram recusadas por esta origem. "
             "Contador acumulado: é o que distingue erro de configuração "
             "de alguém insistindo.")

    # `models.Constraint`, não `_sql_constraints`: na v19 o segundo não é
    # suportado e o índice NÃO é criado — o registry só avisa. Aqui a
    # unicidade é a defesa: sem ela, dois workers criariam duas linhas
    # para o mesmo IP e cada um contaria a sua metade.
    _origem_unica = models.Constraint(
        "unique(origem)", "Já existe contador para esta origem.")

    @api.model
    def _gz_registrar(self, origem, teto, janela_segundos):
        """Conta mais uma requisição. Devolve True se pode seguir.

        Chamado SEMPRE sob `pg_advisory_xact_lock` pela origem — ver
        `bot_auth._check_rate_limit_db`. Sem o lock, dois workers leriam
        a mesma contagem e os dois passariam, que é o defeito original
        em outra roupa.
        """
        agora = fields.Datetime.now()
        limite = fields.Datetime.subtract(agora, seconds=janela_segundos)

        registro = self.search([("origem", "=", origem)], limit=1)
        if not registro:
            self.create({
                "origem": origem,
                "janela_inicio": agora,
                "contagem": 1,
                "ultimo_acesso": agora,
            })
            return True

        if not registro.janela_inicio or registro.janela_inicio < limite:
            registro.write({
                "janela_inicio": agora,
                "contagem": 1,
                "ultimo_acesso": agora,
            })
            return True

        if registro.contagem >= teto:
            registro.write({
                "bloqueios": registro.bloqueios + 1,
                "ultimo_acesso": agora,
            })
            _logger.warning(
                "Rate limit: origem %s excedeu %s requisições em %ss "
                "(bloqueada %s vezes até agora).",
                origem, teto, janela_segundos, registro.bloqueios + 1)
            return False

        registro.write({
            "contagem": registro.contagem + 1,
            "ultimo_acesso": agora,
        })
        return True

    @api.model
    def _cron_gz_limpar(self, dias=7):
        """Remove contadores de origens que sumiram.

        Com teto por rodada, pela razão de sempre: `search` sem `limit`
        numa tabela que acumulou anos carrega tudo em memória — de
        madrugada, quando ninguém está olhando.

        Sete dias porque a janela é de um minuto: uma linha parada há uma
        semana não vai voltar a ser consultada, e o histórico de
        `bloqueios` de um IP que não aparece mais não decide nada.
        """
        limite = fields.Datetime.subtract(fields.Datetime.now(), days=dias)
        antigos = self.search(
            [("ultimo_acesso", "<", limite)], limit=5000)
        quantos = len(antigos)
        if quantos:
            antigos.unlink()
            _logger.info(
                "Rate limit: %s contador(es) inativo(s) removido(s).",
                quantos)
        return True
