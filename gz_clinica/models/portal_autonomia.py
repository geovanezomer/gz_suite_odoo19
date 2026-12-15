# -*- coding: utf-8 -*-
"""Autonomia do paciente no portal.

O objetivo é reduzir chamada à recepção deixando o paciente resolver
sozinho o que é comum: remarcar, atualizar contato, informar a UC ou a
carteirinha, cuidar dos dependentes.

## O que ele pode mudar sozinho, e o que vira solicitação

**Livre:** endereço e foto. Se errar, o prejudicado é ele mesmo — e
corrigir é trivial.

**Na recepção (Q11, obra 0811):** celular e e-mail. São o canal dos
códigos, dos links de assinatura e do "Esqueci a senha": quem troca o
contato toma a conta. Só mudam pelo "Atualizar contato" (documento
conferido, código no contato novo, aviso ao antigo). Vale para TODA porta
do portal — `/my/dados`, a conta padrão do Odoo (`/my/account` e
`/my/address/submit`, `controllers/portal_conta.py`) e a RPC
`res.users.write` do próprio usuário (abaixo); a trava do
`res.partner.write` (N1a) é a rede para quem é titular.

**Solicitação:** convênio, UC e carteirinha. Carteirinha errada vira
**glosa semanas depois**, quando ninguém mais lembra de onde veio o
número. Entra como pendente, e não vale para faturamento até a recepção
conferir contra o documento — o que já acontece presencialmente, porque
comprovante e carteirinha são pedidos no atendimento.

**Nunca:** nome, CPF e data de nascimento. Identificam o paciente no
prontuário, e atestados e receitas já emitidos ficariam com o nome
antigo. A LGPD garante **retificação**, não edição silenciosa — e
retificação passa por quem confere documento.

## Tirar dependente: o portal PEDE, não tira (C9, onda 2 — O2E)

Dependente com histórico não se apaga: prontuário tem guarda de vinte
anos (CFM 1.821/2007). E desde a O2E o portal nem desliga o vínculo: o
"tirar dependente" vira o PEDIDO de exclusão (`gz_portal_pedir_exclusao`).
A saída só acontece pelo caminho de sempre — o termo de exclusão assinado
pelo titular, com o lembrete "avise a cooperativa" — e é quem tem o termo
que o faz (`gz_portal_recepcao`, por herança de
`_gz_portal_exclusao_registrar`). O `gz_clinica` sozinho registra a
solicitação "Tirar dependente" para a recepção. Antes, o portal gravava
`ativo=False` em `sudo`, sem termo e sem aviso à cooperativa (ENG-2,
SEG-8): a luz seguia cobrando quem já tinha saído.

Os pontos da indicação de quem sai voltam quando a SAÍDA acontece
(`_gz_portal_estornar_indicacoes`), não no pedido. Sem isso o programa
teria uma brecha óbvia: cadastra, ganha ponto, desvincula, repete.

## Nada de número no código

Janela mínima de cancelamento, limite de reagendamentos, prazo de
antecedência — tudo em configuração da empresa. A clínica ajusta na
tela quando a regra não estiver funcionando.

## Portas únicas (upgrade clínico, tarefa A1)

O portal não tem regra própria de agenda, de cancelamento nem de
confirmação — chama as do modelo, as mesmas do app, da extensão e do MCP:

* **para quem:** `res.partner._gz_portal_para_quem()` — a pessoa e os
  dependentes da família de que ela é titular, pela primitiva
  `_gz_vinculos_familia` (T5). O `paciente_id` que chega do navegador é
  conferido contra isso no servidor;
* **vaga:** `_gz_portal_vaga` aceita só o horário que a grade única
  (`gz_horarios_disponiveis`, T1a) oferece. Antes o POST gravava qualquer
  `data_hora`: hora torta, madrugada, vaga tomada entre ver e confirmar;
* **agendar:** `gz_portal_agendar` — canal "portal" pelo contexto
  `gz_canal`, empresa do PROFISSIONAL, sala da vaga;
* **remarcar:** `gz_remarcar` (T3): motivo, contador `gz_remarcacoes` (a
  SEQUENCE do .ics da T7) e histórico iguais aos da recepção;
* **cancelar:** `gz_cancelar(<código>, canal="portal")` (T2), com a lista
  curta na língua do paciente (`MOTIVOS_PORTAL`);
* **confirmar:** `gz_marcar_confirmacao("confirmada", "portal")` (T6). O
  campo `gz_confirmada_paciente` saiu; a migração post-50 levou os valores
  para o selo único antes de a coluna cair.
"""
import logging
from datetime import datetime

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from .familia_frases import TEXTO_NAO_E_DEPENDENTE
from .uc import so_digitos

_logger = logging.getLogger(__name__)

#: Motivos que o PACIENTE escolhe ao cancelar pelo portal, na língua dele
#: (parecer_ux §4.4). Os códigos são os de `MOTIVOS_CANCELAMENTO`
#: (gz_selecoes.py) — o relatório agrupa igual ao da recepção. Motivos da
#: clínica (reorganizou a agenda, profissional indisponível, agendado por
#: engano) não são do paciente e não entram aqui.
#:
#: "remarcar" NÃO cancela: leva à tela de remarcar. Quem quer outra data
#: não precisa perder a consulta para descobrir que havia vaga.
MOTIVOS_PORTAL = [
    ("paciente_desmarcou", "Tive um imprevisto"),
    ("paciente_resolveu", "Já estou melhor / resolvi em outro lugar"),
    ("remarcar", "Quero outra data"),
    ("outro", "Outro motivo"),
]
#: O que o portal leva a `gz_cancelar` (os demais da lista não cancelam).
MOTIVOS_PORTAL_CANCELAM = ("paciente_desmarcou", "paciente_resolveu", "outro")


