# -*- coding: utf-8 -*-
"""Configurações da Assinatura (24/09/2026).

Política de envio e de confirmação saiu do formulário de CADA pedido e
veio para cá: canais do link (e-mail, WhatsApp), código de confirmação,
mensagens do WhatsApp e o que estava fixo no código.

Guardado em `ir.config_parameter`. **Booleanos**: o Odoo APAGA o
parâmetro quando o campo é desmarcado; por isso a leitura trata ausente
como desligado, e os que nascem ligados são semeados em
`data/gz_sign_config_data.xml` (noupdate — a escolha do cliente fica).
"""
import logging

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)

PREFIXO = "gz_sign."

#: FM1c (21/10/2026, achado M2P-B2): prazo padrão do link de quem assinou para baixar o documento.
DOCUMENTO_ASSINADO_DIAS = 30

#: Obra 2811 (F4.2, ODO-5): constantes da suíte. Só mudam com o advogado ou o engenheiro, nunca
#: com o dono, e a produção usa o padrão desde 25/09/2026 (conferido em 28/11). O parâmetro
#: gravado (`gz_sign.<chave>`) FICA no banco e passa a ser ignorado; se diferir, vai um aviso
#: ao log. Para mudar, muda aqui (com teste), não na tela.
CONSTANTES = {
    "codigo_validade_min": 10,   # minutos de validade do código
    "codigo_tentativas": 5,      # erros aceitos por código
    "codigo_envios_max": 10,     # códigos por link (10 × 5 = no máximo 50 palpites)
    "timbrado_topo_mm": 45,      # margem do cabeçalho do papel timbrado
    "timbrado_base_mm": 30,      # margem do rodapé do papel timbrado
}

MSG_LINK_PADRAO = (
    "Olá, {nome}. {empresa} enviou um documento para a sua assinatura: "
    "{documento}. Leia e assine pelo link: {link}{validade}")
MSG_CODIGO_PADRAO = (
    "{empresa}: seu código para assinar \"{documento}\" é {codigo}. "
    "Vale por {minutos} minutos.")


class _Faltante(dict):
    """`format_map` tolerante: campo desconhecido fica como está.

    A mensagem é escrita por quem configura; um `{campo}` digitado errado
    não pode derrubar o envio.
    """

    def __missing__(self, chave):
        return "{%s}" % chave


def gz_sign_formatar(modelo, padrao, **campos):
    """Preenche a mensagem; se o texto tiver chaves quebradas, usa o padrão."""
    try:
        return (modelo or padrao).format_map(_Faltante(**campos))
    except (ValueError, IndexError):
        _logger.warning("GZ Sign: mensagem configurada inválida; usando a "
                        "padrão.")
        return padrao.format_map(_Faltante(**campos))


