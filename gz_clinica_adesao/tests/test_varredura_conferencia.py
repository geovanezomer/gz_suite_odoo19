# -*- coding: utf-8 -*-
"""O que a secretária da conferência ainda lê (INTA4, 16/10/2026; `pedidos_inta4.md` A.6).

A AC5 fechou o `gz_clinica` (vínculos, contatos e os modelos clínicos). Faltava o resto do registro:
os ACLs de `base.group_user` dos outros módulos, SEM regra de grupo, deixavam o usuário mínimo da
conferência (`group_conferencia`, só `base.group_user` por baixo) ler leads, envios, listas e
consentimentos do Whats MKT (telefones e nomes de todas as unidades), criar e disparar campanha e
lista (1,1,1,1), abrir os assistentes que falam com o provedor, e ler (e apagar) a trilha das
ferramentas do gateway MCP (`ai.tool.log`), as sessões e as conversas do bot.

Fechado no módulo da função (o papel é deste módulo): regras de grupo que negam
(`security/regras.xml` aqui para o whatsapp_mkt; `gz_clinica_adesao_mcp/security/regras.xml` para o
gz_mcp), cada uma com o par da "equipe" — regras de grupo se somam por OU, e quem também tem papel
da clínica continua como antes.

`test_varredura`: TODO modelo do registro que ela consegue ler (ACL de leitura E regra que não é
"nada") tem de estar em `PERMITIDOS`, com o porquê. Modelo novo de qualquer módulo que abra leitura
a `base.group_user` aparece aqui e obriga a decidir.
"""
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.gz_clinica.tests.test_isolamento_acesso import LIDOS_POR_TODO_INTERNO
from .test_conferencia import _Cenario

PERMITIDOS = {}


def _permitir(motivo, modelos):
    for modelo in modelos.split():
        PERMITIDOS[modelo] = motivo


# ── O trabalho dela ─────────────────────────────────────────────────────────────────────────
_permitir("o pedido do autoatendimento, as linhas, os envios e os assistentes da conferência: regras "
          "por empresa do pedido (a unidade dela)",
          "gz.clinica.adesao gz.clinica.adesao.dependente gz.clinica.adesao.envio "
          "gz.clinica.adesao.pedir.documento gz.clinica.adesao.recusar")
for _modelo, _motivo in LIDOS_POR_TODO_INTERNO.items():
    PERMITIDOS[_modelo] = "gz_clinica (AC5): " + _motivo
_permitir("contatos, usuários e empresas: `res.partner` filtrado pela regra da conferência (AC5); "
          "usuários e empresas básicos (chatter, seletor de empresa, menções)",
          "res.partner res.users res.company res.groups res.groups.privilege res.partner.category "
          "res.partner.industry res.role")
# ── Conversa, atividades e anexos do que ela vê ─────────────────────────────────────────────
_permitir("núcleo do mail/discuss: as regras e o `_check_access` do próprio mail limitam aos "
          "documentos que ela lê e às conversas de que participa (chatter e atividades do pedido)",
          "mail.message mail.notification mail.followers mail.followers.edit mail.activity "
          "mail.activity.type mail.activity.plan mail.activity.plan.template mail.activity.schedule "
          "mail.activity.schedule.line mail.compose.message mail.template mail.template.preview "
          "mail.message.subtype mail.alias mail.alias.domain mail.canned.response mail.guest "
          "mail.scheduled.message discuss.channel discuss.channel.member discuss.call.history "
          "discuss.gif.favorite res.users.settings.volumes ir.attachment rating.rating "
          "snailmail.letter sms.composer sms.template sms.template.preview message.mail.composer "
          "whatsapp.send.message")
# ── O próprio usuário ───────────────────────────────────────────────────────────────────────
_permitir("o próprio usuário: preferências, dispositivos, chaves e senha (regras do núcleo: só os dela)",
          "res.users.settings res.users.settings.embedded.action res.device res.device.log "
          "res.users.apikeys res.users.apikeys.description res.users.identitycheck change.password.own "
          "auth_totp.device auth_totp.wizard auth.passkey.key auth.passkey.key.create ir.filters "
          "ir.default ir.embedded.actions ir.exports.line base.language.export base_import.import "
          "base_import.mapping web_tour.tour web_tour.tour.step digest.digest digest.tip "
          "spreadsheet.dashboard spreadsheet.dashboard.group spreadsheet.dashboard.share "
          "calendar.filters calendar.popover.delete.wizard")