class ResCompanyPortal(models.Model):
    _inherit = "res.company"

    gz_portal_horas_cancelamento = fields.Integer(
        "Cancelar até (horas antes)", default=24,
        help="Abaixo desta antecedência o paciente não cancela sozinho — "
             "o pedido vira solicitação para a recepção avaliar.\n\n"
             "Cancelamento em cima da hora não dá tempo de preencher a "
             "vaga, e é o que esvazia a agenda.")
    gz_portal_horas_reagendamento = fields.Integer(
        "Reagendar até (horas antes)", default=24,
        help="Mesma lógica do cancelamento.")
    gz_portal_max_reagendamentos = fields.Integer(
        "Máximo de reagendamentos", default=2,
        help="Zero = sem limite. Paciente que remarca cinco vezes ocupa "
             "vaga que outro usaria — e cada remarcação é uma agenda "
             "que ficou vazia.")
    gz_portal_dias_antecedencia_min = fields.Integer(
        "Agendar com no mínimo (horas)", default=2,
        help="Impede marcar para daqui a dez minutos, que a clínica não "
             "consegue preparar.")
    gz_portal_dias_antecedencia_max = fields.Integer(
        "Agendar com no máximo (dias)", default=90,
        help="Zero = sem limite. Agenda aberta demais enche de "
             "marcação que ninguém confirma.")
    gz_portal_permite_editar_contato = fields.Boolean(
        "Paciente edita o próprio endereço", default=True,
        help="Ligado: o paciente altera o endereço pelo portal. Celular e e-mail só na "
             "recepção, com documento (\"Atualizar contato\"). Nome, CPF e nascimento nunca.")
    gz_portal_permite_foto = fields.Boolean(
        "Paciente altera a própria foto", default=True, help="Ligado: o paciente troca a própria foto pelo portal.")
    gz_portal_permite_convenio = fields.Boolean(
        "Paciente informa convênio/UC", default=True,
        help="Entra como SOLICITAÇÃO — a recepção confere contra o "
             "documento antes de valer para faturamento.")


