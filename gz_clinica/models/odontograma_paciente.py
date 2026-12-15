# -*- coding: utf-8 -*-
"""Odontograma por PACIENTE, e as regras de execução do plano.

**Decisões de 30/08/2026, de quem opera:**

**A — um odontograma por paciente, atualizado.** O modelo nasceu como
um por consulta (`consulta_id` + `data`, ordenado por data), e
`action_copiar_ultimo` existia para arrastar o estado adiante. Isso
produzia N odontogramas por paciente, e a pergunta "como está a boca
dele hoje?" exigia achar o mais recente.

Um por paciente é como o profissional pensa: a boca é uma só, e o que
muda é o estado dela ao longo do tempo.

**D — execução SEMPRE tem consulta.** "É nela que se faz a avaliação."
A versão anterior avisava no chatter e seguia; agora recusa, porque a
regra é do negócio e não uma conveniência.

**Mas nem toda consulta gera plano, procedimento ou fatura.** Também de
30/08: "às vezes a pessoa faz uma única visita ao dentista para uma
limpeza, sem coparticipação e sem fatura". O mesmo vale para o médico
que só dá uma receita.

Isso é o inverso da regra D e igualmente importante: exigir consulta
para executar NÃO é exigir execução para encerrar consulta.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)


class GzClinicaOdontograma(models.Model):
    _inherit = "gz.clinica.odontograma"

    #: O odontograma VIGENTE do paciente. Um por pessoa.
    #:
    #: Não é `unique` no banco: os registros antigos, criados um por
    #: consulta, continuam existindo — apagá-los perderia o histórico
    #: de como a boca estava em cada data, que é registro clínico.
    #:
    #: O que muda é qual deles é o corrente. `gz_vigente` marca um só,
    #: e a constraint garante isso.
    gz_vigente = fields.Boolean(
        string="Odontograma atual", default=True, index=True,
        help="O odontograma em uso deste paciente. Os anteriores ficam "
             "como histórico — a boca é uma só, o que muda é o estado "
             "dela ao longo do tempo.")
    gz_atualizado_em = fields.Datetime(
        string="Última atualização", readonly=True,
        help="Quando algum dente foi alterado pela última vez.")

    #: **Sem `active` no `depends`.** `gz.clinica.odontograma` não tem
    #: esse campo — a primeira versão o citava e levantava
    #: `AttributeError` em toda gravação.
    #:
    #: O modelo nunca teve arquivamento: o histórico é preservado por
    #: `gz_vigente=False`, não por `active`.
    @api.constrains("gz_vigente", "paciente_id")
    def _check_um_vigente(self):
        """Um odontograma atual por paciente.

        **Constraint Python e não SQL.** A versão em SQL seria
        `EXCLUDE (paciente_id WITH =) WHERE (gz_vigente AND active)`,
        que exige a extensão `btree_gist` no Postgres — e uma
        instalação sem ela falharia na criação da tabela, com mensagem
        de banco que não diz nada a quem lê.

        `unique(paciente_id)` simples não serve: ele impediria o
        histórico, que é registro clínico e não pode ser apagado.
        """
        for rec in self:
            if not (rec.gz_vigente and rec.paciente_id):
                continue
            outro = self.search_count([
                ("id", "!=", rec.id),
                ("paciente_id", "=", rec.paciente_id.id),
                ("gz_vigente", "=", True),
            ])
            if outro:
                raise ValidationError(_(
                    "%s já tem um odontograma atual. Atualize o "
                    "existente — a boca é uma só, e o que muda é o "
                    "estado dela ao longo do tempo.\n\n"
                    "Para recomeçar do zero, use 'Arquivar e "
                    "recomeçar' no odontograma atual."
                ) % rec.paciente_id.display_name)

    @api.model_create_multi
    def create(self, vals_list):
        """Um novo odontograma aposenta o anterior do mesmo paciente.

        Sem isto, a constraint recusaria a criação — e o profissional
        que quer recomeçar do zero ficaria travado sem entender.
        Aposentar é o comportamento que ele espera.
        """
        # **Aposenta ANTES de criar.**
        #
        # A versão anterior chamava `super().create()` primeiro, e a
        # constraint `_check_um_vigente` disparava no próprio create —
        # antes de a linha seguinte poder aposentar o anterior. Seis
        # casos falhavam com "já tem um odontograma atual".
        #
        # `@api.constrains` roda ao FIM do create, não depois do
        # método: não dá para arrumar depois.
        pacientes = [
            v.get("paciente_id") for v in vals_list
            if v.get("paciente_id") and v.get("gz_vigente", True)
        ]
        if pacientes:
            anteriores = self.search([
                ("paciente_id", "in", pacientes),
                ("gz_vigente", "=", True),
            ])
            if anteriores:
                anteriores.write({"gz_vigente": False})
                _logger.info(
                    "GZ odonto: %s odontograma(s) passaram a histórico.",
                    len(anteriores))
        return super().create(vals_list)

    @api.model
    def gz_do_paciente(self, paciente, criar=False):
        """O odontograma vigente, criando se pedido.

        É o método que as telas devem usar em vez de buscar por data.
        Buscar o mais recente funciona até alguém corrigir a data de um
        registro antigo — e aí a tela passa a mostrar o odontograma
        errado sem erro nenhum.
        """
        if not paciente:
            return self.browse()
        vigente = self.search([
            ("paciente_id", "=", paciente.id),
            ("gz_vigente", "=", True),
        ], limit=1)
        if vigente or not criar:
            return vigente

        # **`consulta_id` é `required`.** Sem consulta não há
        # odontograma: ele nasce de um atendimento, e criar solto
        # produziria um registro que ninguém sabe de quando é.
        #
        # A consulta mais recente do paciente é a certa: quem pede o
        # odontograma está atendendo agora.
        consulta = self.env["gz.clinica.consulta"].search(
            [("paciente_id", "=", paciente.id)],
            order="data_hora desc", limit=1)
        if not consulta:
            raise UserError(_(
                "%s não tem nenhum atendimento registrado.\n\n"
                "O odontograma nasce de uma consulta — agende ou "
                "registre o atendimento primeiro."
            ) % paciente.display_name)
        return self.create({
            "paciente_id": paciente.id,
            "consulta_id": consulta.id,
        })

    def action_gz_arquivar_e_recomecar(self):
        """Guarda o atual como histórico e abre um novo em branco.

        Existe para o caso raro em que o estado mudou tanto que
        corrigir dente a dente é pior que recomeçar — reabilitação
        completa, por exemplo.
        """
        self.ensure_one()
        self.gz_vigente = False
        # **`consulta_id` herda o do atual.** O campo é `required` no
        # modelo, e o novo odontograma nasce na mesma consulta em que
        # o profissional decidiu recomeçar.
        novo = self.create({
            "paciente_id": self.paciente_id.id,
            "profissional_id": self.profissional_id.id,
            "consulta_id": self.consulta_id.id,
        })
        self.message_post(body=_(
            "Odontograma arquivado. O atual passou a ser %s."
        ) % novo.display_name)
        return {
            "type": "ir.actions.act_window",
            "res_model": "gz.clinica.odontograma",
            "res_id": novo.id,
            "view_mode": "form",
        }

    # ------------------------------------------------------------------
    def action_criar_plano(self):
        """Cria o plano, e DIZ quando não há o que gerar.

        **A correção do achado P1 da varredura.** A versão anterior era:

            try:
                plano.action_gerar_do_odontograma()
            except UserError:
                pass

        E `action_gerar_do_odontograma` levanta `UserError` em três
        situações — inclusive "sem odontograma vinculado", que é bug,
        não caso normal. O `pass` engolia as três.

        O dentista clicava, o plano nascia vazio, e não sabia se foi
        porque não há cárie ou porque algo quebrou.
        """
        acao = super().action_criar_plano()
        # `super()` já tentou gerar e engoliu o erro. Refazemos a
        # verificação para poder EXPLICAR — sem repetir a geração, que
        # já aconteceu ou já falhou.
        plano_id = (acao or {}).get("res_id")
        if not plano_id:
            return acao
        plano = self.env["gz.clinica.plano.tratamento"].browse(plano_id)
        if not plano.linha_ids:
            plano.message_post(body=_(
                "Nenhum procedimento foi gerado automaticamente. "
                "Provavelmente não há dente marcado com condição que "
                "peça tratamento no odontograma — acrescente as linhas "
                "à mão, ou volte ao odontograma e marque os dentes."),
                message_type="comment", subtype_xmlid="mail.mt_note")
        return acao


class GzClinicaPlanoTratamentoLinha(models.Model):
    _inherit = "gz.clinica.plano.tratamento.linha"

    @api.constrains("executado", "consulta_execucao_id")
    def _check_consulta_na_execucao(self):
        """Executar exige consulta — decisão de 30/08/2026.

        > "Sempre tem que ter uma consulta. É nela que se faz a
        > avaliação."

        A versão anterior avisava no chatter e seguia, porque marcar
        executado é ato clínico e travá-lo pareceria inverter a
        prioridade. Mas a regra é do negócio: sem consulta não há
        cobrança, e o procedimento sai de graça sem ninguém decidir
        isso.

        A mensagem diz o que fazer, não só que está errado.
        """
        for rec in self:
            if rec.executado and not rec.consulta_execucao_id:
                raise ValidationError(_(
                    "Informe em qual atendimento %(proc)s foi "
                    "executado.\n\n"
                    "Todo procedimento executado pertence a uma "
                    "consulta — é nela que a avaliação acontece, e é "
                    "por ela que a cobrança é gerada."
                ) % {"proc": rec.descricao or
                     rec.procedimento_id.display_name or _("o procedimento")})


class GzClinicaConsulta(models.Model):
    """Consulta sem procedimento é caso NORMAL, não pendência.

    Decidido em 30/08/2026:

    > "Às vezes a pessoa vai ao médico, faz uma consulta e o médico dá
    > uma receita. Não tem procedimentos, nem gera coparticipação, nem
    > faturas."

    Isso já funciona — `gz_fatura_pendente` exige `valor_total` — mas
    faltava dizer na tela. Sem o texto, a recepção olha um atendimento
    sem valor e se pergunta se esqueceu de lançar algo.
    """

    _inherit = "gz.clinica.consulta"

    gz_sem_cobranca_motivo = fields.Char(
        string="Situação da cobrança", compute="_compute_gz_sem_cobranca",
        help="Explica por que este atendimento não tem valor — para "
             "ninguém procurar o que não existe.")

    @api.depends("estado", "valor_total", "fatura_id", "isento_fatura",
                 "procedimento_ids")
    def _compute_gz_sem_cobranca(self):
        for rec in self:
            rec.gz_sem_cobranca_motivo = False
            if rec.estado != "finalizada" or rec.fatura_id:
                continue
            if rec.isento_fatura:
                rec.gz_sem_cobranca_motivo = _("Isento de fatura")
            elif not rec.procedimento_ids:
                rec.gz_sem_cobranca_motivo = _(
                    "Só consulta — sem procedimento a cobrar")
            elif not rec.valor_total:
                rec.gz_sem_cobranca_motivo = _(
                    "Tudo incluído no convênio")
