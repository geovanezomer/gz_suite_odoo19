# -*- coding: utf-8 -*-
"""WhatsApp e Notas na aba "Contratos assinados" da página dos termos (FG1, entrega 1910b, 19/10/2026).

Pedido do dono (19/10/2026, com os prints das duas abas): "Naquele link onde aparecem os termos, na
parte de termos assinados, junto com o botão de 'baixar', preciso também de um botão de WhatsApp e
notas. Semelhante ao que temos na aba de 'Contratos parados'."

A página, as rotas e os ganchos são do `gz_contratos_clinica` (`gz.termo.link._gz_assinados_*`);
este arquivo os implementa reaproveitando o que a aba dos parados já faz (`pagina_parados.py`,
`pagina_parados_crm.py`, `higiene.py`) — sempre DEPOIS de o controller validar a sessão, em `sudo` e
só para o termo que a aba dos assinados mostraria ÀQUELE link (`_gz_termo_da_aba`: assinado, dos
quatro tipos, com o PDF final, de uma das unidades do link):

* **A linha é o termo** (referência "t<id>"). Termo do autoatendimento = o que tem pedido
  (`gz.contrato._gz_pedidos_da_pagina`); o do balcão não tem.
* **WhatsApp**: termo com pedido → o MESMO destino das mensagens do pedido (`_gz_parado_numero`:
  o celular confirmado; sem ele, o do cadastro do titular); termo do balcão → o telefone do cadastro
  do titular. Fixo → desabilitado ("ligue"); sem número → desabilitado com o motivo; quem pediu para
  sair (SAIR) ganha o selo e o botão manual continua. O texto é o da unidade do termo
  ("Mensagem do WhatsApp (contratos assinados)", Definições), com {nome}, {unidade} e {termo}.
* **Notas**: o MESMO painel dos parados — histórico higienizado (`_gz_historico`), notas do CRM e o
  motivo da recusa quando houver. Termo com pedido: lê o lead do pedido ("CRM"), o pedido ("Pedido")
  e o próprio termo ("Termo"); grava no lead (sem lead, no pedido). Termo do balcão: lê e grava no
  chatter do termo. A anotação é nota interna (sem e-mail nem notificação), com o autor
  "<nome do link> (página de termos)" (`_gz_anotar_em`).
"""
import re
from urllib.parse import quote

from odoo import api, fields, models

from .higiene import primeiro_nome_seguro, texto_do_html
from .mensagens import gz_adesao_formatar
from .pagina_parados import _texto_whatsapp, _variavel_desconhecida

#: a referência tipada de um termo da aba dos assinados (o controller já conferiu o formato)
REF_TERMO = re.compile(r"t[0-9]{1,9}")
#: variáveis da mensagem do botão WhatsApp dos assinados (nunca CPF, telefone, UC ou dado de saúde)
VARIAVEIS_WHATSAPP_ASSINADOS = ("nome", "unidade", "termo")
TEXTO_WHATSAPP_ASSINADOS = ("Olá {nome}, aqui é da {unidade}. Recebemos o seu termo assinado "
                            "({termo}). Posso ajudar em algo?")


class ResCompanyAssinados(models.Model):
    _inherit = "res.company"

    gz_adesao_whatsapp_assinados_texto = fields.Text(
        "Mensagem do WhatsApp (contratos assinados)",
        default=TEXTO_WHATSAPP_ASSINADOS,
        help="O texto que já vem escrito quando a recepção toca em \"WhatsApp\" na aba "
             "\"Contratos assinados\" da página dos termos desta unidade. Variáveis: {nome} "
             "(primeiro nome do titular), {unidade} (o nome da unidade para o associado) e {termo} "
             "(o número do termo). Em branco: o texto padrão.")

    @api.constrains("gz_adesao_whatsapp_assinados_texto")
    def _check_gz_adesao_whatsapp_assinados_texto(self):
        """Variável desconhecida é recusada ao salvar, como na mensagem dos parados."""
        for empresa in self:
            _variavel_desconhecida(self.env, empresa.gz_adesao_whatsapp_assinados_texto,
                                   VARIAVEIS_WHATSAPP_ASSINADOS)

    def _gz_adesao_whatsapp_assinados(self, nome, termo):
        """O texto do WhatsApp da aba dos assinados nesta unidade, com {nome} = `nome` (o primeiro
        nome do titular) e {termo} = `termo` (o número do termo)."""
        self.ensure_one()
        return _texto_whatsapp(gz_adesao_formatar(
            (self.gz_adesao_whatsapp_assinados_texto or "").strip() or TEXTO_WHATSAPP_ASSINADOS,
            {"nome": nome or "", "unidade": self._gz_adesao_nome_unidade(), "termo": termo or ""}))


class ResConfigSettingsAssinados(models.TransientModel):
    _inherit = "res.config.settings"

    gz_adesao_whatsapp_assinados_texto = fields.Text(
        related="company_id.gz_adesao_whatsapp_assinados_texto", readonly=False)


