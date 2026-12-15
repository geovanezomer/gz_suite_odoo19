# -*- coding: utf-8 -*-
"""Cartão "Caixa do dia" no painel da clínica (tarefa R1, decisão §4.7).

Estende o gancho `gz.clinica.indicadores._gz_cartoes` (contrato da onda 0
do upgrade clínico): a aba Recepção ganha a situação do caixa de hoje de
cada unidade marcada — aberto, fechado ou não aberto — e a diferença
entre o contado e o esperado (abertura e fechamento). Diferença zero é
verde; caixa de um dia anterior ainda aberto é vermelho (alguém esqueceu
de fechar e o dinheiro de dois dias está misturado).

Lê `gz.caixa.dia` com as regras do usuário (recepção e gestor têm
leitura; a regra "por unidade" limita às empresas permitidas). Sem ACL,
o cartão não entra.
"""
from odoo import api, models


class GzClinicaIndicadoresCaixa(models.AbstractModel):
    _inherit = "gz.clinica.indicadores"

    @api.model
    def _gz_semaforo_padrao(self):
        res = super()._gz_semaforo_padrao()
        # Diferença (absoluta) do dia: zero verde, qualquer outra amarelo.
        res["caixa_hoje"] = [0, None, "menor"]
        return res

    @api.model
    def _gz_cartoes(self, perfil, periodo, empresas):
        res = super()._gz_cartoes(perfil, periodo, empresas)
        if perfil == "recepcao" and self.env["gz.caixa.dia"].has_access(
                "read"):
            res.append(self._gz_cartao_caixa(periodo, empresas))
        return res

    @api.model
    def _gz_cartao_caixa(self, periodo, empresas):
        hoje = periodo["hoje"]
        dias = self.env["gz.caixa.dia"].search(
            [("company_id", "in", empresas.ids),
             "|", ("data", "=", hoje), ("estado", "=", "aberto")],
            order="data desc, id desc")
        abertos = fechados = sem_caixa = atrasados = 0
        diferenca = 0.0
        for empresa in empresas:
            do_dia = dias.filtered(lambda d, e=empresa: d.company_id == e)
            dia = (do_dia.filtered(lambda d: d.data == hoje)[:1]
                   or do_dia.filtered(lambda d: d.estado == "aberto")[:1])
            if not dia:
                sem_caixa += 1
                continue
            if dia.estado == "aberto":
                abertos += 1
                atrasados += dia.data < hoje
            else:
                fechados += 1
            diferenca += abs(dia.abertura_diferenca or 0.0) \
                + abs(dia.fechamento_diferenca or 0.0)
        diferenca = round(diferenca, 2)
        partes = []
        if abertos:
            partes.append(self.env._("%(n)s aberto(s)", n=abertos))
        if fechados:
            partes.append(self.env._("%(n)s fechado(s)", n=fechados))
        if sem_caixa:
            partes.append(self.env._("%(n)s não aberto(s)", n=sem_caixa))
        if atrasados:
            partes.append(self.env._("%(n)s de dia anterior", n=atrasados))
        if abertos or fechados:
            partes.append(self.env._("diferença R$ %(v)s",
                                     v=self._gz_moeda_texto(diferenca)))
            semaforo = ("vermelho" if atrasados
                        else self._gz_semaforo("caixa_hoje", diferenca))
        else:
            semaforo = None
        return self._gz_cartao(
            "caixa_hoje", "recepcao", 60, self.env._("Caixa do dia"),
            diferenca if (abertos or fechados) else None, "texto",
            self.env._("Situação do caixa de hoje em cada unidade marcada "
                       "e a soma das diferenças entre o contado e o "
                       "esperado, na abertura e no fechamento. Caixa de um "
                       "dia anterior ainda aberto fica vermelho."),
            valor_texto=" · ".join(partes),
            semaforo=semaforo,
            acao=self.env["ir.actions.actions"]._for_xml_id(
                "gz_clinica_caixa.action_caixa_recepcao"))

    @staticmethod
    def _gz_moeda_texto(valor):
        texto = "{:,.2f}".format(valor or 0.0)
        return texto.replace(",", "X").replace(".", ",").replace("X", ".")
