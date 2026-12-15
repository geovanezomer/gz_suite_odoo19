# -*- coding: utf-8 -*-
"""R4c (decisão do dono): o aviso à cooperativa é MANUAL, da recepcionista.

Assinado o aditivo de troca de UC ou o termo de exclusão (`editar_r4.py`), o pedido ganha o
LEMBRETE `gz_rc_coop_lembrete` ("UC antiga X → nova Y" / "exclusão de <dependente> da UC X"). A
área mostra o lembrete, discreto, no alto da lista da unidade (qualquer aba, sem prazo de 30 dias:
ele fica até alguém marcar) e na linha do "Resolvidos". O "Sim" ao "Já enviou?" (V4: a pergunta
única, antes "Já avisei") só grava a nota no histórico do
pedido (quem, quando) e o lembrete some. Sem atividade, sem e-mail, sem fila.
"""
import logging

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Domain

_logger = logging.getLogger(__name__)

#: quantos lembretes a lista mostra (o resto: "e mais N")
LEMBRETES_MAX = 20
PREFIXO = "Lembrete: avise a cooperativa — "


class GzRecepcaoConsultaCooperativa(models.AbstractModel):
    _inherit = "gz.recepcao.consulta"

    @api.model
    def _gz_dom_lembrete(self, unidade):
        return Domain("company_id", "=", unidade.id) & Domain("gz_rc_coop_lembrete", "!=", False)

    @api.model
    def _gz_textos_lembrete(self, pedido):
        # texto do SERVIDOR (o número da UC é o que a recepção precisa passar à cooperativa; a
        # máscara de números longos do `texto_seguro` o esconderia); a página escapa
        return [PREFIXO + linha.strip()[:300]
                for linha in (pedido.gz_rc_coop_lembrete or "").split("\n") if linha.strip()]

    @api.model
    def _gz_lembretes_cooperativa(self, unidade):
        """{"itens": [{"id", "numero", "nome", "textos"}], "mais"} — os lembretes da unidade."""
        if not unidade:
            return {"itens": [], "mais": 0}
        Adesao = self.env["gz.clinica.adesao"]
        dominio = self._gz_dom_lembrete(unidade)
        total = Adesao.search_count(dominio)
        pedidos = Adesao.search(dominio, order="write_date asc, id asc", limit=LEMBRETES_MAX)
        return {"itens": [{"id": pedido.id, "numero": pedido.name or "",
                           "nome": self._gz_nome(pedido),
                           "textos": self._gz_textos_lembrete(pedido)} for pedido in pedidos],
                "mais": max(total - len(pedidos), 0)}

    @api.model
    def _gz_pedido_lembrete(self, unidade, pedido_id):
        """O pedido DA UNIDADE com lembrete aberto, ou vazio (a rota responde o 404 neutro)."""
        if not unidade or not isinstance(pedido_id, int):
            return self.env["gz.clinica.adesao"]
        return self.env["gz.clinica.adesao"].search(
            Domain("id", "=", pedido_id) & self._gz_dom_lembrete(unidade), limit=1)

    def _gz_linha_resolvidos(self, pedido, agora, novo_desde):
        linha = super()._gz_linha_resolvidos(pedido, agora, novo_desde)
        linha["lembretes"] = self._gz_textos_lembrete(pedido)
        return linha


class GzRecepcaoAcaoCooperativa(models.AbstractModel):
    _inherit = "gz.recepcao.acao"

    @api.model
    def _gz_avisei_cooperativa(self, ator, pedido, codigo):
        """O "Sim" ao "Já enviou?" do lembrete (V4: a pergunta única; antes "Já avisei"): a nota
        no histórico (quem, quando) e o lembrete some. Nada mais."""
        def fazer():
            pedido.invalidate_recordset(["gz_rc_coop_lembrete"])
            textos = [linha for linha in (pedido.gz_rc_coop_lembrete or "").split("\n")
                      if linha.strip()]
            if not textos:
                raise UserError(self.env._("Este lembrete já foi marcado como avisado."))
            agora = fields.Datetime.now()
            quem = ator.usuario.sudo().name or ""
            self._gz_nota(pedido, self.env._(
                "Cooperativa avisada pela recepção: %(o)s. Por %(q)s em %(h)s.",
                o="; ".join(textos), q=quem, h=pedido._gz_hora_local(agora, "%d/%m/%Y às %H:%M")))
            pedido.write({"gz_rc_coop_lembrete": False, "gz_rc_coop_avisado_em": agora,
                          "gz_rc_coop_avisado_por_id": ator.usuario.id})
            return {}
        return self._gz_fazer(ator, pedido, "avisou_cooperativa", codigo, fazer)


