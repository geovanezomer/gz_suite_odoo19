# -*- coding: utf-8 -*-
"""Alçada de aprovação para operações financeiras do assistente.

O problema
----------
``requires_user_consent`` garante que um humano confirme antes de a
ferramenta executar. Não garante que seja o humano **certo**: qualquer
usuário com acesso ao MCP aprovava baixa de qualquer valor.

Numa consultoria isso significa que o assistente só pode ser usado por
quem já teria alçada total de qualquer forma — o que anula boa parte do
ganho. Com alçada, a mesma ferramenta pode ser entregue a um assistente
administrativo: ele resolve o rotineiro sozinho e o que passa do limite
vira tarefa para quem decide.

O desenho
---------
Três decisões que valem explicação:

**Limite no usuário, não no grupo.** Grupo define *o que* alguém pode
fazer; alçada define *até quanto*. São eixos diferentes — dois analistas
do mesmo grupo podem ter limites distintos por senioridade, e forçar isso
em grupos criaria uma explosão de grupos por faixa de valor.

**Zero significa sem limite, não bloqueado.** O campo nasce zerado em toda
base existente. Se zero bloqueasse, atualizar o módulo travaria a operação
de todo mundo até alguém configurar cada usuário. Quem quiser bloquear
usa um valor simbólico e o grupo de aprovação.

**Excedente vira tarefa, não erro.** Recusar e mandar "peça para o
gestor" joga fora o contexto — quais títulos, que valor, que encargos.
A ``mail.activity`` no documento carrega tudo e chega na caixa de quem
decide, com link para o registro.
"""
import logging

from odoo import _, api, fields, models, tools
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class ResUsers(models.Model):
    _inherit = "res.users"

    gz_alcada_maxima = fields.Monetary(
        string="Alçada financeira",
        currency_field="company_currency_id",
        help="Valor máximo que este usuário pode movimentar por operação "
             "usando as ferramentas do assistente: baixa de título, "
             "conciliação, lançamento contábil.\n\n"
             "Zero significa SEM LIMITE. Para restringir de fato, informe "
             "um valor.",
    )
    gz_alcada_registros = fields.Integer(
        string="Alçada por registros",
        help="Máximo de registros que este usuário pode alterar de uma "
             "vez com gravar_lote.\n\n"
             "É a SEGUNDA dimensão da alçada, e existe porque a primeira "
             "não cobre lote: a alçada financeira mede valor, e "
             "reclassificar 204 contas do plano não tem valor — tem "
             "contagem. Sem este limite, uma operação que muda 300 "
             "registros passaria por qualquer critério monetário.\n\n"
             "Zero significa SEM LIMITE. Para restringir de fato, "
             "informe um número.",
    )
    gz_alcada_aprovador_id = fields.Many2one(
        "res.users",
        string="Aprovador",
        help="Para quem vai a tarefa quando uma operação excede a alçada. "
             "Em branco, a tarefa vai para quem tiver o grupo de aprovação "
             "financeira.",
    )
    # String explícita: sem ela o label padrão vira "Currency", igual ao
    # do currency_id nativo do res.users, e o Odoo avisa que dois campos
    # do mesmo modelo têm o mesmo rótulo. Label duplicado confunde na
    # exportação e no seletor de campos de relatório.
    company_currency_id = fields.Many2one(
        "res.currency", string="Moeda da empresa",
        related="company_id.currency_id", readonly=True)


class ResCompany(models.Model):
    """Teto padrão da empresa, para que a alçada não nasça ILIMITADA.

    **O defeito que isto fecha.** `gz_alcada_maxima` é `Monetary`, cujo
    default é zero — e zero significa SEM LIMITE. Todo usuário novo com
    acesso ao assistente movimentava qualquer valor até alguém lembrar
    de configurá-lo, um por um.

    Controle financeiro que falha ABERTO é o pior desenho possível: a
    ausência de configuração não produz sintoma nenhum, então ninguém
    descobre que ele não existe.

    O padrão nasce BAIXO de propósito. Não é uma estimativa do que a
    clínica movimenta — é um valor que a primeira operação real
    ultrapassa, obrigando alguém a decidir conscientemente qual deve
    ser o teto daquela pessoa. Teto alto demais teria o mesmo efeito de
    não ter teto, com a agravante de parecer configurado.
    """

    _inherit = "res.company"

    gz_alcada_padrao = fields.Monetary(
        string="Alçada padrão do assistente",
        currency_field="currency_id",
        default=5000.0,
        help="Teto aplicado a usuários que não têm alçada própria "
             "definida.\n\n"
             "Existe porque zero, no campo do usuário, significa SEM "
             "LIMITE — e um usuário novo herdaria isso em silêncio.\n\n"
             "Zero AQUI também significa sem limite, mas é uma decisão "
             "explícita de quem administra a empresa, não um default.")