class GzClinicaSolicitacaoCadastro(models.Model):
    """Pedido de alteração que precisa de conferência.

    **Por que solicitação e não edição direta.** Convênio, UC e
    carteirinha errados viram glosa semanas depois, quando ninguém mais
    lembra de onde veio o número. A recepção já confere documento no
    atendimento — a solicitação apenas dá a ela a lista do que conferir.

    Modelo próprio em vez de campo "pendente" no convênio porque o
    pedido tem **estado e história**: quem pediu, quando, o que foi
    aprovado, o que foi recusado e por quê.
    """

    _name = "gz.clinica.solicitacao.cadastro"
    _description = "Solicitação de alteração cadastral"
    _inherit = ["mail.thread", "gz.clinica.papeis.mixin"]
    _order = "create_date desc"

    name = fields.Char(
        "Referência", default="Novo", readonly=True, copy=False, index=True, help="Número da solicitação.")
    paciente_id = fields.Many2one(
        "res.partner", string="Paciente", required=True, index=True,
        ondelete="cascade", tracking=True, help="Paciente que pediu a alteração.")
    solicitante_id = fields.Many2one(
        "res.partner", string="Quem pediu", required=True,
        ondelete="restrict",
        help="Pode ser o titular pedindo pelo dependente.")

    tipo = fields.Selection(
        [("convenio", "Convênio / UC"),
         ("identificacao", "Nome, CPF ou nascimento"),
         # C9 (O2E): o titular pediu pelo portal a saída deste dependente (`paciente_id`). Só
         # avisa: quem tira é a recepção, pelo termo de exclusão assinado pelo titular.
         ("exclusao", "Tirar dependente"),
         ("outro", "Outro")],
        string="Tipo", required=True, default="convenio", index=True, help="O que o paciente quer mudar: convênio, identificação ou outro.")

    convenio_id = fields.Many2one(
        "res.partner", string="Convênio informado",
        domain=[("is_convenio", "=", True), ("is_company", "=", True)], help="Convênio informado pelo paciente, a conferir.")
    numero_identificacao = fields.Char(
        "Carteirinha / UC informada",
        help="Número da carteirinha, ou da Unidade Consumidora quando o "
             "convênio é a cooperativa.")
    descricao = fields.Text(
        "O que o paciente pediu",
        help="Texto livre para o que não cabe nos campos.")

    estado = fields.Selection(
        [("pendente", "Aguardando conferência"),
         ("aprovada", "Aprovada"),
         ("recusada", "Recusada")],
        default="pendente", required=True, index=True, tracking=True, help="Pendente, aprovada ou recusada pela recepção.")
    motivo_recusa = fields.Text(
        "Motivo da recusa", tracking=True,
        help="O paciente lê no portal. 'Recusado' sem motivo gera a "
             "ligação que a solicitação existia para evitar.")

    company_id = fields.Many2one(
        "res.company", string="Empresa", default=lambda self: self.env.company,
        required=True, index=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "Novo") == "Novo":
                vals["name"] = self.env["ir.sequence"].next_by_code(
                    "gz.clinica.solicitacao.cadastro") or "Novo"
        return super().create(vals_list)

    def action_aprovar(self):
        """Aplica o que foi pedido.

        Só aqui o dado entra no cadastro de verdade — antes disso ele é
        pedido, não fato.
        """
        self.ensure_one()
        self._gz_exigir_papel(("recepcao", "admin"), "action_aprovar")
        if self.tipo == "convenio":
            if not self.convenio_id:
                raise UserError(_(
                    "A solicitação não informa o convênio."))
            PacConv = self.env["gz.clinica.paciente.convenio"].sudo()
            existente = PacConv.search([
                ("paciente_id", "=", self.paciente_id.id),
                ("convenio_id", "=", self.convenio_id.id),
            ], limit=1)
            if existente:
                # P1 da onda 1 (ODO-2/BUG-01): a solicitação NÃO grava mais a UC nem religa o
                # vínculo que já existe. Gravava `numero_identificacao` e `ativo` em `sudo`, só
                # naquela linha: o titular trocava a UC sozinho (os dependentes ficavam na velha,
                # sem aditivo nem foto da conta) e o cancelado voltava calado (readesão, por cima
                # da regra "um titular por UC"). Vira um AVISO para a recepção, com o caminho.
                # O pedido do que JÁ está no cadastro (ativo, o mesmo número) só se aprova.
                igual = existente.ativo and so_digitos(existente.numero_identificacao) \
                    == so_digitos(self.numero_identificacao)
                if not igual:
                    raise UserError(self._gz_texto_vinculo_existente(existente))
            else:
                # Q58 (correção 1 da obra 0512): aprovar a solicitação NÃO cria titular ativo. A
                # entrada no convênio é o MESMO fluxo do site (dados, termo assinado e aprovação
                # da recepção): a pessoa recebe o caminho no portal.
                self._gz_solicitacao_caminho_da_adesao()
        self.estado = "aprovada"
        self.message_post(body=_(
            "✅ Aprovada por %s.") % self.env.user.name)
        if self.tipo == "exclusao":
            # C9 (O2E): aprovar NÃO tira ninguém — a saída é o termo de exclusão assinado pelo
            # titular (e o aviso à cooperativa), feito pela recepção.
            self.message_post(body=_(
                "Aprovar esta solicitação não tira o dependente do convênio: a saída é feita pela "
                "recepção, com o termo de exclusão assinado pelo titular, e depois a cooperativa "
                "é avisada."))
        return True

    def _gz_solicitacao_caminho_da_adesao(self):
        """Q58: o recado ao paciente (no portal) com o caminho da adesão. Ponto de despacho: o
        autoatendimento põe o link do site do convênio (`_gz_adesao_link_convenio`); sem ele, a
        adesão é na recepção."""
        self.ensure_one()
        link = self.paciente_id.sudo()._gz_portal_link_adesao(self.convenio_id)
        if link:
            texto = _("Para entrar no convênio %(c)s, faça a adesão pelo site (você confirma os "
                      "dados, assina o termo e a recepção aprova): %(l)s") % {
                "c": self.convenio_id.name, "l": link}
        else:
            texto = _("Para entrar no convênio %s, procure a recepção da sua unidade: a adesão "
                      "é feita com o termo assinado e a aprovação da recepção.") % (
                self.convenio_id.name)
        self.message_post(body=texto, partner_ids=self.paciente_id.ids,
                          message_type="comment", subtype_xmlid="mail.mt_comment")
        return texto

    def _gz_texto_vinculo_existente(self, vinculo):
        """O aviso à recepção quando a pessoa JÁ tem vínculo com o convênio pedido (P1 da onda 1):
        a solicitação não muda nada; o caminho certo é atender na recepção."""
        self.ensure_one()
        if vinculo.ativo:
            caminho = _("A troca da UC (ou da carteirinha) é feita em \"Editar contrato\" na "
                        "Gestão de Contratos (troca da conta de luz): a família inteira passa para "
                        "a UC nova, com o termo aditivo assinado.")
        elif vinculo.tipo_titularidade == "titular":
            caminho = _("Quem cancelou volta por um \"Contrato novo\" na Gestão de Contratos "
                        "(readesão: plano vigente, termo novo e a regra \"um titular por UC\").")
        else:
            caminho = _("O dependente volta pelo \"Editar contrato\" do titular, na Gestão de "
                        "Contratos (inclusão, com o termo).")
        return _("%(p)s já tem vínculo com %(c)s, e a solicitação do portal não muda um contrato "
                 "que já existe. %(caminho)s Atenda na recepção e depois recuse esta solicitação "
                 "com o motivo (o paciente lê no portal).") % {
            "p": self.paciente_id.display_name, "c": self.convenio_id.display_name,
            "caminho": caminho}

    def action_recusar(self):
        self.ensure_one()
        self._gz_exigir_papel(("recepcao", "admin"), "action_recusar")
        if not self.motivo_recusa:
            raise UserError(_(
                "Informe o motivo.\n\nO paciente lê no portal, e "
                "'recusado' sem explicação gera exatamente a ligação "
                "que a solicitação existia para evitar."))
        self.estado = "recusada"
        return True


