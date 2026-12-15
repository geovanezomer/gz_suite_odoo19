# -*- coding: utf-8 -*-
"""O autoatendimento no Whats MKT.

* As variáveis do autoatendimento nas campanhas: {link_dependentes} vira um link PESSOAL por
  destinatário (só titular de convênio com autoatendimento; os demais recebem o endereço geral
  /adesao).
* Opt-out em processo (decisão do dono D4, AD2R 15/10/2026): quando um número PASSA a opt-out, o
  Whats MKT chama `wl.consent._wl_apos_opt_out`; aqui, o adaptador fino entrega ao pedido
  (`gz.clinica.adesao._gz_optout_em_processo`, em rotinas.py), que marca os pedidos abertos com
  aquele celular e avisa a recepção da unidade de cada um. As mensagens do processo continuam
  (`send_text_safe(..., finalidade="processo")`).
* Conexão do WhatsApp (onda c1, FC3, 17/10/2026; auditoria funcional 1710b, A3): quando o
  WhatsApp da clínica CAI ou VOLTA, o Whats MKT chama `wl.conexao._wl_conexao_mudou` (pelo webhook
  da Evolution ou porque a própria fila percebeu); aqui, o adaptador fino entrega à fila
  (`gz.clinica.adesao.envio._gz_conexao_mudou`, em mensagens.py), que pausa os envios (sem gastar
  tentativas), avisa o admin uma vez e, ao voltar, retoma sozinha.
"""
from odoo import api, models


class WlCampaignRecipientAutoatendimento(models.Model):
    _inherit = "wl.campaign.recipient"

    def _wl_variaveis(self, texto):
        valores = super()._wl_variaveis(texto)
        if self.partner_id and any("{%s}" % k in (texto or "") for k in (
                "link_dependentes", "convenio", "cidade", "valor_dependente")):
            extras = self.partner_id._gz_adesao_variaveis(texto, origem="campanha")
            extras.pop("nome", None)   # o {nome} do Whats MKT já vale
            valores.update(extras)
        return valores


class WlConsentAutoatendimento(models.Model):
    _inherit = "wl.consent"

    @api.model
    def _wl_apos_opt_out(self, phone, source):
        """O número acabou de pedir para sair: avisa os pedidos abertos com esse celular. Já roda
        sob savepoint (`_wl_avisar_opt_out`): um erro aqui não desfaz o opt-out."""
        super()._wl_apos_opt_out(phone, source)
        self.env["gz.clinica.adesao"].sudo()._gz_optout_em_processo(phone, source)


class WlConexaoAutoatendimento(models.AbstractModel):
    _inherit = "wl.conexao"

    @api.model
    def _wl_conexao_mudou(self, conectado, desde, detalhe, origem):
        """O WhatsApp caiu ou voltou: a fila do autoatendimento pausa/retoma e o admin é avisado.
        Já roda sob savepoint (`_wl_conexao_registrar`): um erro aqui não desfaz o estado."""
        super()._wl_conexao_mudou(conectado, desde, detalhe, origem)
        self.env["gz.clinica.adesao.envio"].sudo()._gz_conexao_mudou(
            conectado, desde=desde, detalhe=detalhe, origem=origem)