class GzSignConfig(models.AbstractModel):
    """Leitura central das configurações — um lugar só."""

    _name = "gz.sign.config"
    _description = "Configurações da Assinatura"

    # Só Python (controllers, modelos, defaults). `@api.private` (varredura de RPC da auditoria
    # de 16/10/2026): o `call_kw` do Odoo 19 não confere acesso, e isto lê os parâmetros em
    # `sudo` — qualquer usuário logado, até o portal, lia a configuração.
    @api.private
    @api.model
    def gz_ler(self):
        icp = self.env["ir.config_parameter"].sudo()

        def sim(chave):
            return (icp.get_param(PREFIXO + chave) or "").lower() in (
                "true", "1", "yes")

        def inteiro(chave, padrao):
            try:
                return max(int(icp.get_param(PREFIXO + chave) or padrao), 0)
            except ValueError:
                return padrao

        def constante(chave):
            gravado = icp.get_param(PREFIXO + chave)
            if gravado not in (None, False, "") and str(gravado).strip() != str(CONSTANTES[chave]):
                _logger.warning("GZ Sign: %s%s=%r gravado é ignorado; vale a constante da "
                                "suíte %s (obra 2811, F4.2).", PREFIXO, chave, gravado,
                                CONSTANTES[chave])
            return CONSTANTES[chave]

        return {
            "link_email": sim("link_email"),
            "link_whatsapp": sim("link_whatsapp"),
            "msg_link_whatsapp": icp.get_param(
                PREFIXO + "msg_link_whatsapp") or MSG_LINK_PADRAO,
            "codigo_exigir": sim("codigo_exigir"),
            "codigo_email": sim("codigo_email"),
            "codigo_whatsapp": sim("codigo_whatsapp"),
            "msg_codigo_whatsapp": icp.get_param(
                PREFIXO + "msg_codigo_whatsapp") or MSG_CODIGO_PADRAO,
            "codigo_validade_min": constante("codigo_validade_min"),
            "codigo_tentativas": constante("codigo_tentativas"),
            "codigo_envios_max": constante("codigo_envios_max"),
            "validade_dias": inteiro("validade_dias", 0),
            "copia_conclusao": sim("copia_conclusao"),
            # FM1c (21/10/2026): por quantos dias, contados da assinatura, o link de quem assinou
            # ainda baixa o documento (vazio ou zero: 30 — nunca sem prazo).
            "documento_assinado_dias": inteiro("documento_assinado_dias",
                                               DOCUMENTO_ASSINADO_DIAS) or DOCUMENTO_ASSINADO_DIAS,
            "leitura_obrigatoria": sim("leitura_obrigatoria"),
            "lembrete_ativo": sim("lembrete_ativo"),
            "lembrete_intervalo_dias": inteiro("lembrete_intervalo_dias", 2)
            or 2,
            "lembrete_max": inteiro("lembrete_max", 3),
            "avisar_cada_assinatura": sim("avisar_cada_assinatura"),
            "percorrer_documento": sim("percorrer_documento"),
            "comprovante_modelo": icp.get_param(
                PREFIXO + "comprovante_modelo") or "layout",
            "timbrado_topo_mm": constante("timbrado_topo_mm"),
            "timbrado_base_mm": constante("timbrado_base_mm"),
        }