# ── Técnicos e catálogos sem dado pessoal ───────────────────────────────────────────────────
_permitir("técnico do núcleo (menus, relatórios, sequências, módulos): sem dado pessoal",
          "ir.ui.menu ir.actions.report ir.sequence ir.sequence.date_range ir.module.category "
          "ir.module.module ir.module.module.dependency ir.module.module.exclusion "
          "base.module.install.request report.layout report.paperformat iap.account iap.service "
          "barcode.nomenclature barcode.rule website website.menu website.page.properties "
          "website.page.properties.base website.event.menu")
_permitir("catálogo sem pessoa (países, moedas, unidades, idiomas, CEP, documentos fiscais)",
          "res.country res.country.group res.country.state res.currency res.currency.rate res.lang "
          "res.bank res.city uom.uom l10n_br.zip.range l10n_latam.identification.type "
          "l10n_latam.document.type gz.tipo.documento gz.aliquota.ibscbs "
          "gz.classificacao.tributaria gz.cnpj.confirmacao gz.cnpj.confirmacao.linha "
          "selection.message utm.campaign utm.medium utm.source utm.stage utm.tag")
_permitir("catálogo de produtos e preços (sem pessoa)",
          "product.attribute product.attribute.category product.attribute.custom.value "
          "product.attribute.value product.category product.combo product.combo.item "
          "product.document product.image product.label.layout product.pricelist "
          "product.pricelist.item product.product product.public.category product.ribbon "
          "product.supplierinfo product.tag product.template product.template.attribute.exclusion "
          "product.template.attribute.line product.template.attribute.value product.uom "
          "website.base.unit website.sale.extra.field quotation.document sale.pdf.form.field "
          "product.wishlist payment.method payment.capture.wizard")
_permitir("plano de contas e impostos (configuração contábil, sem pessoa)",
          "account.account account.account.tag account.analytic.account account.fiscal.position "
          "account.fiscal.position.account account.incoterms account.lock_exception "
          "account.payment.method account.payment.method.line account.payment.term "
          "account.payment.term.line account.tax account.tax.group account.tax.repartition.line "
          "budget.lines import.bank.statement")
_permitir("expediente e feriados (o prazo da conferência sai do calendário da unidade)",
          "resource.calendar resource.calendar.attendance resource.calendar.leaves resource.resource")
_permitir("CRM, vendas e eventos: catálogos (etapas, motivos, equipes, eventos publicados)",
          "crm.lost.reason crm.stage crm.team crm.team.member event.event event.event.ticket "
          "event.question event.question.answer event.slot event.tag event.tag.category")
# ── Núcleo com dado pessoal: o grupo de usuário do PRÓPRIO núcleo tem regra nestes modelos, e
# regra de grupo se soma por OU — uma regra da conferência não restringe nada. Fechar pediria
# mudar o núcleo (fora). Pendência no doc 04 (notas_a4.md). ────────────────────────────────────
_permitir("PENDÊNCIA (núcleo): diretório de colegas, cargos e currículos internos (hr/hr_skills: "
          "todo interno lê; regra de `base.group_user` do núcleo)",
          "hr.employee.public hr.department hr.employee.category hr.job hr.work.location "
          "hr.employee.skill hr.job.skill hr.resume.line hr.resume.line.type hr.skill "
          "hr.skill.level hr.skill.type hr.employee.cv.wizard")
_permitir("PENDÊNCIA (núcleo): agenda (calendar: regra `[(1,'=',1)]` de `base.group_user`; a "
          "regra global do gz_clinica separa a consulta por empresa e a LGPD proíbe dado clínico "
          "no evento)",
          "calendar.event calendar.attendee calendar.alarm calendar.event.type calendar.recurrence")
_permitir("PENDÊNCIA (núcleo): contas bancárias de contatos que não são funcionários (regra de "
          "`base.group_user` do base) e tokens de pagamento do próprio contato",
          "res.partner.bank payment.token")
_permitir("só as do próprio funcionário (regras do hr_expense)",
          "hr.expense hr.expense.split hr.expense.split.wizard")
# ── Terceiros instalados na produção (o banco de teste é cópia dela; F5.2, obra 2811) ──────────
_permitir("assistente de suporte da Cybrosys (`cybrosys_support_client`, terceiro, ACL de "
          "`base.group_user`): formulário TRANSITÓRIO do próprio usuário (nome, e-mail, assunto) "
          "para pedir suporte; não lê dado de associado nem de outra unidade. Terceiro não se "
          "altera; o modelo só existe na base que tem o módulo",
          "client.support")