class ResPartnerPortalAutonomia(models.Model):
    """O que o paciente altera sozinho, e como."""

    _inherit = "res.partner"

    # ── Q58 (correção 1 da obra 0512): a solicitação de convênio leva ao fluxo do site ──
    def _gz_portal_link_adesao(self, convenio):
        """O endereço da adesão pelo site para `convenio`; "" sem o autoatendimento."""
        return ""

    #: Campos que o portal NUNCA deixa alterar.
    #:
    #: Identificam a pessoa no prontuário: atestados e receitas já
    #: emitidos ficariam com o nome antigo, e o histórico deixaria de
    #: casar. A LGPD garante retificação — que passa por quem confere
    #: documento, não por formulário.
    _GZ_PORTAL_BLOQUEADOS = {
        "name", "vat", "l10n_br_cnpj_cpf", "data_nascimento",
        "is_paciente", "is_convenio", "is_company", "parent_id",
        "company_id", "user_ids", "active",
    }

    #: O que ele muda livremente. Se errar, o prejudicado é ele, e
    #: corrigir é trivial.
    #:
    #: **`mobile` REMOVIDO em 30/08/2026.** O campo não existe no
    #: `res.partner` do Odoo 19 — só `phone`. Estava na allowlist, e
    #: um POST do portal com `mobile` chegaria ao `write` e levantaria
    #: `AttributeError` na cara do associado.
    #:
    #: Dois outros pontos do código já traziam o aviso em comentário
    #: (`paciente_acesso.py`, `gz_clinica_recepcao/api.py`); esta
    #: lista tinha ficado para trás.
    #:
    #: **`phone` e `email` REMOVIDOS na obra 0811 (Q11).** O celular e o
    #: e-mail recebem os códigos, os links de assinatura e o "Esqueci a
    #: senha": trocá-los por aqui, sem prova, entregava a conta a quem
    #: tivesse a sessão aberta (celular vendido, totem). Só mudam pelo
    #: "Atualizar contato", na recepção.
    _GZ_PORTAL_LIVRES = {
        "street", "street2", "city",
        "zip", "state_id", "country_id", "image_1920",
    }

    #: Contato da pessoa: nenhuma porta do portal muda (Q11).
    _GZ_PORTAL_CONTATO = frozenset({"phone", "email"})
    #: Identidade do paciente: nenhuma porta do portal muda (retificação passa por documento).
    _GZ_PORTAL_IDENTIDADE = frozenset({"name", "vat"})

    gz_solicitacao_ids = fields.One2many(
        "gz.clinica.solicitacao.cadastro", "paciente_id",
        string="Solicitações de alteração", help="Pedidos de alteração que o paciente fez pelo portal.")
    gz_solicitacao_pendente_count = fields.Integer(
        compute="_compute_gz_solicitacao_pendente", help="Pedidos aguardando a recepção.")

    @api.depends("gz_solicitacao_ids.estado")
    def _compute_gz_solicitacao_pendente(self):
        for parceiro in self:
            parceiro.gz_solicitacao_pendente_count = len(
                parceiro.gz_solicitacao_ids.filtered(
                    lambda s: s.estado == "pendente"))

    @api.private
    def gz_portal_atualizar(self, valores):
        """Grava só o que o portal pode gravar.

        Filtra por **lista de permissão**, não de bloqueio: campo novo
        no `res.partner` entra como proibido por padrão. O contrário —
        bloquear o que se lembra — deixaria passar tudo que fosse
        acrescentado depois, e é assim que portal vira porta dos fundos.
        """
        self.ensure_one()
        company = self.company_id or self.env.company
        if not company.gz_portal_permite_editar_contato:
            raise UserError(_(
                "A edição de dados pelo portal está desligada. Fale com "
                "a recepção."))

        permitidos = set(self._GZ_PORTAL_LIVRES)
        if not company.gz_portal_permite_foto:
            permitidos.discard("image_1920")

        limpos = {k: v for k, v in valores.items() if k in permitidos}
        recusados = set(valores) - permitidos
        if recusados:
            # Não levanta: o formulário do portal pode mandar campo a
            # mais por descuido de template, e derrubar a atualização
            # inteira por isso seria pior que ignorar. Mas registra.
            _logger.info(
                "GZ portal: campos ignorados na atualização de %s: %s",
                self.display_name, ", ".join(sorted(recusados)))
        if limpos:
            self.sudo().write(limpos)
        return limpos

    # ── O que nenhuma porta do portal muda (Q11 e SEG-1, obra 0811) ──────
    def _gz_portal_campos_travados(self):
        """Os campos desta pessoa que NENHUMA porta do portal grava: `/my/dados`, a conta padrão do
        Odoo (`/my/account` → `/my/address/submit`, `controllers/portal_conta.py`) e a RPC
        `res.users.write` do próprio usuário (`ResUsersPortalAutonomia`, abaixo).

        * celular e e-mail de todo paciente e de quem é titular (`_gz_contato_protegido`, N1a): só
          pelo "Atualizar contato", na recepção (Q11);
        * nome e CPF de todo paciente: identificam a pessoa no prontuário — retificação passa por
          quem confere documento (`_GZ_PORTAL_BLOQUEADOS`).

        Quem não é paciente nem titular (o contato comum do site) segue a regra do Odoo."""
        self.ensure_one()
        pessoa = self.sudo()
        if pessoa.is_paciente:
            return self._GZ_PORTAL_CONTATO | self._GZ_PORTAL_IDENTIDADE
        if pessoa._gz_contato_protegido():
            return self._GZ_PORTAL_CONTATO
        return frozenset()

    def _gz_portal_mudou(self, campo, valor):
        """`valor` é OUTRO, e não o que está no cadastro? Nos campos travados o portal não
        normaliza nem reformata nada: o formulário devolve o próprio valor do cadastro (campo só
        leitura), e qualquer diferença é recusada — o mesmo número noutro formato também, porque
        nenhuma porta do portal precisa reformatar o contato de ninguém."""
        self.ensure_one()

        def texto(dado):
            dado = " ".join(str(dado).split()) if dado not in (None, False) else ""
            return dado.lower() if campo == "email" else dado
        return texto(valor) != texto(self.sudo()[campo])

    def _gz_portal_unidade(self):
        """A unidade da pessoa, para os textos do portal: a filial do convênio do vínculo ativo
        mais recente (titular ou dependente); sem vínculo, a empresa do contato."""
        self.ensure_one()
        vinculo = self.env["gz.clinica.paciente.convenio"].sudo().search(
            [("paciente_id", "=", self.id), ("ativo", "=", True)], order="id desc", limit=1)
        return vinculo.convenio_id.convenio_company_id or self.sudo().company_id

    def _gz_portal_nome_unidade(self):
        unidade = self._gz_portal_unidade()
        return (unidade._gz_contato_nome_unidade() if unidade else "") or _("sua unidade")

    def _gz_portal_texto_contato(self):
        """PRD §5 A6: o que o portal mostra no lugar dos campos celular e e-mail."""
        return _("Para trocar o celular ou o e-mail, vá à recepção da %(unidade)s com um "
                 "documento com foto. Assim ninguém troca no seu lugar.",
                 unidade=self._gz_portal_nome_unidade())

    def _gz_portal_texto_identidade(self):
        return _("Para corrigir o nome ou o CPF, vá à recepção da %(unidade)s com um documento "
                 "com foto.", unidade=self._gz_portal_nome_unidade())

    def _gz_portal_texto_travado(self, campos):
        """A recusa de uma porta do portal, em uma frase por grupo de campos."""
        textos = []
        if self._GZ_PORTAL_CONTATO & set(campos):
            textos.append(self._gz_portal_texto_contato())
        if self._GZ_PORTAL_IDENTIDADE & set(campos):
            textos.append(self._gz_portal_texto_identidade())
        return " ".join(textos)

    def _gz_portal_para_quem(self):
        """Para quem esta pessoa agenda pelo portal: ela mesma e os
        dependentes da família de que é TITULAR (vínculo ativo).

        Primitiva única da família (`_gz_vinculos_familia`, T5) — a mesma
        de `gz_dependente_ids`, da mensalidade e das regras de acesso do
        portal. Quem é dependente não é titular de ninguém: a lista dele é
        só ele.

        Devolve em `sudo()`: o usuário do portal não lê o `res.partner` do
        dependente (a regra do portal só alcança o próprio parceiro
        comercial), e o portal precisa do nome para o seletor "para quem".
        A lista já é a família provada — use só para mostrar e comparar.
        """
        self.ensure_one()
        vinculos = self.env["gz.clinica.paciente.convenio"].sudo() \
            ._gz_vinculos_familia(self)
        return self.sudo() | vinculos.paciente_id.sorted("name")

    @api.private
    def gz_portal_pedir_exclusao(self, dependente):
        """C9 (onda 2, O2E): o titular (`self`, o parceiro da sessão) PEDE pelo portal a saída de
        um dependente. Devolve o que aconteceu, para a frase da tela: "papel" (termo para assinar
        na recepção), "link" (termo enviado para assinar no celular), "pedido" (solicitação à
        recepção) ou "ja_pedido" (o mesmo pedido já está aberto).

        **Nunca grava `ativo`.** O dependente só sai pelo caminho de sempre: o termo de exclusão
        assinado pelo titular, que desliga o vínculo e deixa o lembrete "avise a cooperativa".

        **Autorização por objeto:** `dependente` vem da URL. Vale só o vínculo ATIVO desta família
        (`_gz_vinculos_familia`: `titular_id` = o parceiro da sessão); qualquer outro id recebe a
        mesma frase, sem nome nem dado da pessoa.
        """
        self.ensure_one()
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        alvo = dependente.id if dependente else False
        vinculos = Vinculo._gz_vinculos_familia(self).sudo().filtered(
            lambda v: v.paciente_id.id == alvo)
        if not alvo or not vinculos:
            # Frase fixa: nunca o nome de quem foi pedido (o id vem da URL; devolver o nome, como
            # o antigo "X não é seu dependente.", era ler o cadastro alheio pelo portal).
            raise UserError(_(TEXTO_NAO_E_DEPENDENTE))
        resultados = [self._gz_portal_exclusao_registrar(v) for v in vinculos]
        _logger.info("GZ portal: o titular %s pediu a saída de um dependente (%s).", self.id,
                     ", ".join(resultados))
        for codigo in ("link", "papel", "pedido"):
            if codigo in resultados:
                return codigo
        return "ja_pedido"

    @api.private
    def _gz_portal_exclusao_registrar(self, vinculo):
        """O pedido de saída do dependente `vinculo` (desta família — `gz_portal_pedir_exclusao`
        já conferiu). No `gz_clinica` sozinho: a solicitação "Tirar dependente" para a recepção
        da unidade (nada muda no convênio). Quem tem o termo de exclusão (`gz_portal_recepcao`)
        sobrescreve e cria o termo. Devolve "pedido" ou "ja_pedido"."""
        self.ensure_one()
        vinculo = vinculo.sudo()
        dependente = vinculo.paciente_id
        Solicitacao = self.env["gz.clinica.solicitacao.cadastro"].sudo()
        if Solicitacao.search_count([("paciente_id", "=", dependente.id),
                                     ("solicitante_id", "=", self.id),
                                     ("tipo", "=", "exclusao"), ("estado", "=", "pendente")]):
            return "ja_pedido"
        Solicitacao.create({
            "paciente_id": dependente.id,
            "solicitante_id": self.id,
            "tipo": "exclusao",
            "convenio_id": vinculo.convenio_id.id,
            "company_id": (vinculo.convenio_id.convenio_company_id or self.sudo().company_id
                           or self.env.company).id,
            "descricao": _(
                "O titular %(t)s pediu pelo portal a saída de %(d)s do convênio %(c)s. Nada mudou "
                "no convênio: a saída é feita pela recepção, com o termo de exclusão assinado pelo "
                "titular, e depois a cooperativa é avisada.") % {
                "t": self.sudo().name or "", "d": dependente.name or "",
                "c": vinculo.convenio_id.name or ""},
        })
        return "pedido"

    @api.private
    def _gz_portal_exclusoes_pendentes(self):
        """Os dependentes deste titular com a saída já pedida e ainda não concluída (a tela troca o
        botão por "Saída pedida"). Em `sudo`: só para mostrar e comparar."""
        self.ensure_one()
        return self.env["gz.clinica.solicitacao.cadastro"].sudo().search([
            ("solicitante_id", "=", self.id), ("tipo", "=", "exclusao"),
            ("estado", "=", "pendente")]).paciente_id

    @api.private
    def _gz_portal_estornar_indicacoes(self, saiu):
        """Os pontos da indicação de quem SAIU (`saiu`, `res.partner`) deste titular voltam — na
        saída, não no pedido. Sem isso: cadastra, ganha ponto, sai, repete."""
        self.ensure_one()
        indicacoes = self.env["gz.clinica.indicacao"].sudo().search([
            ("indicador_id", "=", self.id),
            ("indicado_id", "in", saiu.ids),
            ("estado", "in", ("registrada", "confirmada", "atendida")),
        ])
        if indicacoes:
            indicacoes.with_context(
                gz_motivo="o dependente saiu do convênio").action_cancelar()
        return indicacoes


