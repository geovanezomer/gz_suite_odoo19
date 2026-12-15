# -*- coding: utf-8 -*-
"""Ferramentas do ciclo completo do lançamento contábil.

O QUE FALTAVA (11/09/2026)
==========================
O assistente conseguia CRIAR (`lancamento_criar`), POSTAR
(`move_lancar`), ESTORNAR (`move_estornar`) e DESFAZER
(`documento_desfazer`). Não conseguia:

* voltar um lançamento postado a rascunho, mantendo o número;
* substituir as linhas de um rascunho de uma vez;
* apagar um rascunho pelo caminho do ORM, com as verificações do
  `account.move`;
* criar, editar e arquivar diários.

Sem `move_rascunho`, corrigir um saldo de abertura postado exigia
estorno + lançamento novo — dois registros para consertar um. E o
`update_record` no campo `state` passaria por fora do fluxo,
quebrando numeração e trilha de auditoria.

O PADRÃO
========
Duas fases, como o `documento_desfazer`: sem token mostra o impacto e
NÃO grava; com token aplica. Motivo obrigatório vai para o chatter.
`company_id` explícito. O que o Odoo já bloqueia (hash de auditoria,
diferença de câmbio, regime de caixa) fica a cargo do nativo — não
reimplemento guarda que o `button_draft` já tem.

O que o nativo NÃO verifica e eu verifico antes: nota fiscal
autorizada. Voltar a rascunho uma fatura com NF-e autorizada deixaria
o fisco com um documento que a contabilidade diz não existir.
"""
import logging

from markupsafe import Markup

from odoo import _, models
from odoo.exceptions import UserError

from .ai_tool_core import gz_mcp_tool

_logger = logging.getLogger(__name__)