# ── gz_automation: sem ponte com o autoatendimento. PENDÊNCIA no doc 04 (notas_a4.md) ───────────
_permitir("PENDÊNCIA (gz_automation, sem ponte com o autoatendimento): réguas, envios e alertas",
          "gz.regua gz.regua.envio gz.alerta.evento")

#: os modelos do Whats MKT e do gateway MCP que ela NÃO lê mais (regras deste módulo e da ponte MCP)
NEGADOS_WL = ("wl.lead wl.send.log wl.campaign wl.campaign.recipient wl.recipient.list "
              "wl.recipient.list.line wl.sequence wl.sequence.step wl.sequence.enrollment wl.group "
              "wl.group.pool wl.consent wl.link.tracking wl.message.template wl.broadcast.wizard "
              "wl.crm.send.wizard wl.qrcode.wizard wl.group.fetch.wizard wl.group.fetch.wizard.line "
              "wl.dashboard").split()
NEGADOS_MCP = ("ai.tool.log ai.session ai.bot.channel ai.bot.conversation ai.bot.message ai.consent "
               "ai.dashboard ai.model ai.provider ai.resource ai.tool ai.tool.access gz.mcp.plano "
               "ai.fetch.model.wizard ai.fetch.model.wizard.line ai.generate.mcp.key "
               "ai.test.tool.wizard").split()


def legiveis(env, usuario):
    """Os modelos que o usuário lê: ACL de leitura e uma regra efetiva que não é "nada"."""
    Regra = env["ir.rule"].with_user(usuario)
    lidos = []
    for nome in sorted(env.registry):
        modelo = env[nome]
        if modelo._abstract or not modelo.with_user(usuario).has_access("read"):
            continue
        if Regra._compute_domain(nome, "read").is_false():
            continue
        lidos.append(nome)
    return lidos


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_inta4")
class TestVarreduraConferencia(TransactionCase, _Cenario):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls._montar()
        # a recepção que também confere (D1): continua vendo como antes
        cls.recep_a.write({"group_ids": [(4, cls.env.ref("gz_clinica_adesao.group_conferencia").id)]})
        cls.fone_saiu = "5548999017777"
        cls.env["wl.consent"].sudo().create({"phone": cls.fone_saiu, "state": "opted_out"})
        cls.lead = cls.env["wl.lead"].sudo().create({"name": "Lead da B", "phone": "5548999018888"})

    def test_varredura(self):
        lidos = legiveis(self.env, self.sec_a)
        sobra = sorted(set(lidos) - set(PERMITIDOS))
        self.assertEqual(sobra, [], "Modelo legível pela secretária da conferência sem justificativa. "
                                    "Feche no módulo da função (regra de grupo que nega, com o par da "
                                    "equipe) ou justifique em PERMITIDOS.")
        self.assertFalse(set(lidos) & set(NEGADOS_WL + NEGADOS_MCP))

    def test_whats_mkt_fechado_para_ela(self):
        sec = self.sec_a
        Lead = self.env["wl.lead"].with_user(sec)
        self.assertFalse(Lead.search([("id", "=", self.lead.id)]))
        with self.assertRaises(AccessError):
            self.lead.with_user(sec).read(["phone"])
        with self.assertRaises(AccessError):
            self.env["wl.campaign"].with_user(sec).create({"name": "Campanha da secretária",
                                                            "body": "Oi"})
        self.assertFalse(self.env["wl.send.log"].with_user(sec).search_count([]))
        self.assertFalse(self.env["wl.consent"].with_user(sec).search_count([]))

    # ── guardas ──────────────────────────────────────────────────────────────────────────────
    def test_opt_out_vale_mesmo_quando_ela_envia(self):
        """A checagem de opt-out lê em `sudo`: sem isso, quem não vê `wl.consent` receberia
        "unknown" e o SAIR seria ignorado em silêncio."""
        Consent = self.env["wl.consent"].with_user(self.sec_a)
        self.assertTrue(Consent.is_blocked(self.fone_saiu))
        self.assertEqual(Consent.get_state(self.fone_saiu), "opted_out")

    def test_recepcao_que_tambem_confere_ve_como_antes(self):
        self.assertTrue(self.recep_a.has_group("gz_clinica_adesao.group_conferencia"))
        self.assertTrue(self.env["wl.lead"].with_user(self.recep_a).search([("id", "=", self.lead.id)]))
        lidos = set(legiveis(self.env, self.recep_a))
        self.assertTrue({"wl.lead", "wl.campaign", "wl.consent"} <= lidos)
