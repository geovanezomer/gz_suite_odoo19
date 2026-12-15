# Copyright (C) 2025 Geovane Zomer
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
#
# Registro de consentimento por telefone — único ponto de verdade
# consultado por QUALQUER via de disparo (campanha por contato, por
# grupo, por lista, ou sequência), independente de qual modelo trouxe
# o destinatário original. Existe separado de wl.lead/res.partner
# porque uma pessoa pode aparecer em várias fontes diferentes (grupo,
# lista importada, contato do CRM) com o mesmo número — o consentimento
# é do NÚMERO, não do registro específico de onde ele veio.

import logging

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)

#: Palavras de saída padrão (sem nada gravado em `wl.opt_out_keywords`). Fonte ÚNICA: a tela de
#: Configurações (`wl_config.py`) e o webhook (`wl_webhook.py`) leem daqui — antes eram dois
#: padrões diferentes. Sem CANCELAR e REMOVER desde 19.0.7.10.0 (decisão do dono D4, 15/10/2026,
#: "separar processo de marketing"): "quero cancelar" e "remover meu filho" são conversa de um
#: pedido em andamento e viravam opt-out global, calando o código, o termo e a aprovação.
PALAVRAS_SAIDA_PADRAO = "PARAR,SAIR,STOP,UNSUBSCRIBE,DESCADASTRAR"

#: Resposta automática padrão ao opt-out (19.0.7.10.0, D4). Opt-out vale para DIVULGAÇÃO: as
#: mensagens de um processo que a própria pessoa começou continuam (`send_text_safe(...,
#: finalidade="processo")`).
RESPOSTA_OPT_OUT_PADRAO = ("Você não receberá mais mensagens de divulgação. Avisos de um pedido "
                           "ou atendimento que você já começou continuam chegando.")