class GzTermoLinkAssinados(models.Model):
    """Os ganchos da aba dos assinados (`gz_contratos_clinica/models/termo_link.py`, FG1)."""
    _inherit = "gz.termo.link"

    # ── o termo, o pedido e o número ────────────────────────────────────
    def _gz_assinados_termo(self, ref):
        """O termo da referência `ref` ("t<id>") se a aba dos assinados deste link o mostra; senão
        vazio (o controller dá 404)."""
        self.ensure_one()
        if not isinstance(ref, str) or not REF_TERMO.fullmatch(ref):
            return self.env["gz.contrato"].sudo()
        return self._gz_termo_da_aba(int(ref[1:]))

    @staticmethod
    def _gz_titular_do_termo(contrato, pedido):
        """O nome do titular do termo (o do cadastro do vínculo; sem ele, o do pedido)."""
        return contrato.vinculo_id.paciente_id.name or (
            pedido and (pedido.t_nome or pedido.titular_id.name)) or ""

    def _gz_termo_numero(self, contrato, pedido):
        """(número para o WhatsApp com 55, "") ou (False, motivo) do termo: com pedido, o destino
        das mensagens dele (`_gz_parado_numero`); do balcão, o telefone do cadastro do titular."""
        if pedido:
            return pedido._gz_parado_numero()
        return self._gz_celular_de(
            contrato.sudo().vinculo_id.paciente_id.phone,
            self.env._("Sem celular no cadastro do titular: ligue para a família."),
            self.env._("Telefone fixo, sem WhatsApp: ligue para a família."))

    # ── os ganchos ──────────────────────────────────────────────────────
    def _gz_assinados_acoes(self, contratos):
        self.ensure_one()
        contratos = contratos.sudo()
        if not contratos:
            return {}
        pedidos = contratos._gz_pedidos_da_pagina()
        numeros = {contrato.id: self._gz_termo_numero(contrato, pedidos.get(contrato.id))
                   for contrato in contratos}
        optout = self._gz_numeros_optout([numero for numero, _m in numeros.values()])
        Adesao = self.env["gz.clinica.adesao"].sudo()
        com_pedido = Adesao.browse(sorted({pedido.id for pedido in pedidos.values()}))
        anotacoes = self._gz_anotacoes(com_pedido, self.env["crm.lead"].sudo(), termos=contratos)
        resultado = {}
        for contrato in contratos:
            pedido = pedidos.get(contrato.id)
            numero, sem_numero = numeros[contrato.id]
            chaves = [("gz.contrato", contrato.id)]
            if pedido:
                chaves.append(("gz.clinica.adesao", pedido.id))
                if pedido.lead_id:
                    chaves.append(("crm.lead", pedido.lead_id.id))
            resultado[contrato.id] = {
                "ref": "t%s" % contrato.id,
                "primeiro_nome": primeiro_nome_seguro(self._gz_titular_do_termo(contrato, pedido)),
                "whatsapp": {"pode": bool(numero), "motivo": sem_numero},
                "optout": bool(numero) and numero in optout,
                "anotacoes": sum(anotacoes.get(chave, (0, None))[0] for chave in chaves),
            }
        return resultado

    def _gz_assinados_whatsapp(self, contrato_id):
        self.ensure_one()
        contrato = self._gz_termo_da_aba(contrato_id)
        if not contrato:
            return None
        pedido = contrato._gz_pedidos_da_pagina().get(contrato.id)
        numero = self._gz_termo_numero(contrato, pedido)[0]
        if not numero:
            return None
        # A mensagem é da unidade DO TERMO (a da coluna "Unidade"), com o primeiro nome do titular
        # (nunca um número ou e-mail que esteja no lugar do nome) e o número do termo.
        empresa = contrato._gz_termos_pagina_unidade()
        texto = empresa._gz_adesao_whatsapp_assinados(
            primeiro_nome_seguro(self._gz_titular_do_termo(contrato, pedido)), contrato.name)
        return {"url": "https://wa.me/%s?text=%s" % (numero, quote(texto, safe="")),
                "contrato": contrato, "registro": contrato, "empresa": empresa,
                "referencia": contrato.name}

    def _gz_assinados_notas(self, ref):
        self.ensure_one()
        contrato = self._gz_assinados_termo(ref)
        if not contrato:
            return None
        pedido = contrato._gz_pedidos_da_pagina().get(contrato.id)
        empresa = contrato._gz_termos_pagina_unidade()
        if pedido:
            lead = pedido.lead_id
            registros = ([(lead, self.env._("CRM"))] if lead else []) + [
                (pedido, self.env._("Pedido")), (contrato, self.env._("Termo"))]
            notas_crm = texto_do_html(lead.description) if lead else ""
            motivo = self._gz_motivo_recusa(pedido)
        else:
            registros, notas_crm, motivo = [(contrato, "")], "", ""
        historico, mais = self._gz_historico(registros, empresa)
        return {"contrato": contrato, "notas_crm": notas_crm, "sem_crm": not pedido,
                "historico": historico, "mais": mais, "registro": contrato, "empresa": empresa,
                "referencia": contrato.name, "motivo_recusa": motivo}

    def _gz_assinados_anotar(self, ref, texto):
        self.ensure_one()
        contrato = self._gz_assinados_termo(ref)
        if not contrato:
            return None
        pedido = contrato._gz_pedidos_da_pagina().get(contrato.id)
        alvo = (pedido.lead_id or pedido) if pedido else contrato
        base = {"contrato": contrato, "registro": alvo,
                "empresa": contrato._gz_termos_pagina_unidade(), "referencia": contrato.name}
        recusa = self._gz_anotar_em(alvo, texto)
        if recusa:
            return dict(base, ok=False, mensagem=recusa)
        if alvo._name == "crm.lead":
            destino = self.env._("Anotação salva no CRM.")
        elif alvo._name == "gz.clinica.adesao":
            destino = self.env._("Anotação salva no pedido.")
        else:
            destino = self.env._("Anotação salva no termo.")
        return dict(base, ok=True, mensagem=destino)