class AiToolLancamentoCiclo(models.Model):
    _inherit = "ai.tool"

    # ------------------------------------------------------------------
    # Comuns
    # ------------------------------------------------------------------
    def _gz_moves_de(self, params, operacao="update"):
        ids = params.get("move_ids") or (
            [params["move_id"]] if params.get("move_id") else [])
        if not ids:
            raise UserError(_("Informe move_id ou move_ids."))
        Move = self._gz_env("account.move", operacao)
        moves = Move.browse([int(i) for i in ids]).exists()
        if not moves:
            raise UserError(_("Lançamento(s) não encontrado(s)."))
        empresas = moves.mapped("company_id")
        if len(empresas) > 1:
            raise UserError(_(
                "Lançamentos de empresas diferentes (%s). Um lote é de "
                "UMA empresa.") % ", ".join(empresas.mapped("display_name")))
        alvo = params.get("company_id")
        if alvo and int(alvo) != empresas.id:
            raise UserError(_(
                "Os lançamentos são de %(m)s, mas a operação foi pedida "
                "para %(p)s.") % {
                    "m": empresas.display_name,
                    "p": self.env["res.company"].browse(int(alvo)).display_name})
        return moves

    def _gz_exigir_motivo(self, params):
        motivo = (params.get("motivo") or "").strip()
        if len(motivo) < 10:
            raise UserError(_(
                "Informe o motivo com pelo menos 10 caracteres. Ele vai "
                "para o histórico do lançamento — quem auditar depois "
                "precisa saber POR QUE, não só que aconteceu."))
        return motivo

    def _gz_nota_autorizada(self, move):
        """Fatura com documento fiscal autorizado não pode voltar.

        O `button_draft` nativo não sabe de NF-e. Voltar a rascunho
        deixaria o fisco com um documento que a contabilidade diz não
        existir — e a numeração da série ficaria com buraco.
        """
        # `l10n_br_fiscal_state` PRIMEIRO (22/09/2026). É o campo que o
        # gz_emissao_notas_focus declara — e o ÚNICO dos quatro que
        # existe nesta base. Os outros três não são declarados por
        # módulo nenhum da suíte (`l10n_br_edi_state` é do l10n_br_edi,
        # que não é Community). Com eles só, esta função devolvia None
        # SEMPRE: o plano dizia "nada impede", o operador aprovava, e
        # quem recusava era o `button_draft` da Focus, depois da
        # aprovação. A proteção existia; a pré-visualização mentia.
        #
        # `pending` trava pelo mesmo motivo que trava no `button_draft`
        # da Focus: a nota está na fila da prefeitura, e mexer na fatura
        # agora descasa o transmitido do gravado. O plano tem de recusar
        # exatamente o que a aplicação recusaria.
        for campo in ("l10n_br_fiscal_state", "gz_nfse_status",
                      "gz_nfe_status", "l10n_br_edi_state"):
            if campo in move._fields:
                v = move[campo]
                if v and str(v).lower() in ("autorizada", "authorized",
                                             "done", "autorizado",
                                             "pending"):
                    return campo, v
        return None

    # ------------------------------------------------------------------
    # move_rascunho
    # ------------------------------------------------------------------
    @gz_mcp_tool("move_rascunho")
    def _gz_move_rascunho(self, params):
        """Volta lançamento(s) postado(s) a rascunho, mantendo o número.

        É o botão "Redefinir para rascunho" do Odoo, com o que ele não
        tem: fase de plano, motivo obrigatório e recusa de nota fiscal
        autorizada.
        """
        moves = self._gz_moves_de(params)
        token = params.get("token")
        if not token:
            return self._gz_rascunho_plano(moves, params)

        plano = self.env["gz.mcp.plano"].gz_resgatar(
            token, operacao="rascunho")
        moves = self._gz_env("account.move", "update").browse(
            plano.gz_ids).exists()
        # Do PLANO: é o texto que o operador escreveu ao ver o
        # impacto. Pedir de novo na aplicação faria o assistente
        # inventar um segundo motivo.
        # `gz_valores` é @property, NÃO método (11/09/2026): já devolve
        # o dicionário. Chamá-lo dava
        #
        #     TypeError: 'dict' object is not callable
        #
        # na fase de APLICAÇÃO — a de plano não o toca, e por isso
        # o defeito só apareceu depois do operador já ter
        # aprovado a operação. As quatro ferramentas antigas usam
        # `plano.gz_valores` sem parênteses; escrevi de memória em
        # vez de olhar o padrão ao lado.
        motivo = plano.gz_valores.get("motivo") or _("não informado")

        # A verificação da nota repete-se na aplicação: entre o plano e
        # o token, a Focus pode ter autorizado.
        for m in moves:
            nota = self._gz_nota_autorizada(m)
            if nota:
                raise UserError(_(
                    "%(n)s tem documento fiscal autorizado ou em emissão "
                    "(%(c)s). Cancele no fisco — ou aguarde o retorno da "
                    "prefeitura — antes de voltar a rascunho.")
                    % {"n": m.name, "c": nota[1]})
        try:
            moves.button_draft()
        except Exception as exc:
            plano.gz_marcar_falha(str(exc))
            raise
        for m in moves:
            m.message_post(body=Markup(_(
                "<b>Voltado a rascunho pelo assistente.</b><br/>"
                "Motivo: %s")) % motivo)
        plano.gz_marcar_aplicado({"moves": moves.ids})
        return {
            "aplicado": True,
            "movimentos": len(moves),
            "numeros": moves.mapped("name"),
            "estado": "draft",
            "aviso": _("O número foi preservado. Edite e poste de novo, "
                       "ou apague com move_apagar."),
        }

    def _gz_rascunho_plano(self, moves, params):
        motivo = self._gz_exigir_motivo(params)
        impedimentos, itens = [], []
        for m in moves:
            item = {"move_id": m.id, "numero": m.name, "estado": m.state,
                    "data": str(m.date), "valor": m.amount_total,
                    "empresa": m.company_id.display_name}
            if m.state not in ("posted", "cancel"):
                impedimentos.append(_("%s já está em rascunho") % m.name)
            if m.inalterable_hash:
                impedimentos.append(_(
                    "%s tem hash de integridade — o diário é auditável "
                    "e o Odoo não permite") % m.name)
            nota = self._gz_nota_autorizada(m)
            if nota:
                impedimentos.append(_(
                    "%(n)s tem documento fiscal autorizado ou em emissão "
                    "(%(c)s)") % {"n": m.name, "c": nota[1]})
            # O que o button_draft vai desfazer, para o operador ver
            # ANTES.
            pagos = m.line_ids.mapped("matched_debit_ids") \
                | m.line_ids.mapped("matched_credit_ids")
            item["conciliacoes_a_desfazer"] = len(pagos)
            # `origin_payment_id` e NÃO `payment_id` (11/09/2026):
            # o campo foi renomeado no Odoo 19. `payment_id` é o nome
            # das versões anteriores e não existe mais — escrevi de
            # memória em vez de conferir, e o erro só apareceu na
            # execução, porque nenhum verificador estático alcança
            # atributo de modelo NATIVO.
            #
            # `origin_payment_id` é o pagamento do qual ESTE
            # lançamento é a contrapartida; `matched_payment_ids` são
            # os pagamentos que quitam esta fatura. Os dois importam
            # aqui: voltar a rascunho desfaz a conciliação dos dois
            # lados.
            item["e_lancamento_de_pagamento"] = bool(m.origin_payment_id)
            item["pagamentos_que_a_quitam"] = len(m.matched_payment_ids)
            item["tem_pagamento"] = bool(
                m.origin_payment_id or m.matched_payment_ids
                or m.line_ids.filtered("reconciled"))
            try:
                m._check_fiscal_lock_dates()
            except UserError as exc:
                impedimentos.append("%s: %s" % (m.name, exc.args[0]))
            itens.append(item)

        if impedimentos:
            return {"plano": False, "impedimentos": impedimentos,
                    "nada_foi_gravado": True, "itens": itens}
        plano = self.env["gz.mcp.plano"].gz_criar(
            "rascunho", "account.move", moves.ids,
            valores={"motivo": motivo},
            resumo=_("Voltar %s lançamento(s) a rascunho") % len(moves))
        return {
            "plano": True, "nada_foi_gravado": True,
            "afetados": len(moves), "itens": itens,
            "token": plano.token, "expira_em": str(plano.expira_em),
            "aviso": _("Conciliações e pagamentos vinculados serão "
                       "desfeitos. Confirme com o token."),
        }

    # ------------------------------------------------------------------
    # lancamento_editar
    # ------------------------------------------------------------------
    @gz_mcp_tool("lancamento_editar")
    def _gz_lancamento_editar(self, params):
        """Substitui as linhas de um RASCUNHO de uma vez.

        Reusa `_gz_preparar_linhas` do `lancamento_criar`: mesma
        validação de conta, parceiro e partida dobrada. Sem isto, o
        assistente editaria linha a linha com `update_record` e o
        lançamento ficaria desbalanceado entre uma gravação e outra —
        o Odoo recusa postar, mas o rascunho quebrado fica.
        """
        moves = self._gz_moves_de(params)
        if len(moves) != 1:
            raise UserError(_("Edite um lançamento por vez."))
        move = moves
        if move.state != "draft":
            raise UserError(_(
                "%s está %s. Só rascunho é editável — use move_rascunho "
                "antes.") % (move.name, move.state))
        linhas = params.get("linhas")
        if not linhas:
            raise UserError(_("Informe as linhas novas."))
        empresa = move.company_id
        preparadas, deb, cred = self._gz_preparar_linhas(linhas, empresa)
        if round(deb - cred, 2):
            raise UserError(_(
                "Partida dobrada não fecha: débito %(d).2f, crédito "
                "%(c).2f, diferença %(x).2f.") % {
                    "d": deb, "c": cred, "x": deb - cred})
        motivo = self._gz_exigir_motivo(params)
        antes = [(l.account_id.code, l.debit, l.credit)
                 for l in move.line_ids]
        vals = {"line_ids": [(5, 0, 0)] + [(0, 0, v) for v in preparadas]}
        for campo in ("ref", "date", "narration"):
            if params.get(campo):
                vals[campo] = params[campo]
        move.write(vals)
        move.message_post(body=Markup(_(
            "<b>Linhas substituídas pelo assistente.</b><br/>"
            "Motivo: %(m)s<br/>Antes: %(a)s linha(s), agora: %(d)s.")) % {
                "m": motivo, "a": len(antes), "d": len(preparadas)})
        # `postar`: editar e postar é UMA operação — uma aprovação. Em
        # 22/09/2026 a correção de uma provisão custou duas idas ao
        # aprovador (editar, depois move_lancar) para o mesmo ato.
        if params.get("postar"):
            move.action_post()
        return {
            "aplicado": True, "move_id": move.id, "numero": move.name,
            "linhas": len(preparadas), "debito": deb, "credito": cred,
            "estado": move.state,
        }

    # ------------------------------------------------------------------
    # move_apagar
    # ------------------------------------------------------------------
    @gz_mcp_tool("move_apagar")
    def _gz_move_apagar(self, params):
        """Apaga rascunho(s) pelo ORM — com as guardas do account.move.

        `delete_record` genérico funciona, mas passa por cima da
        verificação de `posted_before`: lançamento que JÁ FOI postado
        e voltou a rascunho tem número consumido, e apagá-lo abre
        buraco na sequência. O `unlink` nativo recusa; aqui a recusa
        vem na fase de plano, com explicação.
        """
        moves = self._gz_moves_de(params, "delete")
        token = params.get("token")
        if not token:
            motivo = self._gz_exigir_motivo(params)
            imp, itens = [], []
            for m in moves:
                itens.append({"move_id": m.id, "numero": m.name,
                              "estado": m.state, "valor": m.amount_total})
                if m.state != "draft":
                    imp.append(_("%s não é rascunho") % m.name)
                if m.posted_before:
                    imp.append(_(
                        "%s já foi postado — o número está consumido. "
                        "Apagar abriria buraco na sequência; prefira "
                        "cancelar (button_cancel) ou reusar o rascunho.")
                        % m.name)
            if imp:
                return {"plano": False, "impedimentos": imp,
                        "nada_foi_gravado": True, "itens": itens}
            plano = self.env["gz.mcp.plano"].gz_criar(
                "apagar_move", "account.move", moves.ids,
                valores={"motivo": motivo},
                resumo=_("Apagar %s rascunho(s)") % len(moves))
            return {"plano": True, "nada_foi_gravado": True,
                    "afetados": len(moves), "itens": itens,
                    "token": plano.token, "expira_em": str(plano.expira_em)}

        plano = self.env["gz.mcp.plano"].gz_resgatar(
            token, operacao="apagar_move")
        moves = self._gz_env("account.move", "delete").browse(
            plano.gz_ids).exists()
        numeros = moves.mapped("name")
        try:
            moves.unlink()
        except Exception as exc:
            plano.gz_marcar_falha(str(exc))
            raise
        plano.gz_marcar_aplicado({"apagados": numeros})
        return {"aplicado": True, "apagados": len(numeros),
                "numeros": numeros}

    # ------------------------------------------------------------------
    # move_cancelar
    # ------------------------------------------------------------------
    @gz_mcp_tool("move_cancelar")
    def _gz_move_cancelar(self, params):
        """Cancela sem apagar: o número fica, o lançamento vira 'cancel'.

        É o caminho para lançamento que já foi postado e não deve
        existir — apagar abriria buraco na sequência; cancelar
        preserva a trilha.
        """
        moves = self._gz_moves_de(params)
        token = params.get("token")
        if not token:
            # O motivo é exigido AQUI, na fase de plano, como nas
            # outras duas (auditoria 11/09/2026). Antes era pedido
            # acima, fora do `if`, e a fase de aplicação o cobrava de
            # novo — o operador que mandasse só o token levava um erro
            # depois de já ter aprovado a operação.
            motivo = self._gz_exigir_motivo(params)
            imp = [_("%s tem documento fiscal autorizado ou em emissão")
                   % m.name
                   for m in moves if self._gz_nota_autorizada(m)]
            imp += [_("%s já está cancelado") % m.name
                    for m in moves if m.state == "cancel"]
            if imp:
                return {"plano": False, "impedimentos": imp,
                        "nada_foi_gravado": True}
            plano = self.env["gz.mcp.plano"].gz_criar(
                "cancelar_move", "account.move", moves.ids,
                valores={"motivo": motivo},
                resumo=_("Cancelar %s lançamento(s)") % len(moves))
            return {"plano": True, "nada_foi_gravado": True,
                    "afetados": len(moves),
                    "numeros": moves.mapped("name"),
                    "token": plano.token, "expira_em": str(plano.expira_em)}
        plano = self.env["gz.mcp.plano"].gz_resgatar(
            token, operacao="cancelar_move")
        moves = self._gz_env("account.move", "update").browse(
            plano.gz_ids).exists()
        # Do PLANO, não dos params: é o motivo que o operador escreveu
        # quando viu o impacto. Cobrá-lo de novo faria o assistente
        # inventar um segundo texto, e o chatter guardaria o texto
        # errado.
        # `gz_valores` é @property, NÃO método (11/09/2026): já devolve
        # o dicionário. Chamá-lo dava
        #
        #     TypeError: 'dict' object is not callable
        #
        # na fase de APLICAÇÃO — a de plano não o toca, e por isso
        # o defeito só apareceu depois do operador já ter
        # aprovado a operação. As quatro ferramentas antigas usam
        # `plano.gz_valores` sem parênteses; escrevi de memória em
        # vez de olhar o padrão ao lado.
        motivo = plano.gz_valores.get("motivo") or _("não informado")
        try:
            moves.button_cancel()
        except Exception as exc:
            plano.gz_marcar_falha(str(exc))
            raise
        for m in moves:
            m.message_post(body=Markup(_(
                "<b>Cancelado pelo assistente.</b><br/>Motivo: %s")) % motivo)
        plano.gz_marcar_aplicado({"moves": moves.ids})
        return {"aplicado": True, "cancelados": len(moves),
                "numeros": moves.mapped("name")}

    # ------------------------------------------------------------------
    # diários
    # ------------------------------------------------------------------
    @gz_mcp_tool("diario_criar")
    def _gz_diario_criar(self, params):
        """Cria um diário. Sem plano: diário novo não move dinheiro."""
        empresa = self._gz_company()
        Journal = self._gz_env("account.journal", "create")
        nome = (params.get("name") or "").strip()
        codigo = (params.get("code") or "").strip().upper()
        tipo = params.get("type")
        if not (nome and codigo and tipo):
            raise UserError(_("Informe name, code e type."))
        if tipo not in ("sale", "purchase", "cash", "bank", "general"):
            raise UserError(_("type inválido: %s") % tipo)
        if Journal.search_count([("code", "=", codigo),
                                 ("company_id", "=", empresa.id)]):
            raise UserError(_(
                "Já existe diário com código %s em %s.")
                % (codigo, empresa.display_name))
        vals = {"name": nome, "code": codigo, "type": tipo,
                "company_id": empresa.id}
        for campo in ("default_account_id", "currency_id",
                      "sequence", "active"):
            if campo in params:
                vals[campo] = params[campo]
        j = Journal.with_company(empresa).create(vals)
        return {"criado": True, "journal_id": j.id, "name": j.name,
                "code": j.code, "type": j.type,
                "empresa": empresa.display_name}

    @gz_mcp_tool("diario_editar")
    def _gz_diario_editar(self, params):
        """Edita campos SEGUROS do diário.

        `type` e `company_id` ficam de fora: mudar o tipo de um diário
        com lançamentos reclassifica tudo que está nele, e mudar a
        empresa cruza contabilidades. Para isso, cria-se outro.
        """
        Journal = self._gz_env("account.journal", "update")
        j = Journal.browse(int(params.get("journal_id") or 0)).exists()
        if not j:
            raise UserError(_("Diário não encontrado."))
        permitidos = ("name", "code", "default_account_id",
                      "sequence", "active", "currency_id",
                      "bank_account_id", "refund_sequence")
        vals = {k: params[k] for k in permitidos if k in params}
        if not vals:
            raise UserError(_(
                "Nada a alterar. Campos editáveis: %s.")
                % ", ".join(permitidos))
        if "code" in vals and Journal.search_count([
                ("code", "=", str(vals["code"]).upper()),
                ("company_id", "=", j.company_id.id),
                ("id", "!=", j.id)]):
            raise UserError(_("Código %s já usado nesta empresa.")
                            % vals["code"])
        j.write(vals)
        return {"aplicado": True, "journal_id": j.id, "name": j.name,
                "code": j.code, "alterados": sorted(vals)}

    @gz_mcp_tool("diario_arquivar")
    def _gz_diario_arquivar(self, params):
        """Arquiva (nunca apaga) um diário. Diário com lançamento é
        história contábil; `active=False` o tira das listas e preserva
        tudo."""
        Journal = self._gz_env("account.journal", "update")
        j = Journal.browse(int(params.get("journal_id") or 0)).exists()
        if not j:
            raise UserError(_("Diário não encontrado."))
        lanc = self.env["account.move"].sudo().search_count([
            ("journal_id", "=", j.id), ("state", "=", "posted")])
        ativar = bool(params.get("ativar"))
        j.write({"active": ativar})
        return {"aplicado": True, "journal_id": j.id, "code": j.code,
                "active": ativar,
                "lancamentos_postados": lanc,
                "aviso": (_("O diário tem %s lançamento(s) postado(s) — "
                            "por isso é arquivado, nunca apagado.") % lanc
                          if lanc and not ativar else None)}