class ResUsersPortalAutonomia(models.Model):
    """SEG-1 (obra 0811): a RPC do próprio usuário é mais uma porta do portal.

    O Odoo deixa todo usuário gravar o PRÓPRIO nome, e-mail e telefone por RPC
    (`res.users.SELF_WRITEABLE_FIELDS`, `/web/dataset/call_kw/res.users/write`): o núcleo eleva a
    `sudo` e grava no contato. Para o associado do portal (usuário `share`) os campos travados
    (`_gz_portal_campos_travados`) não mudam por aqui — a mesma regra de `/my/dados` e de
    `/my/address/submit`. A recepcionista da área: o R1-B1 (`gz_portal_recepcao`) cobre só esta
    RPC; a porta do `/my/address/submit` dela fecha estendendo `_gz_portal_campos_travados()` (R-SEG,
    parte 2) — o controller (`controllers/portal_conta.py`) já aplica o que o gancho devolver.
    Fora de `sudo`: o caminho do sistema (a troca de contato, a aprovação) não passa por aqui."""

    _inherit = "res.users"

    def write(self, vals):
        usuario = self.env.user
        if not self.env.su and usuario.share and usuario in self:
            pessoa = usuario.partner_id
            mudou = {campo for campo in pessoa._gz_portal_campos_travados() & set(vals)
                     if pessoa._gz_portal_mudou(campo, vals[campo])}
            if mudou:
                raise UserError(pessoa._gz_portal_texto_travado(mudou))
        return super().write(vals)