class AiToolAlcada(models.Model):
    _inherit = "ai.tool"

    # ------------------------------------------------------------------
    # Verificação
    # ------------------------------------------------------------------
    def _gz_verificar_alcada(self, valor, descricao, documento=None,
                             detalhes=None):
        """Bloqueia a operação se ``valor`` exceder a alçada do usuário.

        :param valor: valor absoluto da operação, na moeda da empresa.
        :param descricao: uma linha dizendo o que seria feito, usada no
            texto da tarefa e da mensagem de erro.
        :param documento: recordset (fatura, extrato) onde a tarefa será
            criada. Sem ele a tarefa nasce solta e perde o contexto.
        :param detalhes: dicionário rótulo → valor, mostrado na tarefa.

        Levanta ``UserError`` quando excede — a transação reverte inteira,
        então nada fica gravado pela metade. É o mesmo tratamento que
        ``titulo_baixar`` dá à falha de conciliação.
        """
        usuario = self.env["res.users"].browse(self._effective_uid())
        # A do USUÁRIO manda; na falta dela, a da EMPRESA.
        #
        # A ordem importa: quem configurou a alçada de alguém decidiu
        # sobre aquela pessoa, e o padrão da empresa não pode sobrepor
        # uma decisão individual — nem para mais, nem para menos.
        limite = usuario.gz_alcada_maxima or 0.0
        if not limite:
            limite = usuario.company_id.gz_alcada_padrao or 0.0
        valor = abs(float(valor or 0.0))

        if not limite or valor <= limite:
            return True

        atividade = self._gz_criar_tarefa_aprovacao(
            usuario, valor, limite, descricao, documento, detalhes)

        moeda = usuario.company_id.currency_id
        raise UserError(_(
            "Operação acima da sua alçada.\n\n"
            "%(descricao)s\n"
            "Valor: %(valor)s\n"
            "Sua alçada: %(limite)s %(origem_limite)s\n\n"
            "%(encaminhamento)s\n\n"
            "Nada foi gravado."
        ) % {
            "descricao": descricao,
            "valor": _formatar(moeda, valor),
            "limite": _formatar(moeda, limite),
            "origem_limite": (
                _("(alçada padrão da empresa)")
                if not usuario.gz_alcada_maxima else ""),
            "encaminhamento": (
                _("Uma tarefa de aprovação foi criada para %s.")
                % atividade.user_id.name if atividade
                else _("Não há aprovador configurado — procure o responsável "
                       "financeiro.")),
        })

    def _gz_aprovador_de(self, usuario, valor=0.0):
        """Quem aprova o que este usuário não pode.

        Ordem: aprovador direto do usuário; senão, alguém do grupo de
        aprovação financeira na mesma empresa; senão, ninguém — e a
        operação ainda é recusada, porque a ausência de aprovador não
        pode virar autorização implícita.

        ``valor`` importa: sem ele, a tarefa podia ser encaminhada a um
        aprovador cuja própria alçada é menor que a operação — alguém que
        também não pode aprovar. O pedido morria na caixa de entrada de
        quem não tinha o que fazer com ele.
        """
        if (usuario.gz_alcada_aprovador_id
                and usuario.gz_alcada_aprovador_id.active):
            return usuario.gz_alcada_aprovador_id

        grupo = self.env.ref(
            "gz_mcp.group_gz_aprovacao_financeira",
            raise_if_not_found=False)
        if not grupo:
            return self.env["res.users"]

        # search em res.users, não grupo.users: o campo inverso foi
        # removido de res.groups no Odoo 19 e o atributo não existe mais.
        # Descoberto ao rodar a suíte — o erro só aparecia quando alguém
        # excedia a alçada sem ter aprovador direto configurado, que é
        # exatamente o caminho que o campo existe para cobrir.
        candidatos = self.env["res.users"].sudo().search([
            # group_ids, não groups_id: o campo foi renomeado no Odoo 19.
            # O gz_mcp e o gz_clinica_recepcao já usam o nome
            # novo; o gz_clinica ainda usava o antigo, o que confirma que
            # a renomeação passou despercebida na migração.
            ("group_ids", "in", grupo.id),
        ]).filtered(
            lambda u: u.id != usuario.id
            and u.active                       # usuário desativado não abre
            and usuario.company_id in u.company_ids
        )
        # Sem alçada configurada = sem limite = pode aprovar qualquer coisa.
        sem_limite = candidatos.filtered(lambda u: not u.gz_alcada_maxima)
        if sem_limite:
            return sem_limite[:1]

        # Entre os que têm limite, só serve quem cobre o valor.
        suficientes = candidatos.filtered(
            lambda u: u.gz_alcada_maxima >= abs(valor or 0.0))
        if suficientes:
            # O de menor alçada suficiente: escalar direto para o teto da
            # casa transforma o diretor no aprovador de tudo, e aí ninguém
            # lê mais nenhuma tarefa.
            return suficientes.sorted("gz_alcada_maxima")[:1]

        # Ninguém do grupo cobre o valor. Devolver o de maior alçada é
        # melhor que devolver vazio: ele pelo menos sabe a quem levar.
        return candidatos.sorted("gz_alcada_maxima", reverse=True)[:1]

    def _gz_criar_tarefa_aprovacao(self, usuario, valor, limite, descricao,
                                   documento, detalhes):
        aprovador = self._gz_aprovador_de(usuario, valor)
        if not aprovador:
            _logger.warning(
                "GZ alçada: %s excedeu o limite e não há aprovador "
                "configurado. Operação recusada sem encaminhamento.",
                usuario.login)
            return False

        # Sem documento, a tarefa vai para o CONTATO do solicitante: o
        # usuário (res.users) não tem histórico no Odoo 19, e criar a
        # atividade nele quebrava com "no attribute message_notify" — o
        # aprovador nunca recebia o pedido (26/09/2026).
        documento = documento or usuario.partner_id
        moeda = usuario.company_id.currency_id
        linhas = "".join(
            "<li>%s: %s</li>" % (rotulo, texto)
            for rotulo, texto in (detalhes or {}).items()
        )
        corpo = _(
            "<p>%(usuario)s tentou executar uma operação acima da alçada "
            "dele pelo assistente.</p>"
            "<p><b>%(descricao)s</b><br/>"
            "Valor: %(valor)s — alçada do solicitante: %(limite)s</p>"
            "%(detalhes)s"
            "<p>Nada foi gravado. Se aprovar, execute a operação você "
            "mesmo ou aumente a alçada do solicitante.</p>"
        ) % {
            "usuario": usuario.name,
            "descricao": descricao,
            "valor": _formatar(moeda, valor),
            "limite": _formatar(moeda, limite),
            "detalhes": "<ul>%s</ul>" % linhas if linhas else "",
        }

        vals = {
            "res_model_id": self.env["ir.model"]._get_id(documento._name),
            "res_id": documento.id,
            "activity_type_id": self.env.ref(
                "mail.mail_activity_data_todo").id,
            "summary": _("Aprovação financeira: %s") % descricao[:60],
            "note": corpo,
            "user_id": aprovador.id,
            "date_deadline": fields.Date.context_today(self),
        }

        # CURSOR PRÓPRIO, porque a tarefa precisa sobreviver ao rollback.
        #
        # Este método é chamado logo antes de um `raise UserError`, e o
        # endpoint MCP passou a envolver a execução num savepoint (ver
        # `_mcp_tools_call`). Antes disso a atividade persistia POR
        # ACIDENTE — o endpoint não revertia nada. Com a reversão correta,
        # gravar na transação atual apagaria justamente o pedido de
        # aprovação que o solicitante espera ver na fila do aprovador.
        #
        # Mesmo padrão de `ai_tool.py:_write_execution_log`, inclusive a
        # exceção em teste: cursor separado abre transação própria e não
        # enxerga registro ainda não commitado (o `documento` recém-criado
        # pelo teste), o que daria ForeignKeyViolation.
        if tools.config["test_enable"]:
            return self.env["mail.activity"].sudo().create(vals)
        try:
            with self.env.registry.cursor() as cr:
                return api.Environment(cr, self.env.uid, {})[
                    "mail.activity"].sudo().create(vals)
        except Exception:  # noqa: BLE001
            # Falhar ao ABRIR a tarefa não pode virar uma segunda falha
            # que esconde a primeira: a operação será recusada de todo
            # jeito, e a mensagem ao usuário já diz o que aconteceu.
            _logger.exception(
                "GZ alçada: não foi possível criar a tarefa de aprovação "
                "para %s.", aprovador.login)
            return False


def _formatar(moeda, valor):
    return "%s %s" % (moeda.symbol or "", "{:,.2f}".format(valor).replace(
        ",", "X").replace(".", ",").replace("X", "."))