class ResConfigSettingsGzSign(models.TransientModel):
    _inherit = "res.config.settings"

    gz_sign_link_email = fields.Boolean(
        string="Enviar o link por e-mail",
        config_parameter="gz_sign.link_email",
        help="O link de assinatura vai para o e-mail de cada signatário.")
    gz_sign_link_whatsapp = fields.Boolean(
        string="Enviar o link por WhatsApp",
        config_parameter="gz_sign.link_whatsapp",
        help="O link vai também (ou só) por WhatsApp, para o telefone do "
             "signatário. Disponível com o WhatsApp configurado.")
    gz_sign_msg_link_whatsapp = fields.Char(
        string="Mensagem do link no WhatsApp",
        config_parameter="gz_sign.msg_link_whatsapp",
        help="Campos: {nome} {empresa} {documento} {link} {validade}. Em "
             "branco, usa o texto padrão.")
    gz_sign_codigo_exigir = fields.Boolean(
        string="Exigir código de confirmação",
        config_parameter="gz_sign.codigo_exigir",
        help="Ao clicar em Assinar, o signatário recebe um código de 6 "
             "dígitos e precisa informá-lo. Prova que quem assina controla "
             "o e-mail ou o telefone. Vale para os pedidos enviados daqui "
             "em diante.")
    gz_sign_codigo_email = fields.Boolean(
        string="Código por e-mail", config_parameter="gz_sign.codigo_email",
        help="O código vai para o e-mail do signatário.")
    gz_sign_codigo_whatsapp = fields.Boolean(
        string="Código por WhatsApp",
        config_parameter="gz_sign.codigo_whatsapp",
        help="O código vai para o telefone do signatário por WhatsApp.")
    gz_sign_msg_codigo_whatsapp = fields.Char(
        string="Mensagem do código no WhatsApp",
        config_parameter="gz_sign.msg_codigo_whatsapp",
        help="Campos: {nome} {empresa} {documento} {codigo} {minutos}. Em "
             "branco, usa o texto padrão.")
    gz_sign_codigo_validade_min = fields.Integer(
        string="Validade do código (minutos)",
        config_parameter="gz_sign.codigo_validade_min",
        help="Tempo para o signatário informar o código.")
    gz_sign_codigo_tentativas = fields.Integer(
        string="Tentativas por código",
        config_parameter="gz_sign.codigo_tentativas",
        help="Erros aceitos antes de exigir um código novo.")
    gz_sign_codigo_envios_max = fields.Integer(
        string="Códigos por link",
        config_parameter="gz_sign.codigo_envios_max",
        help="Teto de segurança: acima dele, é preciso reenviar o link. "
             "Com 10 códigos e 5 tentativas, no máximo 50 palpites.")
    gz_sign_validade_dias = fields.Integer(
        string="Validade padrão do link (dias)",
        config_parameter="gz_sign.validade_dias",
        help="Preenche o \"Válido até\" de cada pedido novo. Zero = o link "
             "não expira.")
    gz_sign_documento_assinado_dias = fields.Integer(
        string="Prazo do link para baixar o documento assinado (dias)",
        config_parameter="gz_sign.documento_assinado_dias",
        help="Contado da assinatura: depois dele, o link de quem assinou deixa de baixar o "
             "documento (a pessoa pede uma nova cópia à unidade). Vazio ou zero: 30 dias. A "
             "verificação pública pelo código e o Cofre não mudam.")
    gz_sign_copia_conclusao = fields.Boolean(
        string="Enviar cópia assinada ao concluir",
        config_parameter="gz_sign.copia_conclusao",
        help="Quando todos assinam, cada signatário recebe por e-mail o "
             "PDF final assinado.")
    gz_sign_leitura_obrigatoria = fields.Boolean(
        string="Exigir \"Li o documento\" para assinar",
        config_parameter="gz_sign.leitura_obrigatoria",
        help="O signatário precisa marcar que leu e concorda com o "
             "documento antes de assinar.")
    gz_sign_comprovante_modelo = fields.Selection([
        ("layout", "Layout da empresa"),
        ("timbrado", "Papel timbrado em PDF"),
        ("simples", "Simples"),
    ], string="Modelo do comprovante",
        config_parameter="gz_sign.comprovante_modelo",
        help="Layout da empresa: logo, cores e textos do Layout do documento "
             "nativo (o mesmo das faturas). Papel timbrado: o PDF de cada "
             "empresa, por baixo. Simples: sem moldura.")
    gz_sign_timbrado_topo_mm = fields.Integer(
        string="Margem superior (mm)",
        config_parameter="gz_sign.timbrado_topo_mm",
        help="Espaço reservado ao cabeçalho do papel timbrado.")
    gz_sign_timbrado_base_mm = fields.Integer(
        string="Margem inferior (mm)",
        config_parameter="gz_sign.timbrado_base_mm",
        help="Espaço reservado ao rodapé do papel timbrado.")
    gz_sign_lembrete_ativo = fields.Boolean(
        string="Lembretes automáticos",
        config_parameter="gz_sign.lembrete_ativo",
        help="Quem não assinou recebe o link de novo, pelos mesmos canais.")
    gz_sign_lembrete_intervalo_dias = fields.Integer(
        string="A cada (dias)",
        config_parameter="gz_sign.lembrete_intervalo_dias",
        help="Dias desde o último envio até o próximo lembrete.")
    gz_sign_lembrete_max = fields.Integer(
        string="No máximo (lembretes)",
        config_parameter="gz_sign.lembrete_max",
        help="Quantos lembretes por pessoa, no máximo.")
    gz_sign_avisar_cada_assinatura = fields.Boolean(
        string="Avisar o responsável a cada assinatura",
        config_parameter="gz_sign.avisar_cada_assinatura",
        help="Além da conclusão, recusa e prazo vencido, que sempre avisam.")
    gz_sign_percorrer_documento = fields.Boolean(
        string="Exigir percorrer o documento até o fim",
        config_parameter="gz_sign.percorrer_documento",
        help="O botão de assinar só libera depois que a pessoa chega à "
             "última página do documento.")
    gz_sign_whatsapp_disponivel = fields.Boolean(
        compute="_compute_gz_sign_whatsapp_disponivel",
        help="O WhatsApp da empresa está instalado e configurado.")

    def _compute_gz_sign_whatsapp_disponivel(self):
        disponivel = self.env["gz.sign.request"]._gz_whatsapp_configurado()
        for registro in self:
            registro.gz_sign_whatsapp_disponivel = disponivel

    def action_gz_sign_modelos_email(self):
        return {
            "type": "ir.actions.act_window",
            "name": _("Modelos de e-mail da Assinatura"),
            "res_model": "mail.template", "view_mode": "list,form",
            "domain": [("model", "in", ("gz.sign.signer",
                                        "gz.sign.request"))],
        }
