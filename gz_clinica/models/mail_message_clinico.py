# Copyright (C) 2026 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Registro clínico no chatter não se edita.

O problema
----------
O chatter da ficha do paciente recebe o histórico do que aconteceu na
clínica: triagem concluída com os sinais vitais, consulta iniciada,
receita emitida, atestado, avaliação. É registro de atendimento.

E o Odoo permite editar mensagem — há um ícone de lápis, e o autor pode
reescrever o texto. A regra nativa está em
``_check_can_update_message_content``::

    if messages.tracking_value_ids: recusa
    if message_type != 'comment':   recusa

Ou seja: mensagem com rastreamento de campo é protegida, mas COMENTÁRIO
comum é editável. E as nossas mensagens clínicas são comentários.

Na prática, alguém abria a ficha do paciente, clicava no lápis e mudava
"SpO2: 50%" para "SpO2: 100%". A triagem original permanecia intacta —
o dado clínico não era alterado —, mas o chatter passava a contar outra
história. Divergência entre o registro e o log do registro.

Por que isso é grave em clínica
-------------------------------
O prontuário tem a imutabilidade garantida pela CFM 1.821, e o
gz.clinica.consulta já a implementa. Mas o chatter do PACIENTE não é o
prontuário — é onde a clínica registra o que foi feito, e é para onde
alguém olha quando precisa reconstituir um atendimento.

Log de auditoria que pode ser reescrito não é log de auditoria.

O que este arquivo faz
----------------------
Marca as mensagens vindas do módulo clínico e recusa a edição delas,
para qualquer usuário. Mensagens comuns — o recado que a recepção
escreve no chatter — seguem editáveis, porque não são registro de
atendimento.

Por que não usar message_type='notification' em tudo
-----------------------------------------------------
Seria mais simples: notificação não é editável, e resolveria de uma vez.
Mas muda o comportamento visível — notificação não notifica seguidores
do mesmo jeito, e algumas das nossas mensagens PRECISAM chegar a quem
segue a ficha (alerta de detrator, pedido de cancelamento).

Marcar e bloquear preserva o comportamento e resolve o problema.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# Modelos cujo message_post produz registro de atendimento. Mensagem
# originada aqui — ou espelhada na ficha do paciente a partir daqui —
# não pode ser reescrita.
MODELOS_CLINICOS = (
    "gz.clinica.consulta",
    "gz.clinica.triagem",
    "gz.clinica.prescricao",
    "gz.clinica.atestado",
    "gz.clinica.exame",
    "gz.clinica.odontograma",
    "gz.clinica.plano.tratamento",
    "gz.clinica.paciente.acesso",
)

#: LISTA BRANCA (FH3, 2010a): os únicos campos que se gravam, fora do servidor, numa mensagem
#: clínica. É o que o uso normal do chatter grava na própria mensagem — conferido no `mail` do
#: Odoo 19 (`/opt/odoo19/src/addons/mail`):
#:
#: * estrela: `starred_partner_ids` (`mail.message.toggle_message_starred` e `unstar_all`, em
#:   `sudo`);
#: * fixar: `pinned_at` (`discuss.channel.set_message_pin`, por SQL, só em canal).
#:
#: Reagir e marcar como lida gravam OUTRO modelo: `mail.message.reaction`
#: (`mail.message._message_reaction`, chamado em `sudo` pela rota `/mail/message/reaction`) e
#: `mail.notification.is_read` (`set_message_done`/`mark_all_as_read`, em `sudo`). Postar é `create`.
#: Tudo o mais — data, autor, remetente, destinatários, interno, tipo, subtipo, pai, `model`/
#: `res_id` (mover ou soltar do documento), corpo, assunto, anexos — é o registro: recusado.
CAMPOS_LIVRES = frozenset({"starred_partner_ids", "pinned_at"})


