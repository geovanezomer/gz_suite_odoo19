# -*- coding: utf-8 -*-
"""fatura_reclassificar e chatter_registrar (21/09/2026).

Padrão de construção de `linhas_categorizar`: duas fases, savepoint
próprio, conferência antes e depois, registro no chatter, e recusa com
mensagem que diz o caminho certo.
"""
from markupsafe import Markup, escape

from odoo import _, fields, models
from odoo.exceptions import UserError

from .ai_tool_core import gz_mcp_tool

#: Estados de documento fiscal que ainda estão na prefeitura/SEFAZ.
EM_EMISSAO = ("processando", "em_emissao", "enviada", "enviado",
              "aguardando", "pending", "processing", "sent")

TIPOS_NOTA = [("achado", "Achado"), ("decisao", "Decisão"),
              ("pendencia", "Pendência"), ("correcao", "Correção")]


class MailMessage(models.Model):
    _inherit = "mail.message"

    # Etiqueta PESQUISÁVEL da nota — levantar "todas as pendências
    # abertas" por domínio, não por texto livre (a busca por texto achou
    # 2 de 55 casos em 21/09/2026).
    gz_tipo_nota = fields.Selection(TIPOS_NOTA, string="Tipo da nota",
                                    index=True)


class AiToolFaturaReclassificar(models.Model):
    _inherit = "ai.tool"

    # ================================================================
    # chatter_registrar
    # ================================================================
    @gz_mcp_tool("chatter_registrar")
    def _gz_chatter_registrar(self, params):
        """Nota no chatter pelo NOME do documento + empresa, nunca por id.

        Oito notas foram parar no lançamento errado — sete em outra
        empresa — porque o `res_id` veio de memória. `DIVER/2026/09/0019`
        existe em mais de uma empresa com o mesmo número.
        """
        token = params.get("token")
        if token:
            plano = self.env["gz.mcp.plano"].gz_resgatar(
                token, operacao="chatter_registrar")
            v = plano.gz_valores
            mov = self.env["account.move"].sudo().browse(
                plano.gz_ids).exists()
            if not mov:
                raise UserError(_("O documento do plano não existe mais."))
            msg = self._gz_nota_postar(mov, v["corpo"], v["tipo"])
            plano.gz_marcar_aplicado({"mensagem": msg.id})
            return {"aplicado": True, "documento": mov.name,
                    "empresa": mov.company_id.display_name,
                    "mensagem_id": msg.id, "tipo": v["tipo"]}

        emp_id = int(params.get("company_id") or 0)
        if not emp_id:
            raise UserError(_("company_id é obrigatório: o mesmo nome de "
                              "documento existe em mais de uma empresa."))
        tipo = params.get("tipo") or "achado"
        if tipo not in dict(TIPOS_NOTA):
            raise UserError(_("tipo deve ser achado, decisao, pendencia ou "
                              "correcao."))
        corpo = (params.get("corpo") or "").strip()
        if not corpo:
            raise UserError(_("corpo vazio."))
        mov = self._gz_documento_resolver(
            emp_id, params.get("documento"), params.get("move_line_id"))
        plano = self.env["gz.mcp.plano"].gz_criar(
            "chatter_registrar", "account.move", mov.ids,
            valores={"corpo": corpo, "tipo": tipo},
            resumo=_("Nota [%(t)s] em %(d)s") % {"t": tipo, "d": mov.name})
        return {"plano": True, "nada_foi_gravado": True,
                "documento": mov.name, "empresa": mov.company_id.display_name,
                "data": str(mov.date), "tipo": tipo,
                "token": plano.token, "expira_em": str(plano.expira_em)}

    def _gz_documento_resolver(self, emp_id, documento, move_line_id):
        Move = self.env["account.move"].sudo()
        if move_line_id:
            linha = self.env["account.move.line"].sudo().browse(
                int(move_line_id)).exists()
            if not linha:
                raise UserError(_("A linha %s não existe.") % move_line_id)
            if linha.company_id.id != emp_id:
                raise UserError(_(
                    "A linha %(l)s é da empresa %(e)s, não da empresa "
                    "informada.") % {"l": move_line_id,
                                     "e": linha.company_id.display_name})
            return linha.move_id
        if not documento:
            raise UserError(_("Informe documento (nome) ou move_line_id."))
        achados = Move.search([("name", "=", documento),
                               ("company_id", "=", emp_id)])
        if len(achados) == 1:
            return achados
        if len(achados) > 1:
            raise UserError(_("%(d)s é ambíguo nesta empresa: %(l)s. Use "
                              "move_line_id.") % {
                "d": documento, "l": ", ".join(
                    "%s (%s)" % (m.name, m.date) for m in achados)})
        em_outras = Move.search([("name", "=", documento),
                                 ("company_id", "!=", emp_id)], limit=5)
        parecidos = Move.search([("name", "ilike", documento[-8:]),
                                 ("company_id", "=", emp_id)], limit=8)
        raise UserError(_(
            "%(d)s não existe nesta empresa.%(o)s%(p)s") % {
                "d": documento,
                "o": (_(" Existe em: %s.") % ", ".join(
                    "%s · %s" % (m.name, m.company_id.display_name)
                    for m in em_outras)) if em_outras else "",
                "p": (_(" Parecidos aqui: %s.") % ", ".join(
                    parecidos.mapped("name"))) if parecidos else ""})

    def _gz_nota_postar(self, mov, corpo, tipo):
        rotulo = dict(TIPOS_NOTA)[tipo]
        msg = mov.message_post(
            body=Markup("<p><b>[%s]</b></p>%s") % (rotulo, Markup(corpo)),
            message_type="comment", subtype_xmlid="mail.mt_note")
        msg.sudo().gz_tipo_nota = tipo
        return msg

    # ================================================================
    # fatura_reclassificar
    # ================================================================
    @gz_mcp_tool("fatura_reclassificar")
    def _gz_fatura_reclassificar(self, params):
        """Troca conta, produto, descrição ou data de fatura POSTADA, num passo.

        Antes eram sete chamadas e quatro consentimentos — desconciliar,
        voltar a provisório, editar, conferir, postar, reconciliar par a
        par —, e três vezes o ciclo parou no meio, com fatura
        desconciliada esperando aprovação. Aqui é atômico: ou a fatura
        volta postada, com o mesmo total, as mesmas parcelas e cada
        conciliação religada ao MESMO pagamento, ou nada muda.
        """
        token = params.get("token")
        if not token:
            return self._gz_reclass_plano(params)
        plano = self.env["gz.mcp.plano"].gz_resgatar(
            token, operacao="fatura_reclassificar")
        v = plano.gz_valores
        moves = self._gz_env("account.move", "update").browse(
            plano.gz_ids).exists()
        try:
            with self.env.cr.savepoint():
                feitos = [self._gz_reclass_aplicar(m, v) for m in moves]
        except Exception as erro:  # noqa: BLE001
            self.env.invalidate_all()
            plano.gz_marcar_falha(str(erro))
            raise
        plano.gz_marcar_aplicado({"faturas": [f["documento"]
                                              for f in feitos]})
        return {"aplicado": True, "faturas": feitos}

    def _gz_reclass_plano(self, params):
        emp_id = int(params.get("company_id") or 0)
        if not emp_id:
            raise UserError(_("company_id é obrigatório."))
        motivo = (params.get("motivo") or "").strip()
        if not motivo:
            raise UserError(_("Informe o motivo: ele vai para o chatter de "
                              "cada fatura."))
        mudancas = params.get("mudancas") or []
        if not mudancas:
            raise UserError(_("Informe mudancas."))
        Move = self._gz_env("account.move", "update")
        moves = Move.browse([int(i) for i in params.get("move_ids") or []]
                            ).exists()
        if not moves:
            raise UserError(_("Informe move_ids."))
        recusas, previa = [], []
        for m in moves:
            if m.company_id.id != emp_id:
                recusas.append(_("%(m)s é da empresa %(e)s") % {
                    "m": m.name, "e": m.company_id.display_name})
                continue
            if m.state != "posted" or not m.is_invoice(include_receipts=True):
                recusas.append(_("%s não é fatura postada") % m.name)
            nota = self._gz_nota_bloqueia(m)
            if nota:
                recusas.append(_(
                    "%(m)s tem documento fiscal %(s)s — reclassificar exige "
                    "cancelar a nota na prefeitura e emitir outra; não é "
                    "reversível por dentro do Odoo") % {"m": m.name,
                                                       "s": nota})
            if m.inalterable_hash:
                recusas.append(_("%s está em diário com hash de "
                                 "integridade") % m.name)
            try:
                m._check_fiscal_lock_dates()
            except UserError:
                recusas.append(_("%s está em período bloqueado") % m.name)
            alvo = self._gz_reclass_linhas(m, mudancas)
            if not alvo:
                recusas.append(_("%s: nenhuma linha corresponde às "
                                 "mudanças") % m.name)
            previa.append({
                "documento": m.name, "total": m.amount_total,
                "linhas_alteradas": [
                    {"id": l.id, "descricao": (l.name or "")[:60],
                     "conta": l.account_id.display_name,
                     "mudanca": mud} for l, mud in alvo],
                "conciliacoes": len(self._gz_reclass_foto(m)["parciais"]),
            })
        if recusas:
            raise UserError(_("Nada foi planejado:\n%s") % "\n".join(recusas))
        plano = self.env["gz.mcp.plano"].gz_criar(
            "fatura_reclassificar", "account.move", moves.ids,
            valores={"mudancas": mudancas, "motivo": motivo,
                     "cabecalho": params.get("cabecalho") or {},
                     "permitir_alteracao_total": bool(
                         params.get("permitir_alteracao_total"))},
            resumo=_("Reclassificar %s fatura(s)") % len(moves))
        return {"plano": True, "nada_foi_gravado": True, "faturas": previa,
                "token": plano.token, "expira_em": str(plano.expira_em)}

    def _gz_nota_bloqueia(self, m):
        autorizada = self._gz_nota_autorizada(m)
        if autorizada:
            return _("autorizada ou em emissão (%s)") % autorizada[1]
        for campo in ("l10n_br_fiscal_state", "gz_nfse_status",
                      "gz_nfe_status", "l10n_br_edi_state"):
            if campo in m._fields and m[campo] and \
                    str(m[campo]).lower() in EM_EMISSAO:
                return _("em emissão (%s)") % m[campo]
        return None

    def _gz_reclass_linhas(self, m, mudancas):
        """Pares (linha, mudança). Por linha (`line_id`) ou por regra
        (`de_account_id`: todas as linhas de natureza daquela conta)."""
        pares = []
        natureza = m.invoice_line_ids.filtered(
            lambda l: l.display_type == "product")
        for mud in mudancas:
            if mud.get("line_id"):
                pares += [(l, mud) for l in natureza
                          if l.id == int(mud["line_id"])]
            elif mud.get("de_account_id"):
                pares += [(l, mud) for l in natureza
                          if l.account_id.id == int(mud["de_account_id"])]
        return pares

    def _gz_reclass_foto(self, m):
        """Estado que TEM de sobreviver: total, parcelas, impostos e cada
        conciliação de cada parcela com a linha de pagamento."""
        termos = m.line_ids.filtered(
            lambda l: l.display_type == "payment_term").sorted(
            lambda l: (l.date_maturity or fields.Date.today(), l.id))
        parciais = []
        for i, t in enumerate(termos):
            for p in t.matched_debit_ids | t.matched_credit_ids:
                outra = (p.debit_move_id if p.credit_move_id == t
                         else p.credit_move_id)
                parciais.append((i, outra.id, round(p.amount, 2)))
        return {
            "total": round(m.amount_total, 2),
            "parcelas": [(str(t.date_maturity), round(t.balance, 2))
                         for t in termos],
            "impostos": sorted(round(l.balance, 2) for l in m.line_ids
                               if l.display_type == "tax"),
            "parciais": sorted(parciais),
        }

    def _gz_reclass_aplicar(self, m, v):
        # REVALIDA NA APLICAÇÃO (22/09/2026). O plano conferiu nota e
        # bloqueio — mas entre o plano e o token a Focus pode ter
        # autorizado a NFS-e, ou alguém fechado o mês. Aplicar sobre o
        # retrato velho é o que a separação plano/token existe para
        # impedir. `move_rascunho` já revalidava; aqui faltava.
        nota = self._gz_nota_bloqueia(m)
        if nota:
            raise UserError(_(
                "%(m)s passou a ter documento fiscal %(s)s depois do "
                "plano. Nada foi alterado.") % {"m": m.name, "s": nota})
        if m.state != "posted":
            raise UserError(_("%s deixou de estar postada depois do plano. "
                              "Nada foi alterado.") % m.name)
        m._check_fiscal_lock_dates()
        antes = self._gz_reclass_foto(m)
        alvo = self._gz_reclass_linhas(m, v["mudancas"])
        descricao_antes = [(l.id, l.account_id.display_name,
                            l.product_id.display_name or "—") for l, _m in alvo]
        # 1. desconcilia as parcelas
        termos = m.line_ids.filtered(lambda l: l.display_type == "payment_term")
        termos.remove_move_reconcile()
        # 2. provisório
        m.button_draft()
        # 3. mudanças — produto e preço NA MESMA escrita, para o ORM não
        #    recalcular o preço (e a descrição) a partir do produto
        for l, mud in alvo:
            # Preço e quantidade só vão junto quando o PRODUTO muda — é
            # a troca de produto que faria o ORM recalculá-los. Regravar
            # sempre recalculava o saldo a partir de price_unit x qtd, e
            # a linha de retenção "ajustada ao valor efetivamente retido"
            # (saldo gravado direto, preço com mais casas) mudava um
            # centavo: a NFS-e 104958 foi recusada por isso (22/09/2026).
            vals = {"name": mud.get("name") or l.name}
            if mud.get("product_id"):
                vals.update({"price_unit": l.price_unit,
                             "quantity": l.quantity})
            if mud.get("account_id"):
                vals["account_id"] = int(mud["account_id"])
            if mud.get("product_id"):
                vals["product_id"] = int(mud["product_id"])
            l.write(vals)
        cab = v.get("cabecalho") or {}
        if cab:
            m.write({k: cab[k] for k in ("date", "invoice_date") if k in cab})
            # A data NOVA também tem de estar aberta. O plano só conferiu
            # a antiga — mover a fatura PARA DENTRO de um mês fechado
            # passava sem aviso.
            m._check_fiscal_lock_dates()
        # 4. conferência ANTES de postar
        meio = self._gz_reclass_foto(m)
        if not v.get("permitir_alteracao_total") and \
                meio["total"] != antes["total"]:
            raise UserError(_("%(m)s: o total mudaria de %(a).2f para "
                              "%(d).2f. Nada foi alterado.") % {
                "m": m.name, "a": antes["total"], "d": meio["total"]})
        if meio["parcelas"] != antes["parcelas"]:
            raise UserError(_("%(m)s: as parcelas mudariam (valor ou "
                              "vencimento): %(a)s → %(d)s. Nada foi "
                              "alterado.") % {"m": m.name,
                                              "a": antes["parcelas"],
                                              "d": meio["parcelas"]})
        if meio["impostos"] != antes["impostos"]:
            raise UserError(_("%s: os impostos mudariam. Nada foi "
                              "alterado.") % m.name)
        # 5. reposta e religa cada conciliação ao MESMO pagamento
        m.action_post()
        novos = m.line_ids.filtered(
            lambda l: l.display_type == "payment_term").sorted(
            lambda l: (l.date_maturity or fields.Date.today(), l.id))
        Linha = self.env["account.move.line"].sudo()
        for i, outra_id, _valor in antes["parciais"]:
            (novos[i] | Linha.browse(outra_id)).reconcile()
        depois = self._gz_reclass_foto(m)
        if depois["parciais"] != antes["parciais"]:
            raise UserError(_(
                "%(m)s: as conciliações não voltaram iguais (antes %(a)s, "
                "depois %(d)s). Nada foi alterado.") % {
                    "m": m.name, "a": antes["parciais"],
                    "d": depois["parciais"]})
        # 6. chatter
        # Pelos IDS guardados antes: numa mudança por regra ("todas as
        # linhas da conta X"), depois da troca as linhas não casam mais
        # com a regra — recalcular daria lista vazia no chatter.
        Linha = self.env["account.move.line"].sudo()
        itens = "".join(
            "<li>%s: %s / %s → %s / %s</li>" % (
                escape(Linha.browse(lid).name or str(lid)), escape(ca),
                escape(pa), escape(Linha.browse(lid).account_id.display_name),
                escape(Linha.browse(lid).product_id.display_name or "—"))
            for lid, ca, pa in descricao_antes)
        self._gz_nota_postar(m, Markup(
            "<p>Reclassificada pelo MCP. Motivo: %s</p><ul>%s</ul>"
            "<p>Total, parcelas, impostos e %s conciliação(ões) "
            "conferidos antes e depois.</p>") % (
                escape(v["motivo"]), Markup(itens),
                len(antes["parciais"])), "correcao")
        return {"documento": m.name, "total": depois["total"],
                "linhas": len(descricao_antes),
                "conciliacoes_religadas": len(antes["parciais"])}
