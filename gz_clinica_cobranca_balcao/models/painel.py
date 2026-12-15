# -*- coding: utf-8 -*-
""""Falta cobrar" no Painel da recepção (PRD-3).

O dado já existia (`gz_fatura_pendente`, gravado), mas só aparecia numa
coluna opcional da Sala de espera e numa nota no chatter — coparticipação
esquecida é dinheiro perdido sem barulho. Ele vem junto com o "Cobrar no
balcão" porque, antes dele, contaria também o que a emissão rápida já tinha
cobrado sem baixar a pendência (o ruído do PRD-1).

**Na faixa "Precisa de ação", e não como cartão.** A aba da recepção tem de
6 a 8 cartões por desenho (`test_painel`: com o "Caixa do dia" já são 8), e a
faixa é exatamente "contagem que abre a lista", que só aparece quando há o
que fazer. Dois itens: os de HOJE (com o valor) e os dos 7 dias anteriores —
mais para trás é o que ninguém vai cobrar, e item que nunca zera treina a
não olhar.

Gancho `gz.clinica.indicadores._gz_acoes`. Só entram as unidades com o
financeiro da clínica ligado: com ele desligado a cobrança da consulta não
existe, e a pendência seria ruído.
"""
from datetime import timedelta

from odoo import api, models


class GzClinicaIndicadoresBalcao(models.AbstractModel):
    _inherit = "gz.clinica.indicadores"

    @api.model
    def _gz_acoes(self, perfil, periodo, empresas):
        res = super()._gz_acoes(perfil, periodo, empresas)
        Consulta = self.env["gz.clinica.consulta"]
        if perfil != "recepcao" or not Consulta.has_access("read"):
            return res
        hoje = periodo["hoje"]
        com_cobranca = empresas.filtered("gz_habilitar_financeiro")
        pendente = [("company_id", "in", com_cobranca.ids),
                    ("gz_fatura_pendente", "=", True)]
        visao = self.env.ref("gz_clinica.view_consulta_fila_recepcao_list",
                             raise_if_not_found=False)

        def acao(titulo, dominio):
            janela = self._gz_janela(titulo, "gz.clinica.consulta", dominio)
            if visao:
                janela["views"] = [[visao.id, "list"], [False, "form"]]
            return janela

        dominio = pendente + self._gz_dominio_periodo(hoje, hoje)
        # A busca é do usuário (regras dele); a soma relê as linhas como
        # sistema porque "já está em fatura válida?" atravessa a fatura.
        consultas = Consulta.search(dominio)
        if consultas:
            valor = sum(sum(c._gz_procedimentos_a_faturar().mapped("total"))
                        for c in consultas.sudo())
            res.append({
                "codigo": "falta_cobrar_hoje",
                "titulo": self.env._("Falta cobrar hoje · R$ %(v)s",
                                     v=self._gz_moeda_texto_balcao(valor)),
                "quantidade": len(consultas),
                "acao": acao(self.env._("Falta cobrar hoje"), dominio),
            })
        dominio = pendente + self._gz_dominio_periodo(
            hoje - timedelta(days=7), hoje - timedelta(days=1))
        quantidade = Consulta.search_count(dominio)
        if quantidade:
            res.append({
                "codigo": "falta_cobrar_7d",
                "titulo": self.env._("Falta cobrar (7 dias anteriores)"),
                "quantidade": quantidade,
                "acao": acao(self.env._("Falta cobrar"), dominio),
            })
        return res

    @staticmethod
    def _gz_moeda_texto_balcao(valor):
        texto = "{:,.2f}".format(valor or 0.0)
        return texto.replace(",", "X").replace(".", ",").replace("X", ".")