class MailMessageClinico(models.Model):
    _inherit = "mail.message"

    gz_clinico = fields.Boolean(
        string="Registro clínico", readonly=True, index=True,
        help="Marcado automaticamente nas mensagens originadas pelo "
             "módulo da clínica. Impede a edição: o chatter é o log do "
             "que foi feito no atendimento, e log reescrito não vale "
             "como registro.")

    @api.model_create_multi
    def create(self, vals_list):
        """Marca a mensagem quando ela vem do módulo clínico.

        Na criação e não por compute: o que define é a ORIGEM. Uma
        mensagem escrita na ficha do paciente pela recepção é comum;
        a mesma ficha recebendo "Triagem concluída" é registro clínico.
        A diferença está em quem postou, e isso só se sabe na hora.

        O contexto gz_registro_clinico marca as mensagens que chegam ao
        res.partner vindas do atendimento — o caso mais comum, e
        justamente o que foi editado. Elas nascem com model="res.partner"
        e não seriam pegas pela lista de MODELOS_CLINICOS.

        Cheguei a detectar isso pela pilha de chamada, com
        inspect.stack(). Descartado: é lento (monta o frame inteiro a
        cada mensagem), frágil (depende do caminho do arquivo) e
        invisível para quem lê o código. O contexto explícito na chamada
        é mais verboso e não tem nenhum desses problemas.
        """
        for vals in vals_list:
            # O `False` explícito no `vals` (uma RPC pode mandá-lo) não vence a origem: modelo
            # clínico ou contexto do atendimento marcam sempre.
            if (vals.get("model") in MODELOS_CLINICOS
                    or self.env.context.get("gz_registro_clinico")):
                vals["gz_clinico"] = True
        return super().create(vals_list)

    def write(self, vals):
        """A mensagem clínica só se grava pelo servidor — fora dele, só a LISTA BRANCA (FH2 e FH3, 2010a).

        O `readonly` de `gz_clinico` vale só na tela. Quem o `mail.message` deixa gravar
        (`_check_access` do `mail`: o autor, o destinatário, quem grava o documento) gravava
        `gz_clinico=False` por RPC e, depois, o lápis do chatter reescrevia o registro (FH2). E
        o resto da mensagem também se regravava por RPC (FH3, achados H2-M1 e H2-B2 da auditoria
        2010a): a data (retrodatar a anotação), o autor (atribuí-la a outro profissional), o
        remetente, os destinatários, "interno"; e o administrador do sistema movia a mensagem para
        outro documento (`res_id`) ou a soltava dele (`message_ids: [Command.unlink(id)]`, que grava
        `res_id`) — o `mail` só exige `is_system` para `model`/`res_id`.

        Fora do servidor (`env.su`), na mensagem clínica, o `write` aceita só `CAMPOS_LIVRES` (e
        `gz_clinico` verdadeiro, que não muda nada); qualquer outro campo é recusado — para todos,
        inclusive o administrador do sistema (decisão 3 da FH2). Lista branca, e não lista negra:
        campo novo (de outro módulo, de outra versão do `mail`) nasce protegido. O caminho nativo
        da edição confere a trava e grava em `sudo` (`mail/controllers/thread.py`,
        `mail_message_update_content`; `mail_thread._message_update_content`), e é por ele que a
        recusa chega à tela. `env.su`, e não a sentinela `gz_marca`: os gravadores legítimos são o
        próprio `mail` em `sudo` (estrela, a correção pelo chatter, a mesclagem de contatos, a
        cascata do documento apagado, o "Mover" de mensagens, o e-mail recebido como OdooBot), que
        a suíte não marca; o `write` por RPC chega sem `sudo` (o `call_kw` não eleva), e nenhum
        botão da suíte grava `mail.message` em `sudo` com valores do cliente.
        """
        if not self.env.su and self._gz_mexe_no_registro(vals):
            clinicas = self.filtered("gz_clinico")
            if clinicas:
                raise UserError(_(
                    "Esta mensagem é um registro de atendimento e não pode ser alterada.\n\n"
                    "Se a informação está errada, registre a correção numa mensagem nova — a "
                    "anterior fica como histórico do que foi anotado na hora."))
        return super().write(vals)

    @api.model
    def _gz_mexe_no_registro(self, vals):
        """O `vals` sai da lista branca? Desmarcar (`gz_clinico` falso) também sai."""
        if "gz_clinico" in vals and not vals["gz_clinico"]:
            return True
        return any(campo not in CAMPOS_LIVRES for campo in vals if campo != "gz_clinico")

    def unlink(self):
        """Apagar a mensagem clínica, só o servidor (FH2): a cascata do documento apagado
        (`mail_thread.unlink`, em `sudo`). Por RPC, quem grava o documento apagava o registro."""
        if not self.env.su and self.filtered("gz_clinico"):
            raise UserError(_(
                "Esta mensagem é um registro de atendimento e não pode ser apagada.\n\n"
                "O chatter da clínica funciona como log de auditoria: o que foi anotado fica."))
        return super().unlink()


class MailThreadClinico(models.AbstractModel):
    _inherit = "mail.thread"

    def _check_can_update_message_content(self, messages):
        """Recusa a edição de mensagem clínica.

        Estende a regra nativa em vez de substituí-la: as recusas do
        Odoo — mensagem com rastreamento, tipo diferente de comentário —
        continuam valendo.

        Vale para TODOS os usuários, inclusive administrador. Registro
        de atendimento que o administrador pode reescrever tem o mesmo
        valor probatório de registro nenhum, e a exceção existiria para
        ser usada.

        Corrigir informação errada se faz acrescentando nova mensagem,
        não apagando a anterior — é assim que prontuário funciona no
        papel, e a razão é a mesma.
        """
        clinicas = messages.filtered("gz_clinico")
        if clinicas:
            raise UserError(_(
                "Esta mensagem é um registro de atendimento e não pode "
                "ser editada.\n\n"
                "O chatter da clínica funciona como log de auditoria: "
                "se a informação está errada, registre a correção numa "
                "mensagem nova — a anterior fica como histórico do que "
                "foi anotado na hora."))
        return super()._check_can_update_message_content(messages)