class GzClinicaVinculoDesfazerCooperativa(models.Model):
    """V4 (conselho V3, BUG-01; dono 09/11 22:21): "Desfazer saída" e o lembrete da cooperativa.

    O aviso à cooperativa é SEMPRE manual, da recepção — aqui só o LEMBRETE na área (nada de
    e-mail, mensagem, atividade ou fila). Depois de desfazer a saída (`gz_clinica`, `super()`):

    * a linha "exclusão de X" ainda NÃO avisada sai do lembrete (do pedido do "Editar contrato";
      no termo da "Exclusão ou cancelamento", o lembrete passa a citar só quem continua fora — e,
      se ninguém continua, fecha com a nota "nada a avisar");
    * se a exclusão JÁ foi avisada (o lembrete foi respondido, ou o relatório de exclusão com ela
      foi marcado como enviado), o lembrete ganha "X voltou à UC Y (saída desfeita)" para a
      recepção avisar a volta.
    """
    _inherit = "gz.clinica.paciente.convenio"

    @api.private
    def gz_desfazer_saida(self, motivo):
        saidas = {vinculo.id: vinculo.sudo()._gz_ultima_saida() for vinculo in self}
        resultado = super().gz_desfazer_saida(motivo)
        for vinculo in self:
            vinculo.sudo()._gz_rc_coop_saida_desfeita(saidas.get(vinculo.id))
        return resultado

    def _gz_rc_coop_saida_desfeita(self, saida):
        self.ensure_one()
        vinculo = self.sudo()
        if not saida:
            return False
        Relatorio = self.env["gz.recepcao.relatorio"]
        titular = Relatorio._gz_vinculo_titular(vinculo.convenio_id, vinculo.titular_id)
        uc = Relatorio._gz_uc(titular) if titular else "-"
        nome = vinculo.paciente_id.name or "-"
        # o termo da ÁREA que fez esta saída (FR14 ou "Editar contrato"); o do backend não tem
        # lembrete
        termo = Relatorio._gz_termo_saida("exclusao", titular, vinculo, saida.data).sudo() \
            .filtered(lambda t: t.gz_rc_saida or t.gz_rc_exclusao_motivo)
        pedido = termo._gz_rc_pedido_do_termo() if termo else self.env["gz.clinica.adesao"]
        # 1. ainda não avisada: a linha sai do lembrete (do pedido e/ou do termo)
        tirou = bool(pedido) and pedido._gz_rc_coop_tirar_exclusao(nome)
        pendente = bool(termo.gz_rc_saida) and not termo.gz_rc_saida_coop_em
        if pendente and not termo.dependente_vinculo_ids.filtered(lambda v: not v.ativo):
            termo.write({"gz_rc_saida_coop_em": fields.Datetime.now(),
                         "gz_rc_saida_coop_por_id": self.env.uid})
            self.env["gz.recepcao.saida"]._gz_nota(termo, self.env._(
                "Lembrete da cooperativa fechado: a saída de %s foi desfeita antes do aviso "
                "(nada a avisar).", nome))
        if tirou or pendente:
            return True
        # 2. já avisada (o lembrete respondido, ou o relatório com ela marcado como enviado)?
        enviado = self.env["gz.recepcao.cooperativa"].sudo().search_count(
            [("evento_id", "=", saida.id), ("enviado_em", "!=", False)], limit=1)
        if not (termo or enviado):
            return False            # nunca chegou à cooperativa: nada a avisar
        texto = self.env._("%(n)s voltou à UC %(uc)s (saída desfeita)", n=nome, uc=uc)
        if termo.gz_rc_saida:
            voltou = ", ".join(n for n in (termo.gz_rc_coop_voltou or "").split(", ") + [nome]
                               if n and n != "-")
            termo.write({"gz_rc_coop_voltou": ", ".join(dict.fromkeys(voltou.split(", "))),
                         "gz_rc_saida_coop_em": False, "gz_rc_saida_coop_por_id": False})
            self.env["gz.recepcao.saida"]._gz_nota(termo, self.env._(
                "Lembrete na Gestão de Contratos: a recepção avisa a cooperativa — %s.", texto))
            return True
        pedido = pedido or self.env["gz.clinica.adesao"].sudo().search(
            [("titular_vinculo_id", "=", titular.id)], order="id desc", limit=1) \
            if titular else pedido
        if pedido:
            return pedido._gz_rc_coop_acrescentar(texto, self.env._("saída desfeita"))
        # a família sem pedido no autoatendimento (cadastro antigo): a nota no titular
        _logger.warning("Gestão de Contratos: saída desfeita de %s (vínculo %s) já avisada à "
                        "cooperativa, sem pedido para o lembrete.", nome, vinculo.id)
        (titular.paciente_id or vinculo.titular_id).with_context(
            gz_registro_clinico=True).message_post(
            body=self.env._("Avise a cooperativa (a recepção avisa): %s.", texto),
            subtype_xmlid="mail.mt_note")
        return False