class WlConsent(models.Model):
    _name = "wl.consent"
    _description = "Consentimento WhatsApp (Opt-in / Opt-out)"
    _order = "write_date desc"
    _rec_name = "phone"

    phone = fields.Char(string="Telefone", required=True, index=True)
    state = fields.Selection(
        selection=[
            ("unknown", "Não solicitado"),
            ("opted_in", "Optou por receber (opt-in)"),
            ("opted_out", "Pediu para não receber (opt-out)"),
        ],
        string="Situação", default="unknown", required=True, index=True,
    )
    date = fields.Datetime(string="Registrado em", default=fields.Datetime.now)
    source = fields.Char(
        string="Origem",
        help="Como o consentimento foi obtido/alterado. Ex: 'Palavra-chave "
             "no WhatsApp', 'Cadastro manual', 'Formulário do site'.",
    )
    partner_id = fields.Many2one(
        "res.partner", string="Contato",
        help="Vínculo automático se existir um contato com este telefone.",
    )
    notes = fields.Text(string="Observações")

    _phone_unique = models.Constraint(
        "unique(phone)",
        "Já existe um registro de consentimento para este telefone.",
    )

    @api.private
    @api.model
    def get_state(self, phone):
        """Devolve a situação de consentimento de um telefone
        (normalizado). Retorna 'unknown' se nunca foi registrado.

        Lê em `sudo` (INTA4, 16/10/2026): a checagem de opt-out não pode depender de quem envia —
        sem `sudo`, um usuário que não vê `wl.consent` (a secretária da conferência, regra do
        gz_clinica_adesao) receberia "unknown" e o SAIR seria ignorado em silêncio. Por isso é
        privada (fora do RPC): por `call_kw` ela diria a situação de qualquer número."""
        normalized = self.env["wl.lead"].normalize_phone(phone)
        if not normalized:
            return "unknown"
        rec = self.sudo().search([("phone", "=", normalized)], limit=1)
        return rec.state if rec else "unknown"

    @api.private
    @api.model
    def is_blocked(self, phone):
        """O telefone pediu para NÃO receber?

        Existe para que ninguém mais compare a string do estado à
        mão. Em 07/09/2026 a clínica comparava com "opt_out" e o
        valor gravado é "opted_out": a checagem NUNCA disparava e
        paciente com opt-out recebia lembrete. Um caractere.
        Quem pergunta "está bloqueado?" não precisa saber como o
        estado se escreve.
        """
        return self.get_state(phone) == "opted_out"

    @api.private
    @api.model
    def set_state(self, phone, state, source=""):
        """Cria ou atualiza o registro de consentimento de um telefone.
        Ponto único de escrita — tudo que muda consentimento passa por
        aqui, pra manter data/origem sempre coerentes.

        Quando o número PASSA a ``opted_out`` (antes era outro estado ou
        não havia registro), chama ``_wl_apos_opt_out`` — uma vez por
        transição, nunca a cada repetição do SAIR.

        **Fora do RPC** (`@api.private`, auditoria 16/10/2026, achado 7):
        nenhuma tela nem JS chama isto; quem chama são os webhooks (em
        ``sudo``) e o código Python. Antes, qualquer usuário interno — a
        secretária do autoatendimento, que nem é do Whats MKT — punha por
        RPC o opt-out no celular de um titular de outra unidade, e o
        gancho escrevia no pedido dela. A gravação pela tela
        ("Consentimentos") fica com o gestor (ACL de escrita só de
        ``base.group_system``); os demais internos só leem."""
        normalized = self.env["wl.lead"].normalize_phone(phone)
        if not normalized:
            return False

        partner = self.env["res.partner"].search([
            ("phone", "=", normalized),
        ], limit=1)

        rec = self.search([("phone", "=", normalized)], limit=1)
        anterior = rec.state if rec else "unknown"
        vals = {
            "state": state,
            "date": fields.Datetime.now(),
            "source": source or "",
            "partner_id": partner.id if partner else False,
        }
        if rec:
            rec.write(vals)
        else:
            vals["phone"] = normalized
            rec = self.create(vals)
        if state == "opted_out" and anterior != "opted_out":
            self._wl_avisar_opt_out(normalized, source or "")
        return rec

    def _wl_avisar_opt_out(self, phone, source):
        """Chama o gancho sob savepoint: o pedido de saída é obrigação
        (LGPD, política da Meta) e já está gravado — erro de quem escuta
        não pode desfazê-lo nem derrubar o webhook que o recebeu. O erro
        fica no log com a origem; o savepoint desfaz só o que o gancho
        tinha escrito."""
        try:
            with self.env.cr.savepoint():
                self._wl_apos_opt_out(phone, source)
        except Exception:  # noqa: BLE001 — savepoint acima; o opt-out já valeu
            _logger.exception(
                "wl.consent: o aviso de opt-out falhou (final %s, origem %r); "
                "o opt-out foi registrado.", phone[-4:], source)

    @api.model
    def _wl_apos_opt_out(self, phone, source):
        """Gancho: o número ``phone`` (normalizado, só dígitos com DDI)
        acaba de PASSAR a opt-out, pela origem ``source``.

        Padrão: nada. Quem precisa saber estende — o autoatendimento do
        convênio avisa a recepção quando há pedido aberto com esse
        celular, porque as mensagens do processo continuam saindo
        (``send_text_safe(..., finalidade="processo")``) e a família deve
        ser consultada (decisão do dono D4). Chamado só na transição, já
        sob savepoint (``_wl_avisar_opt_out``); não devolve nada."""
        return None

    @api.private
    @api.model
    def filter_allowed_phones(self, phones):
        """Dado uma lista de telefones, devolve só os que PODEM receber
        campanha — respeitando a configuração 'Exigir opt-in explícito'.
        Sempre remove opt-out, independente da configuração.

        Fora do RPC (`@api.private`): só a campanha e o assistente da
        clínica chamam, em Python — e lê em `sudo`, então por `call_kw` diria
        a situação de qualquer número."""
        # Padrão TRUE, invertido nesta revisão.
        #
        # Antes vinha "False": quem instalava o módulo e disparava sem
        # configurar nada estava mandando marketing para quem nunca
        # autorizou — o caminho mais rápido para o número ser bloqueado
        # em massa e a conta cair. Uma configuração de segurança que
        # nasce desligada protege quem a lê, não quem a instala.
        #
        # Quem precisa disparar para base sem opt-in registrado
        # (importação de lista antiga, por exemplo) desliga
        # conscientemente em Configurações — e aí a decisão fica
        # registrada em quem a tomou.
        require_opt_in = self.env["ir.config_parameter"].sudo().get_param(
            "wl.require_opt_in", "True"
        ) == "True"

        Lead = self.env["wl.lead"]
        normalized = {Lead.normalize_phone(p) for p in phones if p}
        normalized.discard(False)
        if not normalized:
            return set()

        # Em `sudo` (onda a5, AC8; reauditoria R3), como `get_state`: o filtro não
        # pode depender de quem dispara. Sem isso, para quem uma regra esconde o
        # `wl.consent` (a da conferência, no gz_clinica_adesao) todo número virava
        # "unknown": com "exigir opt-in" desligado o opt-out deixava de filtrar.
        records = self.sudo().search([("phone", "in", list(normalized))])
        by_phone = {r.phone: r.state for r in records}

        allowed = set()
        for phone in normalized:
            state = by_phone.get(phone, "unknown")
            if state == "opted_out":
                continue
            if require_opt_in and state != "opted_in":
                continue
            allowed.add(phone)
        return allowed