class GzClinicaConsultaPortal(models.Model):
    """Regras de janela para o que o paciente faz sozinho."""

    _inherit = "gz.clinica.consulta"

    gz_reagendamentos = fields.Integer(
        "Vezes reagendada", default=0, readonly=True, copy=False,
        help="Contado para aplicar o limite. Cada remarcação é uma "
             "agenda que ficou vazia.")
    # `gz_confirmada_paciente` saiu (tarefa A1): a confirmação do portal é
    # o selo único `gz_confirmada` (consulta_confirmacao.py, T6), gravado
    # por `gz_marcar_confirmacao("confirmada", "portal")`. Os valores
    # antigos foram levados pela post-50 (migrations/19.0.84.0.0).

    # ── O que o portal mostra ────────────────────────────────────────
    def gz_portal_quando(self):
        """Data e hora da consulta no relógio da FILIAL ("dd/mm/aaaa hh:mm").

        O `t-field` de Datetime usa o fuso do navegador/usuário: o paciente
        viajando, ou com o celular em outro fuso, via outra hora — e chegava
        na hora errada. A agenda é da filial (`res.company._gz_fuso`)."""
        self.ensure_one()
        local = self._gz_local(self.data_hora)
        return local.strftime("%d/%m/%Y %H:%M") if local else ""

    @api.model
    def gz_portal_motivos_cancelamento(self):
        """Lista curta do cancelamento pelo portal: ``[(código, rótulo)]``."""
        return list(MOTIVOS_PORTAL)

    # ── Janelas ──────────────────────────────────────────────────────
    def gz_portal_pode_cancelar(self):
        """Pode cancelar sozinho? Devolve ``(pode, motivo)``.

        Abaixo da janela, o pedido vira solicitação — recusar seco faria
        o paciente ligar, que é o que se quer evitar. E ele não vem, o
        que é pior que cancelar tarde.
        """
        self.ensure_one()
        if self.estado not in ("agendada", "sala_espera"):
            return False, _("Esta consulta não está agendada.")
        company = self.company_id or self.env.company
        horas = company.gz_portal_horas_cancelamento or 0
        if not horas:
            return True, ""
        limite = fields.Datetime.add(fields.Datetime.now(), hours=horas)
        if self.data_hora and self.data_hora < limite:
            return False, _(
                "Cancelamento pelo portal só até %(h)s horas antes. "
                "Faltam menos que isso — fale com a recepção para não "
                "constar como falta."
            ) % {"h": horas}
        return True, ""

    def gz_portal_pode_reagendar(self):
        """Pode remarcar sozinho? Devolve ``(pode, motivo)``.

        Só a consulta AGENDADA: quem já está na sala de espera chegou à
        clínica, e `gz_remarcar` recusaria do mesmo jeito."""
        self.ensure_one()
        if self.estado != "agendada":
            return False, _("Esta consulta não está agendada.")

        company = self.company_id or self.env.company
        maximo = company.gz_portal_max_reagendamentos or 0
        if maximo and self.gz_reagendamentos >= maximo:
            return False, _(
                "Esta consulta já foi remarcada %(n)s vez(es), o máximo "
                "permitido. Fale com a recepção."
            ) % {"n": self.gz_reagendamentos}

        horas = company.gz_portal_horas_reagendamento or 0
        if horas and self.data_hora:
            limite = fields.Datetime.add(fields.Datetime.now(), hours=horas)
            if self.data_hora < limite:
                return False, _(
                    "Remarcação pelo portal só até %(h)s horas antes."
                ) % {"h": horas}
        return True, ""

    # ── Vaga da grade ────────────────────────────────────────────────
    @api.model
    def _gz_portal_instante(self, quando):
        """`quando` (datetime ou texto do formulário, UTC) como datetime.

        O valor vem do navegador: texto que não é data vira a explicação
        para o paciente, não um erro 500."""
        if isinstance(quando, datetime):
            return quando.replace(tzinfo=None)
        texto = quando.strip() if isinstance(quando, str) else ""
        for formato in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
            try:
                return datetime.strptime(texto, formato)
            except ValueError:
                continue
        raise UserError(_("Escolha um dos horários livres da lista."))

    @api.model
    def _gz_portal_vaga(self, profissional, quando, duracao_minutos=None):
        """A vaga da grade única que começa em `quando` — ou UserError.

        O portal só grava horário que a grade OFERECEU
        (`gz_horarios_disponiveis`): a mesma regra que montou os botões
        confere o POST. Sem isso o navegador escolhia qualquer
        `data_hora` — hora torta, fora da faixa, ou a vaga que outro
        paciente tomou entre ver a lista e confirmar (a criação só deixa
        um aviso de encaixe no histórico; não recusa).

        :param profissional: hr.employee (ou id).
        :param quando: início em UTC (datetime ou texto do formulário).
        :returns: o dicionário da vaga (`inicio`, `fim`, `hora_local`,
            `consultorio_id`).
        """
        if not isinstance(profissional, models.BaseModel):
            profissional = self.env["hr.employee"].browse(int(profissional or 0))
        profissional = profissional.sudo().exists()[:1]
        if not profissional or not profissional.is_profissional_saude:
            raise UserError(_("Escolha um profissional da lista."))
        quando = self._gz_portal_instante(quando)
        empresa = profissional.company_id or self.env.company
        dia = self._gz_local(quando, company=empresa).date()
        inicio = fields.Datetime.to_string(quando)
        vagas = self.sudo().gz_horarios_disponiveis(
            profissional.id, dia, duracao_minutos=duracao_minutos)
        for vaga in vagas:
            if vaga["inicio"] == inicio:
                return vaga
        raise UserError(_(
            "Este horário não está mais livre. Volte à lista e escolha "
            "outro — ela mostra só o que ainda está disponível."))

    # ── Ações do paciente ────────────────────────────────────────────
    @api.private
    @api.model
    def gz_portal_agendar(self, solicitante, paciente, profissional, quando):
        """Agendamento pelo portal. Devolve a consulta criada.

        Confere, nesta ordem: para quem (o titular só agenda para si ou
        para a própria família — `_gz_portal_para_quem`), antecedência
        (`gz_portal_validar_horario`, regra da filial do profissional) e a
        vaga da grade (`_gz_portal_vaga`).

        Cria com `sudo()` (o usuário do portal não tem ACL de consulta)
        e com tudo explícito: canal "portal" pelo contexto `gz_canal`,
        empresa do PROFISSIONAL (o padrão do campo seria a do usuário do
        portal) e a sala da vaga, a mesma que a grade conferiu livre.
        Serviço e duração vêm do modelo (`_gz_servico_padrao`), o mesmo
        helper que dimensionou a vaga.
        """
        if paciente not in solicitante._gz_portal_para_quem():
            raise AccessError(_(
                "Você só pode agendar para si ou para seus dependentes."))
        if not isinstance(profissional, models.BaseModel):
            profissional = self.env["hr.employee"].browse(int(profissional or 0))
        profissional = profissional.sudo().exists()[:1]
        if not profissional or not profissional.is_profissional_saude:
            raise UserError(_("Escolha um profissional da lista."))
        empresa = profissional.company_id or self.env.company
        quando = self._gz_portal_instante(quando)
        self.gz_portal_validar_horario(quando, empresa)
        vaga = self._gz_portal_vaga(profissional, quando)
        valores = {
            "paciente_id": paciente.id,
            "profissional_id": profissional.id,
            "data_hora": vaga["inicio"],
            "estado": "agendada",
            "company_id": empresa.id,
        }
        if vaga.get("consultorio_id"):
            valores["consultorio_id"] = vaga["consultorio_id"]
        return self.sudo().with_context(gz_canal="portal").create(valores)

    @api.private
    def gz_portal_reagendar(self, novo_horario):
        """Remarca pelo portal. Devolve a consulta agendada.

        Passa por `gz_remarcar` (a porta da recepção e do app): motivo
        "paciente", contador `gz_remarcacoes` — que é a SEQUENCE do .ics,
        e sem ela a agenda do celular não atualiza o evento — e o mesmo
        histórico. A MESMA consulta, não uma nova: a portal só remarca a
        agendada, e é ela que carrega o limite (`gz_reagendamentos`).

        O horário tem de ser uma vaga da grade, com a duração DESTA
        consulta. A confirmação dada para o horário antigo é apagada por
        `gz_remarcar` — a regra é de todo canal, não só do portal
        (integrador da onda 2). Aqui fica só o contador do limite do
        portal (`gz_reagendamentos`, conferido em
        `gz_portal_pode_reagendar`).
        """
        self.ensure_one()
        pode, motivo = self.gz_portal_pode_reagendar()
        if not pode:
            raise UserError(motivo)
        novo_horario = self._gz_portal_instante(novo_horario)
        self.gz_portal_validar_horario(novo_horario, self.company_id)
        vaga = self._gz_portal_vaga(
            self.profissional_id, novo_horario,
            duracao_minutos=self.duracao_minutos or None)
        reagendamentos = self.gz_reagendamentos + 1
        consulta = self.sudo().with_context(gz_canal="portal").gz_remarcar(
            vaga["inicio"], motivo_tipo="paciente",
            observacao=_("Remarcada pelo paciente no portal."))
        consulta.sudo().gz_reagendamentos = reagendamentos
        return consulta

    @api.private
    def gz_portal_cancelar(self, motivo, observacao=None):
        """Cancelamento pelo paciente, pela porta única `gz_cancelar`.

        :param motivo: código de `MOTIVOS_PORTAL_CANCELAM` — os motivos que
            são do paciente. "remarcar" não chega aqui (o portal leva à
            tela de remarcar).
        :param observacao: texto livre do paciente (escapado no histórico
            por `gz_cancelar`).

        Quem cancelou = paciente (deduzido do motivo; no "outro", do canal
        portal), canal = portal. A janela da filial vale aqui também.
        """
        self.ensure_one()
        if motivo not in MOTIVOS_PORTAL_CANCELAM:
            raise UserError(_(
                "Escolha o motivo do cancelamento na lista. Se quiser só "
                "trocar o dia, use \"Quero outra data\"."))
        pode, aviso = self.gz_portal_pode_cancelar()
        if not pode:
            raise UserError(aviso)
        return self.sudo().with_context(gz_canal="portal").gz_cancelar(
            motivo, observacao=observacao, canal="portal")

    @api.private
    def gz_portal_confirmar_presenca(self):
        """Confirmação pelo paciente — o selo único (T6).

        Reduz falta e substitui a ligação de confirmação que a recepção
        faz uma a uma. O `tracking` de `gz_confirmada` deixa no histórico
        quem confirmou, por onde e quando.
        """
        self.ensure_one()
        if self.estado != "agendada":
            raise UserError(_(
                "Só consulta agendada pode ser confirmada."))
        return self.sudo().gz_marcar_confirmacao("confirmada", "portal")

    @api.model
    def gz_portal_validar_horario(self, quando, company=None):
        """A antecedência do agendamento cabe na regra?

        Levanta com a explicação — o portal mostra ao paciente, e a
        mensagem precisa dizer o que fazer, não só que recusou.
        """
        company = company or self.env.company
        if isinstance(quando, str):
            quando = fields.Datetime.to_datetime(quando)
        agora = fields.Datetime.now()

        minimo = company.gz_portal_dias_antecedencia_min or 0
        if minimo and quando < fields.Datetime.add(agora, hours=minimo):
            raise ValidationError(_(
                "Agendamento pelo portal exige pelo menos %(h)s hora(s) "
                "de antecedência.\n\nPara hoje, fale com a recepção."
            ) % {"h": minimo})

        maximo = company.gz_portal_dias_antecedencia_max or 0
        if maximo and quando > fields.Datetime.add(agora, days=maximo):
            raise ValidationError(_(
                "A agenda do portal vai até %(d)s dias à frente."
            ) % {"d": maximo})
        return True
