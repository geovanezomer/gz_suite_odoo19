# -*- coding: utf-8 -*-
"""Imutabilidade do prontuário depois de finalizado.

**Por que este arquivo existe separado de `gz_papeis.py`.**

Os dois nasceram juntos, e a instalação quebrou:

```
TypeError: Model 'gz.clinica.consulta' does not exist in registry.
```

`gz_papeis` precisa carregar **primeiro**, porque `consulta_fluxo` e
`consentimento_autorizacao` importam `exige_papel` no topo do arquivo.
Mas a imutabilidade faz `_inherit = "gz.clinica.consulta"`, e nesse
ponto o modelo ainda não existe.

Duas responsabilidades com necessidades de ordem **opostas** no mesmo
arquivo. A separação resolve: o mixin e o decorador ficam lá e carregam
cedo; o que estende a consulta fica aqui e carrega depois dela.

---

Não havia bloqueio nenhum antes: consulta finalizada aceitava `write`
normal. Documento alterável depois não vale como prova — e prontuário é
exatamente isso.

**Nem o administrador edita.** Abrir exceção para quem tem mais poder é
abrir para todo mundo, porque basta pedir a senha. Ele destrava
**reabrindo**, e a reabertura fica registrada com a versão anterior
preservada: corrige sem apagar.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class GzClinicaConsultaImutavel(models.Model):
    """Imutabilidade do prontuário depois de finalizado."""

    _inherit = "gz.clinica.consulta"

    #: Campos clínicos — o conteúdo do prontuário. Depois de
    #: finalizada, NENHUM deles muda.
    #:
    #: Lista por inclusão, não por exclusão: campo novo entra como
    #: livre por padrão, e é melhor esquecer de proteger um campo
    #: administrativo do que travar a cobrança sem querer. Os clínicos
    #: são poucos e estáveis; os administrativos crescem.
    #:
    #: Nomes conferidos na definição do modelo, não supostos — a
    #: primeira versão listava `valor`, `valor_pago` e
    #: `numero_autorizacao`, que não existem em `gz.clinica.consulta`.
    _GZ_CAMPOS_CLINICOS = {
        # Evolução SOAP
        "soap_s", "soap_o", "soap_a", "soap_p",
        "queixa_principal", "relato_paciente",
        # Diagnóstico e conduta
        "cid_ids", "prescricao_ids", "exame_ids",
        # Triagem espelhada na consulta
        "triagem_id", "triagem_responsavel_id",
        "triagem_pa_sistolica", "triagem_pa_diastolica",
        "triagem_temperatura", "triagem_freq_cardiaca",
        "triagem_saturacao", "triagem_queixa",
        "paciente_alergias", "paciente_medicacoes",
        "paciente_info_criticas",
        # Identificação do atendimento
        "paciente_id", "profissional_id", "data_hora",
        "hora_finalizacao",
    }

    #: Estados em que o registro está fechado.
    _GZ_ESTADOS_FECHADOS = ("finalizada", "cancelada", "falta")

    gz_reabertura_ids = fields.One2many(
        "gz.clinica.consulta.reabertura", "consulta_id",
        string="Reaberturas", readonly=True, help="Cada vez que o atendimento finalizado foi reaberto, com motivo e responsável.")
    gz_versao_ids = fields.One2many(
        "gz.clinica.consulta.versao", "consulta_id",
        string="Versões do prontuário", readonly=True, help="Cópias do prontuário antes de cada reabertura — o original nunca se perde.")
    gz_foi_reaberta = fields.Boolean(
        compute="_compute_gz_foi_reaberta", store=True,
        help="Consulta reaberta tem histórico — a evolução pode ter sido "
             "escrita depois do atendimento.")

    @api.depends("gz_reabertura_ids")
    def _compute_gz_foi_reaberta(self):
        for consulta in self:
            consulta.gz_foi_reaberta = bool(consulta.gz_reabertura_ids)

    def write(self, vals):
        """Recusa alteração de conteúdo clínico em consulta fechada.

        **Convive com a proteção que já existia em `consulta.py`.**

        Descobri tarde que havia uma: `write` bloqueando consulta
        `finalizada`, com uma lista `CAMPOS_POS_ATENDIMENTO` do que
        continua editável — avaliação de NPS, retorno, faturamento.
        Aquela lista nasceu de 15 testes de avaliação que quebraram, e
        é conhecimento que não se descarta.

        As duas são complementares e a ordem importa:

        * a de `consulta.py` roda DEPOIS (é a definição base) e cobre
          só `finalizada`;
        * esta roda ANTES, cobre `cancelada` e `falta` também, e
          reconhece a reabertura — que a outra não conhece.

        Consequência prática: depois de `action_gz_reabrir_com_registro`
        o estado vira `em_atendimento`, e aí NENHUMA das duas bloqueia.
        É o que faz a reabertura servir para corrigir.
        """
        return self._gz_write_prontuario(vals)

    def _gz_write_prontuario(self, vals):
        """Implementação, separada para o docstring acima caber.

        **Vale para todos, inclusive o administrador.** Prontuário
        alterável depois não vale como prova, e abrir exceção para quem
        tem mais poder é abrir para todo mundo — basta pedir a senha.

        Quem precisa corrigir usa `action_gz_reabrir_com_registro`: o
        texto anterior é preservado como versão e a reabertura fica no
        chatter. Corrige sem apagar.
        """
        clinicos = set(vals) & self._GZ_CAMPOS_CLINICOS
        if clinicos:
            for consulta in self:
                if consulta.estado in self._GZ_ESTADOS_FECHADOS:
                    raise UserError(_(
                        "A consulta %(nome)s está %(estado)s e o "
                        "prontuário não pode mais ser alterado.\n\n"
                        "Campos recusados: %(campos)s\n\n"
                        "Para corrigir, o Administrador da Clínica usa o "
                        "botão \"Reabrir com justificativa\": o texto atual é "
                        "preservado como versão e a alteração fica "
                        "registrada. Prontuário alterável em silêncio "
                        "não vale como documento."
                    ) % {
                        "nome": consulta.name or consulta.id,
                        "estado": dict(
                            self._fields["estado"].selection
                        ).get(consulta.estado, consulta.estado),
                        "campos": ", ".join(sorted(clinicos)),
                    })
        return super().write(vals)

    def action_gz_reabrir_com_registro(self):
        """Abre o assistente de reabertura.

        Reabrir sem motivo registrado é o mesmo que editar em silêncio,
        só que com passos a mais.
        """
        self.ensure_one()
        if self.estado not in self._GZ_ESTADOS_FECHADOS:
            raise UserError(_("Esta consulta não está finalizada."))
        return {
            "type": "ir.actions.act_window",
            "name": _("Reabrir consulta"),
            "res_model": "gz.clinica.consulta.reabrir.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_consulta_id": self.id},
        }


class GzClinicaConsultaVersao(models.Model):
    """Foto do prontuário antes de uma reabertura.

    Guardar a versão é o que separa "corrigir" de "reescrever a
    história". Sem ela, ninguém responde se a evolução foi escrita no
    dia do atendimento ou três semanas depois.
    """

    _name = "gz.clinica.consulta.versao"
    _description = "Versão do prontuário antes da reabertura"
    _order = "create_date desc"

    consulta_id = fields.Many2one(
        "gz.clinica.consulta", required=True, ondelete="cascade", index=True)
    conteudo = fields.Text(
        "Conteúdo preservado", readonly=True,
        help="Serialização dos campos clínicos no momento da reabertura.")
    motivo = fields.Char("Motivo da reabertura", readonly=True, help="Por que o atendimento foi reaberto.")
    user_id = fields.Many2one("res.users", string="Reaberta por", readonly=True, help="Quem reabriu.")


class GzClinicaConsultaReabertura(models.Model):
    """Evento de reabertura — quem, quando, por quê.

    Modelo separado em vez de campo na consulta: uma consulta pode ser
    reaberta mais de uma vez, e cada vez tem sua justificativa. Campo
    único guardaria só a última.
    """

    _name = "gz.clinica.consulta.reabertura"
    _description = "Reabertura de consulta finalizada"
    _order = "create_date desc"

    consulta_id = fields.Many2one(
        "gz.clinica.consulta", required=True, ondelete="cascade", index=True)
    motivo = fields.Text("Motivo", required=True, readonly=True, help="Justificativa da reabertura.")
    estado_anterior = fields.Char("Estado anterior", readonly=True, help="Etapa em que o atendimento estava.")
    user_id = fields.Many2one(
        "res.users", string="Reaberta por", readonly=True,
        default=lambda self: self.env.user, help="Quem reabriu.")
    versao_id = fields.Many2one(
        "gz.clinica.consulta.versao", string="Versão preservada",
        readonly=True, help="Cópia do prontuário guardada antes da reabertura.")
